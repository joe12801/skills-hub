---
name: youtube-warp-unblock
description: 诊断并解决 yt-dlp / YouTube 下载被风控拦截：区分「机房出口 IP 被拉黑」与「缺登录 cookie」两种根因，用 Cloudflare WARP 官方 SOCKS5 换出口，用 Cookie-Editor 导出 JSON 转 Netscape cookies.txt（绝不删浏览器 cookie、绝不用 cookies-from-browser），并给出「是否一定需要 COOKIE」的判断方法。当用户说「Sign in to confirm you are not a bot」「youtube 下载不了 / 是不是不能下音乐了」「Oracle/云主机 IP 被拉黑」「yt-dlp 要不要 cookie」「Chrome 还登录着但解析失败」时使用。不适用于普通网络不通、ffmpeg 转码或前端播放问题。
agent_created: true
---

# yt-dlp 被 YouTube 风控拦截：诊断与换出口

先分清两种完全不同的失败，再动手。**顺序错了就会去删 cookie、重启 Chrome、反复登录，既没用还会把登录态弄丢。**

## 何时使用

- yt-dlp 报 `Sign in to confirm you're not a bot` / `HTTP 403` / 拿不到格式列表
- 云主机（Oracle / 各类 IDC）上下载失败，本机却正常
- 用户问「是不是一定要 COOKIE」「youtube 是不是不能下载音乐了」
- 用户已登录 YouTube，要求保留登录态

不适用：DNS / 网络整体不通（那是 `windows-remote-ops` 一类）；ffmpeg 转码失败；前端播放器问题；字幕歌词。

## 五条铁律

1. **绝不删除浏览器 cookie，也不要用 `--cookies-from-browser`。** Chrome 127+ 的 App-Bound Encryption（v20）把登录 cookie 绑到原 profile；自动提取 / 复制 profile / 调试端口都会让 Chrome 判定环境变化并**丢弃 v20 登录 cookie**（表现为账号被退出）。用户明确要求保留时，这条是硬约束。
2. **先判断是「出口 IP」还是「cookie」问题。** 用 `warp-doctor.sh` 看出口，再用一个**公开视频**做无 cookie 解析。公开视频能解析 = 不需要 cookie；只有登录/年龄限制内容才需要。
3. **换出口要换到真正的不同 IP。** 环境里注入的 `HTTP_PROXY=http://127.0.0.1:xxxxx` 出口往往仍是同一个云厂商 IP，「走了代理」等于没换。Cloudflare WARP 的 SOCKS5 出口是 AS13335，才是真换。
4. **cookie 只做「只读临时快照」。** yt-dlp 的 `close()` 会回写 cookiefile，验证时必须给临时副本，绝不能把主文件交给它。
5. **cookies.txt 权限 0600 + gitignore + 绝不打印值**。日志只打印 cookie 名与数量。

## 分步流程

### 1 确认根因：跑 doctor

```bash
sh scripts/warp-doctor.sh 40000
```

看两段输出：直连出口 vs 经 WARP SOCKS5 出口。第二段出现 `warp=on` 且 `ip` 与直连不同，才说明代理生效。

再用**公开视频**做无 cookie 解析（这一步就能回答「是否一定要 cookie」）：

```bash
yt-dlp --proxy socks5://127.0.0.1:40000 --skip-download -j \
  "https://www.youtube.com/watch?v=dQw4w9WgXcQ" | head -c 300
```

实测结论：**公开视频在 WARP 出口下不需要 cookie 即可解析**。若仍报 bot 校验，问题可能是 JS challenge 运行时缺失（见第 4 步）。

### 2 换出口：Cloudflare WARP 官方客户端

**Linux（Debian/Ubuntu）**：

```bash
sh scripts/setup-warp-linux.sh        # 装官方源 + warp-svc，注册并切 proxy 模式
```

**Windows**：用 `scripts/setup-warp-windows.ps1`，或手动 `warp-cli registration new` → `warp-cli mode proxy` → `warp-cli connect`，默认监听 `127.0.0.1:40000`。

给 yt-dlp 的参数：`MUSIC_PROXY=socks5://127.0.0.1:40000` 或 `--proxy socks5://...`。

**不改全局路由**：proxy 模式只提供本地 SOCKS5，`warp-cli disconnect` 随时关闭，不影响其它流量。

### 3 只有确实需要登录时才导出 cookie

在**正在运行的浏览器里**、youtube.com 页面用 Cookie-Editor 扩展导出 JSON，然后：

```bash
python3 scripts/cookie-editor-to-netscape.py --input exported.json \
  --out data/cookies.txt --verify --proxy socks5://127.0.0.1:40000
```

- 支持三种输入：Cookie-Editor JSON / Netscape / `name=value; ...` 头字符串
- 只保留 YouTube/Google 相关域名，输出 0600
- `--verify` 用**临时副本**解析公开视频，不污染主文件
- 生成的文件配合只读快照使用：每次调用先 `cp` 到临时路径，用完即删

**更新 cookie 的正确姿势**：重新打开 youtube.com 让浏览器刷新短效 cookie → 再次用 Cookie-Editor 导出 → 重新转换。**不要重启 Chrome、不要复制 profile。**

### 4 补齐 JS challenge 运行时

新版 YouTube 需要 JS 求解器。缺了会表现为「有网、有代理、仍解析不出格式」：

- Python 包：`yt-dlp`（>=2025 版）、`yt-dlp-ejs`
- 运行时：Node.js >= 18（容器里最容易漏，见 `container-registry-publish`）
- 代理支持：`PySocks`（`socks5://` 需要它）

### 5 验证闭环

```bash
yt-dlp --proxy socks5://127.0.0.1:40000 -f bestaudio \
  -x --audio-format mp3 --audio-quality 192K -o "out.%(ext)s" "<url>"
ffprobe -v error -show_entries format=duration,bit_rate out.mp3
```

## 常见坑速查

| 现象 | 根因 | 处理 |
|---|---|---|
| 换代理后出口 IP 没变 | 用的是本地转发代理，出口仍是云厂商 | 用 WARP `proxy` 模式 |
| 账号被退出 / 登录态失效 | 用了 `--cookies-from-browser` 或复制 profile（v20 加密） | 只用 Cookie-Editor 从运行中的浏览器导出 |
| 公开视频也报 bot | 缺 `yt-dlp-ejs` / Node.js | 第 4 步 |
| `socks5://` 不生效 | 缺 `PySocks` | `pip install PySocks` |
| warp-plus 隧道握手成功但不通 | userspace 实现内部连通性失败 | 用官方客户端 |
| cookiefile 被改坏 | yt-dlp `close()` 回写 | 只给临时副本 |

## 参考

- `references/pitfalls.md` — 机房 IP 风控、v20 cookie 加密、真实诊断记录
- `scripts/warp-doctor.sh` — 出口对比诊断（不依赖 Python）
- `scripts/setup-warp-linux.sh` / `setup-warp-windows.ps1` — 官方客户端安装
- `scripts/cookie-editor-to-netscape.py` — 三种格式转 Netscape，0600，不打印值

配套独立项目 `yt-dlp-warp`（含 `ytwarp.py doctor`）可作为命令行工具参考。
