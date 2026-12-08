# 账号运维与迁移

## 账号开通

登录宿主机的管理员 SSH。以下命令从宿主机运行，容器账号由 Docker 单独创建。每个账号使用一个空闲的高位 TCP 端口。

~~~bash
sudo /opt/lab-dev/lab-dev-user add alice 2202
sudo /opt/lab-dev/lab-dev-user list
~~~

两次输入相同的非空密码。终端输入时不回显。模板也支持在端口后指定一个 SSH 公钥文件，例如 `add alice 2202 ./alice.pub`。密码经标准输入写入容器，持久化状态仅含密码散列，权限为 `0600`。首次开通只有通过 APT 索引检查后才启用密码和公钥登录。索引更新失败时修复网络或仓库，再用同名同端口重试。

组员使用自己的端口连接，把示例 IP 换成管理员提供的内网或 VPN 地址。已有公钥时，去掉 `PubkeyAuthentication=no` 即可优先尝试公钥。

~~~bash
ssh -o PubkeyAuthentication=no -p 2202 alice@10.20.30.40
~~~

从组员会话验证以下入口。`sudo apt-get -s install nano` 验证索引解析，带网络的真实验收可改为安装测试包。

~~~bash
pwd
sudo -n id -u
nvidia-smi -L
sudo apt-get -s install nano
df -h /workspace
cat /sys/fs/cgroup/cpu.max /sys/fs/cgroup/memory.max /sys/fs/cgroup/pids.max
~~~

用第二个账号验证两边各自可写，测试文件在对方的 `/workspace` 中不可见。让一个测试账号启动临时进程，确认另一个账号的 `ps` 看不到它。管理员用 `sudo ls -la /srv/labdev/homes` 查看全部家目录。在同一账号重试 `add` 时，沿用原 SSH 端口，管理命令会继续未完成的初始化。更新镜像标签后，既有容器仍通过 `--no-recreate` 启动，适合保留已经安装的软件。

## 重设密码和查看目录

在宿主机执行。管理员重设的密码会在容器重建后从独立认证卷恢复。

~~~bash
sudo /opt/lab-dev/lab-dev-user passwd alice
sudo ls -la /srv/labdev/homes
sudo -i
cd /srv/labdev/homes
ls -la
exit
~~~

执行 `cd` 前进入管理员 Shell。`cd` 由当前 Shell 实现，需要该 Shell 自身拥有目录的遍历权限。

## 删除账号并归档工作区

下面的示例面向本模板生成的 JSON 格式 Compose 配置。先确认账号和端口，通知组员退出，等待计算任务结束。将第一行的 `alice` 改成目标账号。若 `site.json` 使用了其他存储池路径，将示例的 `pool` 替换为实际值。

~~~bash
sudo bash -s -- alice <<'ARCHIVE'
set -euo pipefail
name=$1
[[ "$name" =~ ^[a-z][a-z0-9_]{0,29}$ ]]
pool=/srv/labdev/homes
account="/opt/lab-dev/accounts/$name"
cfg="$account/compose.yaml"
home="$pool/$name"

exec 9>/opt/lab-dev/accounts.lock
flock -x 9
test -f "$cfg"
test -d "$home"
test "$(findmnt -n -M "$pool" -o FSTYPE)" = fuse.mergerfs
python3 - "$cfg" "$home" <<'PY'
import json
from pathlib import Path
import sys
config = json.loads(Path(sys.argv[1]).read_text())
volumes = config["services"]["ssh"]["volumes"]
assert set(config["volumes"]) == {"ssh_host_keys"}
assert any(isinstance(v, dict) and v.get("type") == "bind"
           and v.get("source") == sys.argv[2] and v.get("target") == "/workspace"
           for v in volumes)
PY

install -d -m 0700 "$pool/.retired"
archive=$(mktemp -d "$pool/.retired/$name.XXXXXXXX")
docker compose -p "lab-dev-$name" -f "$cfg" down -v
mv -T -- "$home" "$archive/workspace"
mv -T -- "$account" "$archive/account"
printf 'Archived workspace: %s/workspace\n' "$archive"
ARCHIVE
~~~

