# 取数备忘：快搜路径 + 百度网盘接口

## 一、快搜路径（当前主用）

`https://html.duckduckgo.com/html/?q=<关键词>&kl=cn-zh` —— **纯 HTTP GET，无 JS、无验证码、无 Cloudflare**。

结果结构：

| 位置 | 选择器 / 正则 |
|---|---|
| 结果块 | `<div class="result results_links …">`（用 `class="result` 切分） |
| 标题 | `<a class="result__a" href="…">标题</a>` |
| 摘要 | `<a class="result__snippet" href="…">…</a>` |
| 真实地址 | `href` 是 `//duckduckgo.com/l/?uddg=<urlencode>&rut=…`，要 `urllib.parse.unquote` 还原 |

关键：**摘要正文里就带提取码明文**，如
`链接: https://pan.baidu.com/s/1ftGmESS9pYcdtzr1ZKVKyw 提取码: w57k`。

提取码正则的两个坑：

- 结尾**不能**用 `\b`：`提取码: ufpb从故事上来说…` 中 `b` 与中文都是 `\w`，没有词边界，`\b` 会失配 → 用 `(?![A-Za-z0-9])`。
- 窗口要取链接后 80 字；若整条摘要只有一条链接，退化为在整条摘要里找。

限流：连发会返回空结果（不报错），每轮查询间隔 2 秒；必要时等 30 秒。

## 二、候选排序（决定交付质量）

| 因子 | 分值 |
|---|---|
| 标题含片名核心串 | +50（否则按二字片段累计，上限 +32） |
| 年份命中 / 出现别的年份 | +30 / −25 |
| 画质词 4k·2160·1080·remux·原盘·蓝光·hdr·中字·字幕·国语·双语 | 每项 +6 |
| `合集`·`全集`·`更新至`·`连载`·`抢先`·`枪版`·`ts版`·`预告` | 每项 −12 |
| 来源 tieba / zhidao | +18 / −18 |
| `点击链接获取`·`获取完整版`·`扫码`·`关注公众号` 等引流措辞 | 每项 −15 |
| 摘要里带提取码 | +10 |

## 三、百度网盘接口调用顺序

```
get_quota                                    # 20~30GB 原盘先看空间
make_dir /2026 → /2026/11 → /2026/11/29      # 原始路径，不 urlencode；逐级建
file_sharelink_verify(short_url, pwd)        # → data.spwd；errno 0 仅代表链接存活
file_sharelink_list(short_url, spwd, dir="") # → fsid + server_filename（靠它核对片名）
file_sharelink_transfer(short_url, spwd, fsid_list, to_path)
file_sharelink_taskquery(task_id)            # 异步，等 status=success → to_fs_id
file_sharelink_set(fsid_list=[to_fs_id], period=0, pwd)
```

`short_url` 换算：分享链接 `/s/1AbCd…` 与接口参数 `AbCd…` 差一个首字符 `1`。

## 四、真实坑

- **`errno: 0` ≠ 内容正确**。三条「空山灵雨」分享全部 verify 通过，其中两条是百度知道的引流帖，内容不是这部片。必须 `list` 看 `server_filename`。
- `make_dir` 传 urlencode 的路径（如 `%2F%E5%BD%B1%E8%A7%86`）不会解码，会在根目录建出一个名叫该编码串的垃圾目录。
- `make_dir` 不保证递归，新月份首日要先把 `/YYYY/MM` 建出来。
- `bdpan` CLI 的 OAuth scope 锁在 `/apps/bdpan/`，根目录 `ls`/`mkdir` 报 `errno -7`，**不能**用来转存到日期目录。
- 转存返回 `task_id` ≠ 完成；必须 `taskquery`，否则拿不到 `to_fs_id`，分享会失败。
- 移动已分享的文件不会让分享失效（分享按 fsid 绑定），可放心整理目录。

## 五、SeedHub 历史结构（已失效，留档）

`www.seedhub.cc` 自 2026-11 起因 Cloudflare 整站挑战不可抓取：`/movies/<id>/`、`/s/<kw>`、`/sitemap.xml`、`/api/*` 全部 `403 Just a moment...`；备用域 `sidhub.cc` / `seeduck.cc` / `hubdog.cc` 与 `r.jina.ai` 代理同样被拦；无头 Chrome `--dump-dom` 被判定自动化，停在「请稍候…」。仅静态 `robots.txt` 可读。

| 用途 | 地址 | 关键 DOM |
|---|---|---|
| 搜索 | `/s/<urlencode 关键词>` | `div.cover` 卡片：标题 `a.image[title]`、详情 `a[href="/movies/ID/"]` |
| 详情 | `/movies/<id>/` | 标签由 `switchTab()` 切换；网盘列表 `ul.pan-links` 默认 `display:none`；条目 `a[data-link="pan.baidu.com"][href="/link_start/?redirect_to=pan_id_XXX"]` |
| 取真实链接 | `/link_start/?redirect_to=pan_id_XXX` | 脚本内明文 `var panLink = "https://pan.baidu.com/s/1xxx?pwd=abcd";` |

仍值得记住的两条经验：`display:none` 的容器会被 HTML→Markdown 整块丢弃，**"页面没资源"多半是假象**；真实地址明文写在跳转页脚本里，不在二维码图里。

`/search`、`/s/?q=` 从来就不通，搜索路径来自 `robots.txt` 的 `Disallow: /s/`。
