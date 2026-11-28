# quark-to-baidu

把夸克网盘的资源搬到百度网盘。整目录、单文件、别人的分享链接都能搬，支持断点续跑和同名跳过。

这是个可直接使用的命令行工具，也是一个 WorkBuddy / CodeBuddy 技能——把目录丢给助手说「搬到百度」，它会自己跑。

## 能做什么 / 不能做什么

先说清楚边界，避免白折腾：

| ✅ 能做到 | ❌ 做不到 |
|---|---|
| 夸克任意目录/文件 → 百度 `我的应用数据/bdpan/<子目录>/` | 写百度网盘根目录或其它区域（CLI 权限被锁在 `/apps/bdpan/`） |
| 保留完整目录层级、中文文件名 | 云端点对点直传（必须过本地磁盘中转） |
| 断点续跑、同名跳过、失败重试 | 反向搬运（百度 → 夸克，需另做） |
| 别人的夸克分享链接 → 转存 → 搬运 | 无本地磁盘可暂存的纯云端场景 |
| **非会员下载大文件**（已通过桌面客户端身份绕过） | |

### 非会员大文件限制：已解决

夸克对**网页端**请求限制单文件下载大小，超限时 `/file/download` 返回：

```
23018 download file size limit
```

本工具的处理方式不是"报错让你开会员"，而是**自动换桌面客户端身份重试**：

| 步骤 | 做法 |
|---|---|
| 1 | 先用网页端身份请求（常规路径） |
| 2 | 命中 `23018` / `41010` / `size limit` |
| 3 | 查询参数追加 `sys=win32&ve=2.5.56&ut=&guid=`，UA 换成 `quark-cloud-drive/2.5.56 ... Electron/18.3.5.12` |
| 4 | 同一把 Cookie 重试同一接口，服务端按客户端处理，下发可用直链 |
| 5 | 大文件转异步任务，自动轮询 `task_id` 直到拿到 `download_url` |

