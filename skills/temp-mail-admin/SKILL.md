---
name: temp-mail-admin
description: "只用 admin 密码（x-admin-auth）走管理接口管理临时邮箱并读验证码：获取邮箱（新建/查询/复用地址）→ 读邮件 → 自动提取验证码，不需要也不保存每封邮箱的 jwt，无状态、跨会话跨机器都可用。当用户说「用 admin 拿个邮箱」「获取邮箱」「admin 读一下验证码」「读验证」「查一下邮箱有没有收到信」「重新拿个临时邮箱」「这个邮箱的验证码是多少」「管理后台看邮箱」或需要读任意历史邮箱的信件时使用本技能。"
description_zh: "临时邮箱 admin 版：一把 admin 密码完成「获取邮箱 + 读任意邮箱邮件 + 提取验证码」，零 jwt 状态管理，全程 HTTP 接口，无第三方依赖。"
description_en: "Admin-auth disposable temp-mail toolkit: create/search mailboxes and read any mailbox's mail + extract OTP codes with a single x-admin-auth password (no per-address JWT, stateless, stdlib-only HTTP)."
agent_created: true
---

# 临时邮箱 admin 版 — 获取邮箱 + 读验证码

只凭**一个 admin 密码**（请求头 `x-admin-auth`）完成「获取邮箱 → 读信 → 拿到验证码」：
不管邮箱是谁建的、jwt 还在不在、隔了几天，都能直接读。**全程 HTTP 接口**，不开浏览器。

```
WorkBuddy 本机 ──HTTPS──> xapi.joe1280.cc.cd (Cloudflare Worker + D1)
   x-admin-auth: <admin>   ├─ GET  /admin/address?limit&offset&query  → 列/搜邮箱
                           ├─ POST /admin/new_address {name, domain}  → 新建邮箱
                           └─ GET  /admin/mails?address&limit&offset  → 读任意邮箱邮件
```

## 核心结论（先读这段）

| 事实 | 说明 |
|---|---|
| **一个密码通吃** | 所有请求只带 `x-admin-auth: <admin 密码>`，不依赖、不保存任何邮箱的 jwt。 |
| **jwt 丢失也能读** | 这正是 admin 通道的意义：`temp-mail-otp` 丢了 jwt 要回落到 admin；本技能干脆全程 admin。 |
| **与 temp-mail-otp 的分工** | `temp-mail-otp`：JWT 优先 + admin 兜底（带台账/jwt）；`temp-mail-admin`：纯 admin、无凭证状态，**更适合批量/跨会话/事后查旧邮箱**。 |
| **admin 新建必须给 name** | `POST /admin/new_address` 不接受空 name（`400 Required field is missing`）——随机前缀由脚本自己生成（12 位 `[a-z0-9]`）。 |
| **接口域名≠网页域名** | 网页 `webui.joe1280.cc.cd`，接口 `xapi.joe1280.cc.cd`；请求 webui 的 `/api/*` 只会拿到 HTML。 |
| **limit / offset 必须显式传** | `limit` 1..100，`offset` ≥0 且不可省略（缺了 400 `Invalid offset`）。 |
| **列表按 `id` 倒序** | 最新邮件在最前；重发验证码会作废旧码，**永远取 id 最大的那封**。 |
| **验证码按字符串处理** | `004271` / `023267` 这类前导零验证码一旦转 int 就废了；脚本输出的一直是字符串。 |
| **验证码要按关键词锚定** | 直接正则抓 6 位数字会误中 `#141823`（CSS 颜色）、`CA 94025`（邮编）、年份。脚本内置三级打分提取。 |

## 快速开始

```bash
S=~/.workbuddy/skills/temp-mail-admin/scripts
P="python $S/tempmail_admin.py"      # Windows 是 python，Linux/macOS 可能是 python3
```

第一次先自检（本地配置 + 服务端能力 + admin 密码是否有效）：

```bash
$P settings
# admin_auth : set
# version    = v1.6.0
# admin auth OK — addresses on server: 3271
```

