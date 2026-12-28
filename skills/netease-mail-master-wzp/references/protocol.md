# 网易邮箱大师 WZP 协议（com.netease.mobimail 7.19.1 / versionCode 398）

从 APK base dex 反汇编 + 抓包还原并实测通过的协议事实。本文不含任何真实账号、会话或设备凭据。

## 1. 传输层与帧格式

- 传输：TCP + TLS（443）；先向 locate 服务（TCP 8080，明文 WZP 帧）查询业务网关地址。
- 帧：`0xd1 | tag(u16 BE) | appId(u16) | serviceId(u16) | serialId(u16)`，之后按 tag 依次是：
  - `tag & 0x4000` → `rc(u16 BE)`；
  - `tag & 0x2000` → varint `ehsLen`；
  - `tag & 0x1000` → varint `bodyLen`；
  - `ehsLen` 字节 ehs 段 + `bodyLen` 字节 body 段。
- `WZPTag`：`ENCRYPTED=0x8000, HAS_RESPONSE_CODE=0x4000, HAS_EXTRA_HEADER=0x2000, HAS_BODY=0x1000,
  HEART_BEAT=0x0800, COMPRESSED=0x0400, CHUNKED=0x0200, BROADCAST=0x0100, SILENT=0x0080,
  FORCE_CLOSE=0x0040, TESTER=0x0020`。
- ehs 条目：`code(u16 BE) | len(varint) | value`。整数值（如 `RSA_PUBKEY_VERSION=1`）编码为 2 字节 `u16 BE`。

## 2. locate（明文，不握手）

```
tag=0x2000|0x1000, appId=0, serviceId=1, serial=1
ehs: TRACE_ID(20) = "mobimailandroid|<device_uuid>.1.<serial>"
body: {"appid":"3","srvids":[<serviceId>],"user":"<account>"}
```

响应 JSON：`{"srvs":{"4":["117.135.207.27:443", ...]},"srvs_v6":{...}}`。脚本内置了多个 locate 入口
（`lbs.mail.163.com:8080` 等），失败会轮询下一个。

## 3. 握手（key 201 + RSA_PUBKEY_MD5 + TRACE_ID）

1. 客户端生成 16 字节随机数 `E`，用 **key 201（1024-bit，`scripts/wzp.res` 里的 PEM）** 做
   RSA/ECB/PKCS1Padding 加密。
2. 发送明文帧：`tag=0x3000`（EHS|BODY，无 ENCRYPTED），`appId=1, serviceId=0, serial=1`，ehs：

   | code | 名称 | 值 |
   |---|---|---|
   | 1 | `RSA_PUBKEY_VERSION` | `201`（2 字节 BE） |
   | 2 | `RSA_PUBKEY_MD5` | `MD5(HEXUPPER(modulus_bytes) + "," + HEXUPPER(exponent_bytes))` |
   | 20 | `TRACE_ID` | `"mobimailandroid|<device_uuid>.1.<serial>"` |

   `RSA_PUBKEY_MD5` 对应 `k/p/f/d/a/d/b;->a([B,I,I)`（hex 大写格式化，`0-9A-F` 查表）+ `k/p/f/d/a/d/c;->a(String)`（MD5）。
   实测 key 201 → `ebd3d613565553b4c3c47aeacb6c5ac8`。
3. 响应 `tag=0x4080, rc=100` 成功；`rc=495` 公钥版本不对；`rc=496` 表示公钥已过期，body 是旧公钥可解的
   新公钥（X509 DER），脚本用 RSA 公钥运算恢复后重发握手。
4. 之后所有帧 `tag=0xb000`（ENCRYPTED|EHS|BODY）：**ehs 与 body 各自独立** `AES-128-CBC/PKCS7`，
   key = `E`，IV 固定 `b"0102030405060708"`，每段都重置 IV。
5. 压缩（`tag & 0x0400`）：`COMPRESS_TYPE(3)` 为 `gzip`/`deflate`/`lz4`，先压缩后加密。

