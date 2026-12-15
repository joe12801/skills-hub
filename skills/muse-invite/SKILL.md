---
name: muse-invite
description: "Muse（muse.ai）邀请码兑换：用另一个已登录的 Muse 账号兑换邀请码，并校验双方到账（uses_left 减 1、has_redeemed_invite_code 变 true）。触发词：兑换 muse 邀请码、用这个账号兑邀请码、看看邀请码能不能兑换、查一下 muse 邀请码、muse invite code、redeem invite code。当用户要求用某个 Muse 账号兑换 / 查询 / 测试邀请码时使用。"
description_zh: "Muse 邀请码兑换：切账号 profile → 查码 → 调 /api/hatch/invite-code/redeem → 校验双方状态。"
description_en: "Redeem a Muse (muse.ai) invite code with another logged-in account: switch Chromium profiles behind WARP, read the code, call the redeem API, verify both sides."
agent_created: true
---

# Muse 邀请码兑换（muse-invite）

## 产出

把「邀请方账号的邀请码」用「被邀请方账号」兑换成功（或明确失败原因），并校验双方状态：

- 被邀请方 `has_redeemed_invite_code` 由 `false` → `true`
- 邀请方邀请页 `uses_left` 减 1（`use_count` +1，`max_uses` 30）
- 按页面说明：**兑换成功后双方各得 1 billion Muse tokens**；被邀请方须在加入后 48 小时内兑换

结果归档到当前工作区 `muse-accounts.md`（在该账号行下补一条引用块），并在 `.workbuddy/memory/<今天>.md` 记一行。

## 关键事实（必读）

| 项 | 值 |
|---|---|
| 查当前账号邀请状态 | `GET /api/hatch/invite`（same-origin，带 cookie） |
| 兑换接口 | `POST /api/hatch/invite-code/redeem`，body `{"code":"<CODE>","supportsRedemptionStatus":true}` |
| 成功响应 | `200 {"success":true,"redemptionStatus":"redeemed","waitlistStatus":"admitted"}` |
| 邀请码形态 | 6 位大写字母数字（如 `ABCD12`），账号级，最多 30 次（`max_uses:30`） |
| 每个账号 | 只能兑换一次（`has_redeemed_invite_code` 变 true 后不能再兑） |
| 邀请码来源 | 邀请方 `/api/hatch/invite` 的 `code` 字段；`invite_state` 为 `ELIGIBLE` 才有码，否则 `code:null` |
| 时限 | 被邀请方须在加入后 48 小时内兑换，否则 `window_expired` |

`/api/hatch/invite` 返回示例（邀请方）：

```json
{"invite_state":"ELIGIBLE","code":"ABCD12","has_redeemed_invite_code":true,
 "use_count":1,"max_uses":30,
 "subtitle":"Invite a friend and you'll both get 1 billion Muse tokens when they redeem your code in Settings within 48 hours of joining. 29 uses left."}
```

`uses_left` 从 `subtitle` 的 "N uses left" 正则取；也可以直接用 `max_uses - use_count` 核对。

兑换失败时的 `reason`（前端文案映射）：

| reason | 含义 |
|---|---|
| `already_redeemed` | 当前账号已经兑过邀请码（"You've already redeemed an invite code."） |
| `invalid` | 码不存在 / 格式不对 |
| `used_up` | 这个码 30 次用完了 |
| `window_expired` | 当前账号的兑换窗口已过（加入超 48 小时） |
| `revoked` | 码已作废 |
| `rate_limited` | 尝试太频繁，等一会儿再试 |
| `network` / `unavailable` / `unknown` | 服务端异常，重试 |

## 架构

```
WorkBuddy 本机                                 远端机（美国主机，见 config.json）
├─ 跑 python "$S/remote.py" '<远程命令>' ────►  ├─ warp-cli proxy 127.0.0.1:40000（必须 proxy 模式）
└─ 读 muse-accounts.md 找 profile tag           ├─ Chromium (desktop_user, DISPLAY=:1, CDP 9222)
                                                │   └─ --proxy-server=http://127.0.0.1:40000
                                                │      --user-data-dir=~/.config/chromium-muse-<TAG>
                                                └─ /tmp/muse_driver.py、/tmp/muse_invite.py、/tmp/muse_profile.sh
```

- 每个 Muse 账号一个 Chromium profile：`chromium-muse-<TAG>`，**登录态保存在 profile 里**。TAG 见 `muse-accounts.md` 的 profile tag 列（如 `g8t`、`12805`）。
- **同一时间只能跑一个 Chromium**（都占 CDP 9222）：切换账号 = 杀进程 → 用目标 TAG 重启 → 打开 `https://muse.ai/`。
- 所有请求都要在 `https://muse.ai/` 页面的 JS 上下文里 `fetch`（same-origin，自动带 cookie），不要在外部 curl。
- 远端机的 WARP 必须处于 proxy 模式（`warp-cli --accept-tos status` 看 Mode: proxy，且 `ss -ltnp | grep 40000` 有监听）；切 full tunnel 会断 SSH/VNC，只能去云控制台重启。

