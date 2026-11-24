---
name: container-registry-publish
description: 把同一个 Docker 镜像以多架构 manifest 发布到 GHCR、Docker Hub 与阿里云 ACR：修 Dockerfile 运行时依赖（Node.js / PySocks / 非 root / HEALTHCHECK）、.dockerignore 白名单、buildx 双架构、GitHub Actions 用 secrets 分别登录三个 registry、验证三处 digest 一致。含阿里云 ACR 新版个人版域名、命名空间、provenance attestation 被拒等真实坑。当用户说「做成 docker 镜像传 github/dockerhub」「镜像推到阿里云」「ACR 登录 unauthorized / unknown manifest class」「多架构 manifest」「镜像同时推多个仓库」时使用。与 gha-docker-deploy 的分工：那个管 workflow 编排与自托管部署，本技能只管 registry 侧的登录、发布与兼容。
agent_created: true
---

# 多架构镜像发布到 GHCR / Docker Hub / 阿里云 ACR

一个 Dockerfile → buildx 出 `amd64` + `arm64` → 推三个 registry → 三处 digest 完全一致。难点全在**各 registry 的差异**上。

## 何时使用

- 「做成 docker 镜像传 github、dockerhub」
- 「上传镜像到中国阿里云」
- 推 ACR 报 `unauthorized` / `unknown manifest class for application/vnd.oci.empty.v1+json`
- 需要 `latest` + 版本 + `sha-<commit>` 多标签、双架构 manifest
- 把凭据写进 CI 但不想落盘到仓库

不适用：只在本机 `docker build` 自用；K8s / Helm 发布；workflow 编排与部署机兜底（那是 `gha-docker-deploy`）。

## 六条铁律

1. **先修 Dockerfile 再谈发布。** 最容易漏的是**运行时依赖**：容器里没有外面那套环境。yt-dlp 的 JS challenge 需要 Node.js，`socks5://` 代理需要 `PySocks`。缺了镜像能构建、能启动，但业务请求必失败。
2. **`.dockerignore` 用白名单**。默认排除 `.env`、`cookies*`、`*.log`、`data/`、`*.mp3`、`.git/`。否则真实登录态会进镜像层，且推到公开仓库后无法撤回。
3. **ACR 个人版域名有两代**。老版 `registry.<region>.aliyuncs.com`，2024 年 9 月后新建的是 `crpi-<id>.<region>.personal.cr.aliyuncs.com`。用错域名只会得到 `unauthorized`，密码再对也登不进去。**以控制台「访问凭证」页复制的为准**。
4. **命名空间必须是控制台里真实存在的**。照抄别处的命名空间，登录能成功但 push 被拒。登录名是阿里云账号全名，不是邮箱，也不是 Docker Hub 用户名。
5. **ACR 个人版不接受 provenance attestation**。buildx 默认产出的 OCI index 带 `application/vnd.oci.empty.v1+json`，ACR 直接拒收。必须 `provenance: false` + `sbom: false`。
6. **凭据只进 Actions secrets**（`gh secret set`），绝不写仓库文件；推送认证用带外方式，token 不写进任何配置。

## 分步流程

### 1 Dockerfile 加固

`scripts/check-dockerfile.sh` 做静态自检。必须项：

- 基础镜像装齐**运行时**依赖：`ffmpeg` + `nodejs` + Python 依赖里的 `PySocks` / `yt-dlp-ejs`
- `HEALTHCHECK` 打 `/api/health` 一类轻量端点
- 非 root 用户（如 UID 10001）+ 数据目录 `VOLUME`（缓存、歌词等）
- `MUSIC_HOST=0.0.0.0` 之类监听地址：**容器内不设就访问不到端口映射**
- OCI labels（`org.opencontainers.image.source` 等）
- 启动入口 `python -u run.py`

### 2 构建与冒烟

```bash
docker build -t myapp:test .
docker run -d --name smoke -p 8765:8765 myapp:test
curl -fsS http://127.0.0.1:8765/api/health
docker exec smoke sh -c 'node -v; ffmpeg -version | head -1; id'
docker exec smoke sh -c 'ls -a /app'      # 确认没有 .env / cookies
```

### 3 GitHub Actions 多架构发布

模板见 `scripts/templates/build-push.yml`。要点：

- `docker/setup-qemu-action` + `setup-buildx-action` → `platforms: linux/amd64,linux/arm64`
- 三个 registry **各自独立 `if: env.X != ''` 登录**，缺 secret 就跳过，不硬失败
- GHCR 用内置 `GITHUB_TOKEN`（`packages: write`），Docker Hub / ACR 用 secrets
- `provenance: false`、`sbom: false`（ACR 兼容，第 5 条）
- tag：`latest` + `1.2.3` + `sha-<短 sha>`
- `cache-from/to: type=gha`

secrets 写法（**不落盘**）：

```bash
export GH_TOKEN=...
printf 'joe1280' | gh secret set DOCKERHUB_USERNAME --repo owner/repo
printf '<password>' | gh secret set DOCKERHUB_TOKEN --repo owner/repo
printf '<acr-login-name>' | gh secret set ACR_USERNAME --repo owner/repo
gh secret list --repo owner/repo
```

### 4 各 registry 的坑与对策

| 平台 | 关键差异 |
|---|---|
| GHCR | `GITHUB_TOKEN` 即可；包**默认私有**，要手动改成 public 才能匿名 pull |
| Docker Hub | PAT 换 JWT 可探测用户名：`POST /v2/users/login/` 带 `{"username":...,"password":...}` |
| 阿里云 ACR | 新版 `crpi-*.personal.cr.aliyuncs.com`；命名空间须存在；登录名是账号全名；`provenance: false`；仓库默认私有 |

**ACR 登录失败排查顺序**：域名代际 → 登录名（账号全名）→ 密码类型（必须是「访问凭证」页设置的 docker login 固定密码，不是账号登录密码）→ 命名空间是否存在。

### 5 手动搬运（CI 之外，例如从 Docker Hub 复制到 ACR）

ACR 拒收带 attestation 的 OCI index。绕法：**按子 digest 拉纯单架构镜像 → 推单架构标签 → 组 Docker manifest list**：

```bash
sh scripts/mirror-to-acr.sh <src-image:tag> <acr-domain>/<ns>/<repo> <tag>
```

脚本内部：`docker manifest inspect` 取 amd64/arm64 子 digest → 各自 `pull@sha256` → `tag` → `push` → `docker manifest create` + `docker manifest push`。

### 6 验证三处一致

```bash
sh scripts/verify-digests.sh owner/repo ghcr.io/owner/repo docker.io/user/repo <acr>/<ns>/<repo> 1.2.3
```

检查每个 tag 的 manifest digest 与架构列表；再在目标机真实 `docker pull` 一次。全部一致才算发布完成。

## 参考

- `references/pitfalls.md` — Dockerfile 缺 Node、ACR 域名代际、命名空间、provenance、digest 一致性
- `scripts/check-dockerfile.sh` — Dockerfile / .dockerignore 静态自检
- `scripts/mirror-to-acr.sh` — 单架构搬运 + manifest 组合
- `scripts/verify-digests.sh` — 三 registry digest 对齐
- `scripts/templates/build-push.yml` — 双架构 + 三 registry workflow
