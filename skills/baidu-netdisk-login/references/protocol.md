# 百度网盘 App 登录协议（netdisk 13.40.4 / sapi 9.16.1.9）

从抓包 + APK 还原并实测通过的登录链。本文只记录协议事实与参数，不含任何真实账号数据。

## 1. 请求链路

| 步骤 | 方法 | URL | 关键参数 | 返回 |
|---|---|---|---|---|
| 反重放时间 | GET | `wappass.baidu.com/wp/api/security/antireplaytoken?appid=1&clientfrom=native&tpl=netdisk&time=<ts>&tt=<ts*1000>` | — | `{"errno":110000,"errmsg":"","time":"<serverTime>"}` |
| 能力初始化 | POST | `passport.baidu.com/cap/init` | `ver=2, cuid, clientid, app_version, ak, clientfrom=native, scene=test, tpl=netdisk, sdkversion, zid, refer, appid=1, sdk_version, client=android, _=<ms>` | `{"code":0,"data":{"tk","as","ds","ls","conf"}}` |
| 手机号状态 | POST | `wappass.baidu.com/wp/api/security/getphonestatus` | `username=RSA(手机号)` + COMMON | `errInfo.no=0` 已注册 / 非 0 未注册 |
| 发短信 | POST | `wappass.baidu.com/wp/api/login/sms` | `username=RSA(手机号), k=tk, s=ds` + COMMON + `vstrswitch=1` | `errInfo.no=0` 发送成功 |
| 短信登录 | POST | `wappass.baidu.com/wp/api/login` | `username=RSA(base64(手机号)), sms=1, smsvc=<码>` + COMMON | 成功：`data.bduss`、`data.xml`（含 `stoken_list` 的 `netdisk#<STOKEN>`） |
| 密码登录 | POST | `wappass.baidu.com/wp/api/login` | `username=RSA(base64(账号)), password=RSA(密码 + serverTime), k=tk, s=ds` + COMMON + `isphone=0` | 同上 |

- `cap/init` 的 `refer` 形如 `https://wappass.baidu.com/static/activity/pass-machine.html?clientfrom=native&client=android&ak=<AK>&type=null&scene=test&timestamp=<ms>`，请求头需带同一个 `Referer`。
- 所有 POST 都是 `application/x-www-form-urlencoded`，带 `sig` 字段。

## 2. 签名 sig

```
sig = md5( "".join( for k in sorted(params) if k != 'sig' and v not in (None, ''):
                     k + "=" + java_urlencode(v) + "&" )
           + "sign_key=" + SIGN_KEY )
SIGN_KEY = 0c2d71b9d3aee3947c59a7480df05e85
```

- `java_urlencode` 等价于 `urllib.parse.quote_plus(s, safe='*')` 并把 `~` 换成 `%7E`（Java `URLEncoder`：空格变 `+`，`*` 不编码，`~` 编码）。
- 空值参数不参与签名，但请求里可以保留（服务端同样忽略空值）。

## 3. RSA（PwdRSAEncryptor.encryptString）

- 公钥硬编码：模数 N 为 510 字节（2040 位）大整数，`e = 65537`。
- 明文 UTF-8 字节按 **510 字节**分块，不足补 `\x00`；每块按 **小端** 读成整数，`c = pow(block, e, N)`。
- 每块输出大写十六进制（奇数长度前补 `0`），多块用单个空格连接。
- `flag=True`：先 `base64(明文)` 再 RSA（`username` 在 **登录** 接口用这个）。
- `flag=False`：直接 RSA（`username` 在 **发码 / 手机号状态** 接口用这个；`password` 也用它，且明文是 `密码 + serverTime`，serverTime 来自 `antireplaytoken` 的 `time` 字段）。

## 4. 公共参数（COMMON）

```
logLoginType=sdk_login  clientfrom=native  enableExternalWeb=0  nalogin=1
sdkversion=9.16.1.9  sdk_version=9.16.1.9  isEncrypted=1  client=android
supFaceLogin=1  alg=v3  adapter=3  scanface=1  tpl=netdisk  cv=170601
appid=1  liveAbility=1  support_photo=1  app_version=13.40.4
```

- 密码登录追加：`isphone=0  needNaNextUrl=1  loginmerge=1`
- 发码追加：`vstrswitch=1`
- 短信登录追加：`sms=1  needNaNextUrl=1`
- 每次请求还会带：`cuid, clientid(=cuid), zid, session_id=md5(uuid+ms), time=<秒>, t=<毫秒>`
- UA：`cap/init` 与 `antireplaytoken` 用 `Dalvik/2.1.0 (Linux; U; Android 8.0.0; MI 5s Plus MIUI/V11.0.2.0.OBGCNXM)`；wappass 的 POST 用 `tpl:netdisk;android_sapi_v9.16.1.9`。

## 5. 设备指纹

| 字段 | 形态 | 说明 |
|---|---|---|
| `cuid` / `clientid` | 32 位大写 hex（16 字节） | 客户端随机生成，同一账号固定复用 |
| `zid` | 约 87 字符 base64url（65 字节随机数） | 服务端接受客户端自造值；每次登录不变即可视为同一设备 |
| UA | 固定字符串 | 与 `cuid/zid` 一起构成设备身份 |

- 设备指纹只影响风控（是否弹滑块），**不是登录凭据**；能脱离账号密码/验证码单独使用的只有 `BDUSS`/`STOKEN`。
- 实测：全新随机 `cuid` + 随机 `zid` 直接过 `cap/init`，无需预热。

## 6. 会话与网盘接口

登录成功后的会话字段：

| 字段 | 来源 | 说明 |
|---|---|---|
| `bduss` | `data.bduss` | 192 字符，百度账号登录态核心 Cookie（实测 expires 到 2035 年，服务端可随时作废） |
| `stoken` | `data.xml` 中 `netdisk#<hex>` | 64 位 hex，网盘接口必需 |
| `bdstoken` | `md5(bduss)` | 写操作校验用；`loginStatus` 会另发一个不同的值，两者都可用 |

最小可用 Cookie：`BDUSS=<bduss>; STOKEN=<stoken>`。

常用接口（`clienttype=0&app_id=250528&web=1`）：

- `GET https://pan.baidu.com/api/loginStatus` → `errno=0` 时 `login_info`/`data` 里有 `uk`、`username`、`vip_level`。
- `GET https://pan.baidu.com/api/list?dir=/&order=name&desc=0&num=100` → `list[]`（`isdir`、`size`、`server_filename`、`server_mtime`）。
- App 与网页版共用 `BDUSS` 会话；差异只在登录协议（App 硬编码公钥 + 分块 RSA + sig + 设备指纹 + stoken_list 含 `netdisk#`）。

## 7. 风控与错误码

| 现象 | 含义 | 备注 |
|---|---|---|
| `cap/init` 返回缺 `tk`/`ds` | 要滑块/图片验证 | 脚本抛 `NeedCaptcha`，退出码 2 |
| `200010` | 验证码已失效 | 一次性，提交即消耗 |
| `400011` | 验证码错误 | — |
| `50014` | 发码过频 | 同号 60s / 全局 180s 冷却，`--force` 可跳过但不建议 |
| `400706` | 账号因违反百度用户协议被限制登录 | 账号级封禁；原始返回带 `appealurl`，与设备/IP/脚本无关 |
| `230051` | 手机号格式有误 | 通常是 `username` 的 base64 flag 用错 |

触发滑块的主要因素：账号自身风险（新号、异地、改密、被举报）、一设备短时间登多号、代理/机房 IP、发码过频。干净账号 + 独立设备指纹 + 正常节奏通常直接放行。