## 配置（与 muse-signup 同一套）

`config.json`（技能根目录，已被仓库 `.gitignore` 排除）或环境变量 `MUSE_SSH_HOST` / `MUSE_SSH_USER` / `MUSE_SSH_PORT` / `MUSE_SSH_PASS`；其它键见 `config.example.json`：`desktop_user`、`display`、`warp_proxy`、`warp_port`、`chromium`。

## 脚本清单

目录 `$S` = 本技能 `scripts/`（WorkBuddy 用户级安装时为 `~/.workbuddy/skills/muse-invite/scripts`）：

| 脚本 | 在哪跑 | 作用 |
|---|---|---|
| `remote.py` | 本机 | SSH 封装（读 config.json / 环境变量）。`python "$S/remote.py" '<远程命令>'`，`--put 本地 [名字]`、`--get 名字 本地`、`--cfg <键>`、`--check` |
| `muse_profile.sh` | 远端机 | 重启 Chromium 到指定 profile：`sh /tmp/muse_profile.sh <TAG> [url]`（走 WARP，TZ 美东，最后打印 `muse_driver.py state`） |
| `muse_invite.py` | 远端机 | `status` / `code` / `redeem <CODE>`；连 CDP 9222 在页面里 fetch 邀请接口 |
| `muse_driver.py`（来自 muse-signup 技能） | 远端机 | 通用 CDP 驱动：`state/email/code/click/nav/text/eval`（仅登录时需要） |

一次性上传到远端机（换机器/清 /tmp 后要重传）：

```bash
S=~/.workbuddy/skills/muse-invite/scripts
SIGNUP=~/.workbuddy/skills/muse-signup/scripts
python "$S/remote.py" --put "$S/muse_invite.py" muse_invite.py
python "$S/remote.py" --put "$S/muse_profile.sh" muse_profile.sh
python "$S/remote.py" --put "$SIGNUP/muse_driver.py" muse_driver.py
```

下文 `rsh` 是远程命令简写：`rsh() { python "$S/remote.py" "$@"; }`。

## Step 0 — 环境检查

```bash
S=~/.workbuddy/skills/muse-invite/scripts
python "$S/remote.py" --check
rsh 'ls -la /tmp/muse_invite.py /tmp/muse_driver.py /tmp/muse_profile.sh 2>&1'
```

期望：`SSH_OK`、`warp-cli status` 为 `Connected`、`40000` 在监听、trace 显示 `loc=US warp=on`。

- SSH 不通 → WARP 被切 full tunnel，去云控制台重启远端机。
- WARP 未连或不在 proxy 模式：`rsh 'warp-cli --accept-tos mode proxy; warp-cli --accept-tos connect'`

## Step 1 — 确定两个账号和 profile tag

读工作区 `muse-accounts.md`，找：

- **邀请方**：有邀请码的账号（`invite_state=ELIGIBLE`，`code` 非空）→ 记下它的 profile tag
- **被邀请方**：还没兑过码的账号（`has_redeemed_invite_code=false`）→ 记下它的 profile tag

> 不确定哪个账号有码/没兑过，直接按 Step 2–3 逐一切换查 `status`。

## Step 2 — 切到邀请方，读邀请码

```bash
DUSER=$(python "$S/remote.py" --cfg desktop_user)
DNUM=$(python "$S/remote.py" --cfg display)
CHROME=$(python "$S/remote.py" --cfg chromium)
WARP=$(python "$S/remote.py" --cfg warp_proxy)
rsh "DUSER=$DUSER DNUM=$DNUM CHROME=$CHROME WARP=$WARP sh /tmp/muse_profile.sh <邀请方TAG>"
rsh 'python3 /tmp/muse_invite.py status'
```

期望 `auth.ok:true`、`invite.code` 非空（例：`ABCD12`）。`code` 为 null 说明该账号不是 `ELIGIBLE`（没资格发码）。

- 若 `auth.ok:false` / `viewer_id` 为空 → 该 profile 登录态失效，跳到「附录：profile 未登录时重新登录」。
- 记下 `code` 和 `uses_left`（例：29），后面验证用。

## Step 3 — 切到被邀请方，确认可兑

```bash
rsh "DUSER=$DUSER DNUM=$DNUM CHROME=$CHROME WARP=$WARP sh /tmp/muse_profile.sh <被邀请方TAG>"
rsh 'python3 /tmp/muse_invite.py status'
```

检查 `auth.ok:true` 且 `invite.has_redeemed_invite_code:false`。若已是 `true` → 这个账号已经兑过码（`already_redeemed`），换一个没兑过的账号。

## Step 4 — 兑换

