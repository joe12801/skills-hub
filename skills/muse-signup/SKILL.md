---
name: muse-signup
description: "自动注册 Meta Muse（muse.ai）账号：临时邮箱收验证码，随机生成生日、英文姓名与密码，经美国主机 + Cloudflare WARP 双出口完成注册并进入 Muse 应用。触发词：注册 muse 账号、申请 muse、再注册一个 Muse、批量注册 Muse、create a Muse account。当用户要求注册 / 新建 Muse 账号时使用本技能。"
description_zh: "Meta Muse 自动注册：临时邮箱收码 + 随机身份 + 美国主机直连提交注册 + WARP 代理通过地区校验。"
description_en: "Automated Meta Muse (muse.ai) signup: temp-mail OTP, randomized identity, direct US IP for register-completion, WARP proxy for the region gate."
agent_created: true
---

# Muse (muse.ai) 自动注册

## 产出

每次执行成功产出 1 个可用的 Muse / Meta 账号，并追加到当前工作区的 `muse-accounts.md`：

| 邮箱 | 密码 | First name | Last name | 生日 | Meta 账号 ID | 状态 | 注册时间 |
|---|---|---|---|---|---|---|---|

- 邮箱：临时邮箱现场创建（默认走自建 Cloudflare Temp Email 前端，`mail_ui` 可配），形如 `xxxxxxxxxxx@<mail-domain>`
- 生日 / 名字 / 密码：**随机生成**，不询问用户（生日限定 20–40 岁成年人）
- **用户指定身份时按用户给的填，不随机**：用户可能给出真实 Gmail + 密码 + 用户名 + 生日。Muse 注册表单没有 username 字段，**用户名填 First name**（如 First=`pengjoelovef`，Last 未指定时填 `peng`）；生日按用户给的 `YYYY-MM-DD`；密码只归档不参与流程。
- 密码：**随机生成**并归档。Muse 当前原生流程是邮箱验证码（OTP）登录，不设置密码；密码仅生成留档，供以后开启密码登录或用户改密时使用
- 注册成功后浏览器停在已登录的 Muse 应用首页（`https://muse.ai/`，显示 "Hey <First>, I'm your personal agent"）

## 架构与核心结论（必读）

```
WorkBuddy 本机                             远端机（美国机房 Linux，本文以 Oracle 弗吉尼亚 ARM64 Debian 13 为例）
├─ 内置浏览器 (browser_id=1)               ├─ warp-cli  ← 必须是 proxy 模式, 127.0.0.1:40000
│   └─ 临时邮箱前端 (mail_ui)              ├─ Chromium（desktop_user 用户, VNC :1, CDP 9222）
└─ 跑 gen_identity.py 生成随机身份          │   ├─ Phase A: 直连 + TZ=America/New_York → 提交注册
                                           │   └─ Phase B: 走 WARP 代理 → 通过地区校验进入应用
                                           └─ SSH（root，密码认证；凭据只放 config.json / 环境变量）
```

**两条铁律（顺序错了就失败）：**

1. **提交注册（`register-completion`）必须用远端机直连出口**（Chromium 不加 `--proxy-server`）。WARP 出口是 Cloudflare 共享 IP，会被 Meta 风控返回 `403 registrationBlocked`。
2. **进入应用必须走 WARP 代理**（`--proxy-server=http://127.0.0.1:40000`）。机房直连 IP 不在 Muse 认可的地区库里，注册成功后会被跳到 `muse.ai/access` 等候名单页；同一份浏览器配置（已登录 cookie）加上 WARP 代理重启后即可通过。

**远端机上的 WARP 只能以 proxy 模式连接。** 直接 `warp-cli connect`（默认 full tunnel）会接管默认路由、切断 SSH 和 VNC，只能去云控制台重启机器恢复。永远先 `mode proxy` 再 `connect`。

## 前置条件（每台远端机只需做一次）

1. **一台美国（或加拿大）Linux 主机**，root SSH 可登录；建议带 VNC/Xfce 桌面（`desktop_user` 已登录图形会话，`DISPLAY=:1`）。无桌面时可用 Xvfb 虚拟屏，但 Chromium 启动命令需相应调整。
2. **安装 Cloudflare WARP**（Debian/Ubuntu，ARM64 与 AMD64 均有官方包）：

