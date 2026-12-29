# 协议与逆向参考

## 1. 设备身份包

| 字段 | 来源 / 算法 |
|---|---|
| `etag` | 8 位大写字母数字随机 ID，等价于明文 `pdd_id` |
| `pdd_id_v1` | `Base64(RC4(etag.encode(), KEY))`，`KEY = b"bANoelxRIifGL8dUr5zc2ncyYkebkUkd"` |
| `lat` | `"TNT7" + 45 位大写字母数字 + "123cd5e"` |
| `api_uid` | `Base64(os.urandom(16))`，放进 `cookie: api_uid=...` |
| `mobile_id` | 21 位数字字符串；登录响应会返回服务端分配的 `mobile_id` |
| `anti-token` | Unicorn 离线执行 `libpdd_secure.so` 的 `DeviceNative.info4` |
| `user-agent` | 必须与 SO 内嵌设备指纹一致（见 `pdd_secure_emu.py` 的 `PROPS`） |

反汇编出处（classes5.dex）：

- `Luc2/f0.t`：`pdd_id_v1 = Base64(RC4(pdd_id.getBytes(), KEY))`
- `Luc2/f0.D`：`pdd_id = RC4(Base64Decode(pdd_id_v1), KEY)`
- `yc2/a.k/o`：标准 RC4（KSA + PRGA）
- `Luc2/h.M`：`etag = pdd_id`；`anti-token = SecureNative.info4(DeviceNative)`
- `Luc2/q0`：Dalvik 描述符 `Luc2/q0;` 对应的 Java 类为 `uc2.q0`（`L...;` 是描述符，不是包名）

## 2. `libpdd_secure.so`（拼多多 App 8.35.0 arm64）

关键地址（虚拟地址偏移，`BASE = 0x40000000`）：

| 符号 / 地址 | 作用 |
|---|---|
| `JNI_OnLoad = 0xad1c` | 初始化；离线执行时**不要**直接重放，会 abort |
| `RegisterNatives = 0x2558c` | 动态注册入口 |
| `DeviceNative.info4 = 0x23bb8` | 短 `anti-token`（`2ai...`，47 字符），所有业务接口使用 |
| `DeviceNative.info3 = 0x20030` | 长 `anti-token`（`2ai...`，88 字符） |
| `SecureNative.o(Context, Long, String)` | 转发到 `DeviceNative.info4` |
| 长 token → `SecureNative.b` | 转发到 `DeviceNative.info2` |
| `x-p1` → `SecureNative.sdr` | 当前登录/果园接口不需要 `x-p1`，直接移除 |
| `0x202a4(w5=0)` | info4 内部核心分组加密 + 自定义 base64（前缀 `2ai`） |

离线执行方式：

- 仅加载 `PT_LOAD` 段、处理 `R_AARCH64_RELATIVE(1027)` / `GLOB_DAT(1025)` / `JUMP_SLOT(1026)` / `ABS64(1024)` 重定位
- **不运行 `.init_array`**（`PDD_RUN_INIT` 未设置时跳过），否则破坏 `.data` 静态种子状态
- 为 libc 导入和 `JNIEnv` 表提供 Python 桩；`NewStringUTF(167)` / `GetStringUTFChars(169)` / `FindClass(6)` / `GetMethodID(33)` / `ReleaseStringUTFChars(170)`
- 真机 Frida 直调比对结论：同一 `ts/host` 下前 18 字节（base64 前 24 字符）逐字节一致，末 16 字节为真机随机 nonce，无法也无需复刻

## 3. 接口清单

### 登录链

| 接口 | 说明 |
|---|---|
| `POST https://api-shb1.pinduoduo.com/api/sigerus/mobile/code/request?pdduid=` | 新设备发码；成功返回 `{"mobile_des":"138****8000","need_call":false}` |
| `POST https://api-shb1.pinduoduo.com/api/sigerus/login_mobile` | 提交验证码；成功返回 `uid`、`uin`、`access_token`、`acid`、`mobile_id` |
| `POST /api/sigerus/skip_risk_verify_check` | `login_verification_owner_*.js` 里的跳过风控检查，实测返回 `403/110000`，不可用 |
| `POST /api/phantom/user_verify` | 真滑块通过链（`result:true`），配合发码接口使用 |

### 订单与物流

| 接口 | 说明 |
|---|---|
| `POST https://api-shb1.pinduoduo.com/api/aristotle/order_list_v4?type=all&pdduid=<uid>` | 订单列表，body `{"size":"20","offset":"0","type":"all"}` |
| `GET https://api.pinduoduo.com/order/<order_sn>/shipping?query_type=1&scene_type=1&pdduid=<uid>` | 单笔物流轨迹 |

### 多多果园

| 接口 | 说明 |
|---|---|
| `POST /api/manor/mission/list?pdduid=<uid>` | 刷新 `tubetoken`，返回 `water_amount`、`mission_list` |
| `POST /api/manor/mission/complete/gain?ts=<ms>&pdduid=<uid>` | 定时领水滴，`mission_type=36155`，每天 3 次、每次 15~20g |
| `POST /api/manor/common/water/gain?pdduid=<uid>` | 活动领水，`type=33` 对应新版浇水 PK |
| `POST /api/manor/water/cost?pdduid=<uid>` | 浇水，`cost_water_from=33`、`cost_water_amount=50` |
| `POST /api/manor-query/assist/mission?pdduid=<uid>` | 助力任务档位，`mission_type=37169` |
| `POST /api/fun-gateway/query/inactive/friend?pdduid=<uid>` | 可邀请好友（每人 +50g） |

果园请求必须带 `tubetoken` 并沿响应中的新 `tubetoken` 轮换；`pdd_client.py` 按 uid 落盘维护 `tubetokens.json`，多账号互不串号。

## 4. 风控要点

- `54001`：与手机号、出口 IP/链路、UA 与 SO 指纹一致性相关。换新 `etag` 不一定能解，但同一套自造设备包在干净链路上可直接发码成功（实测 `need_call=false`）。
- `VerifyAuthToken`：发码风控返回的图像验证 token **绑定 etag**，跨设备或未完成滑块时不能放行；脚本按 etag 匹配缓存并附带。
- `40006`：验证码错误或已过期，需重新发码并让用户提供最新验证码。
- 会话独立性：自造设备包登录产生独立 `access_token`，与手机 App 不共用 cookie/签名；但服务端若按手机号维度限制单会话，在 App 端重登同号仍可能把 Python 会话顶掉。

## 5. 可选抓包链路（仅用于逆向新版本）

若需要分析新版 App，可用透明代理把拼多多 UID `10157` 的 80/443 DNAT 到本机桥 `192.168.137.1:8889`，桥按 TLS SNI 做 CONNECT 转发给 mitmdump `8888`，系统 CA 证书（`c8750f0d.0`）装到手机。此链路只用于提取新 SO 与抓新接口，日常运行不需要。