三段式：获取邮箱 → 等验证码：

```bash
$P new --note "给 XXX 注册用"        # 1. 获取邮箱（admin 新建，随机 12 位前缀）
# address     : 2iie396vbn03@joe1280.cc.cd
# address_id  : 3272

# ... 把地址填进目标站点，点「发送验证码」 ...

$P code --wait 120 --json            # 2. 读验证，拿到即返回
# {"address": "...", "code": "748874", "mail_id": 9512, "from": "...", "subject": "...", "auth": "admin"}
```

## 命令

| 命令 | 作用 | 关键参数 |
|---|---|---|
| `settings` | 看本地配置 + 服务端能力 + admin 鉴权自检 | — |
| `new` | 通过 admin 新建邮箱（随机或指定前缀），记入本地台账 | `--name` 指定前缀、`--domain`、`--label`、`--note`、`--json` |
| `addresses` | 通过 admin 列出 / 搜索服务器上的邮箱 | `--query` 名称子串、`--limit`(1..100)、`--offset`、`--sort-by`、`--sort-order`、`--json` |
| `inbox` | 列某邮箱的邮件（id 倒序） | `--limit`、`--from`、`--subject`、`--keyword`、`--since`、`--preview` |
| `code` | **读验证：提取验证码**（核心；`--wait` 时轮询） | `--wait` 秒、`--interval`、`--scan` 扫几封、`--since` 只看新邮件、`--pagesize`、`--all`、`--json`、`--verbose` |
| `show` | 打印单封邮件全文 | 邮件 id、`[address]`、`--full`、`--chars` |

`inbox` / `code` / `show` 的 `target` 可以是：**完整地址**、**本地标签**、**邮箱前缀（local-part）**；
不传 = 用本地台账里最近新建的那个。前缀不在台账时会自动查 `/admin/address?query=` 匹配。

## 推荐用法

**1. 注册流程的标准三段式**

```bash
$P new --note "<站点名>"              # 1. 获取邮箱
# ... 在目标站点填地址、点发送验证码 ...
$P code --wait 120 --json             # 2. 读验证，拿到验证码
```

**2. 复用旧邮箱 / 读历史邮箱（没有 jwt 也行）**

```bash
$P addresses --query meta              # 搜名字里带 meta 的邮箱
$P addresses --limit 20                # 最近 20 个
$P code 1rj3cp2yaxu --wait 90          # 直接拿前缀当 target
$P code oldname@joe1280.cc.cd          # 或完整地址
```

**3. 只认本次新邮件（避免拿到旧码）**

```bash
$P inbox --limit 1                     # 看到 [9512] ... → 基线 9512
$P code --since 9512 --wait 120        # 只扫描 id>9512 的邮件
```

**4. 按发件人 / 主题收窄，避免同邮箱多站点干扰**

```bash
$P code --from security@account.meta.com --subject "Confirm" --wait 120
```

**5. 拿不到码时先看收到了什么**

```bash
$P inbox --limit 10 --preview          # 主题 + 正文前 90 字
$P show 9512 --chars 800               # 看某封全文（自动解 RFC2047 主题、去 HTML）
$P code --scan 20 --verbose            # 扩大扫描范围并打印排查信息
```

**6. 全局找一封最近的信（不指定邮箱）**

`show <id>` 不带地址时会在全站最新 100 封里找该 id（`GET /admin/mails` 省略 `address` = 全站）。

## 验证码提取逻辑（为什么不会抓错）

`extract_codes()` 三级评分，越靠前越可信：

1. **强关键词 + 紧随其后的数字**（`verification code` / `confirmation code` / `OTP` / `验证码` …，窗口 120 字符）
2. **弱关键词 + 紧跟的数字**（单独的 `code` / `pin` / `密码`，窗口收紧到 48 字符）
3. 其他较远命中

