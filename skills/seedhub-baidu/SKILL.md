---
name: seedhub-baidu
description: 给一个片名，搜出百度网盘分享链接（摘要里自带提取码），验证内容无误后转存到我的网盘 /YYYY/MM/DD 目录，并重新生成一条永久分享链接发给我。走 DuckDuckGo 的 HTML 端点 + 百度网盘接口，全程不需要无头浏览器、不受 Cloudflare 拦截影响，几秒出结果。当用户给片名要找百度网盘资源、要求"转存到我网盘再发我链接"、"找百度盘/网盘提取码"时使用。触发词：找百度网盘链接、百度盘、网盘提取码、转存到网盘、给我这条片的网盘、seedhub。
display_name: 影视找百度网盘（跳过 Cloudflare）
description_zh: 给片名，搜出百度网盘分享 → 验证内容 → 转存到 /YYYY/MM/DD → 回一条永久分享链接。不依赖 SeedHub，不走 Cloudflare。
description_en: Given a title, find a Baidu Netdisk share, verify its contents, transfer it into your own netdisk under /YYYY/MM/DD, and return a fresh permanent share link. No headless browser, no Cloudflare.
metadata:
  version: 3.0.0
  tags:
    - 影视
    - 网盘
    - 百度网盘
---

# 影视找百度网盘 → 转存 → 重新分享

