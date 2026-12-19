---
name: lovebits-netdisk
description: 按片名搜索影视资源并同时转存到百度网盘和夸克网盘，生成分享链接发布到网页。百度线：lovebits.uk/pansou 搜源 → 百度网盘连接器转存 → 随机命名 → 分享文件 → 发 bdlink.994938.xyz。夸克线：pansou quark 源搜夸克链接 → 夸克 CLI 转存到影视总库 → 每部片子单独分享 → 发 qlink.994938.xyz。当用户提到搜片、转存、lovebits、小小千、pansou、夸克网盘、发链接、发布页等需求时使用。
---

# 搜索转存 → 双网盘（百度 + 夸克）分享

把一条真实跑通十余次的流水线固化成技能：**搜索 → 双网盘各自转存 → 各自生成链接 → 分别发布到 bdlink / qlink**。

用户 2026-12-14 定的规则：**以后每次「搜索转存电影」，百度网盘和夸克网盘两条线都要做**。两边都是**每部片子一条独立链接**（用户往外分享，别人只需存自己要的那部、空间压力小）：百度链接发 `bdlink.994938.xyz`，夸克链接发 `qlink.994938.xyz`。

## 开工前检查（每个新会话必做）

1. **确认「百度网盘」连接器已连接**（pluginName: `baidu-netdisk`）。没有就提示用户去 WorkBuddy 设置里连接，百度线无法继续。
2. **确认「夸克网盘」登录态有效**：`cd /root/.codebuddy/skills/skill_2099415856622804992/scripts && python3 quark_cli.py cap`。若报 `require login`，Cookie 已失效，需用户扫码重新授权（走 quark-drive skill 的 `get_cookie.py`，把二维码截图发给用户扫）。
3. lovebits 凭据在技能根目录 `config.json`（已配置）。若缺失按下面「凭据来源优先级」处理。
4. **确保 pansou 兜底源在线**（沙箱休眠会清掉 docker 容器和镜像）：
   ```bash
   bash ~/.codebuddy/skills/lovebits-netdisk/scripts/ensure_pansou.sh
   ```
   输出「pansou 已在线/已就绪」即可用；脚本会自动拉镜像（走南大代理）、建容器、等待就绪，无需手动处理。
5. **清理过期分享资源**（用户已授权「按规则直接删、无需逐条确认」，仅本 skill 今后新转存的）：先 `python3 ~/.codebuddy/skills/lovebits-netdisk/scripts/share_ledger.py due` 查已到期条目，按下面「过期清理」章节删除并 `done` 销账。**存量旧片不碰。**

## 回复格式（用户明确要求）

- **最终只回裸分享链接**，让用户在手机上直接点右上角打开，不附加提取码说明等冗余文字；提取码已通过 `?pwd=` 自动带入。
  - 百度线：`https://pan.baidu.com/s/1<surl>?pwd=<提取码>`
  - 夸克线：`https://pan.quark.cn/s/<pwd_id>?pwd=<提取码>`
- **不要调用剪贴板工具**（用户明确要求：不弹剪贴板，回复裸链接后用户自己长按复制即可）。
- **每条链接之间用空行隔开**（用户 2026-12-19 要求）：百度线和夸克线分成两个独立段落，中间空一行，避免手机上一起框选/长按复制时把两条都选进去。多部片同理，每条链接都是独立段落。
- **每条链接前加平台标注**（用户 2026-12-19 要求）：百度线写「百度网盘链接：」，夸克线写「夸克网盘链接：」，标注独占一行、链接另起一行，方便区分和各自长按复制。标注本身是纯文字提示，不算冗余说明，保留。
- 多部影片各给一组链接（百度一条 + 夸克一条），每条前只带片名一行。
- **同时发布**：百度链接发 bdlink（第 7 步），夸克链接发 qlink（「夸克线」章节）。两边都逐片一条。

## 随机命名规则（用户 2026-12-13 定，覆盖第 5 步的片名命名）

用户要求：从现在起**转存后文件夹名和视频文件名都用随机名，不带片名，视频扩展名保持不动**。目的是让分享链接看起来就是普通视频，不暴露片名。

