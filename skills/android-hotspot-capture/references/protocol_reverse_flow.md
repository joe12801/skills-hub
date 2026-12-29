# App 协议逆向标准方法：从域名归类到登录链还原、签名加密与设备指纹

当你已经拿到 HTTP 明文（通过 keylog 解密，或通过 Java 加密 hook 拿到加密前后的数据）后，按本文流程把「一堆抓包记录」整理成「可在 Python 里复现的协议规范」。不要一上来就逐个包硬啃，先结构化分类再逆推流程。

## 目录
1. 阶段划分：建立「时间线 → 域名 → 接口 → 单次业务流程」四层视图
2. 登录链与会话链还原方法（通用模型）
3. 参数与密文特征识别表（一眼判断 MD5 / RSA / AES / HMAC / Base64 / hex）
4. 签名（`sign` / `sig`）逆向套路与验证
5. 密钥来源排查：`shared_prefs`、服务端下发、硬编码与握手协商
6. 设备指纹、风控与限速规则（写客户端最容易翻车的地方）
7. 会话与凭据安全保存规范
8. 交付物模板：`PROTOCOL_NOTES.md`

---

## 1. 四层视图：先分类，再串流程

### 第 1 层：时间线（把用户动作与网络请求对齐）
抓包时就记录用户操作时间点（精确到秒），例如：
```
t+02s  冷启动 App
t+08s  进入「我的」页面
t+15s  点击「密码登录」弹窗出现
t+22s  输入密码点击「登录」
t+25s  弹出滑块 / 进入首页
```
抓完后在 `http_summary.txt` 或 `http_dump.txt` 里按时间戳把请求排开。找不到对应关系时，**让 App 静置 60 秒抓一段「纯心跳/后台轮询」**，之后凡是只在操作时出现的请求就是业务请求，每 30s/60s 固定出现的就是心跳或轮询（通常可以最后实现或只发最小保活）。

### 第 2 层：域名分组（用 `*.domains.txt`）
把域名归类（核心业务 API、账号认证域、媒体 CDN、统计埋点、推送 SDK、厂商 push），**先只保留核心业务与账号域**。很多时候登录、发验证码、拉配置分别在不同子域名（如 `passport.xxx.com`、`api.xxx.com`、`captcha.xxx.com`），漏掉某个子域会导致流程断链。

### 第 3 层：接口卡片（每个接口建一张小表）
对目标接口记录：
- **URL 与 Method**：GET / POST / WebSocket / HTTP2 流。
- **Query 参数**：顺序是否固定、是否有 `_ts` / `timestamp` / `nonce` / `sign`。
- **Header**：`Host`、`Content-Type`（`application/x-www-form-urlencoded` 还是 `application/json` 还是自定义二进制）、`User-Agent`、`Cookie`、`Authorization`、自定义设备头（如 `x-device-id`、`cuid`、`client-ip`）。
- **Body 编码**：普通表单（`a=1&b=2` 还是 `a=1%26b%3D2` URL 编码嵌套）、JSON、Base64/hex 包裹的密文、Protobuf、MessagePack、纯自定义二进制（看前 4/8 字节是否有 magic header 与版本号、长度字段）。
- **响应结构**：外层 JSON 信封（`code` / `errno` / `status` / `error_code` + `message` + `data`），`data` 里是不是又是一段加密串（双层嵌套很常见）。注意：业务错误码 `errno != 0` 经常 HTTP 状态码仍然是 **200**，不能只看 200 就当成功。

### 第 4 层：会话状态流转图
画出「哪个接口返回的值被后面哪个接口当请求参数用掉了」。这是逆向的核心：**抓包里某个奇怪的 32 位 token，几乎一定在前面某个接口响应、某个 Cookie、或某个 `shared_prefs` 文件里出现过**。用 Grep 在 `http_dump.txt` 全文搜这个值（把中间打码保留前后各 6 位搜），能立刻定位它的来源！

## 2. 登录链还原方法（通用模型）

绝大多数 App 密码/验证码登录链都是由下面 4~6 个原子步骤排列组合而成（以常见某网盘/邮箱/账号体系的 `antireplaytoken → cap/init → 登录` 模型抽象说明）：

