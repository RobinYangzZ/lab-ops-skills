# 部署 Ubuntu 24.04 开发服务器

## 1. 核对目标主机

下列流程在管理员已能通过 SSH 登录宿主机的情况下执行。确认内网或 VPN IPv4、可用的 SSH 端口、现有盘的挂载点、计划的 CPU 和内存上限。新节点示例使用两个既有数据盘和根文件系统的空余容量。

~~~bash
hostname
ip -brief -4 address
lsblk -e 7 -o NAME,SIZE,TYPE,FSTYPE,FSAVAIL,MOUNTPOINTS
findmnt --fstab
free -h
nproc
nvidia-smi -L
getent passwd 2000 || true
getent group 2000 || true
~~~

模板在各容器内使用 UID/GID `2000`。把这个数字保留给容器映射。合并的是已有可写文件系统上的新目录，先核实数据盘已经挂载并在重启后能按 UUID 挂载。EFI、swap 和未明确授权处理的原始磁盘留给系统管理员。

## 2. 准备 Docker、CDI 和存储工具

宿主机 Docker Engine 应支持原生 CDI。Docker Engine 28.3 起默认启用。已有 Engine 时检查版本和现有 APT 源，再决定是否安装。

~~~bash
sudo docker version
sudo docker compose version
sudo apt-get update
sudo apt-get install --no-remove ca-certificates curl gnupg mergerfs rsync python3
~~~

### Docker CE APT 源

宿主机缺少 Docker Engine 时，使用下例添加 Docker CE 的独立源。已配置同一仓库时沿用现有条目。Docker CE 软件包与 Ubuntu 镜像使用不同的仓库。若服务器访问 Docker 官方源不顺，可把 `repo` 改为 `https://mirrors.aliyun.com/docker-ce/linux/ubuntu`。安装前检查 APT 的变更清单及已有 containerd、runc 的用途。

~~~bash
repo=https://download.docker.com/linux/ubuntu
sudo install -d -m 0755 /etc/apt/keyrings
sudo curl -fsSL "$repo/gpg" -o /etc/apt/keyrings/lab-docker.asc
sudo chmod 0644 /etc/apt/keyrings/lab-docker.asc
sudo tee /etc/apt/sources.list.d/lab-docker.sources >/dev/null <<EOF
Types: deb
URIs: $repo
Suites: noble
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/lab-docker.asc
EOF
sudo apt-get update
apt-cache policy docker-ce docker-compose-plugin
sudo apt-get --no-remove install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
~~~

