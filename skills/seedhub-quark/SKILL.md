---
name: seedhub-quark
description: 给一个片名（或直接给一条分享链接），搜出网盘资源，验证内容后挑一条最省事的（优先小体积 1080p），返回一条可直接在 nPlayer / VLC / PotPlayer / IINA 里播放的 https 直链。双通道：夸克全程免登录给转码流；百度复用本机 bdpan CLI 登录态给原画 dlink，都不需要转存。当用户说"找夸克网盘链接"、"夸克资源"、"给我一条能播的链接"、"这条分享能不能播"、"用播放器播网盘里的片"、"百度网盘直链"时使用。触发词：夸克网盘、夸克链接、pan.quark.cn、夸克资源、夸克直链、百度网盘、百度直链、dlink、播放地址、m3u8、给我一条链接。
display_name: 影视网盘直链（夸克免登录 / 百度原画）
description_zh: 给片名或分享链接，搜资源 → 验内容 → 挑一条小体积 1080p → 回一条能直接播放的 https 地址。夸克免登录，百度走 bdpan 登录态，都不用转存。
description_en: Given a title or a share URL, find and verify Netdisk shares, then return one small 1080p playable https URL. Quark needs no login; Baidu reuses the local bdpan session. No transfer needed either way.
metadata:
  version: 1.1.0
  tags:
    - 影视
    - 网盘
    - 夸克网盘
    - 百度网盘
    - 直链
---

# 影视网盘直链 → 一条能播的链接

两条通道，按网盘选：

| | 夸克 | 百度 |
|---|---|---|
| 登录 | **免登录** | 要本机 bdpan 已登录 |
| 转存 | 不要 | **不要** |
| 画质 | 转码流（约 720p） | **原画** |
| 有效期 | 约 3 小时 | 约 8 小时 |
| 脚本 | `quark_direct.py` | `bd_direct.py` |

> 配套技能 `seedhub-baidu` 的区别：那个要**转存到你自己网盘**才能下。这两个通道都不转存。

两步：**搜候选 → 验证并挑一条**。默认只交付**一条**链接。

```bash
# 场景一：只知道片名（夸克，免登录）
python {baseDir}/scripts/find_quark.py "沙丘2" --json > /tmp/c.json
python {baseDir}/scripts/quark_direct.py stdin --one --first < /tmp/c.json

# 场景二：用户直接给了夸克分享链接
python {baseDir}/scripts/quark_direct.py "https://pan.quark.cn/s/7186c279bacf" --one

# 场景三：百度网盘（原画，要 bdpan 已登录）
python {baseDir}/scripts/bd_direct.py pick /电影            # 目录里挑一条
python {baseDir}/scripts/bd_direct.py link "/电影/沙丘.mp4"  # 指定文件
```

## 交付格式（重要）

**只回一条链接**，前面加一行说明就够了。不要贴一堆候选、不要把表格塞给用户。

夸克（转码流）：

```
沙丘2 1080p，播放流 275MB：

https://video-play-h-share-preview-zb.drive.quark.cn/.../media.m3u8?auth_key=...
```

百度（原画）：

```
沙丘 1080P，原画 1.8GB：

https://d.pcs.baidu.com/file/...&access_token=...
```

然后补一句有效期（夸克约 3 小时 / 百度约 8 小时），重跑命令可刷新。就这样。

## 阶段一：搜候选

```bash
python {baseDir}/scripts/find_quark.py "沙丘2"
python {baseDir}/scripts/find_quark.py "庆余年" --year 2019 --json
```

数据源是 `lovebits.uk` 的三个聚合接口（`getDyfx` / `getJuzi` / `getTTZJB`）。选它而不用搜索引擎的原因：这个站是**纯 JSON、单次 POST、无验证码、无 Cloudflare 浏览器校验**，而且国内网络直连可达。DuckDuckGo 的 HTML 端点在这里经代理基本 502，夸克的索引量也远小于百度，走搜索引擎是徒劳。

**鉴权只需要一个公开 token**（默认 `xiaoqian`，从前端 JS 里拿到），不需要账号、不需要 Cookie。

两个真实坑：

- token 缺失时接口返回 `{"status":false,"msg":"此链接失效，请重新获取"}`。**别被这句话骗成"站点挂了"**，它实际意思是缺 token。
- 其余接口（`getTop` / `getGirls` / `getXiaoy`）返回空列表，`getGang` / `getGGang` 是 404（前端还在调、后端已下线）。别去试。