```
[0] 预检/初始化（可选但常带关键状态）
      例如: 取 anti-replay token、拉验证码/风控初始化配置（cap/init）、取 RSA 公钥或服务器公钥种子
      产出: token_pre / session_cookie_init / server_time_offset
            │
            ▼
[1] 密码/敏感字段加密
      明文密码 + 固定盐/时间戳前缀 + 服务端 RSA 公钥（或 ECDH 协商密钥） → RSA 分块 / AES / ECDH → Base64/hex
      产出: password_enc / encrypted_key
            │
            ▼
[2] 发送凭证 + 设备指纹 + 签名
      参数: u / username、password_enc、设备标识(cuid/zid/device_id)、渠道、版本、时间戳
      签名: sig = md5( 参数按 key 排序拼接 + "&" + sign_key ) 之类
            │
            ▼
[3] 分支风控判定
      ├─ 直接成功: 返回 BDUSS/STOKEN 类会话 Cookie 或 session_id/token + uid
      ├─ 需要验证码: errno/code 指示图片验证码或滑块 → 取验证码图片(vcode_img) → 带 vcode/vcode_str 重发 [2]（注意重发时 sig 要重算，密码密文若含随机数也要重加密！）
      └─ 需要短信二次验证: 返回手机号掩码与 ticket → 请求发码接口 → 用户给验证码 → 提交验证接口换正式会话
            │
            ▼
[4] 会话落地与验证
      拿返回的 Set-Cookie / session token 调一个轻量只读接口（如查询个人信息 / loginStatus / 容量信息），返回账号 ID 匹配且非游客即确认登录态有效
```

**关键陷阱**：
- **时间戳与会话绑定**：很多登录接口要求第一步拿到的 `token_pre` 与第二步登录在同一个 `Cookie`/会话上下文中发送（`session.cookies` 必须全程共享一个 HTTP Session，不要每次请求新建 session 丢 Cookie）。用 Python `requests.Session()` 或 `curl_cffi.Session()` 复用同一个连接池与 CookieJar。
- **每次重发必须重算**：带时间戳、nonce、随机 padding 的密文，重试时原样复制旧 body 会报「签名过期 / token 无效 / 重放」。写 Python 客户端时必须把「生成参数 → 加密 → 算 sign」写成一个每次请求都调用的纯函数，绝不把抓包里的最终 `sign` 字符串写死在代码里。
- **滑块/图形验证码**：第一次实现时**不要**急着全自动过滑块。先把「遇到验证码错误码 → 保存验证码图片到本地 → 让用户人工识别输入（或用平台允许的打码方式）→ 自动带着验证码重发登录」的半自动链路跑通并落盘 Cookie，之后每次复用 Cookie 就不需要每次登录了。

## 3. 参数与密文特征识别表

| 外观特征 | 长度/形态 | 高度疑似 | 怎么验证 |
|---|---|---|---|
| 32 位小写十六进制 | `[0-9a-f]{32}` | MD5（或 16 字节 AES 块 hex） | Java 模板里搜 `MessageDigest` 事件；无 key 多为 MD5；固定输入得固定输出、雪崩效应 |
| 40 位 hex | `[0-9a-f]{40}` | SHA-1 / HmacSHA1 | Java 模板搜 `SHA-1` / `HmacSHA1` |
| 64 位 hex | `[0-9a-f]{64}` | SHA-256 / HmacSHA256 | Java 模板搜 `SHA-256` / `HmacSHA256`（有 key 的就是 HMAC） |
| 128 / 256 / 512 位 hex | 恰好 128、256、1024 位 hex | AES 密文块 hex（16B=32hex；128B=256hex）或 RSA 密文（RSA2048 = 256B = 512hex） | 看 hex 长度能否被 32 整除（AES 16B 倍数）；RSA 密文每块 hex 长固定且对同一输入（PKCS1 有随机填充，每次不同！ECB/NoPadding 同输入同输出） |
| 尾部带 `==` 或 `=`，含 `+` `/` | Base64 字符串（注意 URL 传输时 `+` 被转成 `%2B` 或空格！） | Base64(AES/RSA 密文) 或 Base64 后的某种编码 | 先做 `urllib.parse.unquote_plus`（注意坑：`+` 在表单解码会变空格，先 unquote 再替换空格为 `+`）再 `base64.b64decode`，看解码后字节长度是否是 16 的倍数 |
| 长度总是 16 的倍数，同样前缀输入产生同样前缀输出 | 分组对称加密 | **AES-ECB** | ECB 特性：两个请求前 16 字节参数相同则密文前 32 位 hex 完全相同！**ECB 不需要 IV**，只需要 key |
| 首块 16 字节总变，后面块长固定 | 随机 IV 或 CBC | **AES-CBC**（IV 常拼在密文前 16 字节一起 Base64） | 看前 16 字节是否变化，把它当 IV 用其余字节解密试试；Java hook `ivHex` 直接确认 |
| 每次长度可变且带 `{"...":"..."}` 或 `uid=` 前缀 | RSA 分块或自定义 TLV | RSA / 自定义序列化 | 搜 `Cipher` hook 或 native `pack` 函数 |

