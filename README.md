# lab-ops-skills

面向实验室的 Codex 运维技能库，收录可复用的部署流程、配置模板和运维命令。

## 共享 GPU 开发服务器

`shared-gpu-dev-server` 用于在 Ubuntu 24.04 上部署和维护多人共用的开发服务器。每位组员通过独立端口登录自己的 Docker 容器，在容器内用 `sudo` 安装依赖。宿主机管理员管理账号、Docker 和工作区存储池。

- **账号和工作区**提供密码登录、可选 SSH 公钥和独立的 `/workspace`。已有数据盘通过 mergerfs 汇聚容量，每个容器只挂载自己的子目录。
- **GPU 共享**使用 NVIDIA Container Toolkit 的原生 CDI。每个容器可访问全部已启用的 GPU，显存和算力随实际任务共享。
- **APT 索引**在构建开发镜像时保留，在开通账号时核对，缺失或过期时刷新。
- **资源上限**默认每容器 8 vCPU、64 GiB 内存、4 GiB swap 和 4096 个 PID，可按宿主机容量调整。部署指南也包含约 60 个账号的 Docker 网段规划。

## 在 Codex 中使用

1. 下载或克隆本仓库，将整个 `shared-gpu-dev-server/` 目录复制到用户级 Skill 目录 `~/.agents/skills/`。Windows 对应 `%USERPROFILE%\.agents\skills\`。
2. 确认 `SKILL.md` 位于 `~/.agents/skills/shared-gpu-dev-server/SKILL.md`，并保留同级的 `assets/`、`references/` 和 `agents/`。
3. 在 Codex 中输入 `$shared-gpu-dev-server`，然后描述要部署的服务器或要处理的运维任务。

例如，可以用下面的提示词先做部署前核对。

```text
$shared-gpu-dev-server 帮我核对这台 Ubuntu 24.04 主机的 Docker、NVIDIA CDI 和数据盘挂载，列出开通两个测试账号的部署与验收步骤。
```

## 部署与运维文档

- 查看 Skill 的适用场景和验收要求。 [SKILL.md](shared-gpu-dev-server/SKILL.md)
- 按步骤配置 Docker、GPU 和存储池，再构建默认镜像。 [部署指南](shared-gpu-dev-server/references/deploy.md)
- 管理账号、密码、工作区归档和资源上限，或迁移已有容器。 [运维与迁移](shared-gpu-dev-server/references/operations.md)
- 下载 Dockerfile、SSH 配置、账号管理脚本和站点示例。 [服务器模板](shared-gpu-dev-server/assets/server/)

首次部署需要宿主机管理员权限。部署时用 `site.example.json` 生成目标主机的配置，真实的站点配置和登录凭据保存在部署环境中。
