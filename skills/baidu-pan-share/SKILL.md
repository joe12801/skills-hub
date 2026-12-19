---
name: baidu-pan-share
description: 给片名（或分享链接），找百度网盘资源 → 校验内容 → 转存到自己的百度网盘 /YYYY/MM/DD → 生成永久分享链接并回验。主通道用 curl_cffi 纯 HTTP 直取 SeedHub 的真实 panLink（几秒出结果，不用开浏览器；scripts/seedhub_links.py，403 时 --browser 兜底），备用内置联网搜索抠贴吧摘要；校验/转存/分享全走百度网盘连接器 file_sharelink_* 工具。当用户说"找XX的百度网盘链接""百度盘资源""百度网盘提取码""转存到我网盘再发我链接""seedhub 百度"时使用。触发词：百度网盘、百度盘、pan.baidu.com、提取码、百度网盘转存、百度网盘分享链接。
display_name: 百度网盘找资源→转存→永久分享
description_zh: 片名 → SeedHub 纯 HTTP 取真实百度盘链接 → 连接器校验 → 转存 /YYYY/MM/DD → 回一条永久分享链接。
description_en: Title → get real Baidu Netdisk share links from SeedHub over plain HTTP (curl_cffi, Chrome TLS fingerprint) → verify → transfer into /YYYY/MM/DD → return a fresh permanent share link.
metadata:
  version: 1.0.0
  tags:
    - 影视
    - 网盘
    - 百度网盘
    - seedhub
---

# 百度网盘：找链接 → 校验 → 转存 → 永久分享

四步走，全程有验证，最终只交付**一条**可用链接。实测一次完整流程约 2–4 分钟。

- 目标目录：`/YYYY/MM/DD`（逐级建，见「转存」）
- 新分享：永久（`period: 0`）+ 随机 4 位密码（数字+小写）

## 第 1 步 · 取真实链接（SeedHub，纯 HTTP 几秒出结果）

```bash
python {baseDir}/scripts/seedhub_links.py "泥面人" --platform baidu --limit 12
```

**默认走纯 HTTP（最快，不需要开浏览器）**：脚本用 `curl_cffi`（Chrome TLS 指纹）+ 浏览器同款请求头（`Sec-Fetch-*` / `Accept-Language` / `Upgrade-Insecure-Requests` / `Referer`）直接请求 `/s/<片名>/` → `/movies/<id>/` → `/link_start/?redirect_to=pan_id_<id>`，从返回 HTML 的 `panLink = "..."` 提取真实链接。实测：搜索页 0.3s、影片页 1s、每条 `link_start` 0.3–1s，**5 条百度链接全程 9 秒**。

输出每条形如 `[ok] 标题` + 链接，`status` 含义：

| status | 含义 | 处理 |
|---|---|---|
| `ok` | 拿到真实链接 | 进第 2 步校验 |
| `dead`（404） | SeedHub 收录的这条分享已失效 | 跳过，取列表下一条 |
| `limited`（429） | `/link_start` 限流（连发约 9–10 条触发） | 脚本已自动退避 8s 重试；仍失败就减小 `--limit` 或加大 `--backoff` |
| `error` | 网络超时等 | 重跑；或换 `--browser` 通道 |

要点：

- 缺 `curl_cffi` 时先装：**`python -m pip install curl_cffi`**（注意用 `python -m pip`，裸 `pip` 可能指向别的 Python）。
- **不需要 Cookie、不需要登录**。实测 seedhub.cc 不发 `cf_clearance` Cookie（浏览器里只有 `_ga`），从 Cookie-Editor 复制出来的 Cookie 给 curl/requests 用照样 403；真正过 Cloudflare 的是 **Chrome TLS 指纹 + 浏览器请求头**（缺 `Sec-Fetch-*` 直接 403）。所以别走「复制 Cookie」那条弯路。
- **兜底通道**：万一纯 HTTP 被拦（403），加 `--browser` 改用 `agent-browser` 有头 Chrome（自动过 Cloudflare，但慢，约 2.5s/条）：
  ```bash
  python {baseDir}/scripts/seedhub_links.py "泥面人" --platform baidu --limit 12 --browser
  ```
- 列表按 SeedHub 排序（新→旧），`--limit 12` 足够；别一次全取（88 条会触发限流）。
- 想换平台：`--platform quark|xunlei|all`；`--json` 给机器读；query 也可直接传影片页 URL。

**备用通道（SeedHub 打不开 / 搜索结果为空时）**：用内置联网搜索（deep 模式），查询 `"<片名> 百度网盘 提取码"`，从贴吧帖摘要里直接抠 `pan.baidu.com/s/1xxxx` 和紧随其后的 4 位提取码。注意贴吧的「点击链接获取」「扫码关注」多半是引流；摘要里没有提取码不等于失效，可先无码 verify。