**URL 编码深坑**：
- `application/x-www-form-urlencoded` 传输时，`+` 表示空格，字面量 `+` 必须编码成 `%2B`。如果你先 `unquote_plus` 会把密文里的 `+` 变成空格导致 Base64 损坏。用 `urllib.parse.parse_qsl(body, keep_blank_values=True)` 后再检查，或手动 split `&` 后只 `urllib.parse.unquote`（不 plus 转空格）看原始值。
- 签名拼接时参数**有没有做 URL 编码**是 sign 算不对的头号原因：有些 App 是对原始值拼接算 sign 再 URL encode 发送，有些是对 URL encode 后的字符串算 sign。用已知的一次抓包输入在 Python 里两种都算一遍对比真实 sign，立刻知道是哪种。

## 4. 签名（`sign` / `sig`）逆向套路与验证

### 4.1 最常见的签名公式
1. **参数排序拼接 + 加盐 MD5/SHA**（最常见）：
   - 把所有非空参数（排除 `sign`/`sig` 自身；有时也排除图片二进制 `file` 等字段）按 **key 字典序（ASCII 升序）** 排序；
   - 拼成 `k1=v1&k2=v2&...` 或直接 `k1v1k2v2`（注意分隔符有没有 `&`、末尾有没有多拼一个 `&`）；
   - 末尾或开头加上固定 `sign_key` / `secret`（如 `... + "sign_key=" + key` 或 `key + "&" + query`）；
   - 算 MD5（小写或大写 hex）或 SHA1。
2. **路径参与签名**：拼 `POST` + `\n` + `path` + `\n` + query（常见于云存储类 REST API）。
3. **嵌套参数特殊排序**：某些支付 SDK 会把参数按字典序拼完后 MD5 再 RSA 私钥签名（验签方用公钥验，这种私钥就在客户端本地 `shared_prefs` 或 assets 里）。

### 4.2 用工具快速定位（不用肉眼翻几十个 dex）
1. **先搜字符串参数名**（假设抓包里参数叫 `sig` 或 `sign_key`）：
   ```bash
   python "{baseDir}/scripts/dex_search.py" --apk base.apk find-string "sig" --class-prefix Lcom/<目标包路径>/ --context 12 --out ./work/find_sig.txt
   ```
2. **搜通用哈希/摘要与排序调用点**（签名函数几乎都会调 `TreeMap` 排序或 `MessageDigest.getInstance("MD5")`）：
   ```bash
   python "{baseDir}/scripts/dex_search.py" --apk base.apk find-string "Ljava/util/TreeMap;-><init>(" --class-prefix Lcom/<目标包路径>/ --context 20 --out ./work/tree_map.txt
   python "{baseDir}/scripts/dex_search.py" --apk base.apk find-string "->digest(" --context 15 --out ./work/digest_hits.txt
   python "{baseDir}/scripts/dex_search.py" --apk base.apk find-string "MD5" --context 10 --limit 20 --out ./work/md5_hits.txt
   ```
3. **找到方法后用 `show --static-values` 看静态盐值**，再顺藤摸瓜看它把结果交给谁：
   ```bash
   python "{baseDir}/scripts/dex_search.py" --apk base.apk show Lcom/example/http/ParamsUtil; --method addSign --static-values --max-ins 1000 --out ./work/addSign.txt
   ```
4. **看 smali 时重点看**：
   - `const-string vX, "..."`：盐值、分隔符、固定字段名全在这里；
   - `invoke-static ..., Ljava/util/Collections;->sort(...)`：排序；
   - `StringBuilder` 的一串 `append`：拼接顺序与分隔符（注意 smali 里寄存器复用容易看晕，这时**直接上 Frida RPC hook 这个方法**看输入输出最快）：
     在 Java agent 里 hook `signMethod`，`onEnter` 打印 `arguments` 每个参数的 `toString()`，`onLeave` 打印返回值 `retval.toString()`，一次就拿到「原始待签字符串 → 最终签名」的精确映射，省得人工把 smali 读反。

5. **验证标准**：拿 3 组不同时间、不同业务参数的抓包记录，用你的 Python 签名函数算出的结果与抓包 `sign` **3 组全部逐字符相等**，才算真正破解，只碰对 1 组可能是巧合（例如漏了某个恰好空的参数）。

## 5. 密钥来源排查：`shared_prefs`、服务端下发、硬编码与握手协商

当你用 Java hook 抓到了 AES keyHex，但换台手机或清数据重装后 key 变了，说明密钥**不是写死的**，而是本地生成或服务端下发的。

