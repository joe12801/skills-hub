# 踩坑记录与原始证据

本文件是 `SKILL.md` 第 6 节那张表背后的细节。每条都对应一次真实故障，日志原样保留（域名/路径做了脱敏）。

## 1. run 卡在 pending，jobs 列表是空的

**现象**

push 之后 Actions 里出现一条新 run，状态 `pending`，点进去 `jobs` 为空，等十几分钟也不动。再 push 一次，还是这样。

**根因**

同 workflow 里的**另一个 run** 有一个 job 处于 `queued`。它排队的那台 runner 离线（比如 NAS 关机），GitHub 就一直等。`concurrency.group` 是抢锁的，这个 queued job 已经占住了组，后面的 run 只能 pending。

关键认知：`concurrency.cancel-in-progress: true` 只取消 **in_progress** 的 run，**对 queued 的 job 无效**。

**处置**

```bash
TOKEN=$(cat ~/.gh_token)
RUN_ID=<卡住的那个 run>

curl -s -o /dev/null -w "%{http_code}\n" -X POST \
  -H "Authorization: token $TOKEN" \
  "https://api.github.com/repos/<owner>/<repo>/actions/runs/$RUN_ID/force-cancel"
# 202 = 已受理
```

`POST /actions/runs/<id>/cancel` 对 queued 的 job 经常返回 409/没效果，用 `force-cancel`。

**根治**：把部署 job 拆成独立 workflow，各自独立并发组。这样 runner 离线只影响部署，构建永远能出镜像。

## 2. checkout 报 443 连接超时（部署机在国内/内网）

**原始日志**

```
git -c protocol.version=2 fetch --no-tags --prune --depth=1 origin +<sha>:refs/remotes/origin/main
##[error]fatal: unable to access 'https://github.com/<owner>/<repo>/':
  HTTP/2 stream 1 was not closed cleanly before end of the underlying stream
##[error]fatal: unable to access '...':
  Failed to connect to github.com port 443 after 134135 ms: Couldn't connect to server
##[error]The process '/usr/bin/git' failed with exit code 128
```

时间线：第 1 次 44 秒失败，第 2、3 次各 134 秒超时，总计约 6 分钟，然后 job 结束，后面 5 个步骤全部 `skipped`。

**判读要点**

- `Set up job` 是 success 的 → runner 在线，与 GitHub 的控制通道正常
- 只有 `git fetch`（`github.com:443`）不通 → 代理只覆盖了 API，或代理进程掉了
- 134135 ms 不是随便的数字，是 git 的默认连接超时

**处置**

1. 部署用的文件不要只有 checkout 一条路（四级兜底，见 SKILL.md 第 4 节）
2. `actions/checkout` 加 `continue-on-error: true` + `timeout-minutes: 2`
3. 想彻底修网络：给 runner 配 `git config --global http.proxy http://127.0.0.1:<port>`，或让代理覆盖 `github.com`

**验证兜底是否生效**：日志里应出现 `✅ checkout 失败，但已通过 GitHub API 取到 compose`，或 `⚠️ 回退到 NAS 本地缓存`。前者说明是 API 救的，后者说明是缓存救的。

## 3. 三个镜像源的真实可用性

同一次部署（国内 NAS，`docker compose pull` 依次尝试）：

```
--- 尝试 ACR（第 1/2/3 次）---   → 全失败
⚠️ ACR 三次均失败，回落 Docker Hub
--- 尝试 Docker Hub（第 1/2/3 次）--- → 全失败
⚠️ Docker Hub 也失败，回落 GHCR
✅ 拉取成功：ghcr.io/<owner>/<repo>:latest
```

所以：

- **顺序建议 ACR → Docker Hub → GHCR**。ACR 在国内通常最快且不限流，但 ACR 个人版公网拉取也会因为网络抖；GHCR 在国内意外地常常能通（走 Fastly）。
- **不要只配一个源**。三个源的成本只是几十行脚本，收益是"总有一个能通"。
- **只 pull 主服务**。`docker compose pull` 不带服务名会把 `node:20-alpine`、第三方中间件一起拉，任何一个拉不动就会让整条命令超时失败。写 `pull <service>`。
- 拉下来的镜像名要写回 `$GITHUB_ENV`（例如 `APP_IMAGE=ghcr.io/...:latest`），让后面的 `up -d` 直接用这个，避免 compose 又按 `latest` 去猜。