[Docker 的 Ubuntu 安装文档](https://docs.docker.com/engine/install/ubuntu/) · [阿里云 Docker CE 源](https://developer.aliyun.com/mirror/docker-ce/)

### 规划 Docker 网段

每个账号的 Compose 项目会占用一个独立 bridge 子网。计划开通 60 个账号时，先核对路由和现有 Docker 子网，再为新账号和其他容器留出容量。核对时包括局域网、VPN 和其他须通过宿主机访问的网段。

~~~bash
ip -4 route show table all
sudo docker network ls
sudo docker network inspect --format '{{.Name}} {{json .IPAM.Config}}' $(sudo docker network ls -q)
~~~

例如，确认 `10.240.0.0/16` 在现场没有冲突后，将 `"default-address-pools": [{"base": "10.240.0.0/16", "size": 24}]` 合并进宿主机 `/etc/docker/daemon.json`。这个池可划分 256 个 `/24` 子网。保留文件中的其他设置，先验证配置。已有业务的宿主机安排维护窗口后再重启 Docker，已创建的网络保留原网段。

~~~bash
sudo dockerd --validate --config-file /etc/docker/daemon.json
~~~

[Docker 网络文档](https://docs.docker.com/engine/network/) · [dockerd 配置文档](https://docs.docker.com/reference/cli/dockerd/)

### NVIDIA CDI

先在宿主机验证 `nvidia-smi -L`。用 NVIDIA 的正式 APT 仓库安装支持原生 CDI 的 Toolkit；只采用 CDI 时可安装 `nvidia-container-toolkit-base`。使用发行版签名验证软件包。已经能列出 `nvidia.com/gpu=all` 时直接复用。

~~~bash
sudo install -d -m 0755 /etc/apt/keyrings
curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey |
  sudo gpg --dearmor -o /etc/apt/keyrings/lab-nvidia-container.gpg
curl -fsSL https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list |
  sed '/^deb https:/!d;s#^deb https://#deb [signed-by=/etc/apt/keyrings/lab-nvidia-container.gpg] https://#' |
  sudo tee /etc/apt/sources.list.d/lab-nvidia-container.list >/dev/null
sudo apt-get update
sudo apt-get --no-remove install --no-install-recommends nvidia-container-toolkit-base
sudo nvidia-ctk cdi list
~~~

Toolkit 1.18 及以上通常由 `nvidia-cdi-refresh` 自动生成配置。列表缺少 GPU 时先查看 `journalctl -u nvidia-cdi-refresh.service`，然后按 NVIDIA 文档触发刷新。官方仓库下载失败时，可通过可达的电脑下载同版本包，在目标主机用已验证 APT 索引里的 SHA-256 对照后再安装。真正测试容器直通用 `docker run --device nvidia.com/gpu=all`。使用支持原生 CDI 的 Docker 时，生成 CDI 配置即可测试。

[NVIDIA CDI 文档](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/cdi-support.html) · [NVIDIA APT 文档](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html#with-apt-ubuntu-debian) · [Docker CDI 文档](https://docs.docker.com/reference/cli/docker/container/run/#cdi-devices)

## 3. 汇聚已有磁盘的专用目录

下例的物理分支是系统盘上的 `/srv/.lab-dev-home-branch`，以及两块已挂载数据盘中的 `.lab-dev-home-branch`。按实际磁盘修改 `What=`、`RequiresMountsFor=` 和目录创建命令。已经部署存储池时，先核对挂载和权限再决定如何沿用。池的上级目录 `/srv/labdev` 由 root 持有，权限 `0700`。分支目录 `0711` 让 mergerfs 以容器用户的 UID 遍历，普通宿主机账号无法列出分支内容。每个用户的子目录用 `2000:2000` 和 `0700`。

~~~bash
findmnt -M /data/nvme0 && findmnt -M /data/nvme1
~~~

两块实际数据盘都确认已挂载后，再运行下面的新建命令。先确认 `/srv/labdev/homes` 尚未挂载、路径中的目录都是真实目录且用途已核对。

~~~bash
(
set -e
findmnt -M /data/nvme0 >/dev/null
findmnt -M /data/nvme1 >/dev/null
if findmnt -M /srv/labdev/homes >/dev/null; then
  printf '%s\n' 'Workspace pool is already mounted. Review the existing configuration.' >&2
  exit 1
fi
sudo install -d -o root -g root -m 0700 /srv/labdev /srv/labdev/homes
test -z "$(sudo find /srv/labdev/homes -mindepth 1 -maxdepth 1 -print -quit)"
sudo install -d -o root -g root -m 0711 /srv/.lab-dev-home-branch /data/nvme0/.lab-dev-home-branch /data/nvme1/.lab-dev-home-branch
sudo tee /etc/systemd/system/srv-labdev-homes.mount >/dev/null <<'EOF'
[Unit]
Description=Lab developer home storage
RequiresMountsFor=/data/nvme0 /data/nvme1
Before=docker.service

[Mount]
What=/srv/.lab-dev-home-branch:/data/nvme0/.lab-dev-home-branch:/data/nvme1/.lab-dev-home-branch
Where=/srv/labdev/homes
Type=mergerfs
Options=allow_other,default_permissions,use_ino,category.create=mfs,minfreespace=20G,nosuid,nodev
TimeoutSec=30

[Install]
WantedBy=local-fs.target
EOF
sudo install -d -m 0755 /etc/systemd/system/docker.service.d
sudo tee /etc/systemd/system/docker.service.d/lab-dev-storage.conf >/dev/null <<'EOF'
[Unit]
Wants=srv-labdev-homes.mount
After=srv-labdev-homes.mount
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now srv-labdev-homes.mount
findmnt -M /srv/labdev/homes
df -h /srv/labdev/homes
)
~~~

`category.create=mfs` 优先在空余较多的盘上创建文件。`minfreespace` 是新建文件的分支选择阈值。文件仍存放在单个底层文件系统，存储池容量可以共享。安装后用实际账号 UID 读写测试，确认三块盘的测试文件能在池中读取。更换挂载路径时，用 `systemd-escape -p --suffix=mount` 算出对应单元名。

保持卸载状态下的底层挂载目录为空。Docker 守护进程会等待挂载尝试结束，依赖工作区的容器通过 `create_host_path: false` 在缺少挂载目录时拒绝启动，账号管理命令也会检查池的文件系统类型。若 Docker 只用于本实验室，且打算让整个服务在挂载失败时不启动，可把该 drop-in 的 `Wants=` 改为 `Requires=`，保留 `After=`。

[mergerfs Ubuntu 手册](https://manpages.ubuntu.com/manpages/noble/man1/mergerfs.1.html)

## 4. 安装模板并构建默认镜像

从 Skill 的 `assets/server` 目录执行。管理员按现场配置创建 `site.json`，把示例的 `192.0.2.10` 换成宿主机可达的内网或 VPN IPv4。`home_pool` 要与 mergerfs 挂载点相同。按宿主机容量选择默认配额。

优先绑定宿主机开机即可取得的固定内网地址。使用 VPN 地址时，确认它在容器启动前就绪。已有 VPN 服务顺序固定时，可给 Docker 的 systemd drop-in 添加对该服务的启动顺序，再验证地址取得时机。若 VPN 先启动但地址稍后才分配，等地址出现后用同名同端口的 `add` 重试启动。新节点上线前，通过一次重启验收数据盘、存储池、VPN 地址和账号端口。

~~~bash
sudo install -d -m 0755 /opt/lab-dev
sudo install -m 0644 Dockerfile .dockerignore sshd_config start-sshd lab-set-password /opt/lab-dev/
sudo install -m 0755 lab-dev-user.py /opt/lab-dev/lab-dev-user
sudo install -m 0644 site.example.json /opt/lab-dev/site.json
sudoedit /opt/lab-dev/site.json
sudo docker build -t lab-dev:managed-24.04 /opt/lab-dev
~~~

Docker Hub 超时，可选择 Canonical 在 Amazon ECR 提供的 Ubuntu 基础镜像。若 Ubuntu APT 仓库访问缓慢，镜像的 APT 地址也可单独替换。示例是一个可用组合。

~~~bash
sudo docker build -t lab-dev:managed-24.04 \
  --build-arg UBUNTU_IMAGE=public.ecr.aws/ubuntu/ubuntu:24.04 \
  --build-arg UBUNTU_MIRROR=http://mirrors.aliyun.com/ubuntu \
  --build-arg UBUNTU_SECURITY_MIRROR=http://mirrors.aliyun.com/ubuntu \
  /opt/lab-dev
~~~

[Canonical OCI Registry 文档](https://ubuntu.com/docs/oci-registries/oci-how-to/getting-started/)

验证镜像内索引和 GPU 驱动注入，再按 [运维指南](operations.md#账号开通) 开通账号。

~~~bash
sudo docker run --rm --network none --entrypoint apt-cache lab-dev:managed-24.04 show nano
sudo docker run --rm --network none --device nvidia.com/gpu=all \
  --entrypoint /usr/bin/nvidia-smi lab-dev:managed-24.04 -L
~~~