同时剔除 CSS 颜色/版本号（数字前是 `#` `/` `.` `-` `$` `_`）、年份（`19xx` / `20xx`）、邮编（`CA 94025`）、
页脚噪音分句（Copyright / Unsubscribe / Inc / Tel / Street 等）、跨关键词。

支持：6 位主流、4 位、8 位、带空格（`731 902` → `731902`）、带连字符（`4821-9037` → `48219037`）、
前导零（`004271`）、中文（`您的验证码为 883920`）。已实测 Meta 真实邮件提取正确（`验证码 748874`）。

## 认证与配置

`config.json`（同目录，**含 admin 密码，勿提交公开仓库**）：

```json
{
  "base_url": "https://xapi.joe1280.cc.cd",
  "mail_ui": "https://webui.joe1280.cc.cd",
  "admin_auth": "<admin 密码>",
  "domain": "joe1280.cc.cd",
  "proxy": "",
  "timeout": 30
}
```

环境变量覆盖（优先级更高）：`TEMPMAIL_BASE_URL`、`TEMPMAIL_MAIL_UI`、`TEMPMAIL_ADMIN_AUTH`、
`TEMPMAIL_DOMAIN`、`TEMPMAIL_PROXY`、`TEMPMAIL_STATE_DIR`。

- **proxy**：直连不通时填本地代理，如 `http://127.0.0.1:10809`；留空则走系统 `HTTP_PROXY`/`HTTPS_PROXY`。
- **台账** `state/addresses.json`：只记 label / 地址 / address_id / 创建时间 / 备注，**不存任何凭证**；
  仓库 `.gitignore` 已排除 `skills/*/state/`。
- 换部署只需改 `base_url` + `admin_auth`，脚本无硬编码主机。

## 退出码

| 码 | 含义 |
|---|---|
| 0 | 成功 |
| 1 | 配置错误、网络错误、admin 密码被拒、地址不存在 / 前缀有歧义 |
| 2 | `code` 轮询超时仍未找到验证码；`inbox` 无匹配邮件 |

轮询期间偶发网络错误不会立即退出（会继续重试直到 `--wait` 到期）。

## 故障排查

| 现象 | 原因 / 处理 |
|---|---|
| `network error: ... SSL/TLS handshake failed` 或超时 | 直连被重置。在 config.json 写 `"proxy": "http://127.0.0.1:10809"` 或设 `TEMPMAIL_PROXY`。 |
| `HTTP 401 — admin credential rejected` | `admin_auth` 填错或服务端换了 `ADMIN_PASSWORDS`。 |
| `HTTP 403 — forbidden` | 服务端配了 `ADMIN_API_IP_WHITELIST`，本机出口 IP 不在白名单（检查是否走了代理出口）。 |
| `400 Required field is missing` | `POST /admin/new_address` 没传 `name`——脚本会自动生成随机前缀；手写请求时 name 不能为空。 |
| `400 InvalidLimitMsg` / `Invalid offset` | 没显式传 `limit`（1..100）和 `offset`（≥0）。 |
| `ambiguous target ...` | 前缀匹配到多个邮箱，改传完整地址。 |
| 一直返回旧码 | 没加 `--since`，扫到了历史邮件；先用 `inbox --limit 1` 看最新 id 作基线。 |
| 拿不到码但 `inbox` 有邮件 | 验证码在图片/链接里。`show <id> --full` 人工看。 |
| `show` 说 id 不在最新 100 封里 | 不带地址时只查全站最新 100 封；把邮箱地址作为第 2 个参数传进去。 |
| 中文主题乱码 | 脚本已解 RFC2047 主题并强制 UTF-8 输出；仍旧乱看 `show --full`。 |

## 参考

- `references/api-notes.md` — admin 三接口契约（参数/响应/限制/实测记录 + 上游 v1.6.0 源码定位）
- 上游项目：`dreamhunter2333/cloudflare_temp_email`（本部署 v1.6.0）
- 相关技能：`temp-mail-otp`（jwt 优先路线）、`pikpak-signup` / `muse-signup`（用临时邮箱收码的注册流程）
