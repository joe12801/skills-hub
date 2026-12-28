---
name: netease-mail-master-wzp
description: "纯 Python 复刻网易邮箱大师 App（com.netease.mobimail 7.19.1）的 WZP 协议客户端：账号密码登录拿 sid/cookie/host（wzpa:loginone），再走 serviceId=128 的邮件 RPC 收信——列文件夹、列邮件、取摘要、读 text/html 正文，以及 mbox:compose 两步发信、存草稿、定时发送、删除、移动邮件；另带多账号批量登录脚本（限速、错误分类、遇风控停止）。含 WZP 帧格式、key 201 握手与 RSA_PUBKEY_MD5、AES-128-CBC 固定 IV、流式 getMessageData 分块等协议细节。当用户要求「登录网易邮箱/126/163 看邮件」「不用 IMAP/SMTP 读网易邮件」「纯 Python 给网易邮箱发信」「批量登录多个网易邮箱账号」「抓不到包/不想开 App 读邮箱」「网易邮箱大师协议」时使用。"
license: MIT
description_zh: "网易邮箱大师 WZP 协议纯 Python 客户端：登录 126/163 邮箱、列文件夹与邮件、读正文、发信/草稿/定时、删除移动，支持多账号批量登录。"
description_en: "Pure-Python client for NetEase Mail Master's WZP protocol: password login, list folders/messages, read text/html bodies, send mail or save drafts, delete/move, plus paced multi-account batch login."
metadata:
  version: 1.0.0
  display_name: 网易邮箱大师 WZP 协议客户端（纯 Python 收发信）
  display_name_en: NetEase Mail Master WZP Client
  author: joe12801
  tags:
    - netease
    - 126
    - 163
    - mail
    - wzp
    - mobimail
    - 网易邮箱
    - 收信
    - 发信
    - 批量登录
---

# 网易邮箱大师 WZP 协议客户端

不依赖 IMAP/SMTP、不装 App、不用抓包：纯 Python（仅 `cryptography`）走网易邮箱大师自己的 WZP 二进制协议，完成 **登录 → 收信 → 读正文 → 发信 → 删信/移动**。协议细节、字段表与混淆类对照见 `references/protocol.md`。

脚本在 `{baseDir}/scripts/`：

| 文件 | 作用 |
|---|---|
| `ne_wzp_client.py` | 主客户端（登录、收信、读正文、发信、删除、移动） |
| `ne_batch_login.py` | 多账号批量登录（限速、重试、错误分类、遇风控停止） |
| `wzp.res` | 握手用的 RSA 公钥 keystore（App 资源文件，只有公钥） |

## 铁律

- **会话文件是登录态凭据**：`$NE_WZP_HOME/sessions/ne_session_<账号>.json` 里的 `sid / cookie / auth_token / coremail_token` 等等价于已登录，只留在本机（默认 `~/.ne_wzp`），不要提交到仓库、贴到聊天或发给他人。
- **发信、删除、移动是不可撤销的真实操作**：`send` 会真的把邮件发给收件人，`delete` 会把邮件移入已删除（`move --fid 4` 同理）。用户没明确要求时只读不写；测试发信请发给自己的账号，测完用 `delete` 清理。
- **只用于本人账号或已获授权的账号**，不要拿批量登录去登录他人或买卖来的账号。
- **批量登录必须限速**：脚本默认每个账号间隔 `--delay 4` + `0~2s` 抖动；命中风控（`risk`）默认停止后续登录（`--stop-on-risk`），不要用 `--no-stop-on-risk` 硬冲。
- **重复登录会触发「新设备登录提醒」邮件**：每登录一次网易就会给该邮箱发安全提醒，这是正常现象，但没必要不要反复 `login`（已有 `sid` 的会话可直接用）。
- **新设备要先注册再登录**：会话里没有 `masterfp/sdid` 时，`login` 会自动先调 `wzpmmc:appinit`（svc=152, `master@master.com`）用当前 `device_id` 换回 `masterfp` + `sdid` 并落盘；**未注册的新 `device_id` 直接 `loginone` 会被风控**（返回 `cause=OM_RETURN_RISK` + `bizVerifyInfo`）。`device_id` 在会话缺失时随机生成 uuid4，同一账号后续请求复用同一个值。

## 快速开始

依赖只有 `cryptography`：

```bash
python -m pip install cryptography
```

数据目录默认 `~/.ne_wzp`（会话在 `sessions/`，报告在 `out/`），可用环境变量 `NE_WZP_HOME` 改到别处。