| 密钥来源 | 特征 | 怎么找 |
|---|---|---|
| **代码硬编码 / 资源文件** | 每次启动、任何设备 key 都一样 | DEX `find-string` 搜 keyHex 的前 8~16 位；或搜 assets 下 `.json`/`.properties`/`.dat` 文件 |
| **`shared_prefs` 本地持久化**（极常见：首次启动随机生成 AES key 存本地，再用 RSA 公钥加密这个 key 发给服务端） | 同一台手机固定不变，卸载重装/换设备就变；RSA 密文每次固定带一个长 `sk`/`secret` 参数 | 有 Root 时拉取私有配置目录（见下面命令），用 Grep 搜 keyHex 或 `<string name=` |
| **服务端接口下发** | 某个 init/config 接口响应里返回 `key`/`session_key`/`token_key` | 在 `http_dump.txt` 里 Grep 搜 keyHex（或它的 Base64 形式） |
| **握手协商（ECDH / X25519 / RSA 换 AES）** | 启动时客户端发公钥给服务端，服务端回一段密钥材料，之后双方算出对称密钥 | hook 对应 ECDH 协商类（搜 DEX `KeyAgreement` 的 `doFinal` 调用）或 hook 协商完成后生成 key 的函数 |

### Root 拉取 `shared_prefs` 实操（只读、不改手机数据）
Android 11+ 直接 `adb shell cat /data/data/...` 有时遇到 SELinux 限制，用 `su -c cat` 管道重定向最稳（`adb exec-out` 避免 PTY 换行转换把 `\n` 变成 `\r\n` 损坏二进制）：
```bash
# 1) 列出目标 App 的 shared_prefs 文件名（确认存在哪些配置）
adb -s <serial> shell "su -c 'ls /data/data/<包名>/shared_prefs/'"

# 2) 把单个 XML 拉到本地分析目录（文本文件用 exec-out 拉流写入本地文件）
mkdir -p ./work/prefs
adb -s <serial> exec-out "su -c 'cat /data/data/<包名>/shared_prefs/xxx.xml'" > ./work/prefs/xxx.xml
```
- **读 `shared_prefs` 也要脱敏**：里面常有真实手机号、uid、token、Cookie。只提取你需要的密钥常量名和算法结构，不要把整份 XML 贴到聊天或提交进 git。
- **安卓 Keystore 硬件密钥**：如果密钥由 Android Keystore 生成（key 存在 TEE 里不可导出，只能通过 `KeyStore.getInstance("AndroidKeyStore")` 拿 key 对象调 `Cipher`），`shared_prefs` 里找不到 keyHex，但**本技能 hook `Cipher.init` 依然能拿到每次运行时真正传进去的 SecretKey**（如果 App 用 `SecretKeyFactory`/`key.getEncoded()` 或直接传给 Cipher，有时能拿到 bytes；若 KeyStore key 不允许 export `getEncoded()` 返回 null，则**直接 RPC 调用 App 的加密方法**最省事，不要去硬抠硬件密钥）。

## 6. 设备指纹、风控与限速规则（写客户端最容易翻车的地方）

很多开发者「签名 100% 对、密码加密也对」，Python 一跑还是报「账号异常 / 操作频繁 / 环境不安全」。原因几乎都在这一节：

### 6.1 一账号固定一套设备指纹（隔离原则）
- App 在首次启动时会生成若干设备标识，常见参数名：`cuid`、`zid`、`device_id`、`android_id`、`imei`（新系统常拿不到真 IMEI 用模拟值）、`uuid`、`oaid`、`serial`。它们常由 `imei + mac + android_id` 做 MD5 或随机 UUID 生成，然后**存进 `shared_prefs`**。
- 你从测试手机抓包拿到的 `cuid/zid` 与你 Python 脚本里随便编的 `android_id` **必须一致或来自同一套生成逻辑**，否则服务端认为「同一账号在两台完全不同的陌生设备上同时登录」→ 直接踢下线或风控。
- **多账号客户端的铁律**：
  - 给每个账号维护一个独立的本地 profile 目录（例如 `~/.cache/<项目>/accounts/<账号别名>/device.json`），里面固定保存该账号的 `cuid`、`zid`、`device_id`、UA、分辨率等；
  - 该账号后续所有请求、Cookie/session 文件**只在这个 profile 目录读写**，绝不两个账号共用一份设备指纹；
  - 同一账号**不要同时**在手机 App 和你的 Python 脚本里高频交替操作（尤其定位差异大的两个 IP），容易互相顶号或触发设备保护。

