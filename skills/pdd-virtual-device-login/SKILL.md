---
name: pdd-virtual-device-login
description: "纯 Python 自造拼多多 App 完整设备指纹（etag/pdd_id_v1/lat/api_uid/mobile_id + Unicorn 离线执行 libpdd_secure.so DeviceNative.info4 现算 anti-token），走 /api/sigerus/mobile/code/request 发码与 /api/sigerus/login_mobile 短信登录，拿到独立 access_token 后不连 ADB、不借 App 签名、不依赖抓包文件即可调用订单、物流、多多果园领水滴/浇水/助力任务。当用户说「用新指纹登录拼多多」「自己生成设备 ID 登录」「纯 Python 模拟拼多多登录」「不用手机做多多果园任务」「领水滴浇水」「自造设备包查订单」或需要脱离手机维持拼多多 App 登录态时使用。不适用：只查 H5 订单物流与取件码（优先用 pdd-logistics 技能，无需 SO）；需要过滑块/人脸识别等强实名风控时。"
display_name: 拼多多自造设备指纹模拟登录与果园任务
description_zh: 纯 Python 自造完整设备包 + Unicorn 离线算 anti-token，短信登录拼多多后直接跑订单、物流、多多果园领水滴与浇水，全程脱离手机。
description_en: Mint a full virtual Pinduoduo Android device fingerprint in pure Python, generate anti-token offline with Unicorn over libpdd_secure.so, log in via SMS, then run orders, logistics and Duoduo Orchard tasks without ADB or the phone.
metadata:
  version: 1.0.0
  tags:
    - pinduoduo
    - device-fingerprint
    - sms-login
    - unicorn
    - anti-token
    - orchard
agent_created: true
---

# 拼多多自造设备指纹模拟登录与果园任务

一句话：**自己造一套 Android 设备身份，纯 Python 离线算出 `anti-token`，短信登录拿独立 `access_token`，之后订单、物流、多多果园全部脱离手机直接跑。**

与 `pdd-logistics` 的区别：那个技能走手机 H5 的 `PDDAccessToken` Cookie（查单号/取件码，无需 SO）；本技能走 **App 协议栈 + 自造设备包**，能登录、能查订单物流、能跑果园任务，且登录态与手机 App 完全独立，不会互踢。

## 何时使用

- 用户要求「生成新设备 ID / 自造指纹 / 不借手机签名登录拼多多」
- 需要纯 Python 完成拼多多短信验证码登录（发码 → 提交验证码 → 落盘会话）
- 需要脱离手机、不连 ADB 地执行多多果园：刷新水量、领定时水滴、领水滴、浇水、查助力档位
- 需要沿同一会话直拉 App 订单列表 `order_list_v4` 与物流 `/order/<sn>/shipping`

不适用：

- 只要查快递单号、物流轨迹、取件码 → 用 `pdd-logistics`，不用准备 SO，速度更快
- 服务端强制滑块/实名核验且 `54001` 带 `verify_auth_token` 时，本技能只能拿到 token 并提示用户先在 App 侧完成验证，不提供打码/绕过人脸

## 五条铁律

1. **凭据绝不进仓库。** `device.json`、`sessions/*.json`、`tubetokens.json`、`verify_auth_token.json` 都保存在 `~/.pdd-virtual-device/`（或 `PDD_DATA_DIR`），包含 `access_token` / `acid` / `etag`，不得贴进对话或提交到 Git。仓库只放 `assets/config.example.json`。
2. **验证码由用户提供。** 脚本只负责 `sms-send` 与 `sms-verify`，短信验证码短时效，必须让用户本人从手机读取后传入，不要在自动化里转述猜测。
3. **UA 与 SO 内嵌设备指纹必须一致。** `pdd_secure_emu.py` 的 `PROPS`（Samsung SM-G9750 / Android 9）与 `pdd_client.py` 的 `USER_AGENT`（MI 5s Plus / phh_android_*）、`X_PDD_QUERIES` 是一套配套值；改动任一处都会触发 `54011` / `54001`。
4. **`Mint` 必须是进程内单例。** `build()` 依赖一次性初始化，重复构建会让第二次 `anti-token` 变成 `None`；`pdd_secure_emu.py` 已用 `__new__` 单例保证。
5. **低频调用，别轮询轰炸。** 领水/浇水一次几笔即可；订单列表一次一个请求，物流按 0.12s 间隔串行。遇风控先停，不要重试硬撞。

## 0. 前置准备（只需一次）

```bash
python -m pip install unicorn pyelftools
```

从拼多多 App **8.35.0 arm64** 的 APK 中提取 `lib/arm64-v8a/libpdd_secure.so`，放到：

```bash
mkdir -p ~/.pdd-virtual-device
cp <提取路径>/libpdd_secure.so ~/.pdd-virtual-device/libpdd_secure.so
```

也可设置 `PDD_SECURE_SO=/path/to/libpdd_secure.so` 指向任意位置。若出口 IP 与 App 侧不一致，可选设置 `PDD_CLIENT_IP=<出口公网 IP>` 补 `vip` 请求头。

