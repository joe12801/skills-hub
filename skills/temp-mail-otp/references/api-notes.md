# 接口契约（实测）

目标服务：自建 `dreamhunter2333/cloudflare_temp_email`，部署版本 **v1.6.0**。
网页 `https://webui.joe1280.cc.cd` 与接口 `https://xapi.joe1280.cc.cd` **是不同子域**——
对 webui 请求 `/api/*` 返回的是前端 SPA 的 HTML，不是 JSON。

> 以下均以 2026-12-15 实测为准，未在代码里写死的部分已标注「可配」。

## 鉴权模型

| 通道 | 请求头 | 作用范围 | 来源 |
|---|---|---|---|
| 用户 | `Authorization: Bearer <jwt>` | `/api/*`，仅限 jwt 里的那个地址 | `POST /api/new_address` 返回值，**只返回一次** |
| 管理 | `x-admin-auth: <admin_password>` | `/admin/*`，**任意地址** | 服务端环境变量 `ADMIN_PASSWORDS` |
| 用户令牌 | `x-user-access-token` | `/admin/*`（用户系统里的 admin 角色） | 需 `DISABLE_USER_SYSTEM=false` 且配了 `ADMIN_USER_ROLE` |

实测结论：

```bash
# 无凭证
GET  /api/settings        → 401 "Invalid address credential"
# 用户通道
GET  /api/mails           -H "Authorization: Bearer <jwt>"   → 200
GET  /api/mails           -H "x-user-token: <jwt>"           → 401（这个头不对，别用）
# 管理通道
GET  /admin/mails         -H "x-admin-auth: <pwd>"           → 200
GET  /admin/address       -H "x-admin-auth: <pwd>"           → 200
GET  /admin/account       -H "x-admin-auth: <pwd>"           → 404（路径不存在）
```

管理鉴权中间件：先查 `ADMIN_API_IP_WHITELIST`（若配了，非白名单 IP 直接 403），
再校验 `x-admin-auth`，然后校验用户令牌角色，最后看 `DISABLE_ADMIN_PASSWORD_CHECK`。

## 公开接口（无需鉴权）

### `GET /open_api/settings`

```json
{
  "announcement": "", "prefix": "", "addressRegex": "",
  "minAddressLen": 1, "maxAddressLen": 30,
  "defaultDomains": ["joe1280.cc.cd"], "domains": ["joe1280.cc.cd"],
  "randomSubdomainDomains": [], "needAuth": false,
  "enableUserCreateEmail": true, "disableAnonymousUserCreateEmail": false,
  "disableCustomAddressName": false, "enableUserDeleteEmail": true,
  "enableAddressPassword": false, "enableGlobalTurnstileCheck": false,
  "enableSendMail": false, "isS3Enabled": false, "version": "v1.6.0"
}
```

`needAuth:false` + `enableGlobalTurnstileCheck:false` ⇒ 可以匿名直接建邮箱。

## 用户接口

### `POST /api/new_address`

请求：

```json
{ "name": "", "domain": "joe1280.cc.cd", "cf_token": "", "enableRandomSubdomain": false }
```

- `name` 留空 = 服务端随机生成
- `cf_token` 是 Cloudflare Turnstile token；服务端未强制校验时可传空串
- `domain` 必须属于 `/open_api/settings` 返回的 `domains`

响应 200：

```json
{
  "jwt": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9....",
  "address": "2ln2ji1mogm@joe1280.cc.cd",
  "password": null,
  "address_id": 2484
}
```

**这是唯一一次拿到 jwt 的机会。** jwt 里 payload 形如 `{"address":"...","address_id":2484}`。

### `GET /api/mails?limit=&offset=`

响应 200：

```json
{
  "results": [
    {
      "id": 9136,
      "message_id": "<f6de9126-...@email.meta.com>",
      "source": "notification@email.meta.com",
      "address": "g8fi4sv6h5@joe1280.cc.cd",
      "raw": "Received: from ...\r\nSubject: ...\r\n\r\n<html>...",
      "metadata": null,
      "created_at": "2026-12-14 23:32:27"
    }
  ],
  "count": 11
}
```

- 排序：`id desc`（最新在前）
- `limit` 合法范围 `1..100`，超出返回 400 `InvalidLimitMsg`
- `count` 仅在 `offset=0` 时计算，其他 offset 返回 0
- `raw` 是完整 MIME 报文，需要自己解析（前端也是浏览器里解析）

