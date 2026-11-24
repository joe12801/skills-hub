# 开源发布踩坑记录

## 1 `-f private=false` 把仓库建成私有，外部访问 404

**症状**：推送显示成功，但 `https://github.com/<owner>/<repo>` 打开是 404，clone 也报找不到。

**原因**：`gh repo create -f private=false` 里 `-f` / `--field` 把 `false` 当作**字符串**提交给 API。JSON 里 `"private": "false"` 是非空字符串，服务端按 truthy 处理，仓库变成私有。

**处置**：
- `gh` 用 `-F private=false`（raw 值，会转成 JSON 布尔）
- 或直接用 REST API：`-d '{"name":"...","private":false}'`
- 已建错的仓库：`PATCH /repos/<owner>/<repo>` 带 `{"private":false}`，或删掉重建

**衍生坑**：某账号的 Actions 被禁用，即使仓库公开 CI 也不跑，换有权限的账号重建即可。

## 2 `data/cookies.before-reimport.bak` 漏进 .gitignore

**症状**：原 `.gitignore` 排了 `data/cookies.txt`，但没排备份文件。重构 cookie 时生成的 `.bak` 含**真实登录态**，差点随首次提交推上公网。

**处置**：改成「目录默认全忽略 + 白名单」：

```gitignore
data/*
!data/cache/
data/cache/*
!data/cache/.gitkeep
!data/lyrics/
data/lyrics/*
!data/lyrics/.gitkeep
data/cookies*
*.bak
*.log
```

**教训**：逐个列举「要排除的文件」永远会漏；默认全关、只放行你确认过的占位文件才稳。

## 3 日志里含完整请求 URL 与 `api_key`

**症状**：服务日志把带 `?key=...` 的完整 URL 打进 `data/service.log`。

**处置**：`*.log` 必须 gitignore；公开仓库的示例文档里密钥一律留空。同时提醒用户日志不要外传。

## 4 LICENSE 末尾附加合规声明 → `NOASSERTION`

**症状**：GitHub 仓库 API 返回 `license.spdx_id = NOASSERTION`，页面不显示 MIT。

**原因**：在标准 MIT 正文后追加了自定义合规声明，GitHub 的 license 识别匹配不上标准模板。

**处置**：`LICENSE` 只保留标准 MIT 正文；补充内容移到 `NOTICE.md`。重推后 GitHub 正确识别为 MIT。

## 5 创建仓库带 `license_template` 产生初始提交

**症状**：远程有一个 MIT 模板 commit，本地 `git push` 被拒（非快进）。

**处置**：全新仓库、无协作者时 `--force` 覆盖是安全的。但**已有协作者或历史的仓库绝不 force**，应先 `git pull --rebase` 或换空仓库创建方式（不加 `license_template`，本地自己写 LICENSE）。

## 6 文档里「本机已配置 X」比真实域名更危险

**症状**：把真实域名替换成 `example.com` 后，文档里还写着「当前部署 1000 GB / 永不过期」「当前部署已启用认证」「端口由 `.env` 设为 8765」「证书续期运行 `tools\renew_cert.cmd`」（含真实路径的本机脚本）。

**问题**：这些私有部署值会让读者困惑，也会泄露内部拓扑（同机还有哪些站点、真实脚本路径、邮箱）。

**处置**：全部改成通用配置说明——「可在 `.env` 里设置 `MUSIC_MAX_CACHE_MB=1024000`」「是否启用认证由部署方决定」。含真实路径的运维脚本保留本机但不入库，另写 `*.example.*` 模板。

## 7 token 写进 remote URL

**症状**：`git remote set-url origin https://<PAT>@github.com/...`，之后 `.git/config` 里明文存着 PAT，任何能读到仓库目录的人都能拿到。

**处置**：认证走带外请求头：

```bash
BASIC=$(printf 'x-access-token:%s' "$GH_TOKEN" | base64 -w0)
git -c "http.extraHeader=Authorization: Basic $BASIC" push origin main
```

remote 始终是干净的 `https://github.com/<owner>/<repo>.git`。推完用 `git remote -v` 回查确认。

## 8 验证不能只看 push 成功

`push` 成功只说明提交上去了，不代表公开、不代表干净。完整回查四项：

1. `GET /repos/<owner>/<repo>` → `private=false`、`license=MIT`
2. 本地 `git rev-parse HEAD` 与 `GET /commits/main` 的 sha 一致
3. 从 `raw.githubusercontent.com` 拉 README / `.env.example` 扫一遍敏感串
4. `GET /git/trees/main?recursive=1` 确认无 cookie / `.log` / `.mp3` / `.env` / 真实运维脚本

另查 CI 各 job 是否全绿。聊天里明文出现的 PAT 最后要提醒 revoke。
