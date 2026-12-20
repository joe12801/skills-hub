---
name: google-voice-caller
description: "用一台远程 Linux 服务器上已登录的 Chrome 里的 Google Voice 自动外呼并播报语音：edge-tts 合成语音 → PulseAudio 虚拟麦克风注入 → CDP 驱动拨号、检测接通、循环播报、挂断；附带余额/扣费查询与服务器端 Cookie 每日定时刷新。当用户说「用 Google Voice 打电话」「GV 打电话通知」「给这个号码打电话并播报一段话」「语音通知」「google voice caller」「再打一遍」「查一下 GV 余额 / 扣了多少钱」「刷新 GV Cookie」时使用；也用于首次在远程服务器上部署整套 Google Voice 外呼环境（Xvfb + Chrome + PulseAudio 虚拟麦克风 + 登录 + cron）。不适用：普通手机/座机拨号、发短信、WhatsApp/微信语音，以及没有远程 Linux 服务器或没有 Google Voice 账号的场景。"
display_name: Google Voice 自动外呼与语音播报
description_zh: "在远程 Linux 服务器上部署并驱动已登录 Chrome 里的 Google Voice：edge-tts 合成语音经 PulseAudio 虚拟麦克风注入通话，自动拨号、等待接通、循环播报、挂断，附余额账单查询与服务器端 Cookie 每日刷新。"
description_en: "Deploy and drive Google Voice inside a logged-in Chrome on a remote Linux server: synthesize speech with edge-tts, inject it through a PulseAudio virtual microphone, auto-dial, wait through the international routing notice, loop the message until answered, hang up, check billing, and refresh cookies daily via cron."
metadata:
  version: 1.0.0
  tags:
    - google-voice
    - phone-call
    - voice-notification
    - tts
    - edge-tts
    - pulseaudio
    - virtual-microphone
    - cdp
---

# Google Voice 自动外呼与语音播报

一句话：**远程服务器上常驻一个已登录 Google Voice 的专用 Chrome；本机只用 SSH 发指令；edge-tts 合成语音，经 PulseAudio 虚拟麦克风灌进正在进行的通话。**

实测（2026-12，Debian 12 ARM 小主机 + Xvfb `:99` + Chromium 161 + PulseAudio）：拨 +86 手机 3.2 秒出现通话计时 → 谷歌路由提示约 8 秒 → 振铃 → 从第 11 秒起每 2.5 秒循环播报同一句 TTS（共 45 秒 / 15 遍）→ 用户任意时刻接起后 2~3 秒内听到语音；32 秒通话扣费 $0.30。

## 何时使用

- 用户给出**目标号码 + 通知内容**，要求用 Google Voice 打电话播报（如「打 159xxxx 说：你好，我是 Muse」）
- 首次在远程服务器部署这套环境（依赖、虚拟麦克风、专用 Chrome、登录、Cookie 定时刷新）
- 查 Google Voice 余额 / 最近扣费 / 刷新 Cookie / 排查「打了没响」「对方没听到」
- 用户说「再打一遍」「换个音色」「改成中文女声 / 英文男声」

不适用：短信、WhatsApp/微信语音、没有 Google Voice 账号、没有可 SSH 的远程 Linux 服务器（Google 需能直连）。

## 六条铁律

1. **一切在远程服务器上跑，本机只发指令。** Chrome、Cookie、TTS、PulseAudio 都在远程；本机只跑 `scripts/gv.py` 通过 SSH 驱动。凭据只写进技能目录的 `config.json`（已被 `.gitignore` 排除），**不要**写进对话、代码、日志或任何提交。
2. **通话必须走已登录的 Chrome 标签页（WebRTC）。** 导出的 Cookie 只能做纯 HTTP 查询与登录态校验，不能拨号、不能传声音。
3. **页面出现「已通话时长」≠ 对方接听。** 打国际号码（尤其 +86）Google 会先播约 8 秒英文提示 *This call is being routed by Google. The cost of this call is 30 cents per minute.*，之后才振铃。所以必须 `--delay 11`（等提示播完进入振铃）再开始播，并用 `--loop 45` 循环播报——否则像早期版本那样接通 2~3 秒就播、5 秒就挂，对方手机根本没响。
4. **语音只能灌进虚拟麦克风 `virtmic`。** 用 `module-null-sink sink_name=gvmic` + `module-remap-source master=gvmic.monitor source_name=virtmic`，并把默认源设为 `virtmic`；Chrome 会过滤掉 `*.monitor` 类音源，不做 remap 网页里就看不到麦克风。
5. **不随便拨真实号码。** 接通即计费（中国手机实测 **$0.30/分钟**，按分钟取整）；未接通或响铃阶段挂断不计费。自检请拨本机 Google Voice 号码（美国号码免费，会自动进语音信箱）。正式拨打前确认号码、内容、音色。
6. **每通电话都要有验证与汇报。** 看脚本日志（接通秒数、TTS 起止、挂断）→ 必要时用 `--rec` 回录虚拟麦克风确认有音频 → 用 `billing` 查扣费 → 向用户汇报时长、金额、余额。

