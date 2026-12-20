# Google Voice 外呼踩坑与排障手册

全部来自 2026-12-20/21 的真实联调（Debian 12 ARM 小主机、Xvfb `:99`、Playwright 缓存的 Chromium 161、PulseAudio、Google Voice 美国号码 `(850) 888-3818` 打 `+86 159 9996 1150`）。

## 1. 打了没响：把「已通话时长」当成对方接听

**现象**：日志显示 `2.5s === CONNECT DETECTED ===`，`paplay` 正常，回录也有声音，页面无任何报错，但用户手机根本没响。

**根因**：Google Voice 打国际号码（至少 +86 手机）接通后先播一段约 8 秒的英文提示：

> This call is being routed by Google. The cost of this call is 30 cents per minute.

播完提示才真正开始向运营商发起呼叫、对方手机才开始振铃（约第 12 秒起能录到 450Hz 回铃音）。早期版本在「已通话时长」出现后 2~3 秒就播 TTS、5 秒就挂断，此时连振铃都没开始。

**定位方法**：用 `parec -d gvmic.monitor --file-format=wav rec.wav` 回录整通电话，按 0.1 秒看能量包络 / 频谱（450Hz 单音 = 回铃音），或装 `faster-whisper`（small）把录音转文字，提示音内容一目了然。

**解决**：`--delay 11`（等提示播完、进入振铃再开口）+ `--loop 45`（每遍 2.5 秒循环播，共约 15 遍）。用户无论第几秒接起，最多 2~3 秒就能听到内容。

## 2. 接听时机与循环播报

- 只播一遍时，用户接起时 TTS 早已播完（振铃阶段的声音对方听不到），所以必须循环。
- 循环周期 = wav 时长 + 0.3 秒，`--loop` 是「从第一遍开始起算的循环总秒数」，不是遍数。
- 用户提前挂断时页面上的「已通话时长」文本消失，`callflow.py` 连续 4 次读不到状态就提前结束循环并收尾，不会空放几十秒 `paplay`。
- 若对方一直不接，Voice 会在响铃若干秒后进语音信箱；`--loop` 结束 + `--tail` 后脚本自动挂断。

## 3. Chrome 看不到虚拟麦克风

**现象**：`navigator.mediaDevices.enumerateDevices()` 里没有虚拟麦克风，页面提示「请检查设置，可能无法接听或拨打电话」。

**根因**：Chrome 会过滤 `*.monitor` 类型的 PulseAudio 源（null-sink 的 monitor 源不被当成麦克风）。

**解决**：多一步 remap：

```bash
pactl load-module module-null-sink sink_name=gvmic sink_properties=device.description=GVMic
pactl load-module module-remap-source master=gvmic.monitor source_name=virtmic source_properties=device.description=VirtualMic
pactl set-default-sink gvmic
pactl set-default-source virtmic
```

`setup_remote.sh` 已幂等完成上述步骤。验证：`gv.py status` 的 `audio inputs` 应包含 `VirtualMic`。

## 4. Chrome 必须带着 PulseAudio 环境变量启动

- `launch_chrome.sh` 导出 `XDG_RUNTIME_DIR=$GV_DIR/run`、`PULSE_RUNTIME_PATH=$XDG_RUNTIME_DIR/pulse`、`PULSE_SERVER=unix:$XDG_RUNTIME_DIR/pulse/native` 再起 Chrome；否则 Chrome 连不上这个 PulseAudio 实例，网页里枚举不到设备。
- PulseAudio 由普通用户以 `pulseaudio --daemonize=yes --exit-idle-time=-1` 启动，runtime 目录权限 700，避免 idle 自动退出。
- 检查正在跑的 Chrome 环境：`tr '\0' '\n' < /proc/$(cat ~/.gv-profile/chrome.pid)/environ | grep -E 'PULSE|XDG|DISPLAY'`。

## 5. 麦克风权限预授权要在 Chrome 停止时改

- 位置：`<profile_dir>/Default/Preferences` 的 `profile.default_content_setting_values.media_stream_mic = 1`（`media_stream_camera` 同理）。
- Chrome 运行中改会被退出时的回写覆盖，所以 `setup_remote.sh` 只在 CDP 端口无响应时才 patch，然后启动 Chrome。
- 启动参数带 `--autoplay-policy=no-user-gesture-required`，避免自动播放/采集被拦。

## 6. 登录（密码 + 2SV 短信）