`down -v` 同时移除已核实的独立 SSH 认证卷。同名账号再创建时，会获得新的认证状态。需要保留账号以便恢复时，可仅执行该 Compose 项目的 `stop ssh`。归档目录的清理按组内文件留存要求另行处理。

## 更新现有账号的资源上限

先检查宿主机的可用资源和目标容器的当前用量。调整前把现有 Compose 文件及目标容器的生效值备份到仅管理员可读取的目录。更新 `site.json` 影响新账号。已有账号需要同步各自的 Compose 配置，运行中的 Linux 容器可以用 `docker update` 在线调整。默认示例给 64 GiB RAM 和最多 4 GiB swap，因此 Docker 的 `memory-swap` 设为两者总和 68 GiB。已有账号采用的更高配额按实际使用需求保留，尤其避免把内存或进程数上限降到当前用量以下。

~~~bash
member=alice
cfg="/opt/lab-dev/accounts/$member/compose.yaml"
cid=$(sudo docker compose -p "lab-dev-$member" -f "$cfg" ps -q ssh)
test -n "$cid"
sudo docker stats --no-stream "$cid"
sudo docker inspect -f '{{.Id}} {{.State.StartedAt}} {{.HostConfig.NanoCpus}} {{.HostConfig.Memory}} {{.HostConfig.MemorySwap}} {{.HostConfig.PidsLimit}}' "$cid"
sudo docker update --cpus 8 --memory 64g --memory-swap 68g --pids-limit 4096 "$cid"
sudo docker inspect -f '{{.Id}} {{.State.StartedAt}}' "$cid"
sudo docker exec "$cid" cat /sys/fs/cgroup/cpu.max /sys/fs/cgroup/memory.max /sys/fs/cgroup/memory.swap.max /sys/fs/cgroup/pids.max
~~~

在相同 Compose 服务持久化 `cpus: 8`、`mem_limit: 64g`、`memswap_limit: 68g`、`pids_limit: 4096`。核对容器 ID、启动时间和 cgroup 上限。如果需要回滚，按记录还原各容器的生效值和 Compose 文件。批量变更时使用 `/opt/lab-dev/accounts.lock` 协调账号开通与手工变更。以上是每账号的上限，总并发按实际 CPU、内存、共享显存与磁盘 I/O 峰值估算。已登录会话和满载仿真任务的容量应分别估算。

## 切换已有容器的 GPU 或工作区挂载

先验证候选 GPU 配置和目标挂载点，再安排目标容器停机。使用上游防火墙或 VPN ACL 暂时只允许管理员访问该账号发布的 TCP 端口，从组员侧验证端口不可达，再停止容器以结束既有会话和后台写入。保持限制直至验证或回滚完成。如果只能在宿主机限制候选容器的访问，把候选 Compose 中发布端口的 `host_ip` 临时设为 `127.0.0.1`。验证通过后恢复原绑定地址，再重建一次并立即复查。原端口恢复后组员即可连接，此后若需要回滚，先重新暂停写入。

暂停用户写入后，将原 Compose 清单、独立 SSH 认证卷和工作区备份到仅管理员可读的位置。对已有系统依赖的容器，停止后用 `docker commit` 保存到仅宿主机使用的账号专用镜像。提交镜像只保留容器可写层，工作区挂载中的文件需单独迁移或保留。账号专用快照可能包含密码散列及其他私有状态，留在宿主机。

