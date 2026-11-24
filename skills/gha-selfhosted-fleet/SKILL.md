---
name: gha-selfhosted-fleet
description: 用 GitHub Actions 自建 runner 把多台内网/自建主机变成自动部署目标——runner 安装为 systemd 服务、label 规划、矩阵工作流一次推多机、离线 runner 导致 job 永久 queued 的处置、以及国内拉 runner 包与拉镜像的四级回退。当用户说「以后推送就自动更新」「多台 NAS 一起部署」「runner 离线/卡在 queued」「不想每次手动 ssh 上去更新」时使用。
agent_created: true
---

# GitHub Actions 自建 runner 集群

## 何时使用
- 有多台自建主机（NAS / 小主机），希望 `git push` 后自动更新
- 已有 runner 但 job 卡在 `queued`、或者部署只跑到一台
- 需要一套"哪台机器对应哪个环境"的矩阵部署

不适用：单机部署（直接 ssh + docker compose 更快）；公有云托管 runner（不需要安装）。

## 五条铁律

1. **runner 必须装成系统服务。** `./run.sh` 前台跑，SSH 一断就掉线，job 直接失败。Linux 用 `svc.sh install`，Windows 用 `svc.bat install`。
2. **job 级 `if` 不能引用 `matrix.*`。** GitHub 在 job 级 `if` 求值时不提供 matrix 上下文，写 `if: matrix.enabled` 会直接报 `Unrecognized named-value: 'matrix'`。要排除某台机器，**把它从矩阵里删掉**，不要试图用条件跳过。
3. **离线 runner 会让 job 永久 queued。** 排队中的 job 不受 `timeout-minutes` 约束（那个超时只在开始执行后计时），一旦矩阵里有台机器 runner 掉线，每次推送都会挂住。**部署前先查 runner 是否 online**，长期离线就从矩阵里摘掉。
4. **runner 用户必须在 docker 组。** 否则 `docker` 命令报 permission denied。装完用 `/proc/<pid>/status` 里的 `Groups` 验证，别用 `su -`（会卡在密码提示）。
5. **国内拉 runner 包和镜像都要回退。** GitHub 直连可能极慢（133MB 拖到超时），且**断点续传会混段导致压缩包损坏**（`gzip: unexpected end of file`）。走代理镜像重下整包，别续传。

## 1 规划

| 机器 | label | 说明 |
|---|---|---|
| NAS A（ARM64，跑汽水音源） | `self-hosted,ARM64,nas` | 内存大，profile=qishui |
| NAS B（ARM64，精简） | `self-hosted,ARM64,nas2` | 内存小，profile 空 |

label 里**带机型**（ARM64/X64）能让 workflow 精确匹配，避免 amd64 镜像跑到 arm64 上。

## 2 装 runner（在目标机上）

```bash
# 拿注册令牌（在任意有权限的机器上）
gh api -X POST repos/<owner>/<repo>/actions/runners/registration-token --jq .token

# 目标机上执行
sudo ./scripts/install-runner.sh \
  --repo joe12801/MeowMusicServer-multisource \
  --token <registration-token> \
  --labels ARM64,nas \
  --user joe1280 \
  --dir /vol1/runner
```

脚本做的事：下载（直连失败自动走 `gh-proxy.com`）→ 解压 → `config.sh --unattended` → `svc.sh install` → 启动 → 打印 systemd 状态。

**下载环节的关键判断**：

```bash
tar tzf actions-runner.tar.gz > /dev/null && echo OK || echo 坏包
```

坏包就删掉重下，不要试图续传修补。

## 3 矩阵工作流

完整模板见 `references/workflow-matrix.md`。骨架：

```yaml
jobs:
  deploy:
    runs-on: ${{ matrix.runner }}
    strategy:
      fail-fast: false          # 一台失败不影响另一台
      matrix:
        include:
          - runner: nas          # 对应 label: nas
            deploy_dir: /vol1/docker/meowmusic
            profile: qishui
          - runner: nas2
            deploy_dir: /vol1/docker/meowmusic
            profile: ""
    steps:
      - uses: actions/checkout@v4
        with:
          timeout-minutes: 2     # 网络抖动时别干等 7 分钟
      - run: docker compose pull && docker compose up -d
        working-directory: ${{ matrix.deploy_dir }}
```

用 `include` 而不是 `matrix.os: [a,b]` + `exclude`，因为每台机器的 deploy_dir/profile 组合不同，`include` 表达力更强也更好读。

## 4 部署前体检（每次动手前 10 秒）

```bash
./scripts/fleet-status.sh joe12801/MeowMusicServer-multisource
```

输出每台 runner 的 `online / offline / busy` 与最近一次 job 结论。**有 offline 就先处理**，否则下一次 push 会挂死。

在线但 job 一直 queued 的排查顺序：

1. `gh api repos/<o>/<r>/actions/runners` → 看 `status` 是否 `online`
2. label 是否匹配（workflow 里 `runs-on` 与 runner 的 labels 必须**同时**满足）
3. runner 机器时间是否同步（差太多 JWT 校验失败）
4. `journalctl -u actions.runner.*` 看重连日志

## 5 分阶段验证（不要一次到位）

```bash
# 1) 单机先跑通
gh workflow run deploy-nas.yml -f only=nas
# 2) 观察一次完整 run
gh run list --workflow deploy-nas.yml --limit 3
gh run view <run-id> --log-failed
# 3) 再加第二台
```

真实耗时参考：同一套流程，旧机（日本，直连 GitHub 156MB/s）20 秒完成；新机（国内，ACR 拉镜像失败回退 GHCR）约 150 秒。**两台耗时差这么多是正常的**，不要当故障。

## 6 常见报错对照

| 报错 | 原因 | 处置 |
|---|---|---|
| `Unrecognized named-value: 'matrix'` | job 级 `if` 引用了 matrix | 删掉该机器，别用条件跳过 |
| job 一直 `queued` | 目标 runner 离线 / label 不匹配 | 查 fleet-status，摘掉离线机 |
| `Resource not accessible by integration` | 用了 GitHub App 连接器的只读 Token 推文件 | 改用 PAT + `git push` |
| `permission denied while trying to connect to the Docker daemon` | runner 用户不在 docker 组 | `usermod -aG docker <user>` 后重启 runner 服务 |
| `gzip: unexpected end of file` | 续传导致包损坏 | 删包重下，走代理镜像 |
| 镜像 `pull` 超时但部署"成功" | 没检查退出码 | compose 命令加 `set -e`，或显式判断 |

## 参考
- `references/workflow-matrix.md` — 可直接复制的 workflow、镜像源四级回退、workflow 模板注释
- `scripts/install-runner.sh` — 目标机一键安装（含国内镜像下载与坏包校验）
- `scripts/fleet-status.sh` — 本机查看全部 runner 与最近 run 状态