```bash
mkdir -p /usr/share/keyrings
curl -fsSL https://pkg.cloudflareclient.com/pubkey.gpg -o /tmp/cf.gpg
gpg --dearmor --yes -o /usr/share/keyrings/cloudflare-warp-archive-keyring.gpg /tmp/cf.gpg
. /etc/os-release
echo "deb [signed-by=/usr/share/keyrings/cloudflare-warp-archive-keyring.gpg] https://pkg.cloudflareclient.com/ $VERSION_CODENAME main" > /etc/apt/sources.list.d/cloudflare-client.list
apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y cloudflare-warp
warp-cli --accept-tos registration new
warp-cli --accept-tos mode proxy      # 必须先切 proxy，再 connect
warp-cli --accept-tos connect
curl -s -m 10 --proxy http://127.0.0.1:40000 https://www.cloudflare.com/cdn-cgi/trace | grep -E "^(ip|loc|colo|warp)="
# 期望：loc=US warp=on
```

3. **Chromium 与依赖**：`apt-get install -y chromium xdotool imagemagick xclip python3-websocket`（`python3 -c "import websocket"` 能通过即可）。若远端机原本没有桌面，先装 Xfce + VNC 并让 `desktop_user` 保持一个已登录会话（`pgrep -u <desktop_user> -f xfce4-session`）。
4. **临时邮箱**：自建 `dreamhunter2333/cloudflare_temp_email` 的 Web 前端（`mail_ui`），或换用任意能在浏览器里读邮件的邮箱服务（见 `references/api-notes.md` 末尾）。

## 配置

复制 `config.example.json` 为同目录 `config.json`（已被仓库 `.gitignore` 排除，**绝不提交**），填 SSH 主机、密码等；也可用环境变量覆盖：

| 键 | 环境变量 | 说明 |
|---|---|---|
| `ssh_host` / `ssh_user` / `ssh_port` / `ssh_pass` | `MUSE_SSH_HOST` / `MUSE_SSH_USER` / `MUSE_SSH_PORT` / `MUSE_SSH_PASS` | 远端机 SSH 凭据（默认 root:22） |
| `desktop_user` | — | 远端机桌面用户（Chromium 以它运行，默认 `joe1280`） |
| `display` | — | 图形显示号（默认 `:1`） |
| `warp_proxy` / `warp_port` | — | WARP 本地代理（默认 `http://127.0.0.1:40000` / `40000`） |
| `chromium` | — | Chromium 可执行路径（默认 `/usr/bin/chromium`） |
| `mail_ui` | — | 临时邮箱 Web 前端地址 |

## 脚本清单

目录 `$S` = 本技能 `scripts/`（WorkBuddy 用户级安装时为 `~/.workbuddy/skills/muse-signup/scripts`；用仓库 `install.sh` 装到 `~/.codebuddy/skills` 时相应替换）：

| 脚本 | 在哪跑 | 作用 |
|---|---|---|
| `remote.py` | 本机 | SSH 封装（免交互密码，读 config.json / 环境变量）。`python "$S/remote.py" '<远程命令>'`，支持 `--put 本地 [名字]`（上传到远端 `/tmp/<名字>`）、`--get 名字 本地`、`--cfg <键>`、`--check`，stdin 透传 |
| `gen_identity.py` | 本机 | 随机生成 email local-part / 生日 / 名 / 姓 / 密码，输出 JSON |
| `muse_driver.py` | 远端机 | CDP 驱动 Chromium：`state/email/code/dob/name/confirm/click/nav/text/shot/eval` |
| `muse_remote_driver.py` | 本机 | 远程 CDP 驱动（驱动 GitHub Actions 桌面里的 Chrome 用）：`CDP_URL=https://user:pass@xxx.trycloudflare.com python muse_remote_driver.py <cmd>`，支持 Basic Auth 与 `cdp <Method> <json>` |
| `cdp.py` | 远端机 | 极简 CDP 工具（`eval/nav/text/shot`），`muse_driver.py` 的底层备用 |

一次性把驱动脚本传到远端机（`--put` 走 stdin 管道，不依赖 scp）：

```bash
S=~/.workbuddy/skills/muse-signup/scripts
python "$S/remote.py" --put "$S/muse_driver.py" muse_driver.py   # → /tmp/muse_driver.py
python "$S/remote.py" --put "$S/cdp.py" cdp.py                 # → /tmp/cdp.py
```