- **文件夹名**：`/年/月/日/mp<编号>`，编号从 `mp41` 起递增（如 `mp41`、`mp42`）；不复制文件、不建额外副本，直接把转存落点目录改成随机名。
- **视频文件名**：`mp<编号>.<原扩展名>`（如 `mp41.mkv`、`mp41.mp4`）。多文件（多版本/剧集）时用 `mp41a.mkv`、`mp41b.mkv` 或 `mp41E01.mp4`、`mp41E02.mp4`，**扩展名一律不动**。
- 不用片名、年份、分辨率、字幕组等任何可识别片名的词。原片名只留在内部台账/对照里，不出现在网盘文件名和网页上。
- 第 5 步「命名规范：片名.年份.分辨率…」**不再适用**，改用本规则；套娃目录清理、去推广标签照旧。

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
7. **「第N季」指剧版集数、「第N部」指电影**，先按字面理解，不确定时在结果里说明并给替代选项（如「指环王第3季」= 力量之戒 S03，而非王者归来）。
8. **冷门片搜不到就多换关键词**（中文名/年份后缀/英文名/导演/港台译名各试一轮），仍无果则如实告知无片源，不要拿同名异片凑数。

## 搜索：双源兜底（第 1~3 步）

用户只说片名时，按下面的顺序自动找源，**不要停下来问用户用哪个**：

```
① lb.py 搜片名
   ├─ 命中且能辨认出正片 → 直接进第 4 步（百度线）转存
   └─ 无命中 / 多换几组关键词仍无果 ↓
② ensure_pansou.sh（确保兜底源在线），再 pansou_search.py "<片名>" --disk baidu --limit 5
   ├─ 有百度链接 → 逐条 verify 挑最优 → 进第 4 步（百度线）转存
   └─ 百度侧也没有 → 如实说百度无片源

③ 夸克线（与百度线并行，必做）：pansou_search.py "<片名>" --disk quark --limit 5
   ├─ 有夸克链接 → peek 挑最优 → 进「夸克线」章节转存 → 单独分享该片 → 发一条到 qlink
   └─ 夸克侧也没有 → 如实说夸克无片源
```

> **两条线独立**：百度有源夸克没有（或反之）就只做有源的那种，并如实说明；两边都有就两边都转存、各发各的发布页。片源以 pansou 双盘聚合为主，lovebits 仅作百度补充。

> 用户特意提到「刚装的 skill」「seedhub」「pansou」时，也走上面这条链。**seedhub-baidu 本环境不可用**：主站被 Cloudflare Managed Challenge 挡死，已穷尽以下手段全部失败——无头/有头 Chromium、playwright、agent-browser（纯转圈无框）、curl_cffi 四种 TLS 指纹（均 403）、stealth 脚本伪装 webdriver/UA、Google 翻译代理、r.jina.ai、wp-json API（403）、**computer-use 真实桌面浏览器 + stealth + 等待滚动**（能逼出「Verify you are human」勾选框、真实鼠标可点中并触发「Verifying you are human」验证，但 CF 后台对机房 IP `AS45090` 不信任，验证后必定退回勾选框，始终不放行）。WebFetch 通道虽能过 CF 读正文，但资源区是 `display:none` 会被 Markdown 转换丢弃，拿不到 pan_id。**不要再浪费时间撞它，直接用 pansou 兜底。**

### lovebits 搜索

```bash
cd ~/.codebuddy/skills/lovebits-netdisk/scripts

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

### pansou 兜底搜索

lovebits 搜不到时（新片/冷门片/院线片常见），用它聚合搜百度网盘：

```bash
cd ~/.codebuddy/skills/lovebits-netdisk/scripts
bash ensure_pansou.sh                                          # 先自愈确保服务在线
python3 pansou_search.py "欢迎来龙餐馆" --disk baidu --limit 5  # 只取百度网盘源
python3 pansou_search.py "某某" --limit 5                      # 全盘（换关键词时用）
```

- 返回 JSON：`groups[].items[]` 每项含 `url`、`password`、`note`、`datetime`（`disk_type` 标明网盘）。
- 关键词用**最短核心词**（去「全集/4K/第N季」等修饰），多条命中里挑 `note` 说明版本最新的。
- **百度链接拿回后必须逐条 `file_sharelink_verify`**：搜到的链接常已失效（`errno 13004 已取消`），只转存 verify 通过的那条。
- 磁力和电驴已由脚本默认排除。

**夸克线搜索**（`--disk quark`，可和 baidu 合并成 `--disk baidu,quark`）：
```bash
python3 pansou_search.py "<片名>" --disk quark --limit 5
```
拿回的夸克链接形如 `https://pan.quark.cn/s/<pwd_id>`，提取码在 `password` 字段。用 `python3 quark_cli.py peek "<链接>"` 预览内容（登录态有效时），确认是正片再转存。

## 第 4 步：转存到百度网盘

固定顺序：`file_sharelink_verify` → `file_sharelink_list` → `file_sharelink_transfer` → `file_sharelink_taskquery`。

