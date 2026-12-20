---
name: xunlei-pan-share
description: 给片名（或分享链接），找迅雷网盘资源 → 匿名校验内容 → 无头扫码登录迅雷云盘（二维码截图发用户扫，不弹桌面窗口）→ 纯 HTTP 转存到 /YYYY/MM/DD → 生成永久分享（expiration_days=-1）→ 匿名回验。找链用 curl_cffi 纯 HTTP 直取 SeedHub 的真实 panLink（scripts/seedhub_links.py --platform xunlei）；校验用 scripts/xunlei_direct.py（匿名自签 captcha）；转存/改名/分享用 scripts/xunlei_api.py（refresh_token 自动续期，access_token 12 小时）；登录态失效时 scripts/xunlei_login.py 无头扫码（自动切二维码视图、过期自动点刷新）。当用户说"找XX的迅雷网盘链接""迅雷云盘资源""迅雷转存""迅雷分享链接""seedhub 迅雷"时使用。触发词：迅雷网盘、迅雷云盘、迅雷链接、pan.xunlei.com、迅雷提取码、迅雷转存、迅雷分享。
display_name: 迅雷云盘找资源→转存→永久分享
description_zh: 片名 → SeedHub 纯 HTTP 取真实迅雷盘链接 → 匿名校验 → 无头扫码登录 → 纯 HTTP 转存 /YYYY/MM/DD → 回一条永久分享链接。
description_en: Title → get real Xunlei Pan share links from SeedHub over plain HTTP → anonymous verify → headless QR login → transfer into /YYYY/MM/DD → return a fresh permanent share link.
metadata:
  version: 1.0.0
  tags:
    - 影视
    - 网盘
    - 迅雷云盘
    - seedhub
---

# 迅雷云盘：找链接 → 校验 → 转存 → 永久分享

四步走（首次需一次扫码登录），全程纯 HTTP + 无头浏览器（虚拟窗口，不弹桌面窗口），最终只交付**一条**可用链接。

- 目标目录：`/YYYY/MM/DD`
- 新分享：永久（`expiration_days: "-1"`）+ 迅雷自带 4 位提取码

## 第 0 步 · 登录态（只需一次，之后自动续期）

登录态都在 `~/.xunlei_to_pan/`：

| 文件 | 内容 |
|---|---|
| `xunlei_user_data/` | 无头浏览器持久化 profile |
| `xunlei_storage.json` | Playwright storage_state（cookies + localStorage） |
| `xunlei_credentials.json` | `access_token`（JWT，12 小时）+ `refresh_token`（长期）+ `user_id` |

```bash
python {baseDir}/scripts/xunlei_api.py whoami   # 打印 user_id / 空间 = 已登录
```

报「未找到迅雷登录态」或「刷新登录态失败」= 需要重新扫码：

```bash
python {baseDir}/scripts/xunlei_login.py --timeout 900 --qr-out ~/.xunlei_to_pan/xunlei_login_qr.png
```

- 后台跑，约 8–12 秒后 `~/.xunlei_to_pan/xunlei_login_qr.png` 出现（已裁剪好的 300x300 二维码）→ 把图发给用户，用**手机迅雷 App** 扫码 → 脚本检测到登录后自动保存 storage + 抽取 credentials，打印 `LOGGED_IN` 退出（退出码 0；超时退出码 2）
- 登录表单在 `i.xunlei.com` 的 iframe 里，默认是「手机验证登录」，脚本自动点右上角图标（1280x800 视口坐标 `1127,162`）切到「扫码登录」
- 二维码约 2 分钟过期：脚本会自动点「点击刷新」并更新 `xunlei_login_qr.png`；用户说失效了就把**最新截图**再发一次
- 用户手机确认后 2–10 秒内脚本即检测到登录
- 调试可加 `--headed` 开有头窗口

登录态能保持多久（实测 2026-12）：