### 6.2 IP 与 TLS/HTTP 指纹
- **IP 因素**：家庭宽带/手机流量 IP 通常比机房（云服务器、海外 VPS）IP 风控评分好得多。如果手机在家里正常登录、Python 部署到海外机房立刻触发滑块或 `400706`（账号受限类错误），那就是 IP 信誉问题，不是代码写错。解决：给 Python 客户端配与手机相同地域的出口代理，或先在本机家庭网络环境验证。
- **TLS 指纹（JA3/JA4）**：某些大厂风控会检查 TLS ClientHello 指纹（Python `urllib`/`requests` 默认指纹一眼被识别为脚本）。如遇到纯代码无误仍 403/滑块，可换 `curl_cffi`（`Session(impersonate="chrome120")` 等）模拟常见浏览器/OkHttp 的 TLS 指纹试试，但**优先靠固定设备指纹与会话降低风控触发率**，不要过度对抗平台安全策略。

### 6.3 限速与错误码处理
- 短信验证码发送接口通常有严格冷却（60s~120s）和单设备/单 IP 每日上限。**测试发码接口前先看响应是否已发成功，不要写循环重试连发**，一次触发上限会锁手机号 24 小时。
- 批量任务加固定间隔（如每个请求间隔 ≥2~5 秒）与指数退避（遇到 `429`、超时或「操作频繁」类 `errno` 时 sleep `5s, 15s, 45s` 后停止而非无限重试）。
- 把业务错误码整理成对照表：`errno == 0` 成功；`errno == X` 需要图片验证码；`errno == Y` 需要短信二次验证；`errno == Z` 密码错误；`errno == W` 设备/账号被风控。**遇到风控码立即停止自动重试并报告给用户**，继续撞只会加重封禁。

## 7. 会话与凭据安全保存规范

1. **保存内容最小化**：只保存复用必需的 Cookie/token（如 `session.cookies` 序列化 + 必要 header token）与过期时间 `expires_at`；不要把用户密码明文落盘（除非用户明确要求做自动重登工具，且文件权限设 600）。
2. **保存位置**：
   - 默认放用户目录下的私有缓存目录，如 `~/.<项目名>/sessions/<账号脱敏标识>.json` 或 `~/.cache/<项目名>/`。
   - **绝不**放在 `skills/` 技能目录、APK 解包目录或 git 仓库目录里（`skills-hub/scripts/pack_skill.py` 虽然会自动排除 `assets/config.json` 并扫 PAT/私钥，但 Cookie/session 不能指望打包器帮你兜底）。
3. **跨会话记忆脱敏**：写入 `.workbuddy/memory/` 或项目 README 的只能是「会话文件保存在 `~/.xxx/sessions/` 下，如何运行 `--check` 检测会话是否有效」，**绝不把 session.json 里的 token、Cookie、skey 原值写进 memory 文件**。

## 8. 交付物模板：`PROTOCOL_NOTES.md`

每次协议逆向收尾时，在工作目录写下面这份模板（**示例值用虚构值，真实 token/密码打码或省略**）：

```markdown
# <App 名称> (<包名>) v<versionName> 协议笔记

## 1. 环境与结论边界
- 测试设备/Root 情况、抓包方式（热点 keylog / Java hook）、抓包日期。
- 已验证可用：列出哪些接口已用纯 Python 复现成功（含只读验证证据）。
- 未解决/限制：滑块、设备绑定、心跳要求等。

## 2. 域名与接口分工
| 域名 | 用途 | 备注 |

## 3. 通用请求要素
- Base URL、必需 Header（UA 原样记录字符串）、Content-Type、Cookie 来源。
- 公共参数表：参数名 | 含义/生成方式 | 示例（虚构）。

## 4. 加密与签名算法（已用 Python 离线复算验证）
- 密码加密：算法/模式/padding/公钥来源/编码方式 + Python 等价代码片段。
- 会话密钥/业务字段 AES：key/iv 来源与存储位置 + Python 等价代码。
- sign 公式：精确到排序规则、分隔符、URL 编码顺序、盐值（盐值若非敏感硬编码可记录，来自用户账号的私盐脱敏）。
- 1 组脱敏对拍测试向量：固定输入参数 + 固定时间戳 + 期望 sign / 密文（用于回归测试！）。

## 5. 核心接口流程
- 登录链：接口 URL → 前置依赖 → 关键参数 → 响应关键字段 → 风控分支 errno。
- 业务接口 1：URL、参数、签名覆盖范围、响应 JSON 结构。

## 6. 设备指纹与风控
- 设备标识字段清单及生成/存储位置；本账号固定 profile 保存路径。
- 已知限速/冷却/封控 errno 表。
```
