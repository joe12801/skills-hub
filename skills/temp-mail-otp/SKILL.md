---
name: temp-mail-otp
description: "用自建 Cloudflare 临时邮箱领地址、收邮件、提取验证码，全程走 HTTP 接口（模拟请求），不用浏览器点击。当用户说「拿个临时邮箱」「创建临时邮箱」「用临时邮箱注册」「读一下 XXX 的验证码」「收验证码」「等验证码」「查邮箱有没有收到邮件」或任何流程需要一次性邮箱收 OTP / 激活链接（Muse、Meta、OpenAI、各种海外站注册）时使用本技能。"
description_zh: "临时邮箱 + 验证码自动提取：接口创建地址、轮询收信、按关键词就近解析 4–8 位 OTP（含中文邮件、带空格/连字符、前导零），零第三方依赖。"
description_en: "Disposable Cloudflare temp-mail over plain HTTP: create an address, poll the inbox, and pull the one-time code out of the message. Keyword-anchored extraction (avoids CSS colours, ZIP codes and years), handles 4/6/8-digit, spaced, hyphenated and leading-zero codes, plus an admin fallback for mailboxes whose JWT is lost."
---

# 临时邮箱 + 验证码提取（接口版）

给任何注册流程提供「一次性邮箱 → 收信 → 拿到验证码」的能力，**全部通过 HTTP 接口完成**，不打开浏览器、不点页面。

```
WorkBuddy 本机  ──HTTPS──>  xapi.joe1280.cc.cd (Cloudflare Worker + D1)
                              ├─ POST /api/new_address   → 新邮箱 + jwt
                              ├─ GET  /api/mails         → 邮件列表（需 jwt）
                              └─ GET  /admin/mails       → 任意邮箱邮件（需 admin 密码）
```

## 核心结论（先读这段）

| 事实 | 说明 |
|---|---|
| **API 域名与网页域名不同** | 网页是 `webui.joe1280.cc.cd`，接口在 **`xapi.joe1280.cc.cd`**。请求 webui 的 `/api/*` 只会拿到前端 HTML。 |
| **jwt 只在创建时返回一次** | `POST /api/new_address` 返回的 `jwt` 是该邮箱**唯一**凭证；密码登录默认关闭（`address_login` 返回 403），丢了就无法用用户接口读信。**脚本会自动存进 `state/addresses.json`。** |
| **admin 密码可读任意邮箱** | 请求头 `x-admin-auth: <密码>` → `GET /admin/mails?address=...`，不需要该邮箱的 jwt。这是忘记 jwt 时的兜底路径。 |
| **列表按 `id` 倒序** | 最上面的就是最新一封；`limit` 上限 **100**；`count` 只在 `offset=0` 时返回非 0。 |
| **重发会作废旧码** | 永远取 id 最大的那封；轮询时用 `--since <id>` 只看更新的邮件。 |
| **验证码必须按关键词就近取** | 直接正则抓全文数字会误取 CSS 颜色 `#141823`、邮编 `CA 94025`、年份 `2024`。本技能用「关键词锚点 + 就近 + 噪音剔除」三级评分。 |
| **前导零必须按字符串** | `023267` 这类验证码一旦转 int 就变成 `23267`，永远校验失败。 |

## 快速开始

```bash
S=~/.workbuddy/skills/temp-mail-otp/scripts
P="python $S/tempmail.py"      # Windows 上是 python，Linux/macOS 可能是 python3
```

一条命令拿新邮箱：

```bash
$P new --note "给 OpenAI 注册用"
# address : pfb2gcwok0p@joe1280.cc.cd
# label   : pfb2gcwok0p
# jwt     : saved
```

把地址填进目标站点，点「发送验证码」，然后：

```bash
$P code --from openai --wait 120     # 最多等 2 分钟，拿到即返回
# CODE     : 428913
```

只要验证码本身（便于脚本化）：

```bash
$P code --wait 90 --json
# {"address": "...", "code": "428913", "mail_id": 9136, "from": "...", "subject": "...", "candidates": [...], "auth": "user"}
```

## 命令

| 命令 | 作用 | 关键参数 |
|---|---|---|
| `settings` | 看服务端能力 + 本地配置（域名、是否需要 Turnstile、版本） | — |
| `new` | 创建新邮箱，自动存 jwt | `--name` 指定前缀、`--label` 别名、`--note` 备注、`--json` |
| `bind` | 把已有地址收进台账 | `--address`、`--jwt`（有就填，能免 admin） |
| `list` | 列出存过的地址 | — |
| `inbox` | 列邮件（id 倒序） | `--limit`、`--from`、`--subject`、`--keyword`、`--since`、`--preview` |
| `code` | **提取验证码**（核心） | `--wait` 轮询秒数、`--interval`、`--scan` 扫几封、`--since` 只看新邮件、`--json` |
| `show` | 打印单封邮件全文 | 邮件 id、`--full`、`--chars` |

所有读信命令都接受：`target`（label 或完整地址，省略=最近创建的那个）、`--address`、`--admin`（强制 admin 通道）、`--from`、`--subject`、`--keyword`。

## 推荐用法

**1. 注册流程里的标准三段式**

