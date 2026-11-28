---
name: seedhub-baidu
description: 从 SeedHub（seedhub.cc）站内搜索影片，取出百度网盘分享链接，再转存到自己的网盘并重新分享出一条永久链接。输入片名即可一步到位：找源 → 转存 → 生成自己的分享链接。当用户给片名要找百度网盘资源、要求"转存到我网盘再发我链接"、或贴出 seedhub.cc 链接要下载地址时使用。触发词：seedhub、SeedHub 搜索、找百度网盘链接、转存到网盘、网盘链接提取码、这部片的百度盘。
display_name: SeedHub 百度网盘链接
description_zh: 给片名，从 SeedHub 找百度网盘资源，转存到自己网盘并生成永久分享链接。
description_en: Search SeedHub by title, pull the Baidu Netdisk share link, transfer it into your own netdisk and hand back a fresh permanent share link.
metadata:
  version: 2.1.0
  tags:
    - 影视
    - 网盘
    - seedhub
---

# SeedHub 找片 → 转存 → 重新分享

> 收录于 [skills-hub](https://github.com/joe12801/skills-hub)：`./scripts/install.sh seedhub-baidu`，或 `python3 scripts/pack_skill.py seedhub-baidu` 打成 .zip 上传安装。

两阶段：先用脚本挖出**源链接**，再用网盘工具完成**转存 + 生成自己的分享**。

- 目标目录：**按日期分层 `/YYYY/MM/DD`**（模板 `/{yyyy}/{mm}/{dd}`，月日补零；脚本自动算出今天，用户 2026-11-29 指定）
- 分享有效期：永久（`period: 0`）+ 每次随机 4 位密码

## 阶段一：找源链接

```bash
python {baseDir}/scripts/seedhub_baidu.py "空山灵雨"          # 人看
python {baseDir}/scripts/seedhub_baidu.py "空山灵雨" --json    # 机读，后续步骤用它
```

输出含 `url`（带 `?pwd=`）、`pwd`、`short_url`（已按规范去掉首字符 `1`）、`to_path`。

其他参数：`--skip N` 换下一条 / `--all` 列全部 / `--movie 16384` 跳过搜索 / `--link <link_start URL>` 只解析。

**取链接的原理与坑（改脚本前必读）**

1. 搜索路径是 `/s/<关键词>`，`/search` 被 Cloudflare 拦死。
2. 资源区是 JS 标签页，容器 `<ul class="pan-links" style="display:none">` 默认隐藏；WebFetch 静态转 Markdown 会整块丢弃，**"页面没资源"是假象**，必须无头渲染取 DOM。
3. 真实网盘地址在 `/link_start/?redirect_to=pan_id_xxx` 页面的脚本里明文写着 `var panLink = "https://pan.baidu.com/s/1xxx?pwd=abcd"`，正则直接抓。
4. `curl` 会 403「Just a moment...」，只能靠本地 Chromium 渲染（脚本已内置探测）。

## 阶段二：转存并生成新分享

按顺序调网盘工具，**不要跳步**：

| 步 | 工具 | 关键参数 |
|---|---|---|
| 0 | `get_quota` | 确认剩余空间够（大片常有 30GB+） |
| 1 | `make_dir` | **逐级**建 `/2026` → `/2026/11` → `/2026/11/29`，已存在会报错可忽略 |
| 2 | `file_sharelink_verify` | `short_url`（脚本给的）、`pwd` → 取 `data.spwd` |
| 3 | `file_sharelink_list` | `short_url`、`spwd`、`dir: ""` → 第一层 `fsid` |
| 4 | `file_sharelink_transfer` | `short_url`、`spwd`、`fsid_list`（字符串化 JSON 数组）、`to_path: "/2026/11/29"` |
| 5 | `file_sharelink_taskquery` | `task_id` → 等 `status: success`，取 `to_fs_id` |
| 6 | `file_sharelink_set` | `fsid_list: ["<to_fs_id>"]`、`period: 0`、`pwd: <4位数字+小写>` |
| 7 | — | 拼链接给用户：`https://pan.baidu.com/s/1<short_url>?pwd=<pwd>` |

必须注意：

- **目标目录按日期走**：`/{yyyy}/{mm}/{dd}`，月份和日期**补零**（`2026/11/09` 而不是 `2026/11/9`），与网盘里已有的 `/2026/11/01…29` 结构保持一致。脚本输出的 `to_path` 就是当天目录，直接用，不要自己拼。
- **`make_dir` 的 `path` 传原始路径，不要 urlencode**。传 `%2F%E5%BD%B1%E8%A7%86` 会在根目录建出一个名叫 `%2F%E5%BD%B1%E8%A7%86` 的垃圾目录（实测踩过）。百度接口不保证递归建目录，所以**先年、再月、再日**逐级调用，父目录已存在的报错直接忽略。
- `short_url` 与正式链接的换算是**去掉/补回首字符 `1`**：`1ObDhcGYs5PR3b58T-t_fmA` ↔ `ObDhcGYs5PR3b58T-t_fmA`。传给工具用去掉后的，给用户看用带 `1` 的。
- 转存是**异步**的：`transfer` 只返回 `task_id`，必须 `taskquery` 到 `status: success` 才能说转存完成并拿 `to_fs_id`。查不到（13070）就保留 task_id 稍后再查，**不要重复提交**。
- `file_sharelink_set` 的 `fsid_list` 用**转存后的** `to_fs_id`，不是分享里的原 `fsid`。
- 常见错误：13045 不能转存自己创建的分享；13071 已有转存任务在跑（等约 5 分钟）；13003 提取码错；13004 分享已失效（`--skip 1` 换源）。
- **不要用 bdpan CLI 做这件事**：它的授权范围锁在 `/apps/bdpan/`，对根目录 `ls`/`mkdir` 直接报 `errno -7`，转存到日期目录必然失败。转存分享只能用网盘工具。

## 输出给用户的格式

```
《幽灵行动阿尔法》4K+1080P 中字
已转存到 /2026/11/29/D 幽H行动阿尔法 (2012)
分享链接：https://pan.baidu.com/s/1HbH9THrM0HPYA2-YwY8Rhw?pwd=v7k2
提取码：v7k2（永久有效）
```

一句话交代：转存位置、分享链接、提取码、有效期。不要贴一堆中间 ID。

## 环境要求

- Python 3.8+，仅标准库
- 本地 Chromium/Chrome/Edge（自动探测 `ms-playwright/chromium-*`、Chrome、Edge，可用 `SEEDHUB_CHROME` 指定）
- 网盘工具需已授权；单次找源约 20–40 秒（3 次页面渲染）

## 故障排查

| 现象 | 处理 |
|---|---|
| `找不到本地 Chromium` | 设 `SEEDHUB_CHROME` |
| `搜索页被 Cloudflare 拦截` | 稍等重试，别高频连打 |
| `该条目没有百度网盘资源` | 该片只有磁力/夸克/迅雷，`--all` 复核或改用 pansou 技能 |
| `跳转页解析失败` | 该 pan_id 已下架，`--skip 1` 换下一条 |
| 转存失败 errno -7 | 用了 bdpan CLI，换网盘工具重来 |
| 空间不足 | 先 `get_quota`，提示用户清理或换小体积版本 |
