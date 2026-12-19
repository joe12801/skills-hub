---
name: quark-pan-share
description: 给片名（或分享链接），找夸克网盘资源 → 匿名校验内容 → 转存到自己的夸克网盘 → 生成公开永久分享并回验。找候选双通道：lovebits 三个聚合 JSON 接口（scripts/find_quark.py，免登录秒出）+ SeedHub 纯 HTTP 直取（scripts/seedhub_links.py，curl_cffi，收录最多，不用开浏览器）；内容校验用 scripts/quark_direct.py ls（匿名）；转存/分享用 quarkclouddrive CLI（node scripts/quark-drive.cjs）。当用户说"找XX的夸克网盘链接""夸克资源""夸克分享""转存到夸克再发我链接""pan.quark.cn"时使用。触发词：夸克网盘、夸克链接、pan.quark.cn、夸克资源、夸克分享、夸克转存。
display_name: 夸克网盘找资源→转存→永久分享
description_zh: 片名 → lovebits + SeedHub 纯 HTTP 双通道取夸克候选 → 匿名 ls 验内容 → quarkclouddrive 转存 → 公开永久分享 → 匿名回验。
description_en: Title → find Quark share candidates via lovebits API and SeedHub over plain HTTP (curl_cffi) → verify anonymously → transfer with quarkclouddrive CLI → create a public permanent share → re-verify.
metadata:
  version: 1.0.0
  tags:
    - 影视
    - 网盘
    - 夸克网盘
    - seedhub
---

# 夸克网盘：找链接 → 校验 → 转存 → 永久分享

五步走，实测完整流程约 2–3 分钟。最终只交付**一条**公开永久链接（`url-type 1` + `expired-type 1`，无提取码）。

> 配套技能：`seedhub-quark` 是「不转存的直链播放」（m3u8，约 3 小时有效）；本技能要的是**网盘分享链接**，别混用。

## 第 1 步 · 找候选（两个来源，可并行）

**A. lovebits 聚合接口（快，首选）**

```bash
python {baseDir}/scripts/find_quark.py "泥面人" --json
```

纯 JSON、单次 POST、免登录，默认 3 条左右。数据源 `lovebits.uk` 的 `getDyfx` / `getJuzi` / `getTTZJB`，token 是前端公开的 `xiaoqian`。若返回 `{"status":false,"msg":"此链接失效，请重新获取"}` 通常是**缺 token**，不是站点挂了。

**B. SeedHub（收录最多，夸克往往 100+ 条）**

```bash
python {baseDir}/scripts/seedhub_links.py "泥面人" --platform quark --limit 10
```

默认**纯 HTTP**（`curl_cffi` Chrome TLS 指纹 + 浏览器请求头，不开浏览器）：搜索页 → 影片页 → 逐个 `/link_start` 取 `panLink`，实测 3 条夸克链接 6 秒出结果。`status`：`ok` 可用 / `dead`(404) SeedHub 收录的已失效 / `limited`(429) 限流（脚本自动退避 8s 重试）。列表按新→旧排，取前 10 条足够。

- 缺依赖先 `python -m pip install curl_cffi`；不需要 Cookie/登录（seedhub.cc 没有 `cf_clearance`，复制 Cookie 也没用，过 CF 靠的是 TLS 指纹+请求头）。
- 纯 HTTP 被 403 时加 `--browser` 走有头 Chrome 兜底（agent-browser，慢，约 2.5s/条）。

## 第 2 步 · 匿名校验内容（不能跳）

```bash
python {baseDir}/scripts/quark_direct.py ls "https://pan.quark.cn/s/41a01951e62b"
```

逐条看：链接能否打开、里面文件名 / 大小 / 清晰度。挑选优先级：

1. **无提取码**的公开链接优先（转存/分享最省事）
2. 只含正片（`4K.mp4` + `1080p.mp4` 这种最干净），不带广告文件/压缩包
3. 有 `1080p` 或 `4K`、中文字幕字样
4. 仍有多条时选文件数少的

失效/要码/风控的换下一条。`ls` 是匿名接口（`/share/sharepage/detail`），不需要登录。

## 第 3 步 · 转存到自己的夸克网盘

用 `quarkclouddrive` 技能（`~/.workbuddy/skills/quarkclouddrive`），首次先 `bash scripts/install.sh`。

**公共参数（每个子命令必带）**：`--session-input "<用户原始提问逐字>"`，`--session-id "<epoch秒>-<6位随机>"`（如 `1797710821-lj1mf0`，同一轮所有调用复用同一个）。

```bash
cd ~/.workbuddy/skills/quarkclouddrive
SID="$(date +%s)-$(python -c 'import secrets,string;print("".join(secrets.choice(string.ascii_lowercase+string.digits) for _ in range(6)))')"

# 0) 看容量（SVIP 一般几 TB，够用）
node scripts/quark-drive.cjs get-user-info --session-input "夸克网盘的链接也找一下" --session-id "$SID"

# 1) 转存（不传目录参数 → 默认存到「来自：分享」，符合 CLI 约束）
node scripts/quark-drive.cjs saveas --url "https://pan.quark.cn/s/41a01951e62b" --session-input "..." --session-id "$SID"
```

`saveas` 输出一行 `type:"result"`，记下 `data.pdir_fid`（保存后的目录 FID）。转存耗时取决于文件大小，给足超时（4K 文件 1–5 分钟）。

```bash
# 2) 看转存进来的内容，拿到文件夹/文件的长格式 FID（形如 ~1xxxx|yyyy）
node scripts/quark-drive.cjs browse --parent-fid "<pdir_fid>" --all --session-input "..." --session-id "$SID"
```

