# 多 registry 镜像发布踩坑记录

## 1 Dockerfile 只装了 ffmpeg，缺 Node.js

**症状**：镜像能构建、容器能启动、`/api/health` 正常，但真实下载请求失败。

**根因**：yt-dlp 解 YouTube JS challenge 需要 `yt-dlp-ejs` + **Node.js**；`socks5://` 代理需要 `PySocks`。容器里没有宿主机那套环境，本地能跑不代表镜像能跑。

**处置**：Dockerfile 里显式装 `nodejs`，requirements 里加 `PySocks` / `yt-dlp-ejs`。冒烟测试要 `docker exec smoke node --version`，而不只探 `/api/health`。

**教训**：发布前的 smoke job 必须覆盖**运行时依赖**，只测端口是不够的。

## 2 容器默认绑 127.0.0.1，端口映射访问不到

**症状**：`docker run -p 8000:8000` 后宿主机 curl 不通。

**根因**：应用默认 `HOST=127.0.0.1`，容器内回环不是宿主机回环。

**处置**：镜像里设 `MUSIC_HOST=0.0.0.0` 一类环境变量。compose 与文档里也要写明。

## 3 阿里云 ACR 域名有两代，用错就是 unauthorized

**症状**：`docker login --username=xxx registry.cn-guangzhou.aliyuncs.com` 一直返回 `unauthorized`，换密码、换用户名都没用。

**根因**：2024 年 9 月后新建的**个人版**实例域名格式是
`crpi-<实例ID>.<地域>.personal.cr.aliyuncs.com`，
不再是老的 `registry.<region>.aliyuncs.com`。用老域名登录，密码再对也过不去。

**处置**：**以控制台「访问凭证」页复制的登录命令为准**，不要凭印象拼域名。企业版又是另一套格式（`<实例名>-registry.<region>.cr.aliyuncs.com`）。

## 4 登录名是阿里云账号全名，不是邮箱 / Docker Hub 用户名

**症状**：拿 Docker Hub 用户名、邮箱、手机号去登 ACR 都失败。

**根因**：ACR 的 docker login 用户名是「阿里云账号全名」（形如 `aliyun1234567890`），密码是「访问凭证」页单独设置的 **docker login 固定密码**，与账号登录密码不是一回事。

**处置**：从访问凭证页原样复制登录名和固定密码。若是 RAM 用户，形如 `name@123456`（不含 `.onaliyun.com`）。

**旁证**：Docker Hub 的用户名可以用 PAT 换 JWT 探测：
`POST https://hub.docker.com/v2/users/login/` 带 `{"username":...,"password":"<PAT>"}`，逐个候选试出能换到 token 的那个。

## 5 命名空间不存在 → 登录成功但 push 被拒

**症状**：`docker login` 成功，`docker push` 报 denied。

**根因**：把别处示例里的命名空间照抄过来，该命名空间在当前实例里并不存在；控制台示例里的那个才是真实有权限的。

**处置**：用控制台「访问凭证 / 仓库管理」里显示的命名空间。**先确认存在再打 tag**，别等 push 失败才发现。

## 6 ACR 个人版拒绝 provenance attestation

**症状**：直接推 buildx 产出的 OCI index 报
`unknown manifest class for application/vnd.oci.empty.v1+json`。

**根因**：`docker/build-push-action` 默认生成 provenance attestation（以及 sbom），manifest list 里多了 `unknown/unknown` 平台项，ACR 个人版不认。

**处置**（两条都要）：
- workflow 里 `provenance: false` + `sbom: false`
- CI 之外手动搬运时，用 `scripts/mirror-to-acr.sh`：**按子 digest 拉纯单架构镜像 → 推 `-amd64` / `-arm64` 单架构标签 → `docker manifest create` 组合**

修完后 CI 推的 manifest 与 GHCR / Docker Hub 的 digest 完全一致（实测三处 `1.2.0` digest 相同，amd64/arm64 子镜像也相同）。

## 7 GHCR 包默认私有

**症状**：镜像推成功，但别人 `docker pull ghcr.io/...` 报 denied。

**处置**：到包的 Settings 把 visibility 改为 public，并关联仓库。Docker Hub 仓库同理可在创建时设为 public 并补描述。ACR 仓库也默认私有，匿名拉取需手动改「公开」。

## 8 凭据绝不能写进 workflow 或 Dockerfile

**症状**：为了「方便」把 registry 域名 / 命名空间写成 workflow 里的 fallback 默认值，甚至把 token 写进模板。

**处置**：
- 所有凭据走 `gh secret set`（`GH_TOKEN` 从环境变量读）
- secrets 检查用 `env:` 中转再写 `$GITHUB_OUTPUT`，**不能直接在 job 级 `if` 里引用 secrets**
- 缺 secret 时跳过对应 registry，不硬失败
- 模板里域名、命名空间一律占位符
- 推完 `git remote -v` 确认 token 没写进 `.git/config`；服务器 `~/.docker/config.json` 里的 base64 登录凭据用完 `docker logout <registry>` 清理

## 9 验证顺序

1. smoke：health + `node -v` + `ffmpeg -version` + `/app` 里没有 `.env` / cookies
2. 各 registry 登录与 push 是否成功（CI jobs 全绿）
3. `verify-digests.sh` 比对三处 manifest digest 与架构列表
4. 目标机真实 `docker pull` 一次
5. 线上文档里的镜像地址与实际 tag 一致（别留占位符）