数据目录默认 `~/.pdd-virtual-device/`，可用 `PDD_DATA_DIR` 覆盖（多账号隔离就给不同目录）。

## 1. 生成新设备指纹并登录

```bash
S="{baseDir}/scripts/pdd_client.py"

# 1) 生成全新设备包（每次 --force 得到新 etag / pdd_id_v1 / lat / api_uid / mobile_id）
python "$S" gen --force

# 2) 请求短信验证码（纯 Python，不需要 App 发码；若触发 54001 见排障）
python "$S" sms-send --mobile 13800138000

# 3) 用户给出验证码后提交，成功则写入 sessions/pdd_full_session_<uid>.json
python "$S" sms-verify 123456 --mobile 13800138000
```

`pdd_id_v1 = Base64(RC4(etag, b"bANoelxRIifGL8dUr5zc2ncyYkebkUkd"))`；`anti-token` 每次请求由 Unicorn 离线执行 `DeviceNative.info4`（偏移 `0x23BB8`）现算，不落地复用。

登录后即可一直复用会话：不需要重复登录，除非同手机号在 App 端重新登录把 token 顶掉，或服务端长时间不活跃使其失效。判断方式：`python "$S" refresh` 返回 HTTP 200 即在线；出现 401/403/40003 就重新走 `sms-send` + `sms-verify`。

## 2. 多多果园任务

```bash
# 只读体检：刷新 tubetoken、看水量与可领任务档位
python "$S" refresh

# 领取今日定时水滴（mission_type=36155，每天 3 次，每次 15~20g）
python "$S" claim

# 领取活动水滴（type=33 对应新版浇水 PK；若该号无活动会返回 920002）
python "$S" water-gain 33

# 浇水（默认每次 50g，tubetoken 沿轮换链自动接力）
python "$S" water 50 --times 3

# 一键：refresh → claim → water
python "$S" run 50 --times 3

# 查助力任务档位与可邀请好友
python "$S" status
```

**领水判定坑**：`mission/complete/gain` 成功时 `result` 为 `null`，真实奖励在 `gain_amount` / `reward_list` 中；脚本已同时检查这几个字段，不要只看 `result`。

## 3. 订单与物流

```bash
python "$S" orders                       # 订单列表 order_list_v4
python "$S" orders --out orders.json     # 同时落盘
python "$S" shipping --all               # 拉全部订单的物流轨迹
python "$S" shipping 261207-192518623661124 --raw
```

多多买菜（`PO-` 开头订单）详情/提货码 App 侧也会拦，属业务限制，不要硬试。

## 4. 任意 App 接口

```bash
python "$S" call "https://api.pinduoduo.com/api/manor/mission/list?pdduid=<uid>" '{"fun_pl":8}'
```

自动带 `accesstoken` + 现算 `anti-token` + 当前 uid 的 `tubetoken`。

## 5. 排障速查

| 现象 | 原因与处置 |
|---|---|
| `FileNotFoundError: libpdd_secure.so` | 按第 0 节提取 SO 或设 `PDD_SECURE_SO`；版本须匹配 8.35.0 |
| `anti-token` 生成结果为 `None` | 重复构建 `Mint` 导致；保持单例，进程内只 `build()` 一次 |
| `54001` 发码被拦 | 换新 `etag`（`gen --force`）或换手机号/出口 IP；若响应带 `verify_auth_token`，脚本会缓存并按 etag 匹配附带，仍需用户在 App 侧完成对应滑块验证 |
| `40006` 验证码错误/失效 | 验证码过期，重新 `sms-send` 并让用户提供最新码 |
| `403 / 40003` | 会话 `access_token` 被顶掉或失效，重新登录；先 `refresh` 确认 |
| `920002` water/gain | 该账号没有「新版浇水 PK」活动，非签名问题，跳过即可 |
| `54011` | UA / `x-pdd-queries` 与 SO 内嵌指纹不一致，恢复默认配套值 |
| 响应乱码 `\x1f\x8b` | gzip 压缩，脚本已自动解压 |

更详细的逆向地址、SO 符号、风控链路见 `references/protocol.md`；历史踩坑见 `references/pitfalls.md`。

## 6. 脚本与参考

| 文件 | 说明 |
|---|---|
| `scripts/pdd_client.py` | 唯一命令行入口：`gen` / `sms-send` / `sms-verify` / `refresh` / `claim` / `water-gain` / `water` / `run` / `status` / `orders` / `shipping` / `call` |
| `scripts/pdd_secure_emu.py` | Unicorn ARM64 加载器 + libc/JNIEnv 桩 + `Mint.info4/info3` |
| `references/protocol.md` | SO 逆向符号与地址、RC4 指纹算法、接口清单、风控链路 |
| `references/pitfalls.md` | 实测踩坑清单与错误码对照 |
| `assets/config.example.json` | 配置模板（只放示例，真实凭据写 `~/.pdd-virtual-device/`） |