```bash
rsh 'python3 /tmp/muse_invite.py redeem ABCD12'
```

脚本会先打 `redeem: <HTTP状态> <响应体>`，再自动打一次 `after: {status JSON}`：

- 成功：`redeem: 200 {"success":true,"redemptionStatus":"redeemed","waitlistStatus":"admitted"}`
- 失败：`redeem: 4xx {"success":false,"reason":"..."}`，按上面 reason 表处理

## Step 5 — 校验双方

1. 被邀请方（当前 profile）：`rsh 'python3 /tmp/muse_invite.py status'` → `invite.has_redeemed_invite_code:true`
2. 切回邀请方：`rsh "DUSER=$DUSER DNUM=$DNUM CHROME=$CHROME WARP=$WARP sh /tmp/muse_profile.sh <邀请方TAG>"` → `rsh 'python3 /tmp/muse_invite.py status'` → `uses_left` 比 Step 2 少 1（`use_count` +1）
3. 切回用户常用的账号 profile 再结束，避免把远端机留在陌生账号上

## Step 6 — 归档

在 `muse-accounts.md` 对应账号行下补引用块（示例）：

```markdown
> 【邀请码兑换 2026-12-15 08:05】用 #20（被邀请方）兑换了 #17 的邀请码 `ABCD12`：`POST /api/hatch/invite-code/redeem` 返回 `{"success":true,"redemptionStatus":"redeemed","waitlistStatus":"admitted"}`；#20 的 `has_redeemed_invite_code` 由 false 变 true；#17 的邀请页从「30 uses left」变「29 uses left」。双方各得 10 亿 Muse tokens。
```

并在 `.workbuddy/memory/<YYYY-MM-DD>.md` 追加一行：邀请方账号/viewer、码、被邀请方账号/viewer、接口返回、uses_left 变化。

## 附录：profile 未登录时重新登录

profile 里 cookie 过期或换了新账号时，走邮箱验证码登录（与 `muse-signup` 的 Step 4 相同驱动）：

```bash
rsh 'python3 /tmp/muse_driver.py state'                 # 确认在 muse.ai 登录页
rsh 'python3 /tmp/muse_driver.py email <邮箱>'
# 去临时邮箱 / Gmail 取 6 位登录码
rsh 'python3 /tmp/muse_driver.py code <6位码>'
rsh 'python3 /tmp/muse_driver.py state'
```

- 出现「Continue with your Meta Account」→ `rsh 'python3 /tmp/muse_driver.py click "Continue"'`
- 跳到 `/access` 等候名单 → 在远端机轮换 WARP 出口 IP（`warp-cli --accept-tos disconnect; sleep 2; warp-cli --accept-tos connect`）后 `rsh 'python3 /tmp/muse_driver.py nav https://muse.ai/'`，直到 URL 是 `/access/disclosure` → `rsh 'python3 /tmp/muse_driver.py click "Continue"'`
- 进入应用（页面出现 `Hey <First>`、`Chats/Call/Invite` 按钮）后再跑 `rsh 'python3 /tmp/muse_invite.py status'`

## 故障排查

| 现象 | 原因 | 处理 |
|---|---|---|
| `muse_invite.py` 报 `no page target on port 9222` | Chromium 没起来 / 没带 `--remote-debugging-port=9222` | 重跑 `muse_profile.sh <TAG>`；看 `/tmp/chromium-muse-<TAG>.log` |
| `auth.ok:false` 或 `viewer_id:null` | 该 profile 没登录 / cookie 失效 | 见「附录：profile 未登录时重新登录」 |
| `invite.code:null` | 该账号 `invite_state` 不是 `ELIGIBLE`（没资格发码） | 换有码的账号当邀请方 |
| `reason:"already_redeemed"` | 被邀请方已经兑过码 | 换一个 `has_redeemed_invite_code:false` 的账号 |
| `reason:"window_expired"` | 被邀请方加入已超 48 小时 | 换新注册的账号 |
| `reason:"used_up"` / `"revoked"` | 码用完了 / 作废 | 换一个码 |
| `reason:"rate_limited"` | 短时间兑换太频繁 | 等几分钟再试 |
| SSH 超时、40000 没监听 | WARP 不在 proxy 模式 / 掉线 | 云控制台重启远端机，先 `warp-cli mode proxy` 再 connect |
| `remote.py` 报 `missing ssh_host` | 没配 `config.json` 也没设环境变量 | 复制 `config.example.json` → `config.json` 并填写 |

## 注意

- 一个账号只能兑一次邀请码；同一个码最多 30 次。
- 不要用「邀请方自己的账号」去兑自己的码。
- 兑换走远端机的 WARP（US 出口）+ 已登录 profile，不需要额外抓包工具；`supportsRedemptionStatus:true` 是前端同款参数，别漏。
- 不要把账号密码/cookie 写进公开文件；`muse-accounts.md` 留在工作区即可。
