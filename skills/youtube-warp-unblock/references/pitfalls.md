# yt-dlp / YouTube 风控踩坑记录

## 1 「走了代理」但出口 IP 没变

**症状**：云主机上 yt-dlp 报 `Sign in to confirm you're not a bot`，加了环境里注入的 `HTTP_PROXY=http://127.0.0.1:61721` 依然失败。

**诊断**：

```bash
curl -s --noproxy '*' https://api.ipify.org
curl -s --proxy http://127.0.0.1:61721 https://api.ipify.org
```

两个地址返回**同一个云厂商 IP**。本地转发代理不换出口，等于没代理。

**根因**：该机出口属于云厂商 AS 段（如 Oracle `AS31898`），被 YouTube 判定为机房流量拉黑。cookie、Chrome 登录态、yt-dlp 版本都不是原因，**不需要重新登录或重启 Chrome**。

**处置**：Cloudflare WARP 官方客户端的 `proxy` 模式，本地 SOCKS5 `127.0.0.1:40000`，出口变成 `AS13335 Cloudflare`。实测被拦的视频恢复返回 40+ 个格式，成功下载 192 kbps / 285 秒 MP3。

## 2 Chrome v20 App-Bound Encryption：不能碰浏览器 profile

**症状**：试图用 `--cookies-from-browser chrome` 或复制 profile / 调试端口自动提取 cookie 后，Chrome 里的 YouTube **账号被退出**。

**根因**：Chrome 127+ 把登录 cookie 用 App-Bound Encryption（v20）绑定到原 profile 环境。任何「重启 Chrome / 复制 profile / 调试端口提取」都会让 Chrome 判定环境变化并丢弃 v20 登录 cookie。

**铁律**：
- **绝不删除浏览器 cookie**
- **绝不用 `--cookies-from-browser`**
- **绝不重启 Chrome 来「刷新」cookie**

**唯一稳妥做法**：让**正在运行的浏览器内部**导出明文 cookie —— 在 youtube.com 页面用 Cookie-Editor 扩展导出 JSON，再用本技能脚本转成 Netscape 格式。更新短效 cookie 的正确姿势是「重新打开 youtube.com，再导出一次」，不是重启浏览器。

## 3 到底要不要 COOKIE？先做无 cookie 对照

**症状**：用户问「是不是一定要 COOKIE」，直觉答案是「要」，实际不是。

**判断方法**（doctor 流程）：

1. `warp-doctor.sh` 确认出口真的变成 Cloudflare（`warp=on` 且 ip 与直连不同）
2. 用**公开视频**（`dQw4w9WgXcQ`）做**无 cookie** 的 `--skip-download -j` 解析
3. 能解析 → 该场景不需要 cookie

**实测结论**：在 WARP 出口下，公开视频无需 cookie 即可解析。**cookie 只在登录态 / 年龄限制 / 会员内容时才需要。** 默认配置关闭 cookie，需要时才导入，这个默认值能省掉大量无谓操作。

## 4 cookiefile 会被 yt-dlp 回写

**症状**：拿主 cookies.txt 直接给 `yt-dlp` 验证，之后文件内容被改动。

**根因**：`YoutubeDL.close()` 会回写 cookiefile。

**处置**：验证一律用**临时副本**（脚本里 `shutil.copyfile` 到 `tempfile.mkstemp`，`finally` 里 `unlink`）。生产调用也用只读快照：每次 `cp` 到临时路径再交给 yt-dlp。脚本生成的 cookies.txt 权限 0600，且**不打印任何 cookie 值**，只打印名称与数量。

## 5 缺 JS 运行时：有网、有代理、仍解析不出格式

**症状**：WARP 生效、cookie 也导入了，yt-dlp 仍拿不到格式列表。

**根因**：新版 YouTube 的 JS challenge 需要求解器与 JS 运行时。

**处置**：
- `yt-dlp`（较新版本）+ `yt-dlp-ejs`
- Node.js >= 18（**容器里最容易漏**，Dockerfile 只装 ffmpeg 就会中招）
- `PySocks`（`socks5://` 代理需要）

## 6 curl 与 yt-dlp 的代理参数写法不同

```bash
curl   --socks5-hostname 127.0.0.1:40000 https://www.cloudflare.com/cdn-cgi/trace
yt-dlp --proxy socks5://127.0.0.1:40000 ...
```

`curl --proxy socks5://` 也可，但 `--socks5-hostname` 保证 DNS 也走隧道（避免 DNS 泄漏导致诊断误判）。诊断脚本用 `warp=on` 且 ip 变化作为生效判据，而不是只看端口在不在监听。

## 7 warp-plus 不通时别死磕

开源 userspace 实现 `warp-plus` 在部分环境隧道握手成功但内部连通性测试始终失败（`context deadline exceeded`）。**用官方客户端**，别把时间花在调 userspace 实现上。若 WARP 出口日后也被标记，再考虑 PO Token provider 或其它地区代理。

## 8 端口探测别写错

早期脚本用 `(exec 3<>/dev/tcp/127.0.0.1/$PORT)` 判断监听，随后 `exec 3<&- 3>&-` 关闭描述符时写法有误会留下告警。现脚本已改为 `2>/dev/null` 包裹 + 正确关闭，并用 `command -v warp-cli` 兜底输出状态。