```bash
# 1) 登录（--account 是顶层参数；密码也可用环境变量 NE_PASSWORD 或交互输入）
#    会话里没有 masterfp/sdid 时会自动先做一次 wzpmmc:appinit 设备登记
python {baseDir}/scripts/ne_wzp_client.py --account you@126.com login --password 'your-password'

# 2) 列文件夹（1 收件箱 2 草稿 3 已发送 4 已删除 5 垃圾 6 病毒 7 广告 18 订阅）
python {baseDir}/scripts/ne_wzp_client.py --account you@126.com folders

# 3) 列收件箱邮件（* = 未读，📎 = 带附件）
python {baseDir}/scripts/ne_wzp_client.py --account you@126.com list --fid 1 --limit 20

# 4) 读最新一封正文（text/html 两个 part 都会拉下来）
python {baseDir}/scripts/ne_wzp_client.py --account you@126.com read --mid last --print-text

# 5) 读指定邮件并存成文件
python {baseDir}/scripts/ne_wzp_client.py --account you@126.com read \
    --mid '424:xtbBqBkDe2sNexkDcAAA3+' --save out/mail --print-text
```

`--account` 可省略一次：设了环境变量 `NE_ACCOUNT` 就用它。

## 命令一览

| 子命令 | 对应 WZP RPC | 说明 |
|---|---|---|
| `probe` | locate + 握手 | 只测连通性与握手（`rc=100` 为成功），不需要账号 |
| `register` | `wzpmmc:appinit`（svc=152） | 用当前 `device_id` 申请 `masterfp` + `sdid` 并写入会话；`login` 在缺这两个字段时会自动调用 |
| `login` | `wzpa:loginone`（svc=4） | 密码 `md5` 小写 hex 提交，成功后写会话文件；`--masterfp/--masterdi/--sdid` 可手工指定 |
| `folders` | `mbox:getAllFolders` | 列出文件夹及 flags |
| `list` | `wzp:listMessages` + `wzp:getMessageInfos` | `--fid 1` 收件箱 / `3` 已发送 / `2` 草稿 / `flaged` 星标；`--limit`、`--sent-date` 翻页、`--json` 打完整摘要 |
| `read` | `wzpm:asyncReadMessage` + `wzpm:getMessageData` | `--mid last` 或具体 mid；`--save 前缀` 生成 `.txt`/`.html`；`--print-text` 打印纯文本 |
| `send` | `mbox:compose`（两步） | `--to/--cc/--bcc/--subject/--body/--body-file`；`--plain` 纯文本（`isHtml=false`），默认 HTML 且自动把无标签文本转义包 `<div>`；`--action deliver\|save\|schedule`；`--schedule-date` epoch 毫秒；`--json` |
| `delete` | `mbox:deleteMessages` | `--mid` 可重复；删除/清理测试邮件 |
| `move` | `mbox:updateMessageInfos` | `--mid ... --fid 4` 移动到已删除（或其他文件夹 id） |

常用组合：

```bash
# 发一封纯文本邮件
python {baseDir}/scripts/ne_wzp_client.py --account you@126.com send \
    --to someone@example.com --cc x@y.com --subject 'hi' --body 'hello' --plain --json

# 存草稿（进草稿箱 fid=2）
python {baseDir}/scripts/ne_wzp_client.py --account you@126.com send \
    --action save --to a@b.com --subject 'draft' --body '...'

# 定时发送（epoch 毫秒）
python {baseDir}/scripts/ne_wzp_client.py --account you@126.com send \
    --action schedule --schedule-date 1800000000000 --to a@b.com --subject s --body b

# 删除 / 移动
python {baseDir}/scripts/ne_wzp_client.py --account you@126.com delete --mid '424:xxx' --mid '424:yyy'
python {baseDir}/scripts/ne_wzp_client.py --account you@126.com move --mid '424:xxx' --fid 4
```

Python 里直接调用：

```python
import sys; sys.path.insert(0, "<skills>/netease-mail-master-wzp/scripts")
import ne_wzp_client as c

sess, path = c.load_session("you@126.com")      # 读 ~/.ne_wzp/sessions/ne_session_you@126.com.json
cli = c.WzpMailClient(sess)                     # 业务请求统一 svc=128
ids = cli.list_messages(fid=1, limit=20)
infos = cli.get_message_infos(ids)
info, parts = cli.fetch_mail(ids[0])            # parts: {"text": b"...", "html": b"..."}
res = cli.send_mail(["a@b.com"], "subject", "body", html=False)
cli.delete_messages([ids[0]])
cli.close()
```

## 多账号批量登录

