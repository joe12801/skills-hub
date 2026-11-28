# quark-to-baidu

把夸克网盘的资源搬到百度网盘 —— 一个可直接用的 CLI + WorkBuddy Skill。

## 为什么需要"落地本地"

| 官方仓库 | 形态 | 能力 |
|---|---|---|
| [quarkclouddrive_offical](https://github.com/quark-clouddrive/quarkclouddrive_offical) | Quark CLI + Skill | 夸克侧的上传/下载/转存/分享，**不涉及其他网盘** |
| [bdpan-storage](https://github.com/baidu-netdisk/bdpan-storage) | bdpan CLI + Skill | 百度侧操作，写入被锁在 `/apps/bdpan/`，**只能读本地文件上传** |

两者都没有"跨网盘直传"的接口，且夸克直链带 Cookie 绑定签名、百度服务端也拉不动它。所以唯一可靠链路是：

```
夸克 API 取直链 → 本地暂存 → bdpan upload → 删本地
```

## 快速开始

```bash
cd scripts

# 1. 一次看清两侧状态
python quark2bd.py doctor

# 2. 看看夸克里有什么
python quark2bd.py list
python quark2bd.py list "某剧集"

# 3. 先看计划（不传任何数据）
python quark2bd.py copy "某剧集" --to "影视/某剧集" --dry-run

# 4. 正式搬
python quark2bd.py copy "某剧集" --to "影视/某剧集" --task ju --big-ok
```

中途断了、报错了，重跑最后一条命令即可——已完成的文件会自动跳过。

## 命令

| 命令 | 作用 |
|---|---|
| `doctor` | 检查夸克 Cookie、bdpan CLI、登录态、磁盘空间 |
| `list [目录名\|fid]` | 列表夸克目录 |
| `copy <目录名> --to <子目录>` | 主命令，整目录/单文件搬运 |
| `share-copy <分享链接> [--pwd 码]` | 别人的分享 → 夸克转存 → 搬去百度 |
| `status [任务名]` | 看进度与失败项 |
| `retry <任务名>` | 清失败标记（之后重跑 copy） |
| `clean [--yes]` | 清本地暂存 |

常用参数：`--dry-run` 只出计划 / `--workers 2` 并发 / `--exists skip` 同名跳过 / `--limit N` 只跑前 N 个 / `--big-ok` 确认大文件。

## 设计要点

- **文件粒度断点续跑**：状态存 `~/.quark2bdpan/state/<任务名>.json`，每个文件记 done/failed。
- **流式暂存**：下一个传一个删一个，峰值占用 ≈ 并发数 × 单文件大小，不是总体积。
- **直链即时使用**：每个文件单独换链并立刻下载，避免批量预取导致直链在排队中过期。
- **Cookie 快照**：直链签名绑定取链时的 Cookie，下载请求必须用同一份快照，否则 403。
- **严格成功判定**：`bdpan --json` 失败也可能退出码 0，只认 `code == 0` 且 `data.saved_path` 非空。
- **远端去重**：按目录缓存远端清单，`--exists skip` 时先比对再决定要不要下载（省带宽）。

## 自测

```bash
python scripts/selftest.py
```

不联网、不需要真实账号，用假客户端跑通「规划 → 下载 → 上传 → 失败 → 续跑 → 同名跳过」与 bdpan JSON 解析契约。

## 依赖

- Python 3.8+（仅标准库，无需 pip 安装）
- 夸克 Cookie：本技能自带 `scripts/quark_qr_login.py` 扫码（推荐），或复用 `quark-drive` 技能的 `get_cookie.py`，或设 `QUARK_COOKIE` 环境变量
- 百度网盘：[baidu-drive Skill](https://github.com/baidu-netdisk/bdpan-storage) 的 `bdpan` CLI（3.8.9 实测可用）并完成登录授权
- 扫码登录额外需要：本机 Chrome/Edge + `websocket-client`（`pip install websocket-client`）

## 授权步骤

```bash
cd scripts

# 夸克：扫码，自动写 cookie.txt
python quark_qr_login.py --check      # 先看现有 Cookie 是否还有效
python quark_qr_login.py --timeout 900   # 失效则扫码（进程保持运行直到扫码完成）

# 百度：扫码授权（需先同意免责声明）
bdpan login --qrcode --accept-disclaimer

# 验证
python quark2bd.py doctor
```

## 安全提示

`scripts/cookie.txt` 含你的真实夸克登录凭据，**不要提交到任何公开仓库**。仓库内的 `.gitignore` 已排除它。