**别用的通道**：`seedhub-baidu/scripts/find_baidu.py`（走 DuckDuckGo HTML 端点，本机经代理返回 502，已废弃）。

## 第 2 步 · 校验内容（百度网盘连接器，不能跳）

`short_url` 换算：**正式链接去掉首字符 `1`**。`https://pan.baidu.com/s/1O0BcWsGABVnu49C5aPxAzA?pwd=6jpj` → `short_url = O0BcWsGABVnu49C5aPxAzA`。

```python
# 1) 验链接存在 + 拿 spwd
file_sharelink_verify(short_url="<去掉首 1 的串>", pwd="<提取码>")
# 2) 列根目录确认是不是这部片（看 server_filename / 大小）
file_sharelink_list(short_url=..., spwd="<上一步 data.spwd>", dir="", page=1, page_size=50)
# 3) 是文件夹就带 dir 继续往里列，直到看到 .mp4/.mkv
```

- `errno: 0` 只说明分享活着，**必须看文件名**确认是这部片（原片名常被打码，如「泥B人」「A 泥B人 (2026)」——看年份、大小、清晰度判断）。
- `pwd` 缺失时先试不带码的 verify；报 `13003` 提取码错就换下一条候选。
- 常见 errno：`13001` 链接状态异常/失效、`13003` 提取码错、`13004` 分享已失效 → 换下一条；`13045` 不能转存自己创建的分享。

## 第 3 步 · 转存 + 生成永久分享

| 步 | 工具 | 关键参数 |
|---|---|---|
| 0 | `get_quota` | 大片 10GB+，先确认空间够 |
| 1 | `file_list` → `make_dir` | 逐级建 `/2026` → `/2026/12` → `/2026/12/20`，已存在就跳过 |
| 2 | `file_sharelink_list` | 取要转存的文件/文件夹 `fsid` |
| 3 | `file_sharelink_transfer` | `fsid_list` = **字符串化的 JSON 数组**（如 `"[\"28880263424475\"]"`）、`short_url`、`spwd`、`to_path` |
| 4 | `file_sharelink_taskquery` | 传 `task_id`，轮询到 `status: success`，拿 `to_fs_id` |
| 5 | `file_sharelink_set` | `fsid_list: ["<to_fs_id>"]`、`period: 0`（永久）、`pwd: <4位数字+小写>`、`remark` |
| 6 | — | 拼链接：`https://pan.baidu.com/s/1<新 short_url>?pwd=<pwd>` |

**必须注意（都是踩过的坑）：**

- **`make_dir` 一定要显式传 `rtype: 0`**，且建之前先 `file_list` 看目录在不在。默认 `rtype: 1` 在目录已存在时会**静默改名**建出 `/2026_20261220_040410` 这种垃圾目录（连接器没有删除接口，只能让用户手动删）。
- `path` 传原始路径，**不要 urlencode**；百度接口不保证递归，必须逐级建。
- 转存是**异步**的：`transfer` 只回 `task_id`，必须 `taskquery` 到 `success` 才有 `to_fs_id`。`13070` 保留 task_id 稍后再查，**别重复提交**（`13071` = 已有任务在跑，等约 5 分钟）。
- `file_sharelink_set` 用**转存后的 `to_fs_id`**，不是分享里的原 `fsid`。
- 传给工具用去掉首 `1` 的 `short_url`，给用户看用带 `1` 的完整链接。
- 不要用 bdpan CLI 做转存（授权锁在 `/apps/bdpan/`，根目录 `mkdir` 报 `errno -7`）。

## 第 4 步 · 回验新分享

```python
file_sharelink_verify(short_url="<新 short_url>", pwd="<新 pwd>")      # errno 0
file_sharelink_list(short_url=..., spwd=..., dir="", page=1, page_size=20)  # 文件数/文件名对得上
```

确认匿名打开有效、里面就是刚转存的那几个文件，再交付。

## 交付格式

```
《泥面人》（Clayface，2026，DC 科幻惊悚）
分享链接：https://pan.baidu.com/s/1xxxxxxxx?pwd=6jpj
提取码：6jpj（永久有效）

保存位置：/2026/12/20/
- 2026.1080p人工中英字幕.mp4（3.99 GB）
- 2026.4KSDR.人工中英字幕.mp4（10.07 GB）
```

只给一条最终链接，交代版本/文件清单、转存位置、提取码、有效期。不贴中间 ID 和未验证候选；失败/死链情况一两句带过即可。

## 故障排查

| 现象 | 处理 |
|---|---|
| 脚本报「缺少 curl_cffi」 | `python -m pip install curl_cffi`，或直接加 `--browser` |
| 脚本报「未找到影片页」 | 片名换原名/英文名/台译名；或直接传影片页 URL |
| HTTP 通道报 403 / 被 CF 拦 | 加 `--browser` 走有头 Chrome 兜底 |
| 全部 `dead` | 该片在 SeedHub 的百度盘收录都失效了，换夸克/迅雷，或走备用 WebSearch 通道 |
| 全部 `limited` | 等 1–2 分钟再跑，或 `--limit 6 --backoff 12` |
| 连接器报未授权 | 让用户重新连接「百度网盘」连接器 |
| 空间不足 | `get_quota` 后提示用户清理，或改挑 1080p 小体积版本 |