## 4. `docker login` 在 self-hosted runner 上失败

```
error getting credentials - err: exit status 1, out: `mkdir /home/runner: no such file or directory`
```

self-hosted runner 的运行用户（例如 `joe1280`）经常没有 home 目录（部署机为了干净没建）。docker 默认把凭据写到 `$HOME/.docker/config.json`，于是 mkdir 失败。

**处置**：job 级

```yaml
env:
  DOCKER_CONFIG: ${{ github.workspace }}/.docker
```

## 5. `workflow_run` 触发的部署用错了 commit

`workflow_run` 是"构建完成后自动部署"的标准做法，但有个隐蔽的坑：

> workflow_run 触发的 run 里，`GITHUB_SHA` 是**默认分支最新提交**，不是触发它的那个构建的 commit。

后果：部署用的 compose 文件来自后来的某次提交，而镜像是更早的 tag，两边对不上。

**处置**：checkout 必须显式指定

```yaml
- uses: actions/checkout@v4
  with:
    ref: ${{ github.event.workflow_run.head_sha }}
- run: echo "部署 ${{ github.event.workflow_run.head_sha }}"
```

并且判 `github.event.workflow_run.conclusion == 'success'`。

## 6. 改 CI 会白白触发一次镜像构建

`on.push.paths-ignore` 里如果只有 `**.md`，那么改 `.github/workflows/*.yml` 也会触发双架构构建——arm64 走 QEMU，白烧 5~10 分钟 CI 额度和一次 registry 推送。

加上：

```yaml
paths-ignore:
  - '**.md'
  - 'LICENSE'
  - '.github/**'
```

注意：加了之后**改动 workflow 本身不会再产生 run**，想验证语法就用 `workflow_dispatch` 手动跑一次，或本地 `check-workflows.sh`。

## 7. 可选 sidecar 把主服务拖死

compose 里如果有可选服务（例如一个 Node 代理），它镜像来自 Docker Hub。部署机拉不动 Docker Hub 时：

- `docker compose up -d` 会尝试拉它 → 超时 → 整条命令失败 → 主服务也没起来

**处置**：给 sidecar 加 `profiles: ["sidecar"]`

```yaml
  sidecar:
    profiles: ["sidecar"]     # 不带 --profile 就永不启动
```

部署脚本里显式 `--profile sidecar up -d`，失败则回退到不带 profile 的 `up -d`。**副作用要记住**：主服务如果依赖这个 sidecar（比如环境变量指向它），忘了带 profile 就会表现为"服务起来了但功能全空"，排查时容易误判成源码 bug。

## 8. 排查用的 API 清单

```bash
TOKEN=$(cat ~/.gh_token)
API=https://api.github.com/repos/<owner>/<repo>

# 最近的 run（看 head_sha / status / conclusion）
curl -s -H "Authorization: token $TOKEN" "$API/actions/runs?per_page=5" |
  python -c "import sys,json;[print(r['id'],r['name'],r['head_sha'][:7],r['status'],r['conclusion']) for r in json.load(sys.stdin)['workflow_runs']]"

# 单个 run 的 step 明细（定位卡在哪一步）
curl -s -H "Authorization: token $TOKEN" "$API/actions/runs/<run_id>/jobs" |
  python -c "import sys,json;d=json.load(sys.stdin);[print(j['name'],j['status'],j['conclusion'],[ (s['number'],s['name'],s['status']) for s in j['steps']]) for j in d['jobs']]"

# 完整日志（grep 关键字）
curl -sL -H "Authorization: token $TOKEN" "$API/actions/jobs/<job_id>/logs" -o /tmp/job.txt
grep -n -iE "error|fatal|timeout|refused" /tmp/job.txt | head -20

# self-hosted runner 是否在线（决定要不要点 Run workflow）
curl -s -H "Authorization: token $TOKEN" "$API/actions/runners" |
  python -c "import sys,json;[print(r['name'],r['status'],'busy=',r['busy']) for r in json.load(sys.stdin)['runners']]"

# 手动触发部署
curl -s -o /dev/null -w "%{http_code}\n" -X POST \
  -H "Authorization: token $TOKEN" \
  "$API/actions/workflows/deploy.yml/dispatches" \
  -d '{"ref":"main","inputs":{"image_tag":"latest"}}'
# 204 = 已受理
```

注意 `/actions/runners` 需要仓库 admin 权限，普通协作者会拿到 403。