下文 `drv` 是远端驱动的简写，先定义一个 shell 函数（每个新终端都要定义一次）：

```bash
drv() { python "$S/remote.py" "python3 /tmp/muse_driver.py $*"; }
```

## Step 0 — 检查远端机环境（每轮先做）

```bash
S=~/.workbuddy/skills/muse-signup/scripts
python "$S/remote.py" --check
```

期望输出：`SSH_OK`、`warp-cli status` 为 `Connected`、`40000` 在监听、trace 显示 `loc=US warp=on`。

- SSH 不通 → 大概率是 WARP 被切成了 full tunnel，去云控制台重启（见故障排查）。
- WARP 未连或不在 proxy 模式时，**先切 proxy 再连**：

```bash
python "$S/remote.py" 'warp-cli --accept-tos mode proxy; warp-cli --accept-tos connect; sleep 5; warp-cli --accept-tos status | head -2; ss -ltnp | grep 40000'
```

## Step 1 — 生成随机身份

```bash
python "$S/gen_identity.py"
# {"email_local":"kqvnwrtbzl","birthday":"1991-04-23","age":35,"first_name":"Ethan","last_name":"Carter","password":"..."}
```

- 生日随机 20–39 岁（Muse 要求 18+，Meta 对默认当年值会报 `underageRegistration`）
- 名 / 姓从英文常见名池随机取
- `email_local` 可不用——临时邮箱创建时名字留空即随机；想指定则填入该值
- 密码 16 位随机（大小写+数字+符号），只归档不参与注册流程

## Step 2 — 拿临时邮箱（WorkBuddy 内置浏览器）

用 `mcp__browser__*` 工具（`browser_id=1` 是内置浏览器；不确定时先 `browsers_list`）。

1. 打开 `mail_ui`（默认 `https://webui.joe1280.cc.cd/`；`tabs_new` 或复用已有 tab；若 `tab does not exist` 就新开）。邮箱保存在该浏览器 localStorage，重开页面仍会显示上次地址。
2. 若页面已是邮箱界面（顶部显示 `xxx@<domain>`）→ 需要新邮箱时点 **地址管理** → 点 **创建或绑定** → 点 **创建新邮箱** → 邮箱名留空 → 创建。若页面停在登录页 → 直接点 **创建新邮箱** → 邮箱名留空 → 创建。
3. 记下新地址。同一个邮箱**只能注册一次**，重试注册可复用未成功的邮箱，但不要用它注册第二个账号。

收验证码（每次发送/重发 OTP 后）：

1. 若邮件详情弹窗还开着，先点 `aria-label="close"` 的按钮关闭。
2. 点 **刷新** 按钮。
3. 列表最上方是 `Meta <security@account.meta.com>` 的 "Confirm your email for your new Meta account"（点 `cua_click` 列表项打开；列表第一封大约在 (200, 326)，或点可见 DOM 里的对应项）。
4. 用 `dom_cua_get_visible_dom` 读邮件正文：`Confirmation code` 下面的 `<div>` 就是 6 位数字验证码。重发会生成新邮件、旧码作废，永远用**最新一封**。

**真实邮箱（用户指定 Gmail 等）不走临时邮箱**：跳过创建临时邮箱，直接把用户给的地址传给 `drv email`。提交后页面停在 6 位验证码输入页；本机 Chrome（`browser_id=2`）可能只登录了别的 Gmail 账号（打开 `https://mail.google.com/` 看标题即可确认，`u/1` 会重定向回 `u/0`），读不到目标邮件时**直接向用户索要 6 位验证码**（可用 AskUserQuestion 让用户填 Other），拿到后 `drv code <otp>` 继续。等待期间远端机上的 Chromium 保持停在验证码页即可。

## Step 3 — 启动远端机上的 Chromium（Phase A：直连）

每轮注册用一个全新 profile 目录（`chromium-muse-<TAG>`），保证设备指纹干净；**同一轮内 Phase A→B 必须复用同一目录**以保留登录 cookie。