## 0. 首次部署（`gv.py setup`）

前置：远程 Linux（有 X 显示，如 Xvfb `:99` 或 VNC 桌面；能直连 Google；有 python3、apt/sudo 或已装好依赖）；本机 Python 3 + `paramiko`（`pip install paramiko`）。

```bash
cd <技能目录>
cp config.example.json config.json      # 填 host / port / user / password / voice_account
python scripts/gv.py setup              # 幂等，可重复执行
```

`setup` 做的事（全部幂等）：

1. 把 `scripts/remote/*` 上传到远程 `$GV_DIR`（默认 `~/.gv-tools`，即 config 的 `remote_dir`）并 `chmod 755`
2. 缺什么装什么：`pulseaudio` / `pulseaudio-utils` / `ffmpeg`（apt，经 `sudo_password`）、`playwright`（只装 Python 客户端，连 CDP 用）、`edge-tts`（`pip3 install --user --break-system-packages`）
3. 启动 PulseAudio（`XDG_RUNTIME_DIR=$GV_DIR/run`），创建 `gvmic` null-sink 与 `virtmic` remap-source，默认输出/输入分别设为 `gvmic` / `virtmic`
4. Chrome 未运行时给 profile 预写 `media_stream_mic=1`（允许麦克风）
5. 启动专用 Chrome：`--remote-debugging-port=<cdp_port>`（默认 9450）、`--user-data-dir=<profile_dir>`（默认 `~/.gv-profile`）、`--no-sandbox --disable-gpu --autoplay-policy=no-user-gesture-required`，带 `PULSE_SERVER` 环境变量
6. 安装远程 crontab：每天 09:00 跑 `refresh_cookies.sh`（可用 `--no-cron` 跳过，`--cron-hour N` 改时间）

验收：`python scripts/gv.py status` 应显示 Chrome 在线、`voice page` 为 `https://voice.google.com/u/0/calls`、`audio inputs` 含 `VirtualMic`、`SOURCES` 含 `gvmic.monitor virtmic`、`EDGE_TTS` 不是 missing、crontab 有一行 `refresh_cookies.sh`。

## 1. 登录 Google（一次，之后长期有效）

```bash
python scripts/gv.py login --email you@gmail.com        # 密码可用 --password 或 config.voice_password，否则交互输入
# 默认 2SV 是手机推送，脚本会自动点 Try another way → Get a verification code at …（短信发到绑定手机）
# 把短信里的 6 位验证码告诉用户要过来：
python scripts/gv.py login-code 421976
```

- 成功输出 `LOGIN_OK`；登录态存在远程 `profile_dir`，重启 Chrome 不掉
- 登录后 Voice 页面可能弹「请检查设置，可能无法接听或拨打电话」，`login-code` 会自动点「关闭」，不影响拨打
- 全程截图保存在技能目录 `state/out/login_*.png`，失败时把截图给助手看再决定下一步（可用 `gv.py act` 手工走页面）

## 2. 拨打电话并播报（核心）

```bash
python scripts/gv.py call +8615999961150 --text "你好，我是Muse。" --rec
```

| 参数 | 默认 | 说明 |
|---|---|---|
| `number` | 必填 | E.164 格式，如 `+8615999961150` |
| `--text` | — | 播报内容；远程 edge-tts 合成到 `$GV_DIR/wav/<name>.wav` |
| `--wav NAME` | — | 用已合成的 wav（`$GV_DIR/wav` 下的名字或绝对路径），不重新合成 |
| `--voice` / `--rate` | `zh-CN-XiaoxiaoNeural` / `-5%` | 音色与语速（男声 `zh-CN-YunxiNeural`，英文 `en-US-AriaNeural` 等） |
| `--delay 11` | 11 秒 | 页面出现通话计时后等多久再播（跨过谷歌路由提示 ~8 秒 + 进入振铃） |
| `--loop 45` | 45 秒 | 从开始播起循环重复 N 秒（每遍播完隔 0.3 秒再播）；`0` = 只播一遍 |
| `--maxwait 30` | 30 秒 | 等待接通上限（超时挂断，不计费） |
| `--tail 2.5` | 2.5 秒 | 播完后留的余量再挂断 |
| `--rec` | 关 | 录制 `gvmic.monitor` 回录并下载到 `state/out/rec_*.wav`，用来证明语音真的进了麦克风 |
| `--dry-run` | 关 | 只合成并打印将要执行的远程命令，不拨号 |

