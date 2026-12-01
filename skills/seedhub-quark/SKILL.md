---
name: seedhub-quark
description: 给一个片名（或直接给一条夸克分享链接），搜出夸克网盘的分享资源，验证内容后挑一条最省事的（优先小体积 1080p），返回一条可直接在 nPlayer / VLC / PotPlayer / IINA 里播放的 https 直链。全程免登录、免 Cookie、免转存，只用 Python 标准库。当用户说"找夸克网盘链接"、"夸克资源"、"给我一条能播的链接"、"这条夸克分享能不能播"、"用播放器播网盘里的片"时使用。触发词：夸克网盘、夸克链接、pan.quark.cn、夸克资源、夸克直链、播放地址、m3u8、给我一条链接。
display_name: 影视找夸克网盘（免登录直链）
description_zh: 给片名或夸克分享链接，搜资源 → 验内容 → 挑一条小体积 1080p → 回一条能直接播放的 https 地址。免登录，不用 Cookie。
description_en: Given a title or a Quark share URL, find and verify Quark Netdisk shares, then return one small 1080p playable https URL. No login, no cookies.
metadata:
  version: 1.0.0
  tags:
    - 影视
    - 网盘
    - 夸克网盘
    - 直链
---

# 影视找夸克网盘 → 一条能播的链接

> 配套技能 `seedhub-baidu` 的夸克版本。区别是：百度那条路要**转存到你自己网盘**，夸克这条路**完全免登录**——拿到的是分享态转码流，直接能播。

两步：**搜候选 → 验证并挑一条**。默认只交付**一条**链接。

```bash
# 场景一：只知道片名
python {baseDir}/scripts/find_quark.py "沙丘2" --json > /tmp/c.json
python {baseDir}/scripts/quark_direct.py stdin --one --first < /tmp/c.json

# 场景二：用户直接给了分享链接
python {baseDir}/scripts/quark_direct.py "https://pan.quark.cn/s/7186c279bacf" --one
```

## 交付格式（重要）

**只回一条链接**，前面加一行说明就够了。不要贴一堆候选、不要把表格塞给用户。

```
沙丘2 1080p，播放流 275MB：

https://video-play-h-share-preview-zb.drive.quark.cn/.../media.m3u8?auth_key=...
```

然后补一句"约 3 小时后失效，重跑命令可刷新"。就这样。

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

## 依赖

只用 Python 标准库，无需 `pip install`。Windows / macOS / NAS 上都能直接跑。