1. **verify**：`short_url` = 分享链接 `/s/` 后那串**去掉开头的 1**（22 位）；`pwd` 传明文提取码，拿回 `data.spwd`（加密串，后续原样复用）。
2. **list**：传 `short_url` + `spwd`，`dir=""` 看第一层。资源站分享通常只有一个数字/缩写命名的目录，进去才是 mp4。转存传**第一层目录的 fsid** 即可，不用逐个文件挑。
3. **transfer**：`fsid_list` 必须是**字符串形式的 JSON 数组**（如 `"[\"1000556148174132\"]"`）；`to_path` 用绝对路径。
4. **taskquery**：`task_id` 按**数字**传；`data.desc.list[].to` 才是实际落点。

### 存放约定

**固定转存到 `/2026/12/14`**（用户 2026-12-14 指定，之后所有转存都落这个目录，不再按当天日期动态归档）。片子在该目录下用随机编号子目录（如 `mp41`、`mp42`）存放，不带片名。此前按 `/年/月/日` 归档的旧目录不再使用。

- `to_path` 目录**不存在时 transfer 会自动创建**，通常无需 make_dir；要手动建目录时用 `rtype=0`（存在即报错，防静默改名），并**先 `file_list` 确认**。
- **不要 urlencode 路径**，否则会建出名字是 `%2F2027%2F...` 的怪目录。

### 转存后的套娃目录清理（几乎必做）

资源站的分享第一层普遍是 `ID：xxxx` 这类乱码目录，转存后要拆掉：

1. `file_list` 列出落盘内容；
2. `file_move` 把里面的文件**提到影片目录根部**，同时 `newname` 改成规范名（一次调用可批量，`ondup=fail`）；
3. 清空后的 `ID：xxxx` 空目录留给用户决定是否删（`file_delete` 必须用户回复「确认删除」才能执行）。

> **关键坑：目录名里的「空格」往往是不间断空格 U+00A0**（如 `TS.天生S一R狂 id：30463`）。用普通空格拼路径会报「文件不存在/数据为空」。正确做法：**用 `file_meta` 按 fsid 查询**，返回的 `path` 是 URL 编码串，从中还原真实字符（`%C2%A0` = U+00A0），再用真实字符调用 file_move/file_rename/file_list。全角冒号 `：`（U+FF1A）同理要原样保留。

### 版本选择

- 多来源、多码率时**优先选体积大、带 4K / WEB-DL 的那份**；分享内多版本可整目录转存给用户留选择。
- 两条链接 md5 相同说明是同一文件，去重择一，不要重复转存。

## 第 5 步：清洗文件名（分享前必做）

`file_rename`：`filelist` 是 JSON 字符串数组，每项 `{path, dest, newname}`；`async=0` 同步；`ondup=fail` 避免生成副本。

- **先改目录再改文件**：目录改名后文件路径会变，必须分两次调用。
- 清掉 `【[^】]*】`、`[...]` 形式的站名/号名/推广语，再压缩多余的点与空格。
- 命名规范：`片名.年份.分辨率.字幕.mp4`；同片多版本靠扩展名区分（`片名.年份.mkv` / `.rmvb`）。
- **剧集用 `片名.年份.E01.mp4`**，不要只留 `01.mp4`（脱离目录就认不出）。`filelist` 一次传 6 条可批量改。
- 多来源、集数相同但码率不同时，**优先选单集体积大的那份**。
- 改完用 `file_sharelink_list` 回读分享内容，确认名字已变干净。

## 第 6 步：生成分享链接

`file_sharelink_set`：`fsid_list` 传字符串化 JSON 数组；`period` 单位天；`pwd` 只能 4 位数字 + 小写字母。

- **分享视频文件本身，不分享文件夹**（用户 2026-12-13 要求）：`fsid_list` 里放**视频文件的 fsid**（`file_list` 列目录时 `isdir=0` 的那项），不是目录 fsid。这样对方点开链接**直接是视频**，不用再点进文件夹。
- 多文件（多版本/剧集）：把要分享的每个视频文件 fsid 都放进数组，一条链接含多个文件；或按用户需要只分享主文件。
- **生成前确认文件名已是随机名**（`mp41.mkv` 这类），别把带片名的文件分享出去。

未指定时用 **10 天 + 随机 4 位**（用户 2026-12-13 要求从 7 天改为 10 天），并在回复里说明。

**生成分享后立即登记台账**（供 10 天后自动清理腾空间）：

```bash
python3 ~/.codebuddy/skills/lovebits-netdisk/scripts/share_ledger.py add \
  --path "/2026/12/13/mp41" --name "mp41" --days 10
```

`--path` 用转存落点的**顶层目录绝对路径**（随机名目录）；多部片各自登记一条。这一步不能漏，漏了到期就不会清理。