keystore `scripts/wzp.res` 是 App 资源里的 JSON：`{"keys":{"0":"PEM(2048)","201":"PEM(1024)"}}`，
只有公钥，用于握手加密会话密钥。

## 4. 登录 `wzpa:loginone`（appId=3, serviceId=4）

- body（`build_loginone_body`）：
  `{"funcid":"loginone","username":<account>,"password":md5(明文)小写hex,"passtype":"0","df":"mbmail_android",
    "product":"mbmail_android","type":"1","app-version":"7.19.1","os-version":"9","channel":"mobimailandroid",
    "device-id":<uuid>,"returnUrs":"true","returnToken":"true"}`
- 请求 ehs：`masterfp(275)`、`sdid(277)`（由 `wzpmmc:appinit` 取得，见第 9 节；未登记的新 `device_id` 直接登录会被风控
  `OM_RETURN_RISK`）、`masterdi(276)`（可选，实测不带也能登录）、
  `FUNC_ID(256)="wzpa:loginone"`、`APP_VER_INNER(271)=<device_id>`、`DEV_TYPE(272)="mbmail_android"`、
  `CODE_112(274)=<app-version>`。
- 响应是**平铺 JSON**（不是 `extraData` 包装）：
  `{"aid","authToken","cookie":["Coremail:...%<sid>%wzp-session-41-18.mail.126.com","MAIL_SESS:<sess>",...],
    "coremailToken","host":"10.47.73.143|2","isMbind":false,"lid","mixmailToken","ntessessToken",
    "result":true,"sid","uid","xhost":"10.47.72.132|2"}`。
- 字段映射（`k/p/g/f/d;->a(JSONObject,String)`）：`sid→d$b.a`、`host→d$b.c`、`xhost→d$b.d`、`uid→d$b.i`、
  `aid→d$b.j`、`isMbind→d$b.k`、`coremailToken→d$b.l`、`mixmailToken→d$b.o`、`ntessessToken→d$b.m`、
  `urssdkToken→d$b.n`、`authToken→d$b.g`。
  `cookie` 数组：`COREMAIL*` → `d$b.b`；`P_INFO*` → `d$b.i = c[7:]`；`MAIL_SESS*`/`QIYE_SESS*` → `d$b.f = c[10:]`。
- 登录失败时响应里有 `code` / `tdCode` / `tdSubCode` / `msg`（如密码错误、风控需验证码），脚本把原始 JSON 一并抛出。
- 后续请求固定带：`SID(257)`、`COOKIE(258)`（`Coremail:...` 整条）、`REQ_HOST(512)=host`、
  `USERINFO(22)="3|<uid>"`；可选 `masterfp(275)/masterdi(276)/sdid(277)`。

## 5. 业务服务号

| serviceId | 用途 |
|---|---|
| 4 | 账号级 `wzpa:loginone`（appId=3） |
| **128** | **邮件业务统一服务号**（`WZPMRequestMessage k/p/g/g/q`，`k/p/g/g/s;->b(cb,obj)`→`c(cb)`→`a(cb,128)`）：`mbox:*` / `wzp:*` / `wzpm:*` 全部 200 |
| 152 | master 类通道（`master@master.com`，`s.a(Object)` / `s.a(String)` / `s.c(String)`）：`wzpmmc:appinit` 设备注册就在这里 |
| 146 | `wzp_master_cloud_android@126.com` |
| 134 / 132 / 130 | 其他辅助通道 |

实测：svc=4 发业务请求会被服务端直接断连；svc=152 返回 `rc=500`；**svc=128 全部 `rc=200`**。
请求 ehs：`FUNC_ID(256)=方法名` + 上述会话 ehs。流式请求（`k/p/g/g/w`）额外加
`REQ_EXT_JSON(259)=JSON(UTF-8)`，body 为空。

## 6. 收信链路（svc=128，实测）

