# Sanyue ImgHub / CloudFlare-ImgBed 接口参考

本文所有请求均在真实部署上验证通过（2026-12）。域名以 `{BASE}` 代指。

## 1. 站点识别

| 探测 | 同源实现的特征 |
|---|---|
| `GET /` | HTML 里出现 `sanyue_imghub`、`Sanyue ImgHub`，静态资源形如 `/js/app.<hash>.js` |
| `GET /api/userConfig` | 返回 `{"defaultLanguage","logoLink","wallpaperEnabled","showDirectorySuggestions",...}` |
| `GET /api/auth/sessionCheck` | 返回 `{"valid":false,"adminRequired":true,"userRequired":true}` |
| `GET /api/channels`（需 admin） | 返回按渠道类型分组的数组：`telegram`/`cfr2`/`s3`/`discord`/`huggingface`/`webdav` |

前端是 Vue SPA，接口路径分散在 `js/<id>.<hash>.js` 分块里，直接读 `/js/app.*.js` 只能看到 3 个入口，其余要下载 chunk 才能翻到。实战中不必逆向前端，按本文接口直连即可。

## 2. 认证

### 2.1 用户端（上传密码）

```http
POST {BASE}/api/auth/login
Content-Type: application/json

{"authCode":"<上传密码>"}
```

- 成功：`200`，`Set-Cookie: user_session=...`
- 失败：`401`

上传请求本身**不需要这个 Cookie**，只要请求头带 `authCode` 即可；登录只用于确认密码正确。

### 2.2 管理端

```http
POST {BASE}/api/auth/adminLogin
Content-Type: application/json

{"username":"<用户名>","password":"<密码>"}
```

```http
HTTP/1.1 200 OK
Content-Type: application/json
Set-Cookie: admin_session=<64 hex>; Path=/; HttpOnly; SameSite=Strict; Max-Age=1209600

{"success":true}
```

Cookie 有效期 14 天，后续管理接口靠它鉴权（`curl -b jar` 或 `Session` 自动带）。

### 2.3 会话状态

```http
GET {BASE}/api/auth/sessionCheck
```

```json
{"valid":true,"authType":"admin","adminRequired":true,"userRequired":true}
```

`authType` 取值 `admin` / `user`；未登录时 `valid:false`。

## 3. 上传

### 3.1 单请求上传（≤20MB）

```http
POST {BASE}/upload?serverCompress=false&uploadChannel=default&uploadNameType=default&autoRetry=true&uploadFolder=<urlencode>
authCode: <上传密码>
Content-Type: multipart/form-data

file=@<本地文件>
```

成功返回：

```json
[{"src":"/file/1796328393722_t.txt"}]
```

`src` 是站内相对路径，直链为 `{BASE}` + `src`。指定目录时形如 `/file/api_test/1796328515890_x.py`。

参数语义：

| 参数 | 默认 | 说明 |
|---|---|---|
| `serverCompress` | 前端 true | 服务端压缩，**仅图片**生效；透明图/大图建议 false |
| `uploadChannel` | `default` | 单请求允许 `default`（服务端自行解析默认渠道） |
| `uploadNameType` | `default` | `default`=时间戳_原名，`index`=时间戳，`origin`=原名，`short`=短哈希 |
| `uploadFolder` | 空 | 多级用 `/`，服务端自动创建目录 |
| `channelName` | 空 | 同类型多渠道时指定具体渠道名 |
| `autoRetry` | true | 失败自动切换备用渠道（`external` 渠道除外） |

### 3.2 分块上传（>20MB）

前端阈值：普通渠道 20MB，Discord 9MB；块大小 16MB（Discord 9MB），3 并发。

**第一步 初始化**

```http
POST {BASE}/upload?...&initChunked=true
authCode: <上传密码>

originalFileName=<文件名>
originalFileType=<MIME>
totalChunks=<块数>
```

```json
{"success":true,"uploadId":"upload_1796328645897_h62n22t11","message":"Chunked upload initialized successfully"}
```

**第二步 逐块上传**（`chunkIndex` 从 0 开始）

```http
POST {BASE}/upload?...&chunked=true
authCode: <上传密码>

file=@<该块二进制>
chunkIndex=0
totalChunks=2
uploadId=upload_1796328645897_h62n22t11
originalFileName=chunked_demo.txt
originalFileType=text/plain
```