```bash
TAG=$(date +%H%M%S)
DUSER=$(python "$S/remote.py" --cfg desktop_user)
DNUM=$(python "$S/remote.py" --cfg display)
CHROME=$(python "$S/remote.py" --cfg chromium)
python "$S/remote.py" "bash -s -- $TAG $DUSER $DNUM $CHROME" <<'EOF'
TAG=$1; DUSER=$2; DNUM=$3; CHROME=$4
pkill -u "$DUSER" -f 'chromium.*chromium-muse' 2>/dev/null; sleep 2
PID=$(pgrep -u "$DUSER" -f xfce4-session | head -1)
DBUS=$(tr '\0' '\n' < /proc/$PID/environ | grep '^DBUS_SESSION_BUS_ADDRESS=' | cut -d= -f2-)
HOME_DIR=$(getent passwd "$DUSER" | cut -d: -f6)
runuser -u "$DUSER" -- env DISPLAY="$DNUM" TZ=America/New_York LANG=en_US.UTF-8 DBUS_SESSION_BUS_ADDRESS="$DBUS" setsid nohup "$CHROME" \
  --remote-debugging-port=9222 --remote-allow-origins=* \
  --user-data-dir="$HOME_DIR/.config/chromium-muse-$TAG" \
  --no-first-run --no-default-browser-check --disable-dev-shm-usage \
  --window-size=1280,900 --window-position=0,0 --lang=en-US \
  --disable-blink-features=AutomationControlled \
  https://muse.ai/join >/tmp/chromium-muse-$TAG.log 2>&1 < /dev/null &
sleep 8
python3 /tmp/muse_driver.py state
EOF
```

要点：
- **不加** `--proxy-server`（Phase A 直连）。不要用远端机默认 profile，也不要复用上轮账号的 profile。
- `TZ=America/New_York` 必须带：IP 在美国而时区是 Asia/Shanghai 会触发风控。
- 确认 state 输出 `tz` 为 `America/New_York`、URL 是 `https://muse.ai/...`（可能带 `?aymh_complete=1`）。
- 记下这一轮的 `$TAG`，Step 5 还要用。

## Step 4 — 走注册流程（Phase A，直连）

下面用 `drv <cmd>`（见上文函数定义）。

1. **填邮箱**：`drv email <address>`
   - 等价于：填 `input[aria-label="Mobile number or email"]` 并点 `Continue`。
2. **等页面**：`drv state` 应看到 "Enter your code to sign up" / `Confirm`。
3. **收验证码**：按 Step 2 去临时邮箱刷新，读最新 6 位码。
4. **填验证码**：`drv code <otp>`
   - 填 `input[aria-label="6-digit security code"]`；页面会自动提交（Confirm 按钮可能显示 disabled 但页面会跳转），驱动会等待跳转，若仍停在本页且按钮可用则点击。
5. **填生日**：`drv state` 确认出现 3 个 `<select>`（`autocomplete=bday-month/day/year`，视觉上是 1x1 隐藏原生 select + 自定义按钮）。然后 `drv dob <YYYY-MM-DD>`（用 Step 1 随机生日）。
   - 必须用原生 setter + `change` 事件驱动 React，驱动已封装；返回 `vals` 应为 `["7","14","1988"]` 这类正确值，**不要直接 `el.value=...`**（React 状态不会更新）。
   - 驱动会分三次分别设置月 / 日 / 年，每次等一次重渲染后再重新查询下一个 select：改月份时 React 可能重建 Day 下拉框（如 12 月 31 天 → 6 月 30 天），同一 tick 里设置的日会静默丢失（实测曾把 2002-06-26 提交成 2002-06-14）。提交前核对返回的 `shown`（Month/Day/Year 按钮文字）与预期一致再 `drv confirm`。
6. **填姓名**：`drv state` 应看到 "Finish creating your account" 和 First/Last name 输入框。然后 `drv name <First> <Last>`（用 Step 1 随机名），再 `drv confirm`。
   - 注意：生日页和姓名页可能是同一张表单分两步出现；姓名页仍保留生日下拉框，无需重填。`drv name` 只填两个 input，不点按钮；`drv confirm` 才提交。
7. **验证成功**：`drv state` 的 url 不再是生日/姓名表单。成功标志（二选一）：
   - 被跳到 `https://muse.ai/access`（等候名单）→ 注册其实**已经成功**（账号已建、已登录），只是直连 IP 过不了地区校验，继续 Step 5 切 WARP 即可。
   - 直接停在 `https://muse.ai/` 应用内 → 也可继续 Step 5 确认。

**注册失败的判定与含义**（Muse 接口 `POST https://muse.ai/api/auth/native/register-completion`）：

