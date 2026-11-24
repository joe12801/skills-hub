# FPK 打包 / 发布 / 安装踩坑记录

## 1 预置 wheelhouse 放错位置或只打了压缩包

**症状**：ARM64 大容量包（数百 MB）在 NAS 上离线安装依赖时失败。

**根因**：wheelhouse 的 `.whl` 没有解压到 `repo/assets/proxy-wheels` 这类与 manifest 同级可达的目录；只放了压缩包，或放到了安装脚本找不到的层级。

**处置**：打包前把 wheelhouse **解压成实际 `.whl` 文件**，放在安装脚本约定的目录。自检脚本会数包内 `.whl` 个数，声明了预置依赖却一个都没有就直接判失败。

## 2 `set -o pipefail` + `tar | grep` → SIGPIPE 误判

**症状**：打包脚本在校验步骤以退出码 141 失败，但包其实是好的。

**根因**：`grep` 命中后提前退出，`tar` 收到 SIGPIPE；开了 `pipefail` 就把整个管道判成失败。

**处置**：**先把 `tar -tf` 的完整 listing 存进变量/文件，再对变量做 grep**，不要管道直连。本技能 `check-fpk.sh` 就是这么写的。

## 3 改了包内容没重算 checksum

**症状**：改端口后重打包，安装时校验失败。

**根因**：manifest 内的 checksum 与发布物旁的 `.sha256` 还是旧值。

**处置**：任何内容改动都要同步更新**两处**：manifest 里的校验和字段 + 包旁边的 `.sha256` 文件。发布说明里的 SHA256 也要更新。

## 4 端口被占用：要重打包，不能只改运行配置

**症状**：飞牛上已有服务占用 8776，新扩展装不上。

**根因**：只改了部署目录的 `.env` / compose 端口，包内 manifest 仍声明旧端口，安装向导按包内配置走。

**处置**：改包内端口 → **重新打 FPK** → 重算 checksum → 出一个带 `-port8777` 后缀的独立包 → 上传安装。实测重打包为 8777 后才装上。

**排查**：`ss -ltnp | grep <port>` 先确认占用者是谁。

## 5 架构不匹配

**症状**：包装上了但容器起不来，日志是 `exec format error`。

**根因**：把 ARM64 预置包装到 x86_64 机型（或反之）。预置包内含平台相关 wheel / 基础镜像。

**处置**：先 `uname -m` 确认机型，选对应包；通用包（在线拉依赖）跨平台但依赖外网。

## 6 安装成功 ≠ 可用

**症状**：`appcenter-cli install-fpk` 返回成功，但扩展实际不工作。

**处置**：安装后必须四项验证：

```bash
curl -fsS http://127.0.0.1:<port>/healthz
curl -fsS http://127.0.0.1:<port>/sources
curl -fsS "http://127.0.0.1:<port>/search?q=笔记"   # 真实搜索一次
# socket / 容器状态检查
```

安装用 `-v 1` 打开详细日志，失败时能看到具体阶段；`-e /tmp/install.env` 传向导选项（如 `wizard_sources`）。

## 7 对外依赖要写进部署目录 `.env`

**症状**：装完扩展，搜索源可用但连不上后端 API。

**处置**：把 `MP3API_BASE_URL`、API Key、在线源开关、直连播放开关等写进部署目录 `.env`（如 `/vol1/@appcenter/.../repo/.env`），再重启扩展服务。这些值**不要打进 FPK**，包应该是通用的。

## 8 发布物清单

每个包都要有：`.fpk` + `.fpk.sha256`，Release 说明里写清架构、体积、SHA256、适用机型、与通用包的区别。`gh release create` 用 `--notes-file` 引用说明文档，避免逐条手打。

## 9 与 fnos-nas-docker 的分工

| 现象 | 用哪个 |
|---|---|
| 打包 / 发布 / 安装 FPK、端口冲突、架构不匹配 | `fnos-fpk-release`（本技能） |
| fnOS 上 Docker 起不来、`dockermgr.conf load failed`、拉镜像超时 | `fnos-nas-docker` |

两者常连着发生：先让 Docker 能跑，再谈装扩展。