- **access_token**：12 小时（JWT `exp`），过期用 `refresh_token` 自动换新（`POST xluser-ssl.xunlei.com/v1/auth/token`，实测 200 且 refresh_token 不轮换）；`python xunlei_api.py refresh` 可强制刷新
- **refresh_token**：长期凭据，每次换 token 滚动续期；只要不在网页端主动退出登录/改密码就能一直用
- **cookie**：只是网页端辅助（`userid` 30 天、`XLA_CI` 1 天、`deviceid`/`xl_fp_rt` 7 天、`sessionid` 会话级），API 鉴权走 `Authorization: Bearer <access_token>`，不依赖 cookie 过期
- 结论：只要 `~/.xunlei_to_pan/` 目录保留，登录态可长期用；失效时重跑一次 `xunlei_login.py` 扫码即可（约 1 分钟）

## 第 1 步 · 找候选（SeedHub 纯 HTTP）

```bash
python {baseDir}/scripts/seedhub_links.py "泥面人" --platform xunlei --limit 30 --json > candidates.json
```

- 与百度/夸克同一个脚本（`seedhub_links.py` 支持 `--platform xunlei`）；403 时 `--browser` 兜底；机房 IP 被 CF 挑战时见 `baidu-pan-share` 的部署小节（`--check`、`seedhub_cookie.py` 通用）
- 迅雷候选失效比例高（《泥面人》30 条里 12 条有效，18 条 `SENSITIVE_RESOURCE`），`--limit 30` 起步
- `/link_start` 会限流（429），串行 `--delay 1` 最稳

## 第 2 步 · 匿名校验（不用登录）

```bash
python {baseDir}/scripts/xunlei_direct.py check --from-json candidates.json --json-out xl_results.json --depth 3
python {baseDir}/scripts/xunlei_direct.py ls "https://pan.xunlei.com/s/VPxxx?pwd=abcd" --depth 3
```

- 匿名即可查分享状态 + 完整文件树：`XunleiAnon` 自签 captcha token（`POST xluser-ssl.xunlei.com/v1/shield/captcha/init`，`captcha_sign` 为 14 层 md5 盐链）
- 状态：`OK` 有效；`SENSITIVE_RESOURCE` 敏感资源（迅雷已拦截，转存/分享也会失败）；`DELETED` / `EXPIRED` / `CANCELED` / `NOT_FOUND` 失效；`PASS_CODE_ERROR` 提取码错
- 选源：优先文件最全、无广告图的（如 4K + 1080p 中英字幕 + 1080p 中字 三文件版）；文件夹名常被打码（「泥面R(2026)」），转存后 `rename` 成干净名字

## 第 3 步 · 转存 + 改名 + 永久分享（纯 HTTP）

```bash
# 转存到 2026/12/20（目录不存在会自动逐级建；Windows Git Bash 下 --dir 别带开头的 /，避免 MSYS 路径转换）
python {baseDir}/scripts/xunlei_api.py save "https://pan.xunlei.com/s/VPxxx?pwd=abcd" --dir 2026/12/20 --json
# 输出 file_ids（转存后的新顶层 ID）→ 重命名文件夹（分享里同步更新）
python {baseDir}/scripts/xunlei_api.py rename <file_id> "泥面人 Clayface (2026)"
# 创建永久分享
python {baseDir}/scripts/xunlei_api.py share <file_id> --title "泥面人 Clayface (2026) 4K+1080p 中英字幕"
```

输出示例：

```
分享链接: https://pan.xunlei.com/s/VP9HctHJORp6mik7wPVW9fB1A1
提取码: u9nc
```

- `save` 流程：`share_info` 拿 `pass_code_token` + 顶层 file_ids → `resolve_path(create=True)` → `POST /drive/v1/share/restore` → `GET /drive/v1/tasks/<id>` 轮询到 `progress>=100` → 解析 `params.trace_file_ids` 得新 ID
- `share` 参数：`share_to: "copy"`、`params: {subscribe_push: "false", WithPassCodeInLink: "true"}`、`restore_limit: "-1"`、`expiration_days: "-1"`（永久）、`file_ids` 用**转存后的新 ID**
- 返回的 `share_url` 可能已带 `?pwd=`，交付时统一拼成 `链接?pwd=提取码`
- 也可 `save ... --share --title "..."` 一步到位（转存完直接分享）

