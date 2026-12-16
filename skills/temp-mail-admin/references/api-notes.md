# admin 接口契约（实测 + v1.6.0 源码核对）

目标服务：自建 `dreamhunter2333/cloudflare_temp_email`，部署版本 **v1.6.0**。
网页 `https://webui.joe1280.cc.cd` 与接口 `https://xapi.joe1280.cc.cd` **是不同子域**——
对 webui 请求 `/api/*` 只会拿到前端 SPA 的 HTML，不是 JSON。

> 本技能只用 **3 个 admin 路由**（`/admin/address`、`/admin/new_address`、`/admin/mails`），
> 全部鉴权只靠一个请求头 `x-admin-auth: <ADMIN_PASSWORDS>`，不需要任何人的 jwt。
> 实测日期：2026-12-16（部署版本 v1.6.0）。

## 鉴权

```
x-admin-auth: <admin 密码>        # 服务端环境变量 ADMIN_PASSWORDS 里的任意一个
```

- 没有这个头 / 密码错 → `401`；配了 `ADMIN_API_IP_WHITELIST` 且来源 IP 不在白名单 → `403`。
- 用户通道（`Authorization: Bearer <jwt>`）本技能**不使用**：
  jwt 只在 `POST /api/new_address` 时返回一次、丢了就没有了，而 admin 密码永久有效。
- 这个部署关闭了邮箱密码登录（`POST /api/address_login` 返回 403 `Password login is disabled`），
  所以「丢了 jwt 就该用 admin」——本技能干脆全程 admin。

## 1) 列出 / 搜索邮箱 — `GET /admin/address`

参数（**`limit` 和 `offset` 必须显式传**；缺 `offset` 会 400 `Invalid offset`）：

| 参数 | 说明 |
|---|---|
| `limit` | 1..100，超出 → 400 `InvalidLimitMsg` |
| `offset` | ≥0，必填 |
| `query` | 按 `name` 模糊匹配（`LIKE %query%`）；query 超 50 字节时源码改用 `instr(name, ?) > 0` |
| `sort_by` | 白名单：`id` `name` `created_at` `updated_at` `source_meta` `mail_count` `send_count`（默认 `id`） |
| `sort_order` | `ascend` → asc，其他一律 desc（默认 desc） |

实测：

```bash
curl -H "x-admin-auth: <pwd>" \
  "https://xapi.joe1280.cc.cd/admin/address?limit=3&offset=0"
```

```json
{
  "results": [
    {"id": 3269, "name": "ycm20jrz0wmz@joe1280.cc.cd", "password": null,
     "source_meta": "admin", "created_at": "2026-12-16 15:31:31",
     "updated_at": "2026-12-16 15:31:31", "mail_count": 0, "send_count": 0}
  ],
  "count": 3271
}
```

`count` 是**全部**邮箱总数（不是当前页行数）；带 `query` 时是匹配总数。

## 2) 新建邮箱 — `POST /admin/new_address`

```json
{"name": "ycm20jrz0wmz", "domain": "joe1280.cc.cd"}
```

- `name` **必填且非空** —— 这是 admin 路由和 `/api/new_address` 最大的区别：
  admin 路由不会帮你随机生成前缀，传 `name:""` 直接 `400 Required field is missing`；
  所以**随机前缀由脚本自己生成**（12 位 `[a-z0-9]`）。
- `domain` 传服务端 `/open_api/settings` 的 `domains` 里的值（本部署 `joe1280.cc.cd`）。
- `enablePrefix` / `enableRandomSubdomain` 可不传（默认 false）。
- admin 路由内部固定 `checkLengthByConfig:false / checkAllowDomains:false / enableCheckNameRegex:false / sourceMeta:'admin'`，
  所以列表里 `source_meta` 显示 `"admin"`。

响应 200（和 `/api/new_address` 同结构）：

```json
{
  "jwt": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
  "address": "ycm20jrz0wmz@joe1280.cc.cd",
  "password": null,
  "address_id": 3269
}
```

> 响应里的 `jwt` **故意不用**（admin 技能不存凭证）。返回的 `address` + `address_id` 已够用。

## 3) 读任意邮箱的邮件 — `GET /admin/mails`

