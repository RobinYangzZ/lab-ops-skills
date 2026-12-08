---
name: shared-gpu-dev-server
description: Use when deploying or maintaining an Ubuntu lab server with per-user Docker SSH accounts, container sudo, shared NVIDIA GPUs, pooled disks, private workspaces, or missing APT indexes in fresh containers. Also applies to managing those accounts and upgrading their resource limits.
---

# 共享 GPU 开发服务器

每位组员有一个独立的 SSH 容器账号和自己的 `/workspace`，管理员在宿主机管理 Docker。容器内的 `sudo` 管理该容器，宿主机管理员可查看整个工作区存储池。所有组员的容器都能使用所有已启用的 NVIDIA GPU。

## 选择流程

- 新部署或复现整套环境，读 [部署流程](references/deploy.md)，使用 [服务器模板](assets/server/)。
- 新增账号、重设密码、归档账号、调整现有容器或排查故障，读 [运维与迁移](references/operations.md)。
- 已有服务器先查 Docker、显卡驱动、磁盘挂载点、运行任务和现有账号清单。使用目标服务器的内网或 VPN 地址及管理员授权。

## 关键配置

- 每人一个 SSH 端口，密码非空，公钥可选。每容器生成独立主机密钥，在独立卷保存密钥和密码散列。宿主机 Docker socket 留给管理员，容器保留独立的进程命名空间与普通权限。
- 用宿主机驱动和 NVIDIA Container Toolkit 的原生 CDI 共享 GPU。每个容器使用 `nvidia.com/gpu=all`，共享显存及算力按实际任务竞争。
- 从现有挂载盘选专用目录组成 mergerfs 池。整个池由管理员访问，每个容器只挂载自己的子目录。Docker 启动时等待池的挂载尝试结束，池未挂载时暂停开通账号。
- 镜像保留经过签名验证的 APT 索引。开通账号时检查实际索引和更新时间，缺失或超过 24 小时就刷新。把修复写进镜像和账号开通流程。
- 模板默认 `8 vCPU / 64 GiB RAM / 4096 PID`，另有 4 GiB swap 上限。调整时分别核对宿主机可用容量、现有容器生效值和未来默认值。规划数十个账号时为每个 Compose 项目预留独立子网。

## 验收

用临时账号分别验证 SSH 密码登录、容器内 `sudo -n id -u`、直接安装一个 APT 包、`nvidia-smi -L`、自己的工作区可写及其他账号的目录不可见。对现有容器换 GPU 或挂载时，先保全其工作区、认证状态和可写层，确认适合短暂停机后再重建。记录实际验证结果并清理测试账号。
