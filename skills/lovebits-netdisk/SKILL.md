---
name: lovebits-netdisk
description: 在 lovebits.uk（小小千）资源站登录、按片名搜索并提取百度网盘链接，再经百度网盘连接器转存到本人网盘、清洗文件名、生成手机可识别的分享短链。当用户提到 lovebits、小小千、lovebits.uk、该站账号登录、按片名找网盘资源、把搜到的资源转存并分享、或给出「资源站搜片 → 存网盘 → 发链接」这类需求时使用。
---

# lovebits 资源站 → 百度网盘 转存分享

把一条真实跑通过六次的流水线固化成技能：**登录 → 搜索 → 抽链接 → 转存 → 清洗文件名 → 分享**。

## 何时用 / 何时别用

**用**：用户给出 lovebits.uk 的站点地址（或直接说"搜某部片"）并要求搜到资源、存进自己的百度网盘、生成分享链接。
**别用**：用户只是问某部片的剧情/评分——那是搜索任务，不用碰网盘；用户没授权就往网盘写文件，也不要转存。

## 铁律

1. **搜索必须用移动端 UA**。后端按 UA 过滤，桌面 UA 对**任何关键词**都返回空数组，会让人误判成"站点没数据"。`lb.py` 已内置 iPhone UA。
2. **拿到 `task_id` 只能说"已提交"**。转存是异步的，必须 `taskquery` 到 `status=success` 才能说成功；大文件（>10G）第一次查通常是 `running`，等 20 秒再查。
3. **片名是常用词时必须逐条辨认**。「英雄」「活着」这类词会混进一堆同名异片，靠标题里的「类型 + 年份 + 地区」三元组锁定，不要拿第一条就转存。
4. **分享前必须清洗文件名**。资源站的文件名普遍带 `【微博@xxx】`「更多请关注公众号：xxx」这类推广标签，直接分享出去很难看。
5. **只给 `/s/1...?pwd=` 短链**。`file_sharelink_set` 返回的 `netdisk/share?surl=` 在手机微信/网盘 App 里常常不被识别，用户点了没反应。
6. **失败要如实说卡在哪一步**，不要用「已保存」这类含糊说法掩盖失败。

## 脚本（第 1~3 步）

```bash
cd ~/.workbuddy/skills/lovebits-netdisk/scripts

python3 lb.py login                    # 验证登录
python3 lb.py search 潜伏6             # 打印网盘链接 + 提取码
python3 lb.py search 英雄 --json       # 机器可读，便于逐条比对
```

凭据来源优先级：`--user/--pass` → 环境变量 `LB_USER`/`LB_PASS` → 技能根目录 `config.json`。

```bash
cp config.example.json config.json    # 然后填账号密码（config.json 已被 .gitignore 排除）
pip install requests
```

`--json` 输出：

```json
{"keyword": "...", "links": [{"url": "...", "pwd": "...", "source": "四号", "title": "..."}]}
```

已按 URL 去重，并从链接所在行往上找最近的说明行做 `title`，便于判断哪条是正片、哪条是合集。

## 第 4 步：转存到百度网盘

固定顺序：`file_sharelink_verify` → `file_sharelink_list` → `file_sharelink_transfer` → `file_sharelink_taskquery`。

1. **verify**：`short_url` = 分享链接 `/s/` 后那串**去掉开头的 1**（22 位）；`pwd` 传明文提取码，拿回 `data.spwd`（加密串，后续原样复用）。
2. **list**：传 `short_url` + `spwd`，`dir=""` 看第一层。资源站分享通常只有一个数字/缩写命名的目录，进去才是 mp4。转存传**第一层目录的 fsid** 即可，不用逐个文件挑。
3. **transfer**：`fsid_list` 必须是**字符串形式的 JSON 数组**（如 `"[\"1000556148174132\"]"`）；`to_path` 用绝对路径。
4. **taskquery**：`task_id` 按**数字**传；`data.desc.list[].to` 才是实际落点。

### 存放约定

按 **`/年/月/日`** 归档（如 `/2026/11/23`），片子以 `片名.年份` 子目录放进去。目标目录通常已存在——**先 `file_list` 确认，不要盲目 `make_dir`**。

> `make_dir` 的 `rtype=1` 在目录已存在时会**静默改名为 `<名字>_<时间戳>`**，不报冲突，会在用户网盘里留垃圾目录；而连接器没有删除能力，只能让用户手动删。同理**不要 urlencode 路径**，否则会建出名字是 `%2F2027%2F...` 的怪目录。

## 第 5 步：清洗文件名（分享前必做）

`file_rename`：`filelist` 是 JSON 字符串数组，每项 `{path, dest, newname}`；`async=0` 同步；`ondup=fail` 避免生成副本。

- **先改目录再改文件**：目录改名后文件路径会变，必须分两次调用。
- 清掉 `【[^】]*】`、`[...]` 形式的站名/号名/推广语，再压缩多余的点与空格。
- 命名规范：`片名.年份.分辨率.字幕.mp4`；同片多版本靠扩展名区分（`片名.年份.mkv` / `.rmvb`）。
- **剧集用 `片名.年份.E01.mp4`**，不要只留 `01.mp4`（脱离目录就认不出）。`filelist` 一次传 6 条可批量改。
- 多来源、集数相同但码率不同时，**优先选单集体积大的那份**。
- 改完用 `file_sharelink_list` 回读分享内容，确认名字已变干净。

## 第 6 步：生成分享链接

`file_sharelink_set`：`fsid_list` 同样传字符串化 JSON 数组，内容是**转存后那个目录的 `to_fs_id`**（对方打开就是整部片子）；`period` 单位天；`pwd` 只能 4 位数字 + 小写字母。

未指定时用 **7 天 + 随机 4 位**，并在回复里说明。

### 转成手机能识别的短链再发

```
https://pan.baidu.com/s/1<surl>?pwd=<提取码>
```

即把 `surl` 的 22 位串前面补一个 `1` 接到 `/s/` 后面。例：`surl=eTs-zpDB3jkeJKCzrXmgrw` + `pwd=t6b2`
→ `https://pan.baidu.com/s/1eTs-zpDB3jkeJKCzrXmgrw?pwd=t6b2`

发出前验证（应 302 到 `pan.baidu.com/wap/init?surl=...`，`200`，标题「请输入提取码」）：

```bash
curl -sS -k -A "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1" \
  -L -o /dev/null -w "%{http_code} %{url_effective}\n" "https://pan.baidu.com/s/1<surl>?pwd=<pwd>"
```

## 回复模板

```
「潜伏6」已转存并生成分享：
链接：https://pan.baidu.com/s/1pwHR_NQwPiszXKirJecf9A?pwd=c6k2
提取码：c6k2
有效期：7 天
网盘位置：/2026/11/23/潜伏6.2026
```

多来源/多版本时补一张对照表说明为什么选这一版；任一步失败就写清卡在哪、原因、补救办法。

## 参考

- 接口清单、UA 过滤、错误码、连接器参数形态与踩坑记录：[references/api.md](references/api.md)

## 边界

- 只处理用户本人账号的检索与转存，不外传分享链接给第三方。
- 站内数据来自互联网公开分享，仅作个人整理用途。
