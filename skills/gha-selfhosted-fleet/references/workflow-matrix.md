# 矩阵部署工作流：可直接复制的模板与细节

## 完整模板

```yaml
name: deploy-nas

on:
  push:
    branches: [main]
    paths:
      - 'deploy/**'
      - '.github/workflows/deploy-nas.yml'
  workflow_dispatch:
    inputs:
      only:
        description: '只部署某一台（留空=全部）'
        required: false
        default: ''

concurrency:
  group: deploy-${{ github.ref }}
  cancel-in-progress: false        # 部署不要互相打断

jobs:
  deploy:
    name: deploy-${{ matrix.runner }}
    runs-on: ${{ matrix.runner }}   # 直接写 runner 的 label 名
    strategy:
      fail-fast: false              # 一台失败，另一台照跑
      matrix:
        include:
          - runner: nas
            host_label: 旧 NAS（日本）
            deploy_dir: /vol1/docker/meowmusic
            profile: qishui
          - runner: nas2
            host_label: 新 NAS（飞牛）
            deploy_dir: /vol1/docker/meowmusic
            profile: ""
    steps:
      - name: 跳过未选中的机器
        if: inputs.only != '' && inputs.only != matrix.runner
        run: echo "skip"
        # 注意：这里只能用 matrix 在 step 级 if，不能放在 job 级 if

      - uses: actions/checkout@v4
        if: inputs.only == '' || inputs.only == matrix.runner
        with:
          timeout-minutes: 2

      - name: 部署
        if: inputs.only == '' || inputs.only == matrix.runner
        working-directory: ${{ matrix.deploy_dir }}
        env:
          PROFILE: ${{ matrix.profile }}
        run: |
          set -euo pipefail
          ARGS=""
          if [ -n "$PROFILE" ]; then ARGS="--profile $PROFILE"; fi
          docker compose $ARGS pull
          docker compose $ARGS up -d --remove-orphans
          sleep 8
          docker compose $ARGS ps
          docker logs --tail 20 meow-music
```

### 为什么用 `include` 而不是 `os: [a,b]` + `exclude`

每台机器的 `deploy_dir` / `profile` / 人类可读名都不同。`include` 直接把"一台机器"表达成一行对象，加机器就是加三行，不用同步改 `exclude` 列表。`exclude` 方案在两台以上时会迅速失控。

### 关于 step 级 `if` 用 matrix

**job 级** `if` 里不能出现 `matrix.*`（会报 `Unrecognized named-value: 'matrix'`），**step 级** 可以。所以"只部署一台"要做成 step 条件，而不是 job 条件。

## 镜像源四级回退

国内自建主机的现实：Docker Hub 常常连不上，GHCR 时快时慢，阿里云 ACR 最稳但需要把镜像推上去。

推荐顺序：**ACR → GHCR → Docker Hub → 离线 save/load**。

在 compose 里写成变量，`.env` 里切：

```yaml
services:
  meow-music:
    image: ${MEOW_IMAGE:-ghcr.io/owner/meowmusic:latest}
```

```bash
# .env
MEOW_IMAGE=crpi-xxx.cn-guangzhou.personal.cr.aliyuncs.com/xxx/meowmusic:latest
```

工作流里不要硬编码镜像名，否则换源要改 workflow。

拉取失败时自动回退（写在 deploy step 里）：

```bash
if ! docker compose pull meow-music; then
  echo "ACR 失败，回退 GHCR"
  MEOW_IMAGE="ghcr.io/owner/meowmusic:latest" docker compose pull meow-music
fi
```

实测：同一台国内 NAS，ACR 拉 132MB 镜像失败后回退 GHCR 成功，整体耗时约 150 秒；旧机在日本直连 GitHub 只需 20 秒。**两台耗时差 7 倍是正常现象**，别当故障排查。

## 双架构镜像

ARM64 NAS 上跑 amd64 镜像会 `exec format error`。构建时用 buildx 一次出两个架构：

```bash
docker buildx build --platform linux/amd64,linux/arm64 \
  -t ghcr.io/owner/meowmusic:latest --push .
```

验证：

```bash
docker buildx imagetools inspect ghcr.io/owner/meowmusic:latest | grep Platform
```

## runner label 规划

| label | 用途 |
|---|---|
| `self-hosted` | GitHub 自动加，不用手写 |
| `ARM64` / `X64` | 架构，避免镜像跑错 |
| `nas` / `nas2` | 单机定位，矩阵里 `runs-on` 直接用它 |

`runs-on: nas` 等价于"所有 label 含 nas 的 runner"。如果两台机器都带 `nas`，任务会被随机分配——所以**每台的独有 label 必须不同**。

## 手动触发单台

```bash
gh workflow run deploy-nas.yml -f only=nas2
gh run list --workflow deploy-nas.yml --limit 1
gh run watch <run-id>
```

## 队列卡住的处置

| 现象 | 检查 | 处置 |
|---|---|---|
| job 一直 queued | `gh api repos/o/r/actions/runners` | 修好离线的 runner，或从矩阵删掉 |
| queued 超过 1 小时 | 同上 | 排队**不受** `timeout-minutes` 约束，只能手动 cancel |
| 立刻失败 `No runner matching labels` | `runs-on` 与 runner labels | 补齐 label 或改 workflow |
| 跑到一半网络错误 | `journalctl -u actions.runner.*` | 加 `timeout-minutes` 到 checkout/pull 步骤 |

取消卡住的 run：

```bash
gh run cancel <run-id>
```

## 为什么不用 GitHub App 连接器推文件

官方 `github` 连接器是 server-side 授权、只读权限，`push_files` / `create_or_update_file` / `create_branch` 会返回 403 `Resource not accessible by integration`。写操作要么走 PAT + 命令行 `git push`，要么走 workflow 自己 checkout 再提交。

## 自托管 runner 的安全底线

- **不要把这个仓库设为 public**。self-hosted runner 接 public repo 意味着任何人开 PR 都能在你的 NAS 上执行命令。
- 只给必要权限的 PAT；fine-grained token 只给 Contents: read/write。
- runner 用户不要用 root 跑业务容器，单独建一个在 docker 组里的普通用户。