## 环境

- Python 3.10+（`curl_cffi` 0.17.x 的 wheel 是 cp310-abi3；Linux/macOS/Windows 都有现成 wheel）
- `curl_cffi`（`python -m pip install curl_cffi`，纯 HTTP 通道用）
- 百度网盘连接器 `baidu-netdisk` 已连接（`file_sharelink_*`、`make_dir`、`get_quota`、`file_list`）
- 可选：`agent-browser` CLI（仅 `--browser` 兜底通道用；Windows 下脚本自动用 `agent-browser.cmd`）
- 可选：`playwright` + Chromium（仅服务器被 CF 挑战时用 `seedhub_cookie.py` 自动过挑战刷 `cf_clearance`）

## 换机器 / 换服务器部署

第 1 步（找链）无状态、不需要账号，**可以整体搬到任意服务器**；第 2–4 步（校验/转存/分享）依赖百度连接器的登录态，留在本机即可。

```bash
# 1) 服务器上准备（Linux，Debian/Ubuntu 为例）
sudo apt-get install -y python3 python3-pip
python3 -m pip install curl_cffi
# 机房 IP 被 CF 挑战时需要（下面 BLOCKED 兜底）：
python3 -m pip install playwright && python3 -m playwright install chromium

# 2) 拷脚本（两个文件，无其他依赖）
scp ~/.workbuddy/skills/baidu-pan-share/scripts/{seedhub_links.py,seedhub_cookie.py} server:/opt/seedhub/

# 3) 上线前先自检（3 秒出结论）
python3 /opt/seedhub/seedhub_links.py --check
```

`--check` 会输出出口 IP、CF 节点、首页/搜索页/影片页/link_start 四级状态码和结论：

| 结论 | 含义 | 处理 |
|---|---|---|
| `PASS` | 这台机器可直连 SeedHub | 直接跑正式命令 |
| `LIMITED`（429） | 能通但当前 IP 被限流 | 加大 `--delay`，或等 1–2 分钟 |
| `BLOCKED`（403 / `cf-mitigated: challenge`） | Cloudflare 挑战这个机房 IP | 走下面「BLOCKED 兜底」：`seedhub_cookie.py` 自动过挑战拿 `cf_clearance` |
| `FAIL` | 网络不通 / 站点结构变了 | 先 `curl -I https://www.seedhub.cc/` 排查网络 |

### BLOCKED 兜底：`seedhub_cookie.py`（实测有效，全自动）

机房 IP（如 Oracle Cloud 日本）会被 CF 挑战（403 + `cf-mitigated: challenge`），但**有头 Chromium 能自动过挑战**；过完 CF 会下发 `cf_clearance`（实测 966 字节），把它交给 `curl_cffi` 后纯 HTTP 全 200：

1. `seedhub_links.py` 请求遇到 403 → 自动调 `seedhub_cookie.refresh()`：Playwright 启动**有头** Chromium（自动探测 `DISPLAY`，没设就找 `/tmp/.X11-unix/X99` 等），打开 seedhub.cc 等标题变成 `SeedHub`（挑战自动通过，不用人点），写 `~/.seedhub_cookies.json`（`cf_clearance` + UA + 过期时间）→ 重试纯 HTTP → PASS。实测：无 cookie 首次 `--check` 8.4 秒；cookie 损坏/过期 8.1 秒自动恢复
2. 之后每次运行自动读 `~/.seedhub_cookies.json` 带 Cookie + 浏览器 UA；cookie 失效时再次自动刷新
3. 服务器没显示器时要有 Xvfb：`Xvfb :99 -screen 0 1600x900x24 -ac &`（有 VNC 的机器通常已有）；实在没有则退回 `--browser` 或换出口 IP

**注意**：`cf_clearance` 绑定出口 IP + UA，「浏览器过挑战」和「curl_cffi 抓取」必须同一台机器；不要把本机生成的 cookie 拷到服务器用。

其它注意：

- 限流（429）按 IP 计，换服务器 = 换一份配额；串行 `--delay 1` 最稳（实测 Oracle 日本：5 条百度 23 秒、3 条夸克 4.2 秒）
- 站点换域名/镜像时设 `SEEDHUB_BASE=https://新域名`；cookie 文件路径可用 `SEEDHUB_COOKIE_FILE` 覆盖
- 服务器只需出站 HTTPS 443，不需要开任何入站端口
- 不要把百度/夸克登录态、Cookie 放到服务器上，服务器只做「找链」这一件事