`browse --all` 的 `result.data.file_list` 只是预览（最多 5 条），完整列表在 `artifact.data.file_path` 指向的 JSONL 里；只要 1–2 个文件时预览够看。

## 第 4 步 · 生成公开永久分享

**FID 格式是坑**：`share` 必须传 `browse` 返回的**长格式 FID**（`~1...|...`，带竖线后缀），传普通 FID 会失败。要分享整个文件夹就传文件夹那一行的长 FID。

```bash
node scripts/quark-drive.cjs share "<长格式FID>" \
  --title "泥面人 Clayface (2026) 4K+1080p 中英字幕" \
  --url-type 1 --expired-type 1 \
  --session-input "..." --session-id "$SID"
```

从返回 `data.share_url` 取链接（`--url-type 1` 公开链接，`data.passcode` 为空；`expired-type 1` = 永久）。标题写清片名/年份/版本。

## 第 5 步 · 匿名回验

```bash
python {baseDir}/scripts/quark_direct.py ls "https://pan.quark.cn/s/<新链接>"
```

匿名能打开、文件清单和刚转存的一致 → 交付。若报「分享不存在或已失效」检查是否用了长 FID / 是否被风控，重试或改分享单个文件。

## 交付格式

```
《泥面人》（Clayface，2026）的夸克网盘链接：
https://pan.quark.cn/s/f74a9db8fea3
（公开链接，无提取码，永久有效）

内容：文件夹「泥-M-人（2026）美国」，含 4K.mp4（9.7 GB）+ Clayface.2026.1080p.中英字幕.mp4（1.6 GB）
```

只给一条最终链接 + 内容清单 + 有效期。可补一句：保存在你的夸克网盘「来自：分享」目录；需要不转存直接在线播放的临时直链（约 3 小时）可另出。

## 故障排查

| 现象 | 处理 |
|---|---|
| `find_quark.py` 返回「此链接失效」 | 缺 token 的误报，检查 token 是否为 `xiaoqian`；或直接用 SeedHub 通道 |
| `ls` 报「分享不存在或已失效」 | 候选死了，换下一条 |
| `ls` 报「提取码不对」 | 该链接需要提取码，URL 带 `?pwd=` 或换公开链接 |
| `ls` 能开但没视频 | 只有文档/压缩包/音频，换下一条 |
| `saveas` 失败/超时 | 确认 `install.sh` 已跑、夸克登录态有效；重试一次；检查容量 |
| `share` 报 invalid fid | 用了短 FID，换 `browse` 返回的 `~1...|...` 长格式 |
| 转存后发现同名 `xxx(1)` | 同一分享重复转存，删掉多余目录再分享 |
| 新链接匿名打不开 | 回第 4 步用长 FID 重新 share；或改分享单个文件 |

## 环境

- Python 3.10+：`find_quark.py` / `quark_direct.py` 仅标准库；`seedhub_links.py` 纯 HTTP 通道需 `curl_cffi`（`python -m pip install curl_cffi`，0.17.x wheel 为 cp310-abi3，Linux/macOS/Windows 均有现成 wheel）
- 可选：`agent-browser` CLI（仅 `seedhub_links.py --browser` 兜底通道用）
- 可选：`playwright` + Chromium（仅服务器被 CF 挑战时用 `seedhub_cookie.py` 自动过挑战刷 `cf_clearance`）
- Node + `quarkclouddrive` 技能已安装并已登录夸克账号（`~/.workbuddy/skills/quarkclouddrive`，登录态持久化）

## 换机器 / 换服务器部署

第 1–2 步（找候选 + 匿名验链）无状态、不需要账号，可搬到任意服务器；第 3–5 步（转存/分享/回验）要夸克登录态，留在本机即可。

```bash
# 服务器上（Linux）
python3 -m pip install curl_cffi
# 机房 IP 被 CF 挑战时需要：
python3 -m pip install playwright && python3 -m playwright install chromium
scp ~/.workbuddy/skills/quark-pan-share/scripts/{seedhub_links.py,seedhub_cookie.py,find_quark.py,quark_direct.py} server:/opt/seedhub/
python3 /opt/seedhub/seedhub_links.py --check     # 先自检：PASS / LIMITED / BLOCKED / FAIL
```

- **BLOCKED（机房 IP 被 CF 挑战）→ `seedhub_cookie.py` 自动兜底**：`seedhub_links.py` 遇 403 自动调 `seedhub_cookie.refresh()`，Playwright 有头 Chromium（自动探测 `DISPLAY`，如 Xvfb `:99`）过挑战拿 `cf_clearance` 存到 `~/.seedhub_cookies.json`，重试即 200；cookie 过期/损坏时自动刷新（实测无 cookie 首次 8.4 秒、损坏后 8.1 秒恢复）。`cf_clearance` 绑定出口 IP + UA，必须同一台机器生成和使用
- 没有 Xvfb/playwright 时的退路：换出口 IP / 住宅代理（`HTTPS_PROXY`）/ `--browser` 兜底 / 回本机跑
- 限流 429 按 IP 计，服务器上串行 `--delay 1` 最稳（实测 Oracle 日本：3 条夸克 4.2 秒）；站点换域名设 `SEEDHUB_BASE`
- `find_quark.py`（lovebits 聚合接口）不经过 Cloudflare，纯 HTTP 直连，任何机器都能跑，不受出口 IP 影响
- 不要把夸克登录态（`quarkclouddrive/workbuddy/config.json`）放到服务器上
