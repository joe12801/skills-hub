---
name: fnos-fpk-release
description: 把飞牛 fnOS 扩展打包成 FPK 并发布 GitHub Release、在 NAS 上安装：通用包与 ARM64/AMD64 预置大容量包、wheelhouse 随包、manifest 校验和、端口冲突时改端口重打包、SHA256 清单、appcenter-cli install-fpk 与安装后 healthz/sources/search 验证。当用户说「打包 FPK」「记得推到 Release」「打个 ARM64 能装的大容量包」「AMD 也发布一下」「在飞牛上安装这个扩展」「端口被占用装不上」时使用。不适用于 fnOS 上 Docker 服务本身的排障（那是 fnos-nas-docker）。
agent_created: true
---

# 飞牛 FPK 打包、发布与安装

FPK 是飞牛应用中心的安装包。**打包环节的错误不会在构建时报错，只会在 NAS 安装时炸**，所以校验必须做在发布之前。

## 何时使用

- 「FPK 打包了吗，记得推送到 Release」
- 「我要在 ARM64 上安装」「AMD 也打包发布一下」
- 「可以打包像这个大容量的 FPK 吗」（预置 wheelhouse / 基础镜像，几百 MB）
- 安装时提示端口被占用，需要改端口重打包

不适用：fnOS 上 Docker 起不来 / 拉不动镜像（用 `fnos-nas-docker`）；扩展内部业务逻辑开发。

## 五条铁律

1. **预置依赖要放在 manifest 能找到的位置。** ARM64 大容量包的 wheelhouse（`.whl`）必须解压到 `repo/assets/...` 与 manifest 同级，只留压缩包或放错目录，安装时离线装依赖会失败。
2. **不要用 `set -o pipefail` 配 `tar ... | grep` 校验**。grep 提前命中会让 tar 收到 SIGPIPE，脚本以 141 退出、误判为打包失败。先把 tar listing 写进变量/文件，再 grep。
3. **改了包内容就要同步更新校验和**。manifest 里的 checksum 与发布物旁边的 `.sha256` 要一起重算，否则安装校验失败。
4. **端口冲突要重打包，不要只改运行配置**。同一台 NAS 上已有服务占用端口时，改 compose/端口后重新打 FPK 并更新 manifest checksum，出一个带 `-portXXXX` 后缀的独立包。
5. **安装后立即验证**，不要只看「安装成功」：`/healthz`、`/sources`、真实搜索一次、socket 健康检查。

## 分步流程

### 1 打包前自检

```bash
sh scripts/check-fpk.sh dist/xxx.fpk
```

脚本检查：能否列出 tar 内容、manifest 是否存在、checksum 与文件实际 SHA256 是否一致、声明的端口、wheelhouse 是否随包、体积是否异常。**先写 listing 再检查**（第 2 条铁律）。

### 2 三种产物

| 包 | 内容 | 典型体积 |
|---|---|---|
| 通用包 `xxx-0.fpk` | 代码 + 在线拉依赖 | 约 40 MB |
| `xxx-prebuilt-arm64.fpk` | 预置 ARM64 wheelhouse / 基础镜像 | 数百 MB |
| `xxx-prebuilt-amd64.fpk` | 预置 AMD64 wheelhouse | 数百 MB |

预置包的价值：NAS 拉不动外网时也能装。**架构必须与实际目标机一致**，装错架构表现为容器起不来。

### 3 发布 Release

```bash
gh release create <tag> dist/*.fpk dist/*.sha256 \
  --repo owner/repo --title "..." --notes-file docs/RELEASE.md
```

每个包旁附 `.sha256`，并在 Release 说明里写清架构、体积、SHA256 与适用机型。

### 4 安装到 NAS（SSH）

```bash
scp dist/xxx.fpk user@nas:/vol1/1000/download/
ssh user@nas
appcenter-cli install-fpk /vol1/1000/download/xxx.fpk \
  -e /tmp/install.env -v 1
```

- `-e` 传环境文件（含 `wizard_sources` 一类安装向导选项）
- `-v 1` 打开详细日志，失败时能看到具体阶段
- 安装后把对外依赖（如 `MP3API_BASE_URL`、API Key）写进部署目录的 `.env`，注意「在线源」与「直连播放」等开关

**端口冲突**：先 `ss -ltnp | grep <port>` 确认占用者；改包内端口 → 重打包 → 重算 checksum → 上传新包。实测曾因 8776 被别的服务占用，重打包为 8777 才装上。

### 5 安装后验证

```bash
curl -fsS http://127.0.0.1:<port>/healthz
curl -fsS http://127.0.0.1:<port>/sources
curl -fsS "http://127.0.0.1:<port>/search?q=笔记"
```

再查 socket / 容器状态。**验证不过就别告诉用户「装好了」。**

## 参考

- `references/pitfalls.md` — wheelhouse 位置、SIGPIPE、checksum、端口冲突、架构不匹配
- `scripts/check-fpk.sh` — 发布前包体自检