## 阶段二：验证并挑一条

```bash
python {baseDir}/scripts/quark_direct.py "<链接>" --one        # 挑一条最省事的
python {baseDir}/scripts/quark_direct.py "<链接>" -n 1 -q      # 只输出 URL
python {baseDir}/scripts/quark_direct.py ls "<链接>"           # 先看里面有什么
python {baseDir}/scripts/quark_direct.py "<链接>" --one --max-gb 3
```

`--one` 的选片逻辑**按播放流体积**（转码后的 `play_size`）排，不是按原文件体积。原因是实测出来的：

| 文件名 | 原文件 | 播放流 |
|---|---|---|
| 沙Q.mp4 | 1.1GB | 283MB |
| 2.国内版.英语.mp4 | 1.8GB | **965MB** |
| 2.2024.1080p.iTunes.WEB-DL.H264.mp4 | 2.2GB | **275MB** |
| 2.2024.2160p.H265.mp4 | 6.6GB | 1.1GB |
| 2.国内版.普通话.mp4 | 1.8GB | 1.1GB |

1.8GB 的"国内版"转出来比 6.6GB 的 4K 还大。所以**按原文件挑会挑错**，必须探测完再比。`--one` 因此会先跑一遍 `video_preview` 再排序，多花几秒是值得的。

优先级：命中 `1080p` 命名 > 不是 4K/原盘 > 播放流最小。

## 能做什么、不能做什么

**做得到**：免登录取到分享里的**播放地址**（HLS `.m3u8`）。

接口：`GET /share/sharepage/video_preview`，只要 `pwd_id` + `stoken` + `fid` + `fid_token`，不需要 Cookie。

**做不到**：免登录取到**原始文件**的 OSS 直链。实测这些端点全部要登录态：

| 端点 | 免登录结果 |
|---|---|
| `/file/download` | 401 require login [share missing] |
| `/file/play` | 401 require login [guest] |
| `/file/preview` | 401 require login [guest] |
| `/share/sharepage/save` | 401 require login [guest] |
| `/share/sharepage/download` | 404 端点不存在 |

要原画只有一条路：用**你自己的**夸克账号转存（不需要分享者的账号），然后取直链：

```bash
QUARK_COOKIE='...' python {baseDir}/scripts/quark_direct.py "<链接>" save --clean
```

`--clean` 会在拿到链接后自动删掉转存件，不占你空间。**除非用户明确说要原画，否则不要走这条路**——转存慢、占空间，而播放流对"看片"这个需求完全够用。

## 百度通道：原画直链，也不转存

用的是 `bdpan` CLI 的登录态，**不需要 Cookie**。原理是它的 access_token 存在本地且能直接调官方开放平台：

```
~/.config/bdpan/config.json  → auth.access_token = "enc:v1:..."（AES-GCM 加密）
~/.config/bdpan/.token_key   → 64 位 hex 密钥
```

```bash
python {baseDir}/scripts/bd_direct.py whoami            # 确认登录态
python {baseDir}/scripts/bd_direct.py ls / --video      # 列视频
python {baseDir}/scripts/bd_direct.py pick /电影         # 挑一条小体积 1080p
python {baseDir}/scripts/bd_direct.py link "/电影/沙丘.mp4" --json
```

### 核心坑：dlink 必须追加 access_token

`filemetas` 返回的 dlink **直接请求是废的**：

```
403 {"error_code":31045,"error_msg":"user not exists"}
```

**必须在末尾追加 `&access_token=<token>`**，追加后：

```
d.pcs.baidu.com → 302 → bdbl-cm00.baidupcs.com (CDN) → 206 video/mp4
```

实测拿到的数据块首字节是 `ftypM4V `，是真视频不是错误页。其它修法全部无效，别浪费时间：加 `Referer`、换 host 到 `pcs.baidu.com`、改 `chkbd=1` —— 都还是 403。

### UA 兼容性

| UA | 结果 |
|---|---|
| `pan.baidu.com` / `VLC` / `nPlayer` / `okhttp` | ✅ 200 / 206 |
| `Mozilla/5.0 (iPhone; CPU iPhone OS 17_0)` | ❌ 403 `31326`（防盗链） |