执行链路：`gv.py` 合成 TTS → 上传 steps → 远程 `callflow.py` 经 CDP 连上 Chrome → 在 Voice 页拨号框（placeholder 含「姓名或电话 / name or number」）输入号码 → 点 `aria-label` 以「呼叫 / Call」开头的按钮 → 每 0.5 秒读页面文本，出现「已通话时长 / In call」即判定接通 → 等 `--delay` 秒 → `paplay -d gvmic <wav>` 循环灌入 → 播完 + `--tail` 或页面通话结束（用户先挂）→ 点挂断按钮。

**向用户解释预期（重要）**：接通后先有约 8 秒谷歌英文提示，随后手机振铃；语音从第 11 秒起每 2.5 秒重复一遍、持续约 45 秒，所以「接起来后最多等 2~3 秒就能听到，不用掐时间」。

其它命令：

- `gv.py hangup` 立即挂断
- `gv.py status` 检查 Chrome / 页面 / 麦克风 / 工具 / cron
- `gv.py act '<JSON steps>'` 在 Voice 页执行原始动作（`goto/click/type/key/eval/shot/text/tabs/reload/cookies/...`，见 `scripts/remote/act.py`），调试页面时用
- `gv.py sh '<cmd>'` 在远程执行任意 shell

## 3. 余额与扣费

```bash
python scripts/gv.py billing
```

输出结算页最近账单行：`日期 时间 类型 目标号码 时长 金额(USD) 余额(USD)`，随后自动切回拨号页。实测要点：

- 中国手机 **$0.30/分钟**（2026-12 实测，和谷歌提示一致）；2026-03 旧账单为 $0.07/分钟，是旧费率
- 32 秒通话按 1 分钟计 **$0.30**；未接通 / 响铃阶段挂断不计费
- 汇报时直接说「本次 $0.30（约 ¥2.1），时长 32 秒，余额 $7.13」这类明细

## 4. Cookie 刷新（服务器端定时）

- 远程 `$GV_DIR/refresh_cookies.sh`：Chrome 不在就 `launch_chrome.sh` → 备份 `out/cookies.prev.json` → `act.py` 导出全部 Cookie（实测 51 条）→ 检查核心 Cookie（SID/HSID/SSID/APISID/SAPISID/`__Secure-1PSID`/`__Secure-3PSID`）齐全并算最早到期日 → `ck_verify.py` 纯 HTTP GET `https://voice.google.com/u/0/calls` 必须 `status=200` 且 `login_redirect=False` → 日志 `$GV_DIR/refresh.log`
- crontab 由 `setup` 安装为每天 09:00；`gv.py cron --hour 9` 重装、`gv.py cron --remove` 移除；已在最小 cron 环境（`env -i HOME=... PATH=/usr/bin:/bin`）实测通过
- 手动刷新 + 校验：`gv.py cookies` → 保存到 `state/cookies.json`（权限 600，上一版 `state/cookies.prev.json`），输出 `COOKIE_OK` 或 `COOKIE_FAIL`
- 核心 Cookie 有效期很长（实测到 2028-01），每日刷新主要是保持最新备份与及时发现登录失效

## 5. 向用户汇报

- 拨打后：是否接通、第几秒接通、播报内容与音色、循环了多少遍 / 多久、挂断方式、`--rec` 回录是否有音频、扣费金额与余额
- 发音提醒：`Muse` 按英文 /mjuːz/ 读；要读中文「缪斯」就把文本改成「你好，我是缪斯。」
- 失败时：给出日志关键行 + 截图路径 + 下一步建议（如重新登录、余额不足、页面选择器变了用 `gv.py act` 排查）

## 6. 脚本与参考

| 文件 | 说明 |
|---|---|
| `scripts/gv.py` | 本机 CLI：`setup / status / login / login-code / tts / call / hangup / cookies / billing / cron / act / sh` |
| `scripts/remote/act.py` | 远程 CDP 动作执行器（JSON steps → JSONL 结果，可截图并回传） |
| `scripts/remote/callflow.py` | 远程拨号流程：拨号 → 检测接通 → 延迟 → 循环灌 TTS → 挂断 / 回录 |
| `scripts/remote/gen_tts.sh` | edge-tts 合成 + ffmpeg 转 48k 单声道 s16 wav |
| `scripts/remote/launch_chrome.sh` | 启动专用 Chrome（自动探测 chrome/chromium/Playwright 缓存，幂等） |
| `scripts/remote/setup_remote.sh` | 幂等初始化：apt/pip 依赖、PulseAudio + gvmic + virtmic、麦克风预授权、拉起 Chrome |
| `scripts/remote/refresh_cookies.sh` | 服务器端 Cookie 刷新 + 校验（cron 调用，日志 `refresh.log`） |
| `scripts/remote/ck_verify.py` | 用导出的 Cookie 纯 HTTP 校验登录态 |
| `config.example.json` | 配置样例（复制为 `config.json` 填写；真实凭据不入库） |
| `references/pitfalls.md` | 实测踩坑与排障手册（路由提示、监听音源被过滤、计费、登录 2SV、环境变量等） |