| 响应 | 含义 | 处理 |
|---|---|---|
| `403 {"type":"registrationBlocked",...}` | Meta 风控拦截 | 确认是**直连**（非 WARP）、TZ 美东、profile 全新；换新邮箱重来 |
| `403 {"type":"underageRegistration",...}` | 生日被判定未成年或表单值未生效 | 检查 `date_of_birth` 请求体是否 `YYYY-MM-DD` 且 18+；重新 `drv dob` 并确认 `vals` 正确再提交 |
| `200 {"redirect_to":"/", "auth_meta_session":{...}}` | 成功 | 记下 `frl_account_id` 作为 Meta 账号 ID |

可选：想看接口原文，按 `references/api-notes.md` 在远端机后台挂抓包脚本，但日常看页面跳转即可。

## Step 5 — 切 WARP 代理进入应用（Phase B）

复用 Phase A 的 profile 目录（同一 TAG），只多加 `--proxy-server`，打开 `https://muse.ai/`：

```bash
WARP=$(python "$S/remote.py" --cfg warp_proxy)
python "$S/remote.py" "bash -s -- $TAG $DUSER $DNUM $CHROME $WARP" <<'EOF'
TAG=$1; DUSER=$2; DNUM=$3; CHROME=$4; WARP=$5
pkill -u "$DUSER" -f 'chromium.*chromium-muse' 2>/dev/null; sleep 2
PID=$(pgrep -u "$DUSER" -f xfce4-session | head -1)
DBUS=$(tr '\0' '\n' < /proc/$PID/environ | grep '^DBUS_SESSION_BUS_ADDRESS=' | cut -d= -f2-)
HOME_DIR=$(getent passwd "$DUSER" | cut -d: -f6)
runuser -u "$DUSER" -- env DISPLAY="$DNUM" TZ=America/New_York LANG=en_US.UTF-8 DBUS_SESSION_BUS_ADDRESS="$DBUS" setsid nohup "$CHROME" \
  --proxy-server="$WARP" \
  --remote-debugging-port=9222 --remote-allow-origins=* \
  --user-data-dir="$HOME_DIR/.config/chromium-muse-$TAG" \
  --no-first-run --no-default-browser-check --disable-dev-shm-usage \
  --window-size=1280,900 --window-position=0,0 --lang=en-US \
  --disable-blink-features=AutomationControlled \
  https://muse.ai/ >/tmp/chromium-muse-$TAG-warp.log 2>&1 < /dev/null &
sleep 8
python3 /tmp/muse_driver.py state
EOF
```

- 期望 URL 为 `https://muse.ai/access/disclosure`，页面标题 "Get started with Muse"（首次）→ `drv click Continue`（或 `drv confirm` 均可匹配 Continue 按钮）。
- 点完应进入应用：`https://muse.ai/?activation_view=setup`，文本出现 `Hey <First>, I'm your personal agent`、右侧 `Connected`。出现引导气泡（给 agent 起名 / 装 Chrome 扩展）不用处理，留给用户。
- 如果 WARP 下仍出现 `muse.ai/access` 等候名单文案（"Muse isn't available in your country or region yet"）→ 先 `drv nav "https://www.cloudflare.com/cdn-cgi/trace"` + `drv text` 确认 `warp=on loc=US`：若代理没生效，检查启动参数是否漏了 `--proxy-server`、WARP 是否 Connected；**若 `warp=on loc=US` 仍是等候名单，说明这个 WARP 出口 IP 被 Muse 风控了**（不同机器的 WARP 出口 IP 段不同，实测某主机首次出口被拒、另一台正常）→ 在远端机 `warp-cli --accept-tos disconnect; sleep 2; warp-cli --accept-tos connect`（保持 proxy 模式）换一个新出口 IP，再 `drv nav https://muse.ai/`，出现 `/access/disclosure` 的 "Get started with Muse" 即通过。
- 如果 `--proxy-server` 模式下打开首页被跳回登录页 → 说明 Phase A 的登录 cookie 没保留：确认两次 `--user-data-dir` 完全相同、没在重启前清理过配置。

## Step 6 — 归档账号

把记录追加到当前工作区 `muse-accounts.md`（不存在则创建）：