> 收录于 [skills-hub](https://github.com/joe12801/skills-hub)：`./scripts/install.sh seedhub-baidu`，或 `python3 scripts/pack_skill.py seedhub-baidu` 打成 .zip 上传安装。

三步：**快搜拿候选 → 验证内容 → 转存并重新分享**。默认只交付**一条**可用链接。

- 目标目录：**按日期分层 `/YYYY/MM/DD`**（模板 `/{yyyy}/{mm}/{dd}`，月日补零，脚本自动算今天）
- 分享：永久（`period: 0`）+ 每次随机 4 位密码

## 为什么不再用 SeedHub

`www.seedhub.cc` 现在整站被 Cloudflare 挑战：`/movies/<id>/`、`/s/<kw>`、`/sitemap.xml`、`/api/*` 全部 **403 `Just a moment...`**，只有静态的 `robots.txt` 能过。备用的 `sidhub.cc` / `seeduck.cc` / `hubdog.cc` 与 Jina 渲染代理同样被拦。无头 Chrome 的 `--dump-dom` 会被判定为自动化，页面停在「请稍候…」。

**结论：不要再花时间渲染 SeedHub。** 改用搜索引擎摘要——贴吧/资源站的摘要文本里就写着「链接: https://pan.baidu.com/s/1xxx 提取码: abcd」，纯 HTTP 一次请求即可拿到，比渲染快一个数量级。

## 阶段一：快搜候选

```bash
python {baseDir}/scripts/find_baidu.py "空山灵雨" --year 1979
python {baseDir}/scripts/find_baidu.py "奥德赛" --year 2026 --json
```

输出按相关度排序的候选（带 `--json` 时含 `short_url` / `full_url` / `pwd` / `score`）。脚本做的事：

1. 查 `https://html.duckduckgo.com/html/?q=<片名> 百度网盘`（多轮：片名、片名+年份、片名+提取码）
2. 从结果标题与摘要里正则抠 `pan.baidu.com/s/xxx`，并在其后 60 字内找 `提取码|密码|pwd=` 的 4 位码
3. 打分排序：标题命中 +50、年份命中 +30 / 不匹配 −25、画质词（1080p/4K/REMUX/原盘/中字）+6、`合集|全集|更新至` −12

**打分里的两个真实教训**（改脚本前必读）：

- **百度知道的结果多半是引流**：「点击链接获取完整版」「扫码关注公众号」这类，即使链接真能打开，内容也常是别的片。脚本给它 −18 分并降低 `点击链接获取` 类措辞。
- **摘要里没有提取码 ≠ 链接无效**：有时只截到「回复 1楼 2021-02-14」，`pwd` 会是 `未取到`。这类可以先用无码方式 verify，别直接丢弃。

## 阶段二：验证内容（不能跳过）

```python
# 1) 验链接存在 + 拿 spwd
file_sharelink_verify(short_url="<去掉首字符1的串>", pwd="<候选里的码>")
# 2) 列目录确认是不是这部片
file_sharelink_list(short_url=..., spwd=<上一步 data.spwd>, dir="", page=1, page_size=50)
```

**`errno: 0` 只说明分享还活着，不代表内容对。** 实测三条「空山灵雨」的分享全部 `errno: 0`，其中两条是百度知道的引流帖。必须看 `list` 返回的 `server_filename`（如 `空山灵雨 空山靈雨 1979.mp4`，3.16GB）确认片名，再决定转存。

`pwd` 缺失时先试不带码的 verify；报 13003（提取码错）就换下一条候选。

## 阶段三：转存并生成新分享

| 步 | 工具 | 关键参数 |
|---|---|---|
| 0 | `get_quota` | 大片常有 30GB+，先看空间 |
| 1 | `make_dir` | **逐级**建 `/2026` → `/2026/11` → `/2026/11/29`，已存在报错可忽略 |
| 2 | `file_sharelink_list` | 取目标文件/文件夹的 `fsid` |
| 3 | `file_sharelink_transfer` | `fsid_list`（**字符串化 JSON 数组**）、`to_path` |
| 4 | `file_sharelink_taskquery` | `task_id` → 等 `status: success`，取 `to_fs_id` |
| 5 | `file_sharelink_set` | `fsid_list: ["<to_fs_id>"]`、`period: 0`、`pwd: <4位数字+小写>` |
| 6 | — | 拼链接：`https://pan.baidu.com/s/1<short_url>?pwd=<pwd>` |

必须注意：

- **`make_dir` 的 `path` 传原始路径，不要 urlencode**。传 `%2F%E5%BD%B1%E8%A7%86` 会在根目录建出一个名叫 `%2F%E5%BD%B1%E8%A7%86` 的垃圾目录（实测踩过）。百度接口**不保证递归**，先年、再月、再日逐级调用。
- `short_url` 与正式链接换算：**去掉/补回首字符 `1`**。`1ObDhcGYs5PR3b58T-t_fmA` ↔ `ObDhcGYs5PR3b58T-t_fmA`。传给工具用去掉后的，给用户看用带 `1` 的。
- 转存是**异步**的：`transfer` 只返回 `task_id`，必须 `taskquery` 到 `success` 才有 `to_fs_id`。13070 就保留 task_id 稍后再查，**不要重复提交**。
- `file_sharelink_set` 用**转存后**的 `to_fs_id`，不是分享里的原 `fsid`。
- 常见错误：13045 不能转存自己创建的分享；13071 已有任务在跑（等约 5 分钟）；13003 提取码错；13004 分享已失效（换下一条）。
- **不要用 bdpan CLI**：它的授权范围锁在 `/apps/bdpan/`，对根目录 `ls`/`mkdir` 报 `errno -7`，转存到日期目录必然失败。只能用网盘工具。

## 输出给用户的格式

```
《空山灵雨》1979 1080p REMUX 国语
已转存到 /2026/11/29/空山灵雨 空山靈雨 1979.mp4（3.16GB）
分享链接：https://pan.baidu.com/s/1ftGmESS9pYcdtzr1ZKVKyw?pwd=w57k
提取码：w57k（永久有效）
```

只给一条，交代：版本、转存位置、链接、提取码、有效期。不要贴一堆中间 ID 或未验证的候选。

## 环境要求

- Python 3.8+，**仅标准库**，不需要浏览器
- 网盘工具需已授权（否则只能拿到源链接，不能转存）
- 单次找源约 2–4 秒；DDG 对连发有限流，脚本每轮间隔 2 秒

## 故障排查

| 现象 | 处理 |
|---|---|
| 候选为空 | 换原名/别名/英文名/台译名再搜；`--year` 别写错 |
| DDG 返回空且无报错 | 可能被限流，等 30 秒重试；必要时用 WebSearch 兜底找链接 |
| 得分最高的不是这部片 | 看 `snippet`，百度知道类结果常蹭片名，往下一名取 |
| verify `errno: 0` 但文件名不对 | 引流分享，换下一条候选 |
| 转存失败 `errno -7` | 用了 bdpan CLI，换网盘工具 |
| 空间不足 | `get_quota` 后提示用户清理或换小体积版本 |

## 历史路径（已失效，仅留档）

`scripts/seedhub_baidu.py` 是 2.x 版的 SeedHub 抓取器（无头 Chromium 渲染 JS 标签页 → `link_start` 页面脚本里取 `var panLink`）。它记录了两条仍有价值的经验：

- 资源区是 `switchTab()` 标签页，容器 `ul.pan-links` 默认 `display:none`，**静态抓取会把隐藏节点整块丢掉**，导致"该片没资源"的假象；
- 真实网盘地址明文写在 `/link_start/?redirect_to=pan_id_xxx` 的脚本里，不在二维码里。

但站方上了 Cloudflare 后此路不通，**新任务不要调用它**，除非确认 `curl -o /dev/null -w "%{http_code}" https://www.seedhub.cc/s/test` 返回 200。