```json
{"success":true,"message":"Chunk 1/2 received and being uploaded","uploadId":"...","chunkIndex":0}
```

**第三步 合并**

```http
POST {BASE}/upload?...&chunked=true&merge=true
authCode: <上传密码>

uploadId=...
totalChunks=2
originalFileName=chunked_demo.txt
originalFileType=text/plain
```

```json
[{"src":"/file/api_test/1796328650200_chunked_demo.txt"}]
```

### 3.3 分块上传的三个硬约束

1. **`uploadChannel` 必须是具体类型**（`telegram`/`cfr2`/`s3`/`discord`）。服务端在 `uploadChunkToStorage` 里用 if-else 精确匹配这四个值，`default` 命中不到任何分支 → 每块返回 200 但状态是 `failed` → 合并报：
   ```
   500 Error: Failed to merge chunks - Only 0/1 chunks completed successfully. Final status: {"retry_failed":1}
   ```
2. **uploadId 一次性**。合并失败时服务端已清理会话和数据，原 uploadId 再 merge 只会得到 `400 Error: Invalid or expired upload session`；必须重新 init。
3. **合并前所有块必须 `completed`**。服务端会同步重试失败块，仍不足则整单失败；WebDAV 渠道明确不支持分块（`400 Error: WebDAV channel does not support chunked uploads`）。

## 4. 管理端

全部需要 `admin_session` Cookie。

| 接口 | 返回 |
|---|---|
| `GET /api/manage/quota` | `{"success":true,"quotaStats":{"<渠道名>":{"usedMB":7079.1,"fileCount":287}},"totalSizeMB":7079.1,"totalCount":295,"lastUpdated":<ms>}` |
| `GET /api/channels` | `{"telegram":[{"name":"cfpan1280","type":"TelegramNew"}],"cfr2":[],"s3":[],"discord":[],"huggingface":[],"webdav":[{"name":"win107","type":"WebDAV"}]}` |
| `GET /api/directoryTree` | `{"tree":{"name":"/","path":"","children":[{"name":"movie","path":"movie/","children":[]}]}}` |
| `GET /api/manage/list?count=-1&dir=<目录>` | `{"files":[{"name":"api_test/xxx.png", ...}]}`，`name` 含目录前缀 |
| `GET /api/manage/delete/<path>?folder=false` | `{"success":true,"fileId":"api_test/xxx.png"}` |
| `GET /api/manage/delete/<path>?folder=true` | 递归删除整个目录 |

其他可用路由（未逐一实测，来自前端 chunk）：`/api/manage/sysConfig/{upload,security,page,others}`、`/api/manage/apiTokens`、`/api/manage/cusConfig/{blockip,whiteip}`、`/api/manage/tags/batch`、`/api/manage/batch/{index,restore}/*`。

## 5. 错误对照

| 响应 | 含义 |
|---|---|
| `401 Unauthorized` | 上传缺 `authCode` 头，或用了 `Authorization` |
| `400 Error: Missing initialization parameters` | init 缺 `originalFileName`/`originalFileType`/`totalChunks` |
| `400 Error: Missing chunk upload parameters` | 分块缺 `file`/`chunkIndex`/`uploadId`/`originalFileName`/`originalFileType` |
| `400 Error: Invalid or expired upload session` | uploadId 已消费或超 1 小时 |
| `400 Error: Session parameters mismatch` | 本次 `originalFileName`/`totalChunks` 与 init 不一致 |
| `410 Error: Upload session expired` | 超过 1 小时 |
| `500 Error: Failed to merge chunks - ...` | 分块未全部完成，优先查 `uploadChannel` 是否写成 default |

## 6. 实测数据

| 文件 | 通道 | 结果 |
|---|---|---|
| 238B PNG | 单请求 | `image/png`，MD5 一致 |
| 894KB APK | 单请求 | `application/octet-stream`，SHA256 一致 |
| 143MB ZIP | 分块 9×16MB | `application/x-zip-compressed`，2m28s |
| 1.5KB 跨块 | 分块 2 块 | 合并后逐字节一致 |

时间参考：上传带宽决定一切，143MB 约 2.5 分钟（≈1MB/s）；单块超过 3 分钟服务端会判 timeout 并标记失败。