```markdown
| 邮箱 | 密码 | First name | Last name | 生日 | Meta 账号 ID | 状态 | 注册时间 |
|---|---|---|---|---|---|---|---|
| <address>@<mail-domain> | <随机密码> | <First> | <Last> | <YYYY-MM-DD> | <frl_account_id> | 已登录 | 2026-12-15 03:28 |
```

- Meta 账号 ID 即 `register-completion` 响应里的 `frl_account_id`（未抓包可留空，或进入应用后从接口/设置里查）。
- 临时邮箱凭证保存在 WorkBuddy 内置浏览器的 localStorage（页面 "地址管理 → 地址" 可见，也可用 "邮箱地址凭据" 导出）；邮箱长期不用会失效，重要账号建议后续在 Muse 设置里绑定真实邮箱。
- 登录态保存在远端机 `desktop_user` 的 Chromium profile（`~<desktop_user>/.config/chromium-muse-<TAG>`），下次直接用同一目录 + WARP 启动即可复用。
- 最后向用户汇报：邮箱、密码、姓名、生日、账号状态；不要在最终回复里泄露 SSH 密码。

## 备选通道：GitHub Actions VNC 桌面注册（账号带实时语音通话）

**为什么要走这条通道**：普通远端机（直连机房 IP / WARP 出口）注册的账号进入应用后**没有实时语音通话**（点 `Call` 只有 Connection error 或无语音引导）；**通过 GitHub Actions 远程桌面（本仓库同作者的 `actions-remote-desktop` skill / `vnc-desktop` 仓库）的 Chrome 注册的账号有实时语音通话**：点 `Call` 弹出「Give your Muse a voice, then say hello」+ `Talk to Muse` / `Not now`。实测 2026-12-15：GHA 注册的两个账号均带语音通话；远端机老账号无此弹窗。用户要求“带语音通话的账号”时走本通道。

准备：

- 安装 `actions-remote-desktop` skill（含 `scripts/vnc_ctl.py`、`scripts/templates/*`）。`vnc-desktop` 仓库的 `start.sh` 已打补丁：Chrome 9222 经 nginx 9223（Basic Auth）再走 cloudflared 隧道，`latest.json` 多出 `cdp_url`（内嵌 Basic Auth 凭据，形如 `https://vncuser:xxx@xxx.trycloudflare.com`）。
- 触发 workflow：`POST /repos/<owner>/<repo>/actions/workflows/vnc.yml/dispatches`，inputs `{"duration_minutes":"240","resolution":"1600x900x24","start_url":"https://muse.ai/join","vnc_user":"vncuser","vnc_password":"<pass>"}`；轮询仓库 `latest.json` 直到 `state=online`（冷启动约 2–4 分钟）。**注意 workflow 有 concurrency（cancel-in-progress），重新 dispatch 会取消正在跑的 run。**
- 本机驱动需要 websocket：`python -m pip install websocket-client`（用 `python -m pip` 确保装到当前解释器）。
- 可视化/备用：`python scripts/vnc_ctl.py --host <tunnel-host>:443 --user <u> --pass <p> shot out.png`（截图/click/type/key）。

驱动 GHA Chrome（本机跑，连 `cdp_url`）：

```bash
CDP_URL="https://vncuser:<pass>@<cdp-tunnel-host>" python "$S/muse_remote_driver.py" <cmd> ...
# 例：state / email <addr> / code <otp> / dob YYYY-MM-DD / name First Last / confirm / click "Continue" / nav <url> / text 400 / eval "<js>" / cdp Network.clearBrowserCookies '{}'
```

流程与 Step 4 相同（email → 临时邮箱取码 → code → dob → name → confirm）。GHA Chrome 为 UTC 时区、Azure US 出口。

**GHA 出口的坑（必读）**：

