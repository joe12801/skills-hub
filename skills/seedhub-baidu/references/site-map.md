# SeedHub 站点结构与接口备忘

## 页面与选择器

| 用途 | 地址 | 关键 DOM |
|---|---|---|
| 搜索 | `https://www.seedhub.cc/s/<urlencode 关键词>` | `div.cover` 卡片：标题 `a.image[title]`、详情 `a[href="/movies/ID/"]`、信息行 `<li>1979 / 电影 / 中国香港 / …</li>` |
| 排序 | `/s/<kw>?order=update`（或 date、score） | 同上 |
| 详情 | `/movies/<id>/` | 资源标签由 `switchTab()` 切换（seed 磁力 / baidu / quark / xunlei / uc / ali）；网盘列表 `ul.pan-links`（默认 `display:none`）；条目 `a[data-link="pan.baidu.com"][href="/link_start/?redirect_to=pan_id_XXX"]` |
| 取真实链接 | `/link_start/?redirect_to=pan_id_XXX` | 脚本内明文 `var panLink = "https://pan.baidu.com/s/1xxx?pwd=abcd";`，页面展示用 qrcode.js 现画二维码 |

`/search`、`/s/?q=` 走不通：前者 404/被拦，后者参数无效。搜索路径来自 `robots.txt` 的 `Disallow: /s/`。

## 为什么必须渲染

`curl` 直接请求会拿到 403 + `Just a moment...`（Cloudflare JS 挑战）。WebFetch 虽然能过，但把 HTML 转 Markdown 时会丢弃 `display:none` 的节点，资源列表整块消失——**"没有资源"的结论多半是这么来的假象**。

正确姿势：本地 Chromium `--headless=new --dump-dom`，等 `--virtual-time-budget` 让 JS 跑完，再从 DOM 里正则取 `data-link` / `panLink`。

## 网盘侧调用顺序（百度网盘连接器）

```
get_quota                                  # 20~30GB 原盘要先看空间
make_dir /2026 → /2026/11 → /2026/11/29    # 原始路径，不 urlencode；逐级建
file_sharelink_verify(short_url, pwd)      # → data.spwd
file_sharelink_list(short_url, spwd, dir="")# → 第一层 fsid
file_sharelink_transfer(short_url, spwd, fsid_list, to_path)
file_sharelink_taskquery(task_id)          # 异步，等 status=success → to_fs_id
file_sharelink_set(fsid_list=[to_fs_id], period=0, pwd)
```

`short_url` 换算：分享链接 `/s/1AbCd…` 与接口参数 `AbCd…` 差一个首字符 `1`。

## 真实坑

- `make_dir` 传 urlencode 的路径（如 `%2F%E5%BD%B1%E8%A7%86`）不会解码，会在根目录建出一个名叫该编码串的垃圾目录。
- `make_dir` 不保证递归，新月份首日要先把 `/YYYY/MM` 建出来。
- `bdpan` CLI 的 OAuth scope 锁在 `/apps/bdpan/`，根目录 `ls`/`mkdir` 报 `errno -7`，**不能**用来转存到日期目录。
- 转存返回 `task_id` ≠ 完成；必须 `taskquery`，否则拿不到 `to_fs_id`，分享会失败。
- 移动已分享的文件不会让分享失效（分享按 fsid 绑定），可放心整理目录。
