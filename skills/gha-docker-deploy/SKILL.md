---
name: gha-docker-deploy
description: 用 GitHub Actions 给自建服务搭「多架构构建 → 推多个镜像仓库 → 自托管 runner 拉取部署」的管线：构建与部署拆成两个 workflow 避免并发组互卡、镜像多源回退（ACR / Docker Hub / GHCR）、部署机连不上 github.com 时的四级文件兜底、部署后健康检查。当用户要求「给项目配自动构建」「push 完自动部署到我的服务器/NAS」「CI 一直卡在 pending」「runner 装在自己的 NAS 上」「镜像同时推 Docker Hub 和阿里云」时使用。
agent_created: true
---

# GitHub Actions：构建 + 自托管部署

一条跑通过在用的管线，专治两类现实问题：**并发组把 run 卡死**，和**部署机在国内/内网连不上 github.com**。

## 何时使用

- 给新项目配 CI：多架构出镜像，推多个 registry
- 想让 push 后自动（或一键）部署到自己的服务器 / NAS / 树莓派
- 现有 pipeline 卡 `pending`、jobs 列表为空、点了没反应
- 部署机是国内主机或内网机器，github.com 时通时不通
- `docker login` 在 self-hosted runner 上报 "no such file or directory"

不适用：单机手动部署（那是 `meowmusic-deploy` 一类技能的事）；K8s / GitOps 体系。

**与 `gha-selfhosted-fleet` 的分工**：本技能只管**一个项目的一条流水线**——构建模板、部署模板、部署机连不上 GitHub 时的兜底。多台主机、runner 装成系统服务、矩阵一次性推多机、runner 掉线导致 job 永久 `queued` 的处置，看 `gha-selfhosted-fleet`。

## 四条铁律

1. **构建和部署必须是两个 workflow。** 部署需要一台可能关机的机器，构建不需要。写在一个 workflow 里，部署 job 排队就会拖累构建。
2. **两个 workflow 不能共用并发组。** `concurrency.cancel-in-progress: true` 只能取消**正在跑**的 run，取消不了 **queued** 的 job；一个卡住的 queued job 会永久占住组，之后每次 push 的 run 都是 `pending` 且 jobs 为空。
3. **部署机不要假设能访问 github.com。** runner 能收到 job（走 `api.github.com`）≠ git 能 fetch（走 `github.com:443`），这两个故障经常只发生一个。
4. **部署步骤必须幂等且可观察。** 顺序固定：定位 → 备份 → pull → up -d → 健康检查 → 失败打日志，不要 `restart` 代替 `up -d`。

## 1 职责边界

| workflow | 触发 | 跑在哪 | 干什么 |
|---|---|---|---|
| `build-push.yml` | `push` main + `workflow_dispatch` | `ubuntu-latest` | QEMU + buildx 出 amd64/arm64，推 2~3 个 registry |
| `deploy.yml` | **只有** `workflow_dispatch` | `[self-hosted, <label>]` | 拉镜像 → 重建容器 → 健康检查 |

拆开之后，NAS 关机时只是没人替你部署，构建照常出镜像。

## 2 构建 workflow

模板：`scripts/templates/build-push.yml`。要点：

- `paths-ignore` 至少包含 `**.md`、`LICENSE` 和 **`.github/**`**。改 CI 本身不该白跑一次双架构构建（arm64 走 QEMU，5~10 分钟）。
- `concurrency: group: ${{ github.workflow }}-${{ github.ref }}` + `cancel-in-progress: true`：同一分支连推只保留最新。
- 三个 registry 用 `if: env.X != ''` 分别登录，缺 secret 就跳过，不要硬失败。
- `docker/build-push-action` 开 `cache-from/to: type=gha`，第二次构建能省一半时间。
- tag 策略给两个：`latest` + `sha-<短 sha>`。**部署时用 sha 可回滚**，latest 只用于"我要最新"。

## 3 部署 workflow

模板：`scripts/templates/deploy-selfhosted.yml`。要点：

- `DOCKER_CONFIG: ${{ github.workspace }}/.docker`。self-hosted runner 的运行用户常常没有 home 目录，`docker login` 会去 `mkdir /home/xxx` 然后失败。
- **镜像多源回退**：ACR → Docker Hub → GHCR，每个源重试 3 次，成功后把胜出的镜像名写进 `$GITHUB_ENV` 的 `MEOW_IMAGE`（或你项目里对应的变量），后续 `up -d` 直接复用，避免又去猜。
- **只 pull 主服务镜像**。第三方 sidecar（`node:20-alpine`、`lrcapi` 之类）把它本地已有，跟着 pull 会在拉不动 Docker Hub 的机器上把整条流程拖死。
- 可选 sidecar 用 `profiles: ["xxx"]` 隔离，`up` 时显式带 `--profile`；失败就回退成不带 profile 的 `up -d`，别让附属服务拖垮主服务。
- 健康检查固定 `for i in $(seq 1 20); curl -fsS -m 3 http://127.0.0.1:PORT/ ; sleep 3`；超时就 `logs --tail 80` 再 `exit 1`。
- 收尾 `docker image prune -f --filter "until=24h"`，别让 NAS 攒满几十个旧镜像。