- 从旧 Docker 卷迁往存储池时，可以在停机后直接向空目录复制。用 `rsync -aHAX --numeric-ids` 保留权限和数字 ID。做过在线预复制时，在容器停止后以原工作区为来源，向该账号的专用目标目录试跑 `rsync -aHAXn --numeric-ids --delete --itemize-changes`。逐项确认方向和删除清单，再去掉 `-n` 同步。对比目录项和文件校验和，核对旧容器与目标服务的账号 UID/GID。需要转换时只处理该账号工作区内对应的旧属主和属组，并验证权限。旧卷保留为回滚备份。
- 在原 Compose 项目中修改对应服务的 `devices` 或 `volumes`，镜像引用账号专用快照。工作区以 `type: bind`、`target: /workspace`、`bind.create_host_path: false` 配置。所有开发容器共享 GPU 时使用 `devices: ["nvidia.com/gpu=all"]`。
- 使用原项目名先运行 `docker compose config -q`，再对该账号运行 `up -d --pull never --force-recreate --wait`。检查主机密钥、密码登录、目录读写、既有依赖和 `nvidia-smi -L`，通过后再恢复用户访问。验证失败时用备份清单、挂载和快照回滚。用户已在新工作区写入时，先暂停写入并同步切换后的文件变动，再恢复旧挂载。

升级默认镜像时，先用新标签试建临时账号并验证，再更新 `site.json` 中的新账号默认镜像。现有账号若要迁到新基础镜像，先整理依赖安装清单并在候选容器重装验证。用 `docker commit` 取得的快照继承当前基础镜像，适用于保留现有依赖的 GPU 或挂载调整。

[Docker 在线调整文档](https://docs.docker.com/reference/cli/docker/container/update/) · [Docker commit 文档](https://docs.docker.com/reference/cli/docker/container/commit/)

## 常见故障

| 现象 | 检查与处理 |
| --- | --- |
| `Unable to locate package docker-ce-rootless-extras` | 查看 `apt-cache policy` 和 Docker CE APT 源。Ubuntu 镜像与 Docker CE 仓库分别配置。此架构由管理员管理宿主机的 Docker Engine，可按实际方案选装 Rootless 组件。 |
| `Unable to locate package nano` | 核对 `/var/lib/apt/lists` 与 APT 源。单个容器可先运行 `sudo apt-get update`。要覆盖后续账号，在默认 Dockerfile 保留索引，并验证开通流程的 `refresh_apt` 分支。 |
| `nvidia-smi: command not found` 或容器看不全卡 | 先在宿主机查驱动和 `nvidia-ctk cdi list`，再查目标服务的 `devices`。镜像里的 CUDA 库与宿主机 CDI 共同决定 GPU 能否使用。 |
| Docker Hub 超时 | Ubuntu 镜像仓库和 APT 仓库分别验证。使用可达的官方 OCI 源，或校验 Ubuntu Base 官方散列及架构后导入。 |
| `Permission denied` 或 `sudo cd` | `/srv/labdev` 的遍历权限属于 root。用 `sudo ls` 查看，或先 `sudo -i` 再 `cd`。 |
| 启动容器时工作区不存在 | 用 `findmnt -M /srv/labdev/homes` 核对 FUSE 挂载和各块数据盘。既有账号的工作区缺失时，先找回原目录或从备份恢复，再启动容器。 |
| 组员想在容器内运行 Docker | 由宿主机管理员运行组员指定的镜像并挂载其工作区。需要自主管理 Docker 守护进程时，按租户规划独立运行环境，例如虚拟机。 |

## 机器人仿真环境

- Ubuntu 24.04 的 ROS 2 可选 Jazzy。跨容器或连接实物机器时，另外核对 DDS 发现、网络和端口。
- MuJoCo 可以使用 Python 环境进行无头仿真。启用 GPU 渲染时验证 EGL 或所选后端。
- Isaac Sim 和 Isaac Lab 按 NVIDIA 兼容矩阵选版本。检查容器实时 CPU、RAM 配额和 GPU 显存，运行兼容性检查器。远程 Isaac Sim 可采用官方容器的无头模式，界面使用 WebRTC。管理员确认镜像许可及网络要求后再部署。`nvidia-smi` 只能证明设备与驱动通路。

[ROS 2 Jazzy](https://docs.ros.org/en/jazzy/Installation/Ubuntu-Install-Debs.html) · [MuJoCo Python 文档](https://mujoco.readthedocs.io/en/stable/python.html) · [Isaac Sim 系统要求](https://docs.isaacsim.omniverse.nvidia.com/latest/installation/requirements.html) · [Isaac 版本兼容表](https://docs.isaacsim.omniverse.nvidia.com/latest/installation/compatibility.html)