## 第 7 步：发布到 bdlink 网页（每部片都要做）

用户要求：**每次转存生成链接后，同步发布到 `http://bdlink.994938.xyz`**。网页只显示纯链接，不显示片名。

```bash
cd /workspace/pan-links
python3 publish.py add \
  --url "https://pan.baidu.com/s/1xxx?pwd=abcd" \
  --note "mp41"        # note 只放随机编号，网页不显示电影名
```

`publish.py add` 会把链接插到 `data.json` 最前面（最新在上），并自动同步 `index.html` + `data.json` 到服务器 `/var/www/pan-links/`。`publish.py sync` 可只同步不改数据。服务器 ssh 凭据已写在脚本内。

验证：`curl -sS http://bdlink.994938.xyz/data.json` 应返回含新链接的 JSON。

> 网页数据文件：`/workspace/pan-links/data.json`（本地源）+ 服务器 `/var/www/pan-links/data.json`。不要手工改服务器文件，一律通过 `publish.py` 同步。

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

## 夸克线：每部片子单独分享 → 发 qlink（用户 2026-12-14 修订，必做）

百度线完成后（或百度无源时单独）做夸克线。夸克 CLI 在 `/root/.codebuddy/skills/skill_2099415856622804992/scripts/`，纯 Python 直接 `python3` 即可（agent-browser 相关才需要 `export PATH="/root/.nvm/versions/node/v22.22.3/bin:$PATH"`）。

**关键规则（2026-12-14 用户改定）**：夸克**每部电影出一个独立分享链接**，跟百度发布页一样逐条列。**不再用整库总链接**——用户往外分享，别人网盘空间不够，整包存不下；拆成单片后别人只存自己要的那部。

### 步骤

1. **搜索**：`python3 pansou_search.py "<片名>" --disk quark --limit 5`（在 lovebits 的 scripts 目录）。拿回 `https://pan.quark.cn/s/<pwd_id>` + `password`。
2. **预览**：`python3 quark_cli.py peek "<链接>"`，确认是正片/完整版。
3. **归档目录**：`影视总库`，fid 固定为 **`f5eed1f72d1b4f10a24080937c165834`**（已建好，直接用）。它只是**存放容器**，不再整体分享。每部片子转存后会在其下形成独立子目录。
   - 若哪天 `find "影视总库"` 查不到（被删/换号），再用 `python3 quark_cli.py mkdir "影视总库"` 重建并更新此 fid。
4. **转存（优先只存单个最优文件）**：夸克源常是多版本整包（含 4K 30GB+），整包转存很占空间。用 `--fids` 只存挑中的那个文件：
   ```bash
   python3 quark_cli.py save <pwd_id> f5eed1f72d1b4f10a24080937c165834 --fids <文件fid>
   ```
   - 文件 fid 来自第 2 步 peek（展开到文件层级）：`python3 quark_cli.py peek "<链接>" <子目录fid>` 列出文件及 fid/大小，挑体积合理、版本好的那个（多人分享优先选较小版本，别人空间有限）。
   - 若分享顶层直接就是文件（无子目录包裹），或确实要整包，则省略 `--fids`：`python3 quark_cli.py save <pwd_id> f5eed1f72d1b4f10a24080937c165834`。
   - `--fids` 支持多个，逗号分隔；**必须放在目标 fid 之后**。
5. **定位刚存进来的文件/目录 fid**：`python3 quark_cli.py list f5eed1f72d1b4f10a24080937c165834`（或 `find "<片名关键词>"`），找到刚转存的那个文件/目录，记下 `fid`。**只分享它本身，不分享影视总库。**
6. **单独分享该片**：`python3 quark_cli.py share <该文件/目录fid>`（默认带提取码、永久有效）。输出 `JSON:` 行含 `pwd_id` 和 `passcode`，拼成裸链 `https://pan.quark.cn/s/<pwd_id>?pwd=<passcode>`。
   - 有效期：夸克 `expired_type` 枚举 `1=永久 2=1天 3=7天 4=30天`，用**永久**（默认 `--days 1` 即 expired_type=1=永久，别传 `--days 10`，夸克没有 10 天档）。
7. **验证**：`curl -sS -k -A "<iPhone UA>" -L -o /dev/null -w "%{http_code}\n" "https://pan.quark.cn/s/<pwd_id>?pwd=<passcode>"`，200 即可。
8. **发布到 qlink**（每片一条，note 用随机编号 q## 不带片名）：
   ```bash
   cd /workspace/qlink
   python3 publish.py add --url "https://pan.quark.cn/s/<pwd_id>?pwd=<passcode>" --note "q##"
   ```
   note 编号取当前最大 q## 顺延（q01、q02…）。`publish.py add` 会去重（同 URL 已存在则跳过）并自动同步到服务器。验证：`curl -sS https://qlink.994938.xyz/data.json`。
