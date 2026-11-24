---
name: github-opensource-launch
description: 把一个正在本机运行、含真实配置的项目整理成可公开托管的 GitHub 仓库：敏感信息扫描与脱敏、加固 .gitignore（cookie 备份、日志、缓存、真实运维脚本）、补 LICENSE/NOTICE/CI/badge、创建公开仓库并用带外认证头推送（token 不落盘）、验证线上内容与 CI。当用户要求「把这个项目做成开源项目传 GitHub」「推到 github 并写说明」「整理成独立仓库发布」「仓库怎么 404 了」「把真实域名/IP 从文档里去掉」时使用。不适用于全新空项目首次初始化，或只想推私有仓库且不做脱敏。
agent_created: true
---

# 本地项目安全开源推 GitHub

把一个**已经跑通、带着本机配置和运行时数据**的项目变成公开仓库。核心价值不在 `git init`，而在于**别把正在服务的私有信息一起推上去**：真实域名、出口 IP、API Key、浏览器登录态 cookie、绝对路径、日志里的完整请求 URL。

## 何时使用

- 用户给了 token，要求「把这个项目做成项目 / 传 GitHub / 写说明」
- 项目里有 `.env`、`data/`、`cookies.txt`、`*.log`、下载的媒体文件、本机运维脚本
- 一个仓库推送后访问 404（多半是误建成私有）
- 需要把 README / 接口文档里的真实基础设施信息脱敏

不适用：全新空项目首次初始化（无敏感历史）；只想推私有仓库且不做脱敏。

## 五条铁律

1. **先扫描，再 `git init`。** 顺序反了就会在提交历史里留下密钥，之后 force push 也洗不掉已推送的历史。
2. **`.gitignore` 用「目录默认全忽略 + 白名单放行」**，不要用「逐个排除文件」。漏掉 `data/cookies.before-reimport.bak` 这类备份文件，就是把真实登录态推上公网。
3. **文档脱敏包括「本机已配置 X」这类措辞**，不只是替换域名。私有部署值要改成「可在 `.env` 里设置」的通用配置说明。
4. **token 只走带外认证头**，绝不写进 remote URL 或 `.git/config`。
5. **推完必须回查线上**：本地/远程 SHA 一致、从 `raw.githubusercontent.com` 拉下来扫一遍、git tree 里没有 cookie/日志/媒体/`.env`。

## 分步流程

### 1 摸底与身份

从环境变量读 token（不要写进任何文件）：

```bash
curl -s -H "Authorization: token $TOKEN" https://api.github.com/user
curl -s -I -H "Authorization: token $TOKEN" https://api.github.com/user | grep -i x-oauth-scopes
```

确认 login、是否具备 `repo` / `workflow` 权限，并查同名仓库是否已存在（`GET /repos/<owner>/<name>` 返回 200 就别重复建）。

### 2 敏感扫描（先于 git init）

```bash
sh scripts/audit-secrets.sh <项目目录>
```

脚本只做**只读报告**，列出命中的文件与行号。重点看：`ghp_` / `github_pat_` / `dckr_pat_`、API Key 值、`*.log`、`*.mp3`、`cookies*`、`_profile_backup`、`_clipboard_raw`、真实域名/IP/邮箱、`C:\Users\...` 绝对路径、内部工具路径、真实续期脚本。

同时列出**将被纳入版本库的文件预览**：`git add -A --dry-run`，逐条确认。

### 3 加固忽略与脱敏

- 重写 `.gitignore`：`data/*` 全忽略，仅 `!data/cache/.gitkeep` 一类占位文件放行；显式排除 `.env`、`*.log`、`data/cookies*`、`*.bak`、`*.mp3`、`_clipboard_raw*`、`_profile_backup/`、本机真实运维脚本、安装包。
- 文档替换：真实域名 → `example.com`、真实出口 IP → 「云厂商出口」、真实邮箱 → `you@example.com`、绝对路径 → 占位符；把「当前部署已启用认证 / 本机已配置 1000 GB」改成「可在 `.env` 里设置」。
- 含真实路径的运维脚本**保留本机但不入库**，另写一份 `*.example.*` 模板。

### 4 补齐开源标配

- `LICENSE`：只放**标准 MIT 正文**。末尾附加合规声明会让 GitHub 识别为 `NOASSERTION`，把补充内容拆到 `NOTICE.md`。
- `NOTICE.md`：合规声明 + 第三方组件。
- `.gitattributes`：统一 LF，`*.ps1` / `*.cmd` 可保留 CRLF。
- `.github/workflows/ci.yml`：多平台 × 多 Python 版本矩阵 + 导入冒烟测试。
- `.env.example`：所有密钥项留空。
- README 顶部：仓库地址、badge、clone 命令、开源与安全约定。

### 5 提交与推送（token 不落盘）

```bash
sh scripts/publish-repo.sh <owner> <repo> <项目目录>
```

脚本做四件事：用 REST API 的 JSON 布尔值创建**公开**仓库、本地提交、用 `http.extraHeader` 推送、回显干净的 remote。

**关键坑**：用 `gh repo create -f private=false` 时，`-f` 把 `false` 当成**字符串**传给 API，GitHub 视为 truthy → 仓库变私有，外部访问 404。要么用 `-F private=false`（raw 值），要么直接用 REST API 写明 JSON 布尔 `"private": false`。

创建仓库时若带了 `license_template`，远程会有一个初始提交。全新仓库且无协作者时，本地 `--force` 覆盖是安全的；**已有协作者或历史的仓库绝不 force**。

### 6 验证

```bash
# 本地 / 远程 SHA 一致
git rev-parse HEAD
curl -s -H "Authorization: token $TOKEN" https://api.github.com/repos/<owner>/<repo>/commits/main

# 线上文件扫描
curl -s https://raw.githubusercontent.com/<owner>/<repo>/main/README.md | grep -nE 'ghp_|真实域名|绝对路径'

# git tree 里不应出现 cookie / 日志 / 媒体 / .env
curl -s -H "Authorization: token $TOKEN" \
  "https://api.github.com/repos/<owner>/<repo>/git/trees/main?recursive=1"
```

再查 CI runs 的 jobs 是否全绿、仓库 `license` 是否为 `MIT`、`private` 是否为 `false`。

### 7 收尾

提醒用户 **revoke 聊天里明文出现过的 PAT**；确认本机运行中的服务、`.env`、cookies 都没被文档脱敏影响；后续更新直接 `git push`（remote 已是干净 https 地址）。

## 参考

- `references/pitfalls.md` — 每条铁律对应的真实事故与复现条件
- `scripts/audit-secrets.sh` — 只读敏感信息扫描
- `scripts/publish-repo.sh` — 公开仓库创建 + 带外认证推送