`ne_batch_login.py` 复用 `wzp_login()`，逐个账号登录并把会话落盘。

账号文件默认 `$NE_WZP_HOME/accounts.txt`，每行一个账号：`account password`（也支持 `account----password`、`account,password`、`account|password`、TAB 分隔；`#` 注释）。

```bash
python {baseDir}/scripts/ne_batch_login.py --dry-run                 # 只看将要登录的账号
python {baseDir}/scripts/ne_batch_login.py                           # 按默认账号文件登录
python {baseDir}/scripts/ne_batch_login.py -f my.txt --delay 6 --jitter 3 --stats --unread
python {baseDir}/scripts/ne_batch_login.py --accounts a@126.com,b@126.com --password '***'
```

行为要点：

- 账号之间默认 `--delay 4` 秒 + `0~2` 秒随机抖动（`--jitter 2`）；
- 网络类错误（timeout / locate / 握手）自动重试 `--retries 2` 次，间隔 `--retry-delay 5` 秒；
- 错误分类：`risk`（风控/需验证码）、`auth`（密码错误）、`net`、`other`；
- 命中 `risk` 默认停止后续登录（`--stop-on-risk`），`--stop-on-fail` 任何失败即停，`--no-stop-on-risk` 可关闭；
- `--skip-existing` 跳过已有 `sid` 的会话；`--stats` 登录后统计收件箱数，`--unread` 额外统计未读数；
- 报告写到 `$NE_WZP_HOME/out/batch_login_<时间>.json`；退出码：0 全成功、1 有失败、2 因风控提前停止。

所有账号默认共用已有会话里的那套设备字段（`device_id/masterfp/masterdi/sdid`）；一个会话都没有时，每个账号首次登录会自动 `wzpmmc:appinit` 登记自己的 `device_id`（拿到 `masterfp`/`sdid` 后落盘）。

## 结果判读与排障

| 现象 | 含义 | 处理 |
|---|---|---|
| `LOGIN OK` + `sid/host/cookie` | 登录成功 | 会话已写入 `sessions/`，后续命令直接跑 |
| `cause=OM_RETURN_RISK` + `bizVerifyInfo` | 风控：新设备未登记或登录过频 | 确认会话已有 `masterfp/sdid`（`register` 会自动做）；仍命中就等一段时间/换网络，别连续重试 |
| `loginone failed: code=... msg=...` | 账号/密码/风控问题 | 看原始 `raw`；`risk`/验证码类提示说明触发风控，停手换时间/换网络，不要硬重试 |
| 握手 `rc=495` | 公钥版本不对 | 必须用 `wzp.res` 里的 key **201** + `RSA_PUBKEY_MD5` + `TRACE_ID` |
| 握手 `rc=496` | 服务端公钥已轮换 | 脚本会自动用旧公钥恢复新公钥重发；仍失败说明协议变了 |
| `connection closed by peer` | 用错了 serviceId | 登录走 svc=4，**邮件业务全部走 svc=128**（152 返回 rc=500） |
| `TimeoutError`（读 `getMessageData` 时） | 单帧已收完但还在等下一帧 | 响应不带 `CHUNKED` 即结束，脚本已处理 |
| `locate failed` / 连接超时 | 8080 定位服务或 443 网关不通 | 检查网络/代理；脚本内置多个 locate 入口轮询 |
| `会话缺少 sid` | 还没登录或 `NE_WZP_HOME` 指到了别的目录 | 先 `login`，确认两次命令用同一个 `NE_WZP_HOME` |
| 列表里 `*` 很多但看不到正文 | `read` 需要 mid | 用 `list` 输出里的 `mid`（形如 `424:xtbBq...`） |

实测记录：发信（`deliver`）返回 `code=S_OK` 与 `savedSent=<msid>:<mid>`，几秒后收件箱出现未读新邮件、已发送也有记录，`read` 读回正文与发送内容一致；`--action save` 进草稿箱；`delete` 后各文件夹恢复原状。

## 边界

- 只实现了**纯文本 / HTML 发信**；附件上传（`upload:prepare` + `k/p/g/g/y` 的 `check`/`upload` 分步）与附件下载未实现，带附件的邮件正文仍可正常读取（`attachments` 列表里有 part 元数据）。
- 不支持 IMAP/POP/SMTP 那些账号；只走邮箱大师的 `wzpa:loginone` 账号密码登录，遇到服务端强制二次验证/风控时会登录失败。
- 协议对应 `com.netease.mobimail` 7.19.1 (versionCode 398)；App 升级后服务端可能调整字段，排障时对照 `references/protocol.md` 的混淆类重新反汇编。