## 4 部署机连不上 GitHub：四级兜底

真实日志（NAS → GitHub）：

```
fatal: unable to access 'https://github.com/.../':
  Failed to connect to github.com port 443 after 134135 ms: Couldn't connect to server
```

重试 3 次共 6 分钟，后面所有步骤 skipped。但同一时刻 runner **能收 job**——说明控制通道是通的，只有 git 直连挂了。所以部署需要的文件不该只有 checkout 一条路：

1. **本次 checkout** 成功 → 直接用，并顺手把文件缓存到部署目录
2. **Contents API 直取**（最关键的一级）：
   ```bash
   curl -fsS -m 40 -H "Authorization: Bearer $GH_API_TOKEN" \
     -H "Accept: application/vnd.github.raw" \
     "https://api.github.com/repos/$REPO_SLUG/contents/deploy/docker-compose.yml?ref=$COMMIT_SHA" \
     -o "$CACHE/docker-compose.yml"
   ```
   `api.github.com` 与 `github.com:443` 是两个主机，代理规则经常只放行前者。
3. **NAS 本地缓存** `$DEPLOY_DIR/.repo-cache/`（上面两级成功时写入）
4. **部署目录存量文件** `$DEPLOY_DIR/docker-compose.yml`

配套三件事，缺一个兜底就跑不通：

- `actions/checkout` 加 `continue-on-error: true` + **`timeout-minutes: 2`**（单次连接超时就是 134 秒，还会重试 3 次，不掐就干等 7 分钟）
- job 级 `permissions: contents: read`（API 读文件要它）
- 选中的路径写进 `$GITHUB_ENV`，后面 pull / up / logs 全部用这个变量，别再写死 `$GITHUB_WORKSPACE/...`

**一个容易踩的细节**：compose 文件换了位置不影响相对路径，因为基准是 `--project-directory`，不是 compose 文件所在目录。`docker compose -f "$ANY_PATH/docker-compose.yml" --project-directory "$DEPLOY_DIR"` 即可。

## 5 想恢复「push 后自动部署」

用 `workflow_run`，但有个必须避开的坑：`workflow_run` 触发的 run 里 `GITHUB_SHA` 是**默认分支最新提交**，不是触发它的那个 commit。checkout 必须显式用 `head_sha`，否则镜像 tag 和部署用的 compose 会对不上。

```yaml
on:
  workflow_run:
    workflows: ["Build and Push Docker Image"]
    types: [completed]
    branches: [main]
# steps:
#   - uses: actions/checkout@v4
#     with:
#       ref: ${{ github.event.workflow_run.head_sha }}
#   - run: echo "部署 ${{ github.event.workflow_run.head_sha }}"
```

另外记得判 `github.event.workflow_run.conclusion == 'success'`，失败构建不该触发部署。

## 6 常见坑

| 现象 | 原因 | 处理 |
|---|---|---|
| run 一直 `pending`，jobs 列表为空 | 同 workflow 里有 queued job 占着并发组（典型：部署 job 卡在离线 runner） | `POST /actions/runs/<id>/force-cancel`，再拆 workflow 根治（多机矩阵场景见 `gha-selfhosted-fleet`） |
| `cancel-in-progress` 取消不掉 | 它只作用于 running 的 run，queued 的 job 不受理 | 同上，force-cancel |
| checkout 报 443 连接超时 | 代理只覆盖 API，没覆盖 git 直连 | 第 4 节兜底；或给 runner 配 `git config --global http.proxy` |
| `docker login` 报 no such file | runner 用户没有 home 目录 | `DOCKER_CONFIG` 指向 workspace |
| 部署超时但容器是 Up | `pull` 阶段在等一个拉不动的第三方镜像 | 只 pull 主镜像，sidecar 用 profile 隔离 |
| 构建比预期慢一倍 | arm64 走 QEMU 模拟 | 正常，开 gha 缓存；真嫌慢就上原生 arm runner |
| 三个 registry 全失败 | 部署机整体没外网 | 先在能上网的机器 `save` 再离线 `load` |
| 部署完接口还是旧的 | 只 `restart` 没 `up -d`，或 `image:` tag 没变 | `up -d` 会按 digest 变化重建；必要时先 `pull` |

## 7 自检

```bash
sh scripts/check-workflows.sh .github/workflows    # YAML 能否解析 + 列出触发条件与 job
```

提交前至少确认：构建与部署是否分开、部署 workflow 是否只有 `workflow_dispatch`、`paths-ignore` 是否含 `.github/**`、部署 workflow 是否有 `timeout-minutes` 和健康检查。

## 参考

- `references/pitfalls.md` — 每条坑的原始日志与复现条件
- `scripts/templates/build-push.yml` — 构建模板（三 registry + 双架构）
- `scripts/templates/deploy-selfhosted.yml` — 部署模板（四级兜底 + 多源回退 + 健康检查）