- 入口：`https://accounts.google.com/ServiceLogin?hl=en&continue=https://voice.google.com/`
- 邮箱框 `#identifierId`，密码框 `input[type=password]`，回车提交。
- 默认 2SV 是手机推送确认；需要点 `Try another way`（尝试其他方式）→ 再点 `Get a verification code at …`（通过短信发送验证码），短信发到账号绑定手机。
- 验证码输入框是 `#idvPin`（6 位数字，逐字符输入后回车），成功后会跳到 `voice.google.com` 并可能弹「请检查设置」对话框，点文本为「关闭 / Close」的按钮即可。
- 登录态存在 `~/.gv-profile`，重启 Chrome 不掉；如登录失效，`gv.py cookies` 的 `VERIFY` 会显示跳转 `accounts.google.com`，重新 `gv.py login`。
- 页面文案可能随 Google UI 更新，`gv.py login` 用正则兼容中英文（`Try another way|尝试其他方式|…`）；失败时看 `state/out/login_*.png`，用 `gv.py act` 手工补点。

## 7. Cookie 导出与校验

- `ctx.cookies()`（CDP）一次导出全部域，实测 51 条；核心是 `.google.com` 的 `SID / HSID / SSID / APISID / SAPISID / __Secure-1PSID / __Secure-3PSID`，实测到期日 2028-01-24。
- 纯 HTTP 校验：带这些 Cookie `GET https://voice.google.com/u/0/calls`，`status=200` 且最终 URL 不含 `accounts.google.com` 即有效（`ck_verify.py`）。
- 注意：`/u/0/billing` 的 HTML 是纯前端渲染，`requests` 拿不到余额/账单文本，必须用浏览器页面读（`gv.py billing`）。
- Cookie 是敏感凭据：`state/cookies.json` 权限 600，`state/` 与 `config.json` 都已被仓库 `.gitignore` 排除。

## 8. 计费与账单（实测）

| 时间 | 号码 | 时长 | 金额 | 说明 |
|---|---|---|---|---|
| 2026-12-21 00:10 | +86 159 9996 1150 | 00:32 | $0.30 | 接通并播报，余额 $7.43 → $7.13 |
| 2026-12-20 23:43~23:57 | +86 159 9996 1150 | — | $0.00 | 未接 / 响铃阶段挂断，账单无记录 |
| 2026-03-23 | +86 136 … | 00:51 | $0.07 | 旧费率，不要拿来估算现在 |

- 当前中国手机 $0.30/分钟，按分钟取整；谷歌提示里的报价与实际扣费一致。
- 自检请拨自己的 Google Voice 号码（美国号码免费，自动进语音信箱，约 3 秒「接通」），不要拿真实号码做测试。

## 9. 运行环境与脚本细节

- 远程脚本全部走环境变量 `GV_DIR / GV_PROFILE_DIR / GV_DISPLAY / GV_CDP_PORT / GV_CHROME_BIN`，默认 `~/.gv-tools`、`~/.gv-profile`、`:99`、`9450`；**不要**写死 `/home/<用户名>`。
- 上传脚本用 `cat > 文件` 管道（无 SFTP 也能用），本机 Windows 写出的 CRLF 在 `gv.py` 上传时统一转 LF，远程 shell 脚本若带 CRLF 会报 `$'\r': command not found`。
- Windows Git Bash 下，命令行参数里出现 `/home/...` 会被 MSYS 自动转成 `C:/Program Files/Git/home/...`；`gv.py` 把远程路径放在 stdin/命令串里传，不受影响。老式 `python remote.py sh "cat /home/..."` 写法需要 `MSYS_NO_PATHCONV=1`。
- `callflow.py` 有 `faulthandler.dump_traceback_later(secs + 60)` 看门狗，CDP 卡死时自动退出，不会留下僵尸脚本。
- 页面选择器兼容中英文：拨号框 placeholder 匹配 `姓名或电话|name or number`，呼叫按钮 `aria-label` 匹配 `^(呼叫|Call)`，接通判定 `已通话时长|In call`，挂断按钮匹配 `挂断|结束通话|Hang up|End call`。
- 只允许一个专用 Chrome 实例占着 CDP 端口（默认 9450），不要和用户日常 Chrome（9222 等）混用；`launch_chrome.sh` 幂等，已在运行时直接返回。
- Xvfb 等 X 显示若没起，Chrome 会立即退出，看 `~/.gv-profile/chrome.log`；无桌面机器可先用 `workbuddy-linux-headless` 那套 Xvfb + x11vnc 准备 `:99`。

## 10. 音色与文本

- 默认 `zh-CN-XiaoxiaoNeural`（中文女声，语速 -5%），男声 `zh-CN-YunxiNeural`，英文 `en-US-AriaNeural` 等，`edge-tts --list-voices` 可看全部。
- `Muse` 会被读成英文 /mjuːz/；要读中文「缪斯」直接把文本写成「缪斯」。
- edge-tts 需要服务器能访问微软 TTS 接口；失败时 `gen_tts.sh` 无输出，`gv.py` 会报 `TTS failed`，先手动跑 `edge-tts --list-voices | head` 排查网络。
- 文本里避免特殊 shell 字符（`$`、反引号、引号）——`gv.py` 已用 `shlex.quote` 转义；手写远程命令时记得加引号。