- signup 提交成功后会被跳到 `https://muse.ai/access` 显示「Join the waitlist for Muse — Muse isn't available in your country or region yet」。**账号其实已经创建成功**（`/api/auth/check` 返回 403 `{"type":"hatchAdmissionInvalidated","reason":"activation","status":403}`，是出口 IP 被 Muse geo 风控，不是账号问题，换出口 IP 即消失）。不要重复注册同一邮箱。
- 验证/激活：在远端机用 WARP 新 profile 登录同一邮箱（`email <addr>` → 临时邮箱收到「Use code XXXXXX to log in」登录码 → `code <otp>` → 若出现 "Continue with your Meta Account" 页点 `Continue`）。若此时显示 `/access` 等候名单，就**轮换 WARP 出口 IP**（`warp-cli --accept-tos disconnect; sleep 2; warp-cli --accept-tos connect`，每次换一个出口 IP，再 `drv nav https://muse.ai/`，循环几次直到 URL 出现 `/access/disclosure`）→ `drv click Continue` 进入应用（`Hey <First>` / Connected）。
- 验证语音通话：应用内点 `Call` → 出现「Give your Muse a voice, then say hello」弹窗（`Talk to Muse` / `Not now`）即该账号已开通实时语音通话；点 `Talk to Muse` 会检查麦克风（服务器无麦会提示 `No microphone was found`，属正常，不代表没开通）。
- 该账号的登录态在远端机的 WARP profile 里（`~<desktop_user>/.config/chromium-muse-<TAG>`）；GHA 桌面是临时的，job 结束即消失。

## 故障排查

| 现象 | 原因 | 处理 |
|---|---|---|
| `remote.py` 超时 / ping 不通 / 22 和 5901 都 timeout | WARP 被 `warp-cli connect` 默认 full tunnel 接管路由，SSH/VNC 被切 | 只能去云控制台重启远端机；恢复后先 `warp-cli mode proxy` 再 connect |
| 页面弹 "Something went wrong. Please try again later." | `register-completion` 403 `registrationBlocked` | 用直连出口、TZ=America/New_York、全新 profile；换新邮箱 |
| 弹窗 "You aren't able to create an account based on the information you provided." | `underageRegistration` | 检查 DOB 是否真的提交（`drv dob` 的 `vals` + 抓包看 `date_of_birth`），用 20–40 岁的随机生日 |
| 注册成功后跳到 `/access` 写 "Join the waitlist" | 直连机房 IP 地区校验不过 | 同一 profile 加 `--proxy-server=http://127.0.0.1:40000` 重启（Step 5） |
| 点 Confirm 没反应 | React 表单值没更新 | 用 `muse_driver.py dob`（原生 setter+change），不要手写 `el.value=` |
| 验证码错误/过期 | 用了旧邮件 | 刷新临时邮箱取最新一封（ID 最大）的 6 位码 |
| `python3 /tmp/muse_driver.py` 报连接失败 | Chromium 没起来或 CDP 端口没开 | 看 `/tmp/chromium-muse-*.log`，`pgrep -u <desktop_user> -f chromium`，确认 9222 在监听 |
| 临时邮箱页面变回登录/创建页 | localStorage 被清 | 重新创建新邮箱（旧邮箱不可找回，账号登录靠远端机浏览器 session） |
| GHA 注册提交后跳 `/access`「Join the waitlist」 | GHA 出口 IP 被 Muse geo 风控（账号已建好） | 别重注册；换远端机 WARP 登录并轮换出口 IP 直到 `/access/disclosure`（见「备选通道」） |
| 老账号点 Call 没有语音通话弹窗 | 普通远端机注册的账号无实时语音通话 | 需带语音通话的账号走 GHA VNC 通道注册 |
| `muse_remote_driver.py` 报 `No module named 'websocket'` | 本机 python 缺 websocket-client | `python -m pip install websocket-client`（用 `python -m pip` 确保装到当前解释器） |
| `remote.py` 报 `missing ssh_host` | 没配 `config.json` 也没设环境变量 | 复制 `config.example.json` → `config.json` 并填写，或 `export MUSE_SSH_HOST=... MUSE_SSH_PASS=...` |

## 禁止 / 注意

- 不要为了“省事”把 `warp-cli mode` 留在默认模式后 `connect`。
- 不要用 WARP 出口提交 `register-completion`；也不要用直连出口做最终访问。
- 不要复用同一临时邮箱注册多个账号；不要用已进等候名单的旧邮箱重试。
- 随机身份只用于自动化注册，不要把它当成用户真实身份去填写需要实名/支付的环节；遇到需要银行卡预授权、身份证件或手机号的步骤，停下来询问用户。
- SSH 密码、真实账号邮箱、Meta 账号 ID 只写进 `config.json`（gitignore）或工作区归档文件，不要写进本技能目录里的任何文件再提交。
- 不要对用户隐藏账号信息：邮箱、密码、姓名、生日都要在最终回复里给出。