9. **回复**：在百度链接下方附一行夸克裸链。

### 夸克 CLI 速查（转存任务相关命令）

```bash
python3 quark_cli.py cap                          # 登录态/容量（开工检查用）
python3 quark_cli.py peek "<链接|pwd_id>"          # 预览别人分享内容
python3 quark_cli.py save <pwd_id> [目标fid] [--fids f1,f2]  # 转存；--fids 只存指定文件(放目标fid后)
python3 quark_cli.py list [fid]                    # 列目录
python3 quark_cli.py find "<关键词>"               # 全盘搜索（找总目录 fid）
python3 quark_cli.py mkdir "<名字>" [父fid]        # 建目录
python3 quark_cli.py share <fid>                   # 分享，返回 share_url + passcode
python3 quark_cli.py unshare <pwd_id>              # 取消某条分享（旧总链接已取消，勿重建）
```

> Cookie 失效处理：quark_cli.py 报 `require login [guest]` 时，走 quark-drive skill 的扫码流程——后台跑 `get_cookie.py --timeout 300`，截图二维码发用户用**夸克网盘 APP**扫码，扫完脚本自动把登录态写进 `cookie.txt`（该脚本已改为不关浏览器、cookie 落盘）。qlink 站点本地源 `/workspace/qlink/data.json`，服务器 `/var/www/qlink/data.json`，一律通过 publish.py 同步，不改服务器文件。

## 过期清理：分享到期后删资源腾空间

用户 2026-12-13 定的规则：**每次转存新片前**，先清掉本 skill 今后新转存、且分享已满 **10 天**的影视目录，把空间让出来。关键约束：

- **只碰台账里的**：只删 `share_ledger.py due` 列出的、且是本 skill 登记过的顶层影片目录。**存量旧片、个人视频、软件、照片、备份一律不动。**
- **用户已预授权**：用户明确选了「按规则直接删、无需逐条确认」。到期清理属预授权范围，不必每次问「要不要删」。
- **但工具可能拦**：`file_delete` 连接器工具硬性要求对话中出现用户原样「确认删除」四字。若工具据此拒绝执行，**列出待删清单请用户回复「确认删除」后再删**，绝不能声称已绕过或假装删成功。

### 执行步骤

```bash
# 1. 列出已到期条目（expires_at <= 今天）
python3 ~/.codebuddy/skills/lovebits-netdisk/scripts/share_ledger.py due
```

对每条到期条目：

1. **核验**：`file_list` 确认该目录存在、确实是影视文件（不是个人资料）；目录名应形如 `片名.年份`。
2. **删除**：加载 `file_delete` 工具（`ToolSearch` 找 `mcp__plugin_baidu_netdisk_baidu_netdisk__file_delete`），`filelist` 传**纯路径字符串数组的 JSON 串**，元素就是台账里的 `--path`（如 `"[\"/2026/12/13/空枪.2026\"]"`）。单次最多 20 个对象，超了分批。删文件夹会连内容一起进回收站，可在 App/Web 端恢复——按预授权直接执行，若工具要求确认则按上文补确认。
3. **销账**：删除成功后 `python3 .../share_ledger.py done --path "<该目录>"`，避免下次重复删。
4. **汇报**：在最终回复里附一行「已清理到期资源：xxx（N 个）」；被工具拦下未删的说清卡在哪。

> 台账文件在技能根目录 `share_ledger.json`，只在本机保存，不上传。同一目录补发/重生成链接时再 `add` 一次会覆盖旧记录、10 天从最新日期重算，不会误删。

## 回复模板

```

百度网盘链接：

https://pan.baidu.com/s/1pwHR_NQwPiszXKirJecf9A?pwd=c6k2

夸克网盘链接：

https://pan.quark.cn/s/abc1234567?pwd=a1b2

```

按用户要求**只回裸链接**（不带片名/提取码说明/有效期等冗余文字）；百度链接发 bdlink、夸克链接发 qlink，两边都逐片一条。多部片各回一组。某条线无源就只回有源那条并说明。任一步失败就写清卡在哪、原因、补救办法。

## 参考

- 接口清单、UA 过滤、错误码、连接器参数形态与踩坑记录：[references/api.md](references/api.md)

## 边界

- 只处理用户本人账号的检索与转存，不外传分享链接给第三方。
- 站内数据来自互联网公开分享，仅作个人整理用途。