```bash
$P new --note "<站点名>"              # 1. 拿地址
# ... 在目标站点填地址、点发送验证码 ...
$P code --wait 120 --json             # 2. 等码，拿到即打印
```

**2. 只处理本次新邮件（避免拿到旧码）**

先记下当前最大 id，再只认更新的：

```bash
$P inbox --limit 1                    # 看到 [9136] ... → 基线 9136
$P code --since 9136 --wait 120        # 只扫描 id>9136 的邮件
```

**3. 按发件人/主题收窄，避免同邮箱多站点干扰**

```bash
$P code --from security@account.meta.com --subject "Confirm" --wait 120
```

**4. 邮箱有 jwt 丢了 / 是别人创建的**

```bash
$P code --address g8fi4sv6h5@joe1280.cc.cd --admin
```

**5. 拿不到码时先看收到了什么**

```bash
$P inbox --limit 10 --preview        # 主题 + 正文前 90 字
$P show 9120 --chars 800             # 看某封全文
$P code --scan 20 --verbose          # 扩大扫描范围并打印排查信息
```

## 验证码提取逻辑（为什么不会抓错）

`extract_codes()` 三级评分，越靠前越可信：

1. **强关键词 + 紧随其后的数字**（`verification code` / `confirmation code` / `OTP` / `验证码` …，窗口 120 字符）
2. **弱关键词 + 紧跟的数字**（单独的 `code` / `pin`，窗口收紧到 48 字符）
3. 其他较远命中

同时剔除：

- CSS 颜色/版本号（数字前面是 `#` `/` `.` `-` `$`）
- 年份（`19xx` / `20xx`）
- 邮编（`CA 94025`、裸 `94025-1234`）
- 页脚噪音（`Copyright` / `Unsubscribe` / `Inc` / `Tel` / `Street` 等所在分句）
- 跨关键词（两个关键词之间的数字不算）

支持格式：6 位主流、4 位、8 位、**带空格**（`731 902`）、**带连字符**（`4821-9037`）、**前导零**（`004271`）、中文（`您的验证码为 883920`）。

> 已实测：合成用例 10/10 通过；Meta 真实邮件 11/11 全部正确（含 `023267`、注册确认信、密码重置信）。

## 认证与配置

`config.json`（同目录，**含 admin 密码，勿提交**）：

```json
{
  "base_url": "https://xapi.joe1280.cc.cd",
  "mail_ui": "https://webui.joe1280.cc.cd",
  "admin_auth": "<admin 密码>",
  "domain": "joe1280.cc.cd",
  "timeout": 30
}
```

环境变量覆盖（优先级更高）：`TEMPMAIL_BASE_URL`、`TEMPMAIL_MAIL_UI`、`TEMPMAIL_ADMIN_AUTH`、`TEMPMAIL_DOMAIN`、`TEMPMAIL_STATE_DIR`。

- 有 `jwt` 时优先用用户接口读信；401/403 才回落到 admin。
- `admin_auth` 留空时，没有 jwt 的邮箱**无法读取**（脚本会明确报错，不会静默失败）。
- 地址台账在 `state/addresses.json`（权限 600），记录 label / 地址 / jwt / address_id / 创建时间 / 备注。**含可用的 jwt，不要提交到 Git**（仓库 `.gitignore` 已排除 `skills/*/state/`）；需要换位置用 `TEMPMAIL_STATE_DIR`。
- 换到别的部署（域名不同）只需改 `base_url` + `admin_auth`，脚本不含任何硬编码主机。

## 退出码

| 码 | 含义 |
|---|---|
| 0 | 成功 |
| 1 | 配置错误、网络错误、凭证被拒、地址不存在 |
| 2 | 轮询超时仍未找到验证码（`code` 命令） |

`inbox` 无匹配邮件也返回 2，便于 shell 判断。

## 故障排查

| 现象 | 原因 / 处理 |
|---|---|
| `HTTP 401 — credential rejected` | jwt 失效或 admin 密码错。有 admin 密码就用 `--admin`，否则只能新建邮箱 |
| `HTTP 403 — Password login is disabled` | 服务端关掉了邮箱密码登录，`address_login` 走不通；jwt 是唯一凭证 |
| `HTTP 404 — endpoint not found` | 该部署版本没有这个接口（如 `parsed_mails` 在 v1.6.0 不存在）；本技能只用 `new_address` / `mails` / `admin/mails` 三个稳定接口 |
| `new` 报 401/403 | 站点开启了 Turnstile 人机校验；改为在网页 UI 里创建，再用 `bind --address ... --jwt ...` 收进台账 |
| 拿不到码但 `inbox` 有邮件 | 邮件正文是图片 / 验证码在链接里。用 `show <id> --full` 人工看，或改看链接里的 token |
| 一直返回旧码 | 没加 `--since`，扫描到了历史邮件；用最新 id 作基线 |
| 中文乱码 | 脚本已强制 UTF-8 输出；仍有问题看 `TEMPMAIL_DEBUG` 段或 `show --full` |

## 参考

- `references/api-notes.md` — 接口契约（路径、鉴权头、请求/响应字段、限制、实测记录）
- 上游项目：`dreamhunter2333/cloudflare_temp_email`（本服务部署版本 v1.6.0）
