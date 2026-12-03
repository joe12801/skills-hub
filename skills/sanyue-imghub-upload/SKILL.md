---
name: sanyue-imghub-upload
description: "把文件上传到自建的 Sanyue ImgHub（CloudFlare-ImgBed）图床/文件床：小文件走单请求、超过 20MB 自动分块上传并合并，支持指定目录、命名策略、渠道选择、上传后 SHA256 回验，以及后台容量/目录列举/删除等管理操作。当用户说「上传到图床」「传到 ImgHub」「扔到 cfdrive」「把这个 apk / zip / 图片传到图床」「大文件分块上传」「图床后台看下容量」「删掉图床上那个文件」时使用。含两个必踩的坑：上传只认 authCode 请求头（带 Authorization 一定 401）；分块上传的 uploadChannel 传 default 会让合并阶段 500。"
license: MIT
compatibility: 需要 Python 3.8+（requests、pyyaml 非必需）；需要目标站点的上传密码（authCode），管理端操作另需后台账号；服务端需为 CloudFlare-ImgBed / Sanyue ImgHub 同源实现。
description_zh: 把文件上传到自建 Sanyue ImgHub（CloudFlare-ImgBed）图床，支持 20MB 以上分块上传、上传后完整性回验与后台管理操作。
description_en: Upload files to a self-hosted Sanyue ImgHub (CloudFlare-ImgBed) instance with chunked upload for large files, post-upload integrity verification, and admin operations.
metadata:
  version: 1.0.0
  display_name: Sanyue 图床上传
  display_name_en: Sanyue ImgHub Upload
  tags:
    - imghub
    - cloudflare-imgbed
    - upload
    - chunked-upload
    - 图床
    - 文件床
---

# Sanyue ImgHub 文件上传

## 这个技能解决什么

自建图床（CloudFlare-ImgBed / Sanyue ImgHub 系）的前端是 Vue 单页应用，接口没有公开文档。本技能把**实测跑通**的协议固化成脚本：登录 → 选渠道 → 单请求或分块上传 → 回验完整性 → 可选的目录/删除/容量管理。适用于把安装包、压缩包、图片等文件丢到自己的图床并拿到直链。

## 铁律（按顺序看，违反必失败）

1. **上传鉴权只认请求头 `authCode`**。`Authorization` 头一律 401，Cookie 也不是必需项。上传密码即 authCode（同时也能 `POST /api/auth/login {"authCode": ...}` 换会话）。
2. **>20MB 必须分块上传**。单请求受 Cloudflare 请求体限制，且 Telegram 渠道单文件上限 20MB。脚本按 20MB 阈值自动切换，无需人工判断。
3. **分块的 `uploadChannel` 绝不能传 `default`**。服务端只认 `telegram` / `cfr2` / `s3` / `discord`；传 `default` 时每个分块的上传任务都匹配不到分支，合并阶段报 `500 Only 0/N chunks completed successfully. Final status: {"retry_failed":N}`。正确做法是先读 `/api/channels` 推断默认渠道真实类型（本技能脚本已自动处理）。
4. **上传完必须回验**。图床链路是 Cloudflare → Telegram/R2/S3，HTTP 200 不代表字节一致。用 `verify` 子命令对比本地 SHA256。
5. **凭据不写进代码**。走 `assets/config.json`（已被 `.gitignore` 与打包器排除）或环境变量，示例见 `config.example.json`。
6. **合并失败会作废整个会话**。`uploadId` 只能用一次；重试必须重新 `initChunked=true`，直接重发 merge 只会得到 `400 Invalid or expired upload session`。

## 前置配置

```bash
cp config.example.json assets/config.json   # 然后填写真实值
```

```json
{
  "base_url": "https://your-imghub.example.com",
  "auth_code": "上传密码",
  "admin_user": "后台用户名",
  "admin_password": "后台密码",
  "default_folder": ""
}
```