### `GET /api/mail/:mail_id` · `DELETE /api/mails/:id`

单封详情 / 删除。本技能未使用。

### `POST /api/address_login`

```json
{ "email": "...", "password": "...", "cf_token": "" }
```

实测返回 **403 `Password login is disabled`** —— 该部署关闭了邮箱密码登录，
所以丢失 jwt 后**无法**通过此接口重新取回凭证，只能走 admin。

### `GET /api/parsed_mails` · `/api/parsed_mail/:id`

**在 v1.6.0 上返回 404**（较新分支才有）。本技能不依赖它，自己解析 MIME。

### 其他存在但未使用的路由

`/api/settings`、`/api/delete_address`、`/api/clear_inbox`、`/api/clear_sent_items`、
`/api/auto_reply`、`/api/webhook/settings`、`/api/attachment/*`、`/api/send_mail`。

## 管理接口

### `GET /admin/address?limit=&offset=&query=&sort_by=&sort_order=`

```json
{
  "results": [
    { "id": 2246, "name": "g8fi4sv6h5@joe1280.cc.cd", "password": null,
      "source_meta": "138.2.32.216",
      "created_at": "2026-12-14 21:54:24", "updated_at": "2026-12-15 10:45:49",
      "mail_count": 11, "send_count": 0 }
  ],
  "count": 1
}
```

- `query` 按 `name` 模糊匹配；超过 50 字节时服务端改用 `instr()`
- `sort_by` 白名单：`id` / `name` / `created_at` / `updated_at` / `source_meta` / `mail_count` / `send_count`

### `GET /admin/mails?address=&limit=&offset=`

与 `/api/mails` 同结构，但可跨地址查询（`address` 省略则查全部）。
**这是本技能读取「没有 jwt 的邮箱」的唯一方式。**

### 其他管理路由

`POST /admin/new_address`、`DELETE /admin/delete_address/:id`、
`DELETE /admin/clear_inbox/:id`、`GET /admin/show_password/:id`、
`GET /admin/mails/:id`、`GET /admin/statistics`、`GET /admin/users` 等。

## 服务端硬性限制（源码 `worker/src/common.ts: handleMailListQuery`）

```js
if (!limit || limit < 0 || limit > 100) return InvalidLimitMsg   // 400
if (offset == null || offset < 0) return InvalidOffsetMsg         // 400
const orderClause = orderBy || 'id desc'
```

## 验证码提取：为什么不能全文正则

Meta 登录信实测（正文仅 463 字符）：

```
... Login code 515678 If you did not try to log in, you can disregard this message.
This message was sent to ... Meta Platforms, Inc., Attention: Community Support,
1 Meta Way, Menlo Park, CA 94025
```

朴素的 `\b\d{6}\b` 会得到 `515678` 和 `94025`（门牌邮编）；
HTML 里还有 `color:#141823`，`\b\d{6}\b` 也会命中 `141823`。

因此提取规则：

1. 先去标签、`<style>`/`<script>`、HTML 注释，再解实体
2. 找关键词锚点（强：`verification code`/`OTP`/`验证码`…；弱：`code`/`pin`）
3. 只取锚点之后、下一个关键词之前的数字（强 120 字符窗口，弱 48 字符）
4. 剔除：紧贴 `# / . - $` 的数字、年份 `19xx/20xx`、`CA 94025` 型邮编、页脚噪音分句
5. 打分排序：`(层级, 是否 6/8 位, 距离)`
6. **全程按字符串处理数字**，保留前导零

## 上游源码定位（便于核对）

| 关注点 | 文件 |
|---|---|
| 路由注册 | `worker/src/mails_api/index.ts`、`worker/src/admin_api/index.ts` |
| 新建地址 | `worker/src/mails_api/mails_crud.ts` |
| 列表分页与限制 | `worker/src/common.ts` → `handleMailListQuery` |
| admin 邮件列表 | `worker/src/admin_api/admin_mail_api.ts` |
| admin 鉴权中间件 | `worker/src/worker.ts`（`app.use('/admin/*', ...)`） |
| 地址 JWT 签发/校验 | `worker/src/address_auth.ts` |