播放器 UA 全过，**只有伪装成 iPhone Safari 的会被拦**。所以别用浏览器打开验证，播放器直接粘就行。

### 官方 API 能力边界（别试那些不存在的）

| 接口 | 结论 |
|---|---|
| `xpan/file?method=list` | ✅ 全盘可列 |
| `xpan/multimedia?method=filemetas&dlink=1` | ✅ 出 dlink，8h |
| `xpan/file?method=streaming` | ❌ `errno 2` / `31023`；`M3U8_AUTO_720` 给 `errno 133` + 广告 token（要会员） |
| `xpan/share?method=list` | ⚠️ 端点存在但提取码过不去（`-9`），`pwd`/`passwd`/`spwd` 三种参数都无效 |
| `xpan/share?method=transfer` | ❌ `errno 2` |
| `pcs/file?method=download` | ❌ 404 已下线 |

所以百度这条路**只管自己网盘里的文件**，别人的分享过不去。要处理百度分享，只能用转存（`seedhub-baidu`）或 MCP 连接器的 `file_sharelink_*`。

### 字段名不一致的坑

`filemetas` 返回 `filename`，`file/list` 返回 `server_filename`。脚本里已用 `fname()` 统一。

### Windows Git Bash 的坑

传 `/` 开头的路径时，Git Bash 会把它改写成 `C:/Program Files/Git`，导致 `errno -7`。加环境变量：

```bash
MSYS_NO_PATHCONV=1 python {baseDir}/scripts/bd_direct.py ls / --video
```

## 播放地址的三个特征

1. **约 3 小时过期**（`auth_key` 里 `x-ttl=10800`）。不是永久外链，不能分发给别人长期用。
2. **是转码流，不是原盘**。4K 原盘压到 1440x780 / 1~3 Mbps。好处是稳、不卡；坏处是画质不如原文件。这是免登录这条途径的上限，不是工具的缺陷——**回复用户时要讲清这一点**，别让人以为拿到了原画。
3. **拉流不需要任何请求头**。无 UA、无 Referer 也是 200，所以 nPlayer / VLC / PotPlayer / IINA 直接把 URL 粘进去就能播。这一点已实测确认（m3u8 返回 `200 / application/vnd.apple.mpegurl`，ts 分片返回 `200 / video/MP2T`）。

## 用 curl 验证时的一个坑

如果手动用 curl 抓 m3u8 或分片，**必须加 `-g`**：

```bash
curl -g -s -o /dev/null -w "%{http_code}\n" "$URL"
```

因为 URL 的 `x-oss-process` 参数里带 `{}`，curl 默认会把它当通配符展开，报 `InvalidConditionExpression`。脚本内部用 urllib，不受影响。

## 常见报错

| 现象 | 原因 |
|---|---|
| `分享不存在或已失效` | 链接错了 / 被取消 / 过期 |
| `提取码不对` | `?pwd=` 写错，或该分享需要码但没带 |
| `能打开但没有视频` | 分享里只有文档/压缩包/音频。`video_preview` 只对视频生效 |
| `--match 筛掉了（该分享有 N 个视频）` | 是筛选词不匹配，不是没资源。换词或去掉 `--match` |
| `还在转码，稍后重试` | 分享者刚上传，夸克还没转完。等几分钟 |
| 登录后页面有 `debugger` 反调试 | 只影响浏览器，不影响接口调用 |
| 百度 `403 31045 user not exists` | dlink 没追加 `&access_token=`。这是最常见的一错 |
| 百度 `403 31326 hitcode:119` | UA 伪装成了 iPhone Safari。换播放器 UA |
| 百度 `errno -7` | Git Bash 把 `/` 路径改写了。加 `MSYS_NO_PATHCONV=1` |
| 百度 token 解密失败 | bdpan 重新登录：跑 skill 目录下的 `scripts/login.sh` |

## 依赖

夸克通道只用 Python 标准库，无需 `pip install`。

百度通道需要 `cryptography`（解密 bdpan 的 token）：

```bash
pip install cryptography
```

以及 `bdpan` CLI 已登录：

```bash
npx skills add https://github.com/baidu-netdisk/bdpan-storage/skills --skill baidu-drive
```

Windows / macOS / NAS 上都能跑（bdpan CLI 的 Windows 原生支持有限，优先 WSL）。