**实测坑（都踩过）：**

- **captcha_token 的 action 必须与请求对应**：`"<method>:<path>"`（如建目录 `post:/drive/v1/files`、转存 `post:/drive/v1/share/restore`、建分享 `post:/drive/v1/share`）；拿 `get:/drive/v1/share` 的 token 调 POST 会 400 `captcha_invalid (error_code 9)`。脚本已按请求自动换 action，并保留 `get:/drive/v1/share` 兜底
- **登录态下 captcha `meta.user_id` 必须填真实用户 ID**（`xunlei_credentials.json` 的 `user_id`）；空字符串拿到的 743 字符 token 会被拒，填了是 765 字符长 token
- 转存传分享**顶层** file_ids（文件夹只传文件夹 id，自动带全部子文件），不是里面的文件 id
- `trace_file_ids` 可能是 JSON 字符串（数组或 map）或已解析对象，脚本都兼容
- 同名文件夹迅雷允许重复；建目录前先 `ls` 确认，别重复建
- 空间：`whoami` 看已用；非会员 `about` 返回 `limit: 0` 不显示上限（已用 15.5GB 时转存 19.3GB 成功）
- 本技能只做找链、转存、分享，不含下载/播放直链

## 第 4 步 · 匿名回验新分享

```bash
python {baseDir}/scripts/xunlei_direct.py ls "https://pan.xunlei.com/s/<新share_id>?pwd=<提取码>" --depth 3
```

确认 `状态: OK`、`过期: 永久`、文件树/大小对得上，再交付。

## 交付格式

```
《泥面人》（Clayface，2026，DC 科幻惊悚）
分享链接：https://pan.xunlei.com/s/VP9HctHJORp6mik7wPVW9fB1A1?pwd=u9nc
提取码：u9nc（永久有效）

保存位置：/2026/12/20/泥面人 Clayface (2026)/
- Clayface.2026.2160p.AMZN.WEB-DL.DV.HDR.DDP5.1.H.265.mkv（11.63 GB）
- 2026.1080p中英字幕.mp4（3.96 GB）
- 2026.1080p中字.mp4（3.70 GB）
```

只给一条最终链接，交代版本/文件清单、转存位置、提取码、有效期。不贴中间 ID 和未验证候选。

## 故障排查

| 现象 | 处理 |
|---|---|
| `未找到迅雷登录态` / `刷新登录态失败` | 跑 `xunlei_login.py` 让用户重新扫码 |
| 登录脚本 `NO_BROWSER` | 本机没有 Edge/Chrome 且 Playwright 浏览器未装：`python -m playwright install chromium` |
| 登录脚本一直 `NOT_QR` | 页面改版：`--headed` 看一眼，调整 `SWITCH_XY` |
| 二维码扫了没反应 / 已失效 | 脚本会自动点刷新并更新 `xunlei_login_qr.png`；把最新图再发用户；过期太快就重跑 `xunlei_login.py` |
| `captcha_invalid` | 确认 `xunlei_credentials.json` 的 `user_id` 非空；脚本已按 method+path 自动取对应 action 的 token |
| `SENSITIVE_RESOURCE` | 迅雷已拦截该分享，换下一条候选 |
| 转存任务 `progress<100` 超时 | 看返回的 `message`；空间不足先清理；`--tries` 加大 |
| 创建分享 `share_url` 为空 | 看报错里的原始响应；确认 `file_ids` 是转存后的新 ID 且未过期 |
| 空间不足 | 改挑 1080p 单文件版，或让用户清理 |

## 环境

- Python 3.10+；`curl_cffi`（HTTP）、`playwright`（无头登录用；系统 Edge/Chrome 即可，或 `python -m playwright install chromium`）
- 登录态文件在 `~/.xunlei_to_pan/`，**等同账号凭据，不要提交/外传**
- 换服务器：第 1、2 步（找链/校验）无状态、可放任意服务器；第 0、3 步依赖登录态，建议留在本机（同百度/夸克技能的边界）