也可用环境变量 `SANYUE_BASE_URL` / `SANYUE_AUTH_CODE` / `SANYUE_ADMIN_USER` / `SANYUE_ADMIN_PASSWORD`，命令行参数优先级最高。

## 工作流

1. **探站**：`GET /api/userConfig` 返回 `defaultLanguage`/`logoLink` 等字段即同源实现；`GET /api/auth/sessionCheck` 看是否强制认证。
2. **上传**：`python scripts/sanyue_upload.py upload --file <路径> --folder <目录>`。目录不存在会自动创建。
3. **大文件**：>20MB 自动分块（默认 16MB/块）。143MB 实测 9 块、耗时 2 分 28 秒。
4. **回验**：`python scripts/sanyue_upload.py verify --url <直链> --file <本地文件>`，比对大小与 SHA256。
5. **管理**（可选）：`quota` 容量、`browse` 目录树、`list --dir` 列文件、`delete --path` 删除。

## 命令参考

```bash
python scripts/sanyue_upload.py upload --file a.apk --folder software   # 单请求
python scripts/sanyue_upload.py upload --file big.zip --folder software # 自动分块
python scripts/sanyue_upload.py upload --file big.zip --chunked         # 强制分块
python scripts/sanyue_upload.py verify --url https://.../file/xxx --file big.zip
python scripts/sanyue_upload.py quota | channels | browse
python scripts/sanyue_upload.py list --dir software
python scripts/sanyue_upload.py delete --path software/xxx.zip
```

关键查询参数（`POST /upload`）：

| 参数 | 取值 | 说明 |
|---|---|---|
| `serverCompress` | `true`/`false` | 仅图片生效，透明背景/大分辨率建议 false |
| `uploadChannel` | `default`/`telegram`/`cfr2`/`s3`/`discord`/`webdav` | 单请求可用 `default`，分块必须具体类型 |
| `uploadNameType` | `default`/`index`/`origin`/`short` | `时间戳_原名` / `时间戳` / `原名` / `短哈希` |
| `uploadFolder` | URL 编码的目录 | 多级用 `/`，不存在自动建 |
| `channelName` | 渠道名 | 同类型多渠道时指定，如 `cfpan1280` |
| `autoRetry` | `true`/`false` | 失败自动切备用渠道 |

## 排障：报错 → 根因 → 处理

| 现象 | 根因 | 处理 |
|---|---|---|
| `401 Unauthorized` | authCode 缺失/错误，或误用 `Authorization` | 请求头写 `authCode: <密码>` |
| `500 Only 0/N chunks completed successfully` | 分块 `uploadChannel=default` | 换成 `telegram`（用 `/api/channels` 确认） |
| `400 Invalid or expired upload session` | uploadId 已用过或超 1 小时 | 重新 init 拿新 uploadId |
| `400 Missing chunk upload parameters` | 缺 `chunkIndex`/`uploadId`/`originalFileName` 等 | 五个字段齐全再发 |
| `Error: WebDAV channel does not support chunked uploads` | WebDAV 不支持分块 | 换渠道或让单文件 <20MB |
| 合并 HTTP 200 但文件打不开 | 分块内容拼接错位 | 逐块校验 SHA256，合并后 `verify` |
| 后台接口全 401 | 未带 `admin_session` | `POST /api/auth/adminLogin` 拿 Cookie（14 天） |

## 实测基准

| 场景 | 结果 |
|---|---|
| 238B PNG | 单请求，回验 MD5 一致 |
| 894KB APK | 单请求，回验 SHA256 一致，`application/octet-stream` |
| 143MB ZIP | 9 块分块上传，2m28s，`application/x-zip-compressed` |
| 跨块边界（1000B+500B 两块） | 合并后 1500B 逐字节一致 |

## 相关文件

- `scripts/sanyue_upload.py` — 全部命令的实现，仅依赖 `requests`
- `references/api.md` — 接口签名、Cookie 属性、返回结构、分块时序
- `config.example.json` — 配置样例
