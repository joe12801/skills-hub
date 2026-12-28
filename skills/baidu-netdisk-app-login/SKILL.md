---
name: baidu-netdisk-app-login
description: "纯 Python 模拟百度网盘 App（netdisk 13.40.4 / sapi 9.16.1.9）登录：短信验证码或账号密码走完 antireplaytoken → cap/init → 登录接口，拿到 BDUSS / STOKEN / bdstoken 并落盘成会话文件，之后直接调网盘接口（loginStatus、列目录）不用再登录。含签名 sig 算法、510 字节分块 RSA、按账号隔离的设备指纹（cuid/zid）、发码冷却限速、滑块检测与账号受限识别。当用户要求「模拟登录百度网盘」「用手机号+验证码登录网盘」「拿到 BDUSS/STOKEN」「网盘 Cookie 失效重新登录」「多账号各自一套设备指纹」「不抓包登录百度网盘」时使用。"
license: MIT
description_zh: "百度网盘 App 协议登录（纯 Python）：短信或密码登录，产出 BDUSS/STOKEN 会话并校验；按账号隔离 cuid/zid 设备指纹，发码限速，滑块/账号受限可识别。"
description_en: "Pure-Python Baidu Netdisk app login: SMS-code or password sign-in over the wappass chain, producing a BDUSS/STOKEN session, with per-account device fingerprints, SMS pacing, and captcha/restricted-account detection."
metadata:
  version: 1.0.0
  display_name: 百度网盘 App 协议登录（BDUSS/STOKEN）
  display_name_en: Baidu Netdisk App Login
  author: joe12801
  tags:
    - baidu
    - netdisk
    - login
    - bduss
    - stoken
    - wappass
    - 百度网盘
    - 模拟登录
---

# 百度网盘 App 模拟登录

不用抓包、不用手机，纯 HTTP 走完百度网盘 App 的登录链，拿到 `BDUSS` + `STOKEN`（netdisk）并保存成会话文件；后续调网盘接口只要带上这两个 Cookie 即可。协议细节与字段见 `references/protocol.md`。

## 铁律

- **一次登录只服务一个账号**：每个账号第一次用会自动生成专属设备指纹（`cuid` + `zid`），存 `devices/bd_device_<账号>.json`。不要拿 A 号的设备文件去登 B 号，也不要多号共用一套指纹——「一设备多号」是最典型的风控特征。
- **`sms-send` 会真的发短信**：同账号 60s、全局 180s 冷却，脚本会自动等待；`--force` 才能跳过，非必要别用。
- **验证码一次性**：提交一次即失效，重试同码会得到 `200010`。看到 `200010` 就重新发码，不要反复提交旧码。
- **会话是敏感凭据**：`sessions/` 里的 `bduss`/`stoken` 等价于登录态（约 8 年有效，服务端可随时作废），只留在本机 `~/.bd_login`（或 `$BD_LOGIN_HOME`），不要写进仓库、日志或聊天记录。
- **滑块脚本解不了**：`cap/init` 没返回 `tk`/`ds` 时脚本打印 `NEED_CAPTCHA` 并以退出码 2 结束，这是服务端要求滑块/图片验证，只能换干净账号或降低频率，不要硬重试。
- 仅用于本人账号或已获授权的账号；批量注册/买卖来的账号属于他人账号数据，不要用本技能登录。

## 快速开始

脚本在 `{baseDir}/scripts/bd_login_client.py`，数据目录默认 `~/.bd_login`（可用环境变量 `BD_LOGIN_HOME` 改）。

```bash
# 1) 发短信验证码（真实短信；会先查手机号状态）
python {baseDir}/scripts/bd_login_client.py sms-send 138xxxxxxxx

# 2) 用收到的 6 位码完成登录（成功后写 sessions/bd_session_138xxxxxxxx.json）
python {baseDir}/scripts/bd_login_client.py sms-verify 138xxxxxxxx 123456

# 3) 校验会话是否可用（调 loginStatus，返回 errno/uk/username/vip_level）
python {baseDir}/scripts/bd_login_client.py verify 138xxxxxxxx

# 4) 列网盘目录（证明 Cookie 可用）
python {baseDir}/scripts/bd_login_client.py list 138xxxxxxxx /
```