| 参数 | 说明 |
|---|---|
| `address` | 要读的邮箱全地址；**省略 = 全站所有邮箱**（按 id 倒序） |
| `limit` | 1..100（默认？建议总是显式传 20/100）；超出 400 `InvalidLimitMsg` |
| `offset` | 必填，≥0 |

响应（与 `/api/mails` 同结构，`results` 按 `id` 倒序，最新在前）：

```json
{
  "results": [
    {"id": 9512, "message_id": "<0d4fe2cb-...@account.meta.com>",
     "source": "security@account.meta.com", "address": "wxb0tpmz1jh@joe1280.cc.cd",
     "raw": "Received: from ...\r\nSubject: ...\r\n\r\n...",
     "metadata": null, "created_at": "2026-12-15 14:48:48"}
  ],
  "count": 1
}
```

- `raw` 是完整 MIME 原文，需要自己解析（`email.message_from_string` + 解 RFC2047 主题 + 去 HTML）。
- 想只认新邮件就带 `--since <当前最大 id>`：脚本只扫描 `id > since` 的邮件。
- 每封邮件分页按 id 倒序，重发验证码后**永远取 id 最大（最新）那封**。

## 其他 admin 路由（存在，本技能不用）

`DELETE /admin/delete_address/:id`、`DELETE /admin/clear_inbox/:id`、`DELETE /admin/mails/:id`、
`GET /admin/mails_unknow`、`GET /admin/statistics`、`GET /admin/sendbox`、`POST /admin/cleanup` 等
（见 v1.6.0 `worker/src/admin_api/index.ts`）。技能刻意只提供「建/列/读」，不提供删除，避免误删。

## 服务端硬性限制（v1.6.0）

- `handleListQuery` / `handleMailListQuery`：`limit` 必须在 `1..100`，否则 400；`offset` 必须显式给出且 ≥0。
- 不存在的路由/方法 → 404（例：v1.6.0 没有 `GET /admin/mails/:id`，也没有 `/api/parsed_mails`）。

## 验证码提取（与 temp-mail-otp 同一套，实测有效）

Meta 真实邮件（实测正文只有一句话 + 页脚）：

```
... 请输入以下验证码来为你的新 Meta 账户验证邮箱。 验证码 748874 ...
© Meta. Meta Platforms, Inc., Attention: Community Support, 1 Meta Way, Menlo Park, CA 94025
```

朴素 `\d{6}` 会同时命中 `94025`（门牌邮编）和 `#141823`（HTML 颜色）。提取规则：

1. 先去掉 `<style>/<script>`/注释/HTML 标签、解 HTML 实体
2. 找关键词锚点（强：`verification code` / `OTP` / `验证码` …；弱：单独的 `code` / `pin` / `密码`）
3. 只取锚点之后、下一个关键词之前的数字（强 120 字符窗口，弱 48 字符）
4. 剔除：紧贴 `# / . - $ _` 的数字（CSS 颜色/版本号）、年份 `19xx/20xx`、`CA 94025` 型邮编、页脚噪音分句（Copyright/Unsubscribe/Inc/Tel/Street…）
5. 打分排序：`(层级, 是否 6/8 位, 距离)`
6. **全程按字符串处理数字**，保留前导零（`004271` / `023267` 不能转 int）

## 网络与代理

本机直连 `xapi.joe1280.cc.cd` 可能被重置（实测 `schannel SSL/TLS handshake failed / connection reset`）。
两种走本地代理的方式（二者选一）：

- `config.json` 里 `"proxy": "http://127.0.0.1:10809"`（也支持 `TEMPMAIL_PROXY` 环境变量）
- 或不写 proxy —— Python `urllib` 默认遵守 `HTTP_PROXY` / `HTTPS_PROXY` 环境变量

## 上游源码定位（v1.6.0，便于核对）

| 关注点 | 文件 |
|---|---|
| admin 路由注册 / 地址列表 / new_address | `worker/src/admin_api/index.ts`（`api.get('/admin/address')`、`api.post('/admin/new_address')`） |
| admin 读信 | `worker/src/admin_api/admin_mail_api.ts` → `getMails` |
| 新地址逻辑 `newAddress()` | `worker/src/common.ts` |
| 分页校验 `handleListQuery` / `handleMailListQuery` | `worker/src/common.ts` |
| admin 鉴权中间件 | `worker/src/worker.ts`（`/admin/*` 的 `x-admin-auth` 校验） |