| 步骤 | 方法 | 请求 body | 响应要点 |
|---|---|---|---|
| 文件夹 | `mbox:getAllFolders` | 空 | `[{"id":1,"name":"收件箱","flags":{"system":true}}, ...]`；1 收件箱 2 草稿 3 已发送 4 已删除 5 垃圾 6 病毒 7 广告 18 订阅 |
| 列表 | `wzp:listMessages` | `{"sentDate":"","fids":[1],"limit":10}`（`label0:1`=星标） | `["424:xtbBqBr2b2syJhoEtgAA38", ...]`，mid 形如 `<fid>:<base64ish>` |
| 概要 | `wzp:getMessageInfos` | `{"ids":[...],"returnThreadsInfo":true,"returnTag":true,"returnMerch":true}` | `[{fid,subject,flags,mid,hmid,sentDate,size,from,to,tag,...}]` |
| 结构 | `wzpm:asyncReadMessage` | `{"id":mid}`；完整模式 `{"id":mid,"mode":"both","autoName":false,"unlock":true,"header":true,"returnHeaders":{"From":""}}` | `{from,to,replyTo,subject,sentDate,text:{id,encoding,contentLength},html:{...},attachments:[]}` |
| 正文 | `wzpm:getMessageData` | ehs `REQ_EXT_JSON={"mid":mid,"part":N[, "offset":off]}`，body 空 | body 即 part 原文；`encoding=quoted-printable` 用 `quopri` 解码，`base64` 用 base64 解码 |

响应 ehs：`256=FUNC_ID, 337=RES_DATA_TYPE(b"\x02"), 338=RES_CODE(b'{"code":"S_OK"}'), 22=USERINFO`。

**分块**：`tag & 0x0200`（CHUNKED）时，`ehs CHUNKED_STATUS_FLAG(12)` 值为 `1`=还有后续、`2`=最后一块、
`0`=中间；`CHUNKED_SEQ_NUM(11)` 为序号。实测 `getMessageData` 的 text/html 通常单帧收完、不带 CHUNKED，
此时读完第一帧就结束（不要继续等下一帧，会超时）。

## 7. 发信 `mbox:compose`（`ComposeRequest k/p/g/f/j/b` 两步状态机，svc=128）

1. **step1**：body `"{}"`（`k/p/g/f/i;->a()` 常量），响应是带引号/括号的 draftId（实测 `"1798458125729"`，
   解析规则 `substring(1, len-1)`）。
2. **step2**：body = `k/p/g/f/i;->a(draftId, u, account)` 的 JSON：

```json
{
  "id": "<draftId>",
  "action": "deliver",
  "returnInfo": true,
  "returnSavedSent": true,
  "attrs": {
    "id": "<draftId>",
    "account": "you@126.com",
    "subject": "...",
    "content": "<div>...</div>",
    "saveSentCopy": true,
    "priority": 3,
    "isHtml": true,
    "to": ["a@b.com", "\"张三\" <c@d.com>"],
    "cc": [], "bcc": []
  }
}
```

- `action`：`deliver` 立即发信（带 `returnInfo`/`returnSavedSent`）；`save` 存草稿（`k/p/g/f/i;->a(Z,u,draftId,account)`，
  另加 `"notReturn":["content","headers"]`）；`schedule` 定时（`notifyEML:true` + `attrs.scheduleDate` epoch 毫秒）。
- `attrs` 可选字段：`reply-to`、`scheduleDate`、`accountSettings`、`ctrls{at,bigattach,cloudattach,qqattach,plus,traceKey,traceAttCnt}`。
- 响应：`{"code":"S_OK","savedSent":{"msid":424,"mid":"xtbBq...","mailSize":1161,"imapFolder":"Sent Items",...}}`，
  消息 id = `"<msid>:<mid>"`。
- 带附件时状态机步数 `n = 2 + 附件数`：step1 若 preUpload 检查命中返回 `"PRE_UPLOAD"`，中间步走
  `upload:prepare` / `upload:attach`（`k/p/g/f/i;->a(draftId,name,size)` 等，`k/p/g/g/y` 负责 `{"opt":"upload"|"check",...}`），
  **纯文本/HTML 发信不需要，脚本未实现附件上传**。

## 8. 邮件管理（svc=128，实测）