这个方案来自两个独立开源项目的一致实现（[QuarkPanTool](https://github.com/ihmily/QuarkPanTool) 与 [kuake_cli](https://github.com/zhangjingwei/kuake_cli)），参数与 UA 完全相同。本工具已实测验证。

改造前后对比（同一账号，10GB 容量免费版，`member_type: NORMAL`）：

| 文件大小 | 改造前 | 改造后 |
|---|---|---|
| 6.9 MB / 26.8 MB / 29.8 MB | ✅ 成功 | ✅ 成功 |
| 49.3 MB | ✅ 成功 | ✅ 成功 |
| **95.1 MB** | ❌ 23018 | ✅ **成功** |
| **126 MB** | ❌ 23018 | ✅ **成功** |
| **132.6 MB** | ❌ 23018 | ✅ **成功** |
| **232.9 MB** | ❌ 23018 | ✅ **成功** |

端到端实测：单个目录 9 个文件、共 703.7MB，全部落地百度，大小逐一核对一致。

**边界说明**：这属于绕过平台策略的做法，处于灰色地带。若夸克日后收紧校验会失效——此时会明确抛 `QuarkRestricted` 并说明"两种身份都被拒"，而不是静默失败。不要把它当成永久保证。

## 为什么必须"落地本地"

| 官方仓库 | 形态 | 能力 |
|---|---|---|
| [quarkclouddrive_offical](https://github.com/quark-clouddrive/quarkclouddrive_offical) | Quark CLI + Skill | 夸克侧上传/下载/转存/分享，**不涉及其他网盘** |
| [bdpan-storage](https://github.com/baidu-netdisk/bdpan-storage) | bdpan CLI + Skill | 百度侧操作，写入锁在 `/apps/bdpan/`，**只能读本地文件上传** |

两者都没有跨网盘直传的接口。更关键的是，夸克下载直链的**签名绑定取链时的 Cookie**，百度服务端根本拉不动。所以唯一可靠链路是：

```
夸克 API 取直链 → 本地暂存 → bdpan upload → 删本地
```

暂存是**流式**的：下一个传一个删一个，峰值只占「并发数 × 单文件大小」，不是总体积。

## 安装

三种方式，任选其一：

**1. WorkBuddy 技能市场**

下载 `quark-to-baidu.skill`（zip 包），在 WorkBuddy 里从「技能」入口导入即可。

**2. 手动拷贝**

```bash
# 解压 .skill 包（本质是 zip），把目录放到技能目录下
unzip quark-to-baidu.skill -d ~/.workbuddy/skills/
```

**3. 从 Git 仓库安装**

```bash
git clone <你的技能库地址>
cd <技能库目录>
./scripts/install.sh quark-to-baidu
```

依赖：

- Python 3.8+（**只用标准库**，无需 pip 安装）
- 扫码登录额外需要：本机 Chrome/Edge + `pip install websocket-client`
- 百度侧：[bdpan CLI](https://github.com/baidu-netdisk/bdpan-storage)（实测 3.8.9 可用）

## 重新打包（分发给别人时）

```bash
# 校验 frontmatter 是否符合规范
python tools/validate_skill.py .

# 打包成 .skill（本质是 zip）
python tools/package_skill.py . dist
```

打包会**强制排除** `scripts/cookie.txt`、`config.json`、`__pycache__`、`*.log` 等，不必担心把凭据一起发出去。分发前建议自己再扫一遍（`__pus`、`ghp_` 是夸克 Cookie 与 GitHub Token 的特征前缀）：

```bash
unzip -p dist/quark-to-baidu.skill | grep -cE '__pus|ghp_' || echo "干净"
```

## 授权

两侧都要授权一次，之后 cookie / token 会持久化。

```bash
cd scripts

# 1. 夸克：扫码登录，自动写 cookie.txt 并验证
python quark_qr_login.py --check          # 先看现有 Cookie 还有效吗
python quark_qr_login.py --timeout 900    # 失效则扫码

# 2. 百度：扫码授权（--accept-disclaimer 是同意免责声明）
bdpan login --qrcode --accept-disclaimer

# 3. 确认两侧都通
python quark2bd.py doctor
```

`doctor` 的真实输出：

```
========================================================
① 夸克网盘登录态
   Cookie 完整性: 完好
   容量: 已用 8.4GB / 总 10.0GB (84.2%)
   ✅ 夸克可用
② 百度网盘 bdpan CLI
   版本: 3.8.9
   ✅ 已登录
   容量: 总 2.20 TiB / 已用 32.95 GB
③ 暂存目录
   ~/.quark2bdpan/tmp  可用空间: 19.1GB
========================================================
结论: 两侧均就绪，可以开始搬运
```

**扫码时注意**：`quark_qr_login.py` 必须**保持运行**直到你扫完。它截完二维码就退出的话，二维码立刻失效，你扫了也没用。脚本会打印 `QR_IMAGE=<路径>`，把那张图拿出来扫。

## 用法

```bash
cd scripts

# 看看夸克里有什么
python quark2bd.py list
python quark2bd.py list "某剧集"

# 先出计划，不传任何数据（强烈建议）
python quark2bd.py copy "某剧集" --to "影视/某剧集" --dry-run

# 确认后正式搬
python quark2bd.py copy "某剧集" --to "影视/某剧集" --task ju --big-ok
```

`--dry-run` 的真实输出：

```
源: 夸克上传文件 (fid=526af7ec043443a89fd7cccec11f4f30)
目标: 百度网盘 /apps/bdpan/测试
扫描夸克目录: 夸克上传文件 ...
共 9 个文件，总计 703.7MB
同名策略: skip（百度端已有同名文件则跳过）
待搬运 9 个文件，703.7MB

--dry-run 计划如下（未产生任何传输）:
  com.kiwibrowser.browser-arm64-14310011181-github.apk  232.9MB
  Google Play Store_50.9.23-24 [0] [PR] 895453497_apkcombo.com.apk  95.1MB
  ...
```

正式跑的真实输出（演练大文件，桌面身份回退已生效）：

```
  ↓ Onvier v22.49 (Premium).apk (6.9MB)
  ↑ Onvier v22.49 (Premium).apk → bdpan:测试/大文件验证/Onvier v22.49 (Premium).apk (6.9MB)
  ✓ Onvier v22.49 (Premium).apk 完成 6.9MB / 17s
  ↓ com.kiwibrowser.browser-arm64-14310011181-github.apk (232.9MB)
  ↑ com.kiwibrowser.browser-arm64-14310011181-github.apk → bdpan:测试/大文件验证/... (232.9MB)
  ✓ com.kiwibrowser.browser-arm64-14310011181-github.apk 完成 232.9MB
  ↓ Telega_2.2.0.apk (126.0MB)
  ✓ Telega_2.2.0.apk 完成 126.0MB / 221s
```

232.9MB 与 126MB 这两个文件在改造前都会被 `23018` 拒绝，现在正常通过。

## 命令

| 命令 | 作用 |
|---|---|
| `doctor` | 检查夸克 Cookie、bdpan CLI、登录态、磁盘空间 |
| `list [目录名\|fid]` | 列出夸克目录（`fid` 列出来方便下一步用） |
| `copy <目录名\|--fid X> --to <子目录>` | 主命令：整目录或单文件搬运 |
| `share-copy <分享链接> [--pwd 码]` | 别人的分享 → 先转存到夸克 → 再搬去百度 |
| `status [任务名]` | 看进度与失败项 |
| `retry <任务名>` | 清失败标记（之后重跑 copy 即可） |
| `clean [--yes]` | 清本地暂存 |

### 参数

| 参数 | 作用 | 默认 |
|---|---|---|
| `--to` | 百度目标子目录（相对 `/apps/bdpan/`） | 夸克源目录名 |
| `--task` | 任务名，断点续跑靠它区分 | `default` |
| `--workers` | 并发数 | 2（建议 ≤3，百度侧并发高了易限流） |
| `--exists skip\|overwrite` | 百度已有同名文件怎么办 | `skip` |
| `--overwrite` | 允许 bdpan 覆盖同名文件 | 关 |
| `--dry-run` | 只出计划不传输 | 关 |
| `--limit / --start-at / --stop-at` | 只处理一段，用于分批或试跑 | 全部 |
| `--big-ok` | 确认 >2GB 的传输 | 关 |
| `--tmpdir` | 本地暂存目录 | `~/.quark2bdpan/tmp` |
| `--keep-local` | 上传后不删本地副本 | 关 |

### 单文件与断点续跑

```bash
python quark2bd.py copy --fid <32位文件fid> --to "资料"   # 搬单个文件（自动识别是文件还是目录）
python quark2bd.py status                                 # 看所有任务
python quark2bd.py status ju                              # 看某个任务
python quark2bd.py retry ju                               # 清失败标记
python quark2bd.py copy "某剧集" --to "影视/某剧集" --task ju  # 重跑即续传
python quark2bd.py clean --yes                            # 清本地暂存
python quark2bd.py clean --yes --reset-state              # 连进度一起清，下次从头搬
```

进度存在 `~/.quark2bdpan/state/<任务名>.json`，**文件粒度**记录。断网、关机、Ctrl+C 都不丢；重跑同一命令只处理没完成的文件。

## 设计要点

- **文件粒度断点续跑** —— 每个文件独立记 done/failed，不是整批。
- **流式暂存** —— 下一个删一个，峰值占用 ≈ 并发数 × 单文件大小。
- **直链即时使用** —— 每个文件单独换链并立刻下载。批量预取会让直链在排队中过期，而且一次传太多 fid 会整批报错。
- **Cookie 快照** —— 直链签名绑定取链时的 Cookie，下载请求必须用同一份，否则 403。
- **大文件双身份回退** —— 网页身份被 `23018` 拒绝时，自动换 `quark-cloud-drive/2.5.56` 桌面 UA + `sys=win32&ve=2.5.56` 重试同一接口；大文件自动轮询异步任务。
- **上传失败自动重试** —— 大文件并发上传偶发失败（本机 IO 争抢），失败后退避重试一次，并把 stderr 一并带回，不会只留一句"上传失败"。
- **严格成功判定** —— `bdpan --json` 失败也可能退出码 0，只认 `code == 0` 且 `data.saved_path` 非空。
- **远端去重** —— 按目录缓存远端清单，`--exists skip` 时先比对再决定要不要下载，省带宽。

## 排障

| 现象 | 原因 | 处理 |
|---|---|---|
| `23018 download file size limit` | 网页端身份被拒 | 本工具会自动切桌面身份重试。若仍报错，说明两种身份都被拒，需开会员或用官方客户端 |
| `41010` 或提示需要会员 | 同上 | 同上 |
| 大文件上传偶发失败 | 并发上传时本机 IO 争抢 | 已内置退避重试；仍失败可 `--workers 1` 重跑，断点续跑会跳过已完成 |
| 所有接口 `code != 0`、401 | 夸克 Cookie 过期 | `python quark_qr_login.py` 重新扫码 |
| `bdpan` 报未登录 | 百度 token 过期 | `bdpan login --qrcode --accept-disclaimer` |
| `mkdir` 报错但目录实际建好了 | bdpan 3.8.9 的 `mkdir` 返回 `status:"ok"` 没有 `code` 字段 | 已在代码里归一化，升级到本版本即可 |
| 扫码后二维码失效 | 截图脚本已退出 | 保持脚本运行直到扫完 |
| 上传成功但网盘主目录看不到 | 落在 `我的应用数据/bdpan/` | 客户端里手动拖出来，CLI 无权写主目录 |
| 端口 9333 被占用 | 上次的 Chrome 残留 | `netstat -ano \| grep 9333` 找 PID 后结束，或用 `--profile-suffix` 换配置目录 |

## 自测

```bash
python scripts/selftest.py
```

不联网、不需要账号，用假客户端跑通「规划 → 下载 → 上传 → 失败 → 续跑 → 同名跳过」，并验证 bdpan 的 JSON 解析契约（含 `status:ok` 与顶层数组两种返回形态）。改代码后至少跑一次。

## 作为库调用

```python
from quark_client import QuarkClient
from bdpan_client import BdpanClient
from transfer import State, Transfer
import os

q = QuarkClient()                 # 自动读 cookie.txt / QUARK_COOKIE
b = BdpanClient(); b.require_login()
st = State(os.path.expanduser("~/.quark2bdpan/state/myjob.json"))
tr = Transfer(q, b, st, workers=2, exists_policy="skip")

items = tr.plan("<夸克目录fid>", "剧名")
for it in items:
    it["key"] = it["rel"]
tr.run_batch(items, "影视/剧名")

# 更底层
q.download_urls(["<fid>"])                      # 只取直链
q.download_file("<fid>", "/tmp/a.mkv", size_hint=123, progress=cb)  # 断点续传
b.upload("/tmp/a.mkv", "影视/剧名/a.mkv")        # 严格判定
b.ls("影视/剧名"); b.ensure_dir("a/b/c"); b.quota()
```

`Transfer.__init__(q, b, state, workers=2, stage_dir=None, overwrite=False, exists_policy="skip", log=None)`

## 安全

- `scripts/cookie.txt` 含你的真实夸克登录凭据，**不要提交到任何公开仓库**。本目录的 `.gitignore` 已排除它。
- `doctor` 只报状态，不打印任何凭据。
- 本工具只删除自己刚下载的**本地暂存文件**，绝不调用 `bdpan rm` 或夸克的删除接口。
- 涉及他人分享链接时，注意版权与内容合规。

## License

见仓库根目录 LICENSE。