密码登录（账号需未开二次验证，否则走短信）：

```bash
python {baseDir}/scripts/bd_login_client.py pwd 138xxxxxxxx 'your-password'
```

其它命令：

```bash
python {baseDir}/scripts/bd_login_client.py device 138xxxxxxxx   # 查看/创建该账号的设备指纹
python {baseDir}/scripts/bd_login_client.py device-list          # 已有哪些账号的设备文件
python {baseDir}/scripts/bd_login_client.py where                 # 打印数据目录
```

## 登录链（脚本已封装，排障时对照）

```
GET  wappass.baidu.com/wp/api/security/antireplaytoken   → time（serverTime）
POST passport.baidu.com/cap/init                         → data.tk / data.ds
POST wappass.baidu.com/wp/api/security/getphonestatus    → 手机号是否已注册
POST wappass.baidu.com/wp/api/login/sms                  → 发送短信验证码（k=tk, s=ds）
POST wappass.baidu.com/wp/api/login                      → 短信登录（sms=1&smsvc=码）
                                                          或密码登录（password=RSA(密码+serverTime)）
```

- 所有 POST 都带 `sig = md5(按 key 字典序拼接 "k=URLEncoder(v)&" + "sign_key=<常量>")`。
- `username`：**登录接口**用 `RSA(base64(账号))`，**发码/查状态接口**用 `RSA(账号)`——两者 flag 不同，写错会报 `230051 手机号格式有误`。
- RSA 公钥硬编码在 App 里（模数 510 字节分块、小端整数、`e=65537`、大写 hex、块间空格），脚本里已内置。

## 结果判读

| 返回 | 含义 | 处理 |
|---|---|---|
| `errInfo.no = 0` + `bduss` | 登录成功 | 会话已自动保存，跑 `verify` 确认 |
| `errInfo.no = 200010` | 验证码已失效/已用过 | 重新 `sms-send` 拿新码 |
| `errInfo.no = 400011` | 验证码错误 | 让用户核对后重输 |
| `errInfo.no = 50014` | 发码过频 | 等几分钟再发，别用 `--force` |
| `errInfo.no = 400706` | **账号因违反用户协议被限制登录** | 账号级封禁，与设备/脚本无关；可看原始返回里的 `appealurl` 申诉，或换号 |
| `errInfo.no = 230051` | 手机号格式有误 | 检查账号格式，或 `username` 加密 flag 写反 |
| 打印 `NEED_CAPTCHA`（退出码 2） | `cap/init` 未给 `tk`/`ds`，要求滑块/图片验证 | 脚本解不了；换干净账号、降低频率、隔一段时间再试 |

实测结论（供判断预期）：

- 全新随机 `cuid` + 87 字符随机 `zid` 的「新设备」可以直接过 `cap/init`，不弹滑块——说明随机 zid 的格式被服务端接受，按账号各生成一套指纹可行。
- 是否弹滑块、能否登录成功，主要看**账号自身状态**：干净号首次发码即通过；被处罚的号发码也成功，但最后一步返回 `400706`。
- `loginStatus` 返回的 `bdstoken` 与 `md5(BDUSS)` 不同，但两者调接口都可用；脚本保存的是 `md5(BDUSS)`。

## 多账号隔离

- 设备文件：`~/.bd_login/devices/bd_device_<账号>.json`（`cuid` 32 位大写 hex；`zid` 87 字符 base64url）。
- 会话文件：`~/.bd_login/sessions/bd_session_<账号>.json`，字段 `account / bduss / stoken / bdstoken / cuid / zid / ts`。
- 冷却状态：`~/.bd_login/login_state.json`。
- 登录成功后直接调接口的最小 Cookie：`BDUSS=<bduss>; STOKEN=<stoken>`，`User-Agent` 用设备文件里的 `ua_dalvik`。
- 同一账号重新登录会复用同一个设备文件；只有账号本身异常才需要重走发码。会话被服务端作废（改密、退出所有设备、风控）时 `verify` 会返回非 0 `errno`，此时再登录即可，指纹不变。

## 依赖与排障

- 仅依赖 `requests`（`python -m pip install requests`）。
- `python {baseDir}/scripts/bd_login_client.py`（无参数）打印全部用法。
- 更细的字段、参数集、加密细节见 `references/protocol.md`。