- `mbox:deleteMessages`：`{"ids":[...]}`（进已删除；草稿箱里的直接删除）。
- `mbox:updateMessageInfos`：`{"ids":[...],"attrs":{"fid":4}}`（移动到指定文件夹，4=已删除）。
- `mbox:updateMessageTags`：`{"ids":[...],"add"|"set"|"delete":["%st_...%"]}`。

## 9. 设备标识、注册与会话

- `device_id`：App 在 `loginone` 的 `device-id`、握手/ locate 的 `TRACE_ID`、设备注册的 `deviceId` 里使用同一个 UUID。
  脚本在会话里没有 `device_id` 时随机生成 uuid4 并随会话落盘，同一账号后续请求复用同一个值。
- **新设备注册 `wzpmmc:appinit`**（`Lk/p/g/f/j/g;->a(String)` + `Lk/p/g/g/j`，走 `s.b(Object)`）：
  appId=3、**serviceId=152**、账号 `master@master.com`，ehs 带 `FUNC_ID(256)="wzpmmc:appinit"`、
  `USERINFO(22)="3|master@master.com"`；body 是设备信息 JSON（`Lk/p/n/t0`）：

  ```json
  {"deviceId":"<uuid>","devType":"android","appVersion":"7.19.1","configId":3}
  ```

  响应 `{"code":200,"data":{"masterfp":"<218 字符>","sdid":"<16 位数字>","checkLmm":false}}`。
  把 `masterfp`/`sdid` 写回会话后，`loginone` 的 ehs 就会带上 `masterfp(275)`、`sdid(277)`。
- **风控**：未登记的随机 `device_id` 直接调 `loginone` 会返回 `{"result":false,"cause":"OM_RETURN_RISK","bizVerifyInfo":"..."}`；
  先 `appinit` 再登录即可通过（实测全新 uuid + 新 masterfp/sdid 一次成功）。
- `masterdi(276)`：`Lk/p/g/f/g/j/t/b;->a()` 拼的 JSON（`deviceId / ursfp / ydfp / devType / appVersion / configId /
  appClsName / pmClsName / md5Sign`，`md5Sign` 是 APK 签名证书字节的 md5）。实测 `loginone` 不带 `masterdi` 也能成功，脚本不生成它。
- 会话文件：`$NE_WZP_HOME/sessions/ne_session_<account>.json`（默认 `~/.ne_wzp/sessions/`），
  包含 `device_id / masterfp / sdid / sid / cookie / host / xhost / sess_token / auth_token / coremail_token /
  mixmail_token / ntessess_token` 等 —— 登录态凭据等价于账号登录态，只留在本机。

## 10. 参考实现位置（APK 混淆类）

| 类 | 作用 |
|---|---|
| `k/p/f/u/c/a/a,d` | WZP 帧编解码 |
| `k/p/f/u/a/a..g` | 握手、RSA 公钥 keystore（`wzp.res`）、`RSA_PUBKEY_MD5` |
| `k/p/f/u/b/a..d` | 消息基类、加密/压缩标记、分块 |
| `k/p/f/c/k/j/a`、`k/p/f/c/k/r/d` | 出站/入站分块（`CHUNKED_STATUS_FLAG` 1/2/0，最大 737280 字节） |
| `k/p/g/g/s` | 请求发送（`b(cb,obj)`→svc 128；`a(cb,obj)`→svc 4） |
| `k/p/g/g/q` | `WZPMRequestMessage`（ehs：FUNC_ID/SID/COOKIE/REQ_HOST/USERINFO） |
| `k/p/g/g/w`、`k/p/g/g/k` | 流式请求 + `wzpm:getMessageData`（`REQ_EXT_JSON={"mid","part","offset"}`） |
| `k/p/g/f/d` | `loginone` 响应解析（`d$b` 字段映射） |
| `k/p/g/f/i` | compose 组包（attrs / 附件分步） |
| `k/p/g/f/j/b`、`n` | `ComposeRequest` / `DraftRequest` 状态机 |
| `com/netease/mailwzp/wmsvr/*` | `WmsvrFolder` 等：listMessages / getMessageInfos / asyncReadMessage 请求结构 |
