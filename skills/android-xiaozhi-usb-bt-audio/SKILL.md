---
name: android-xiaozhi-usb-bt-audio
description: "修复并部署 Android 4.4 随身WiFi 上小智应用（com.cc10.xiaozhi）的 USB 声卡与蓝牙音频链路——USB 放音/麦克风识别、重启后麦克风增益归零、板载 WCNSS 蓝牙驱动 hci_smd 的 0x041c tx timeout / ACL 秒断、A2DP 推流到天猫精灵蓝牙音箱（bt_a2dp serve 常驻守护与开机自启）、小智 TTS/音乐优先走蓝牙否则回退 USB Speaker。当用户提到安卓小智、随身WiFi 小智、USB 声卡无声/不识别、换了麦克风不唤醒、mic 增益被重置、蓝牙连不上/连上没声音、hci_smd、0x041c timeout、天猫精灵蓝牙音箱、bt_a2dp、小智声音还在原 speaker 等场景时使用。"
license: MIT
description_zh: "安卓小智 USB 声卡与蓝牙音频修复：USB 放音/麦克风识别与增益持久化（重启归零）、板载 WCNSS hci_smd 0x041c 双事件补丁（Command Status + Complete）、bt_a2dp raw-HCI A2DP 推流与天猫精灵音箱守护自启、小智 TTS/音乐优先走蓝牙回退 USB Speaker。"
description_en: "USB audio and Bluetooth audio bring-up for Android 4.4 pocket-WiFi Xiaozhi devices: USB playback/mic detection plus mic-gain persistence, a WCNSS hci_smd 0x041c Command Status + Complete synthetic-event patch, raw-HCI A2DP streaming (bt_a2dp serve) to a Tmall Genie speaker with boot autostart, and Xiaozhi app routing TTS/music to Bluetooth with USB Speaker fallback."
metadata:
  version: 1.0.0
  display_name: 安卓小智 USB 声卡与蓝牙音频修复
  display_name_en: Android Xiaozhi USB & Bluetooth Audio Fix
  author: joe12801
  tags:
    - xiaozhi
    - android
    - usb-audio
    - microphone
    - bluetooth
    - a2dp
    - hci
    - wcnss
    - hci_smd
    - tinyplay
    - 随身wifi
    - 小智
---

# 安卓小智 USB 声卡与蓝牙音频修复

把一台运行 Android 4.4 的随身WiFi/盒子上的「USB 麦克风 + USB/蓝牙放音 + 小智语音」整条音频链路修好、固化到开机自启，并验收出声。参考实现位于 `E:/cc10-build`（驱动 `kobj/hcismd-src/hci_smd.c`、蓝牙工具 `hcismd-tool/bt_a2dp.c`、APK 工程 `usbxiaozhi-repo`）。

## 硬性约束

- 动手前先确认目标：`adb devices`，本文默认 `-s 192.168.2.160:5555`。**只操作被要求的设备**，同网段其它设备（如 194、164）一律不要碰。
- adb 走 Git Bash 时每条命令前置 `MSYS_NO_PATHCONV=1`，shell 内路径用 `/data/...`。
- 设备是 Android 4.4.4 + Magisk：`su -c '...'` 可用；`su 0 sh` 会挂住；系统 `sh` 没有 `tail/head/setsid/md5sum`，统一用 `/data/local/tmp/busybox`（或 `/data/adb/magisk/busybox`）。后台派生用 `busybox setsid`。
- 不要用 `su -c 'xxx &'` 在 adb 会话里直接后台起守护，会话结束/超时会连带被杀；用 service.d 脚本或 `busybox setsid ... </dev/null >/dev/null 2>&1 &`。
- 杀旧守护按 pid 文件杀（`bt_a2dp.pid`、`bt_a2dp_guard.pid`），不要 `pkill` 包含同名字符串的脚本。

## 快速诊断（先跑这一组，再决定分支）

```bash
D=192.168.2.160:5555
MSYS_NO_PATHCONV=1 adb -s $D shell 'su -c "cat /proc/asound/cards; echo ---DEV; ls /dev/snd/; echo ---MIX; tinymix -D 1 2>/dev/null | head -n 10; echo ---LSMOD; /data/local/tmp/busybox lsmod | /data/local/tmp/busybox grep -E \"hci_smd|btusb\"; echo ---USB; /data/local/tmp/busybox lsusb; echo ---BT; /data/local/tmp/busybox cat /data/local/tmp/bt_a2dp.state; echo; /data/local/tmp/busybox tail -n 6 /data/local/tmp/bt_a2dp.log; echo ---PS; /data/local/tmp/busybox ps | /data/local/tmp/busybox grep -E \"bt_a2dp serve|bt-a2dp-guard|usbmic-gain|com.cc10\" | /data/local/tmp/busybox grep -v grep"'
MSYS_NO_PATHCONV=1 adb -s $D logcat -d -t 120 2>&1 | grep CC10Assistant | grep -E "kws level|wake hit|xz tts|root=|root wav|root mp3|ws |ready" | tail -25
```

判读要点：

| 现象 | 结论 | 跳转 |
|---|---|---|
| `card1` 有 `Capture` 无 `Playback`；`lsusb` 只有 `08bb:2902` | 放音声卡未插（只剩麦克风），USB 回退通路不存在 | 让用户插回放音声卡；蓝牙是唯一输出 |
| 混音器 `Mic Capture Volume = 0`，KWS `peak=50~65` | 重启后增益被清零（最常见） | 场景 A |
| KWS `peak` 正常（数百~数千）但无 `wake hit` | 看 `ws ready/ws not ready`，多为网络/云端重连，不是硬件 | 等 WS 恢复或查网络 |
| `lsmod` 无 `hci_smd`，`/sys/class/bluetooth/` 无 `hci0` | 板载蓝牙驱动未加载 | 场景 B |
| 有 `btusb` | USB 蓝牙模块在抢 hci0 | 场景 B：卸载 `btusb` 回板载 |
| `bt_a2dp.state=connecting`，日志 `ACL connection failed status=0x02` | 寻呼超时：音箱没开/休眠/太远/被别的设备占着 | 让用户给音箱断电重启并靠近 |
| 日志 `signaling L2CAP connect failed: Connection refused`，但 AVRCP PSM 23 能连 | 音箱侧 A2DP 会话残留（上次没 Close 就重启设备） | 让用户给音箱断电重启一次 |
| `state=streaming`，应用日志 `root=bt-a2dp` 或 `bt=true` | 蓝牙链路正常，小智在走蓝牙输出 | 触发播报验收 |

参考：`references/troubleshooting.md`（症状→原因→修复表），`references/architecture.md`（全部底层细节、编译命令、源码位置）。

## 场景 A：USB 声卡与麦克风

1. 识别设备节点：`cat /proc/asound/cards`、`cat /proc/asound/cardN/stream0`（看是 Capture 还是 Playback）、`ls -l /dev/snd/`。Android 4.4 上 `tinyplay/tinycap` 用 `-D <card>`；小智应用通过 tinyplay/tinycap 子进程访问声卡。
2. 麦克风有采集但没电平或唤醒不了：先查混音器
   ```bash
   MSYS_NO_PATHCONV=1 adb -s $D shell 'su -c "tinymix -D 1"'
   ```
   `Mic Capture Volume` 被重置为 0 是重启后的默认值。临时修复：
   ```bash
   tinymix -D 1 1 16   # 第 1 列是控件序号；先 tinymix -D 1 看实际序号
   tinymix -D 1 2 1    # Auto Gain Control（如有）
   ```
3. 固化到开机自启：把 `scripts/usbmic-gain.sh`、`scripts/99d-usbmic-gain.sh` 推到 `/data/adb/` 与 `/data/adb/service.d/`，`chmod 755`，然后直接运行 `99d-usbmic-gain.sh` 并确认进程 `usbmic-gain.sh` 在跑、每 5 秒写一次音量。
   - 脚本内 shell 无 awk？用 `busybox awk`，awk 程序用单引号并正确转义（`$1` 不要被外层 shell 展开）。
4. 验证：两秒后 `logcat -d | grep "kws level"`，对着麦克风说话时峰值应到数百~数千（实测 687–822 即正常）；再放一遍唤醒词音频验证命中：
   ```bash
   MSYS_NO_PATHCONV=1 adb -s $D shell 'su -c "tinyplay /data/local/tmp/hey_google_tts_48k.wav -D <放音卡序号> -d 0 >/dev/null 2>&1"'
   MSYS_NO_PATHCONV=1 adb -s $D logcat -d 2>&1 | grep CC10Assistant | grep -E "wake hit|kws hit"
   ```
   超时/权限异常时看 `dmesg` 的 USB 枚举与 `snd` 日志。

## 场景 B：板载蓝牙（WCNSS）链路

### B1. 驱动：`hci_smd.ko` 必须带 0x041c 补丁

WCNSS 固件对 `Read Remote Extended Features (0x041c)` 回 `Command Disallowed (0x0c)`，内核旧逻辑把它当失败并 `hci_conn_drop`，2 秒断链。正确修法（已改在 `E:/cc10-build/kobj/hcismd-src/hci_smd.c` 的 `hci_smd_send_frame`）：拦截发往固件的 `0x041c`，不发给固件，改为本地向内核注入两个事件：

1. `Command Status (0x0f)`：`status=0, ncmd=1, opcode=0x1c 0x04` —— **必须发**，否则内核 `hdev->cmd_timer` 2 秒后报 `hci0 command 0x041c tx timeout`。
2. `Read Remote Extended Features Complete (0x23)`：`status=0, handle, page=1, max_page=1, features[0]=0x01 (LMP_HOST_SSP)`。

不要用「屏蔽 LMP_SIMPLE_PAIR 位」的旧思路（位掩码易错，且走了非 SSP 流程对端回 0x16 断开）。

重新编译与部署：

```bash
cd E:/cc10-build/kobj && bash -c "source E:/cc10-build/kobj/kbuild_zig28.sh && kcc E:/cc10-build/kobj/hcismd-src/hci_smd.c E:/cc10-build/kobj/out/hcismd/hci_smd.o hci_smd"
python E:/cc10-build/kobj/mkmod.py hci_smd E:/cc10-build/kobj/out/hcismd/hci_smd.ko E:/cc10-build/kobj/out/hcismd/hci_smd.o
MSYS_NO_PATHCONV=1 adb -s $D push E:/cc10-build/kobj/out/hcismd/hci_smd.ko /data/local/tmp/hci_smd.ko
```

加载（先停守护、卸 btusb）：

```bash
su -c '/data/local/tmp/busybox killall -9 bt_a2dp 2>/dev/null; /data/local/tmp/busybox rmmod btusb 2>/dev/null; /data/local/tmp/busybox rmmod hci_smd 2>/dev/null; /data/local/tmp/busybox insmod /data/local/tmp/hci_smd.ko && echo 1 > /sys/module/hci_smd/parameters/hcismd_set; ls -l /sys/class/bluetooth/'
```

### B2. 用户态 A2DP 工具 `bt_a2dp`（`E:/cc10-build/hcismd-tool`）

raw HCI + 自研 SSP 配对 + AVDTP/A2DP + bluez-4.101 SBC 编码，静态 ARM 产物在 `/data/local/tmp/bt_a2dp`。模式：

- `scan [sec]`、`pair <mac>`、`tone <mac> [sec] [freq]`、`play <mac> <pcm|-> [--rate N] [--channels N] [--continuous]`、`serve <mac> [fifo]`。

重新编译并部署：

```bash
cd E:/cc10-build/hcismd-tool && E:/cc10-build/zig/zig-windows-x86_64-0.13.0/zig.exe cc -target arm-linux-musleabi -mcpu=cortex_a7 -static -Os -s -I. -Isbc -o bt_a2dp bt_a2dp.c sbc/sbc.c sbc/sbc_primitives.c sbc/sbc_primitives_armv6.c sbc/sbc_primitives_neon.c -lm
MSYS_NO_PATHCONV=1 adb -s $D push bt_a2dp /data/local/tmp/bt_a2dp && MSYS_NO_PATHCONV=1 adb -s $D shell 'su -c "chmod 755 /data/local/tmp/bt_a2dp"'
```

要点（改代码前必读）：
- 链路密钥存 `/data/local/tmp/bt_keys.txt`（`mac keyhex type`）。换控制器（如切到 USB 蓝牙）后旧 key 无效，要删掉重配；`pair` 需要音箱进入可配对状态（或删 key 后重配）。
- SSP 事件：`0x042b IO_CAPABILITY_REPLY`（NoInputNoOutput）、`0x042c USER_CONFIRM_REPLY`、`0x040b LINK_KEY_REPLY`、`0x040d PIN_CODE_REPLY`，保存 `0x18 Link Key Notify`。
- SBC caps 按位解析：`c[0]` 高半字节频率（0x10=48k/0x20=44.1k/0x40=32k/0x80=16k），低半字节声道模式（0x01 joint/0x02 stereo/0x08 mono）；`c[1]` 高半字节 block length（0x10=16/0x20=12/0x40=8/0x80=4），bits3-2 subbands（0x04=8/0x08=4），bits1-0 alloc（0x01 loudness/0x02 SNR）。天猫精灵回 `ff ff 02 40` → 选 48k joint stereo 16 blocks / 8 subbands / bitpool 51，frame 115 字节，5 帧/包，RTP 12 字节头 + 1 字节 payload 头。
- `serve` 常驻：写 pid 到 `/data/local/tmp/bt_a2dp.pid`，状态到 `/data/local/tmp/bt_a2dp.state`（`connecting`/`streaming`/`error`）；PCM FIFO 默认 `/data/local/tmp/bt_pcm.fifo`，控制 FIFO `/data/local/tmp/bt_ctl.fifo`（收到 `'F'` 清空缓冲，用于抢占后 flush）；空闲发预编码全静音 SBC 包保活；断线 3 秒重试、连接失败 8 秒重试；必须 `signal(SIGPIPE, SIG_IGN)`，否则 ACL 掉线会写死守护。
- 首次验证直连：`busybox timeout 20 /data/local/tmp/bt_a2dp tone d4:4b:b6:11:18:7a 2 440`。若 ACL 能连、AVRCP(PSM 23) 能连但 A2DP(PSM 25) 被拒（`Connection refused - Security block`），是音箱侧状态残留，让用户断电重启音箱，不需要改代码。

### B3. 守护与开机自启

把 `scripts/bt-a2dp-guard.sh`、`scripts/bt-a2dp-boot.sh` 放 `/data/adb/`，`scripts/99c-bt-a2dp.sh` 放 `/data/adb/service.d/`，全部 `chmod 755`。启动方式：

```bash
su -c 'sh /data/adb/service.d/99c-bt-a2dp.sh'   # 或让其随开机自启
```

- `99c` 只做 `busybox setsid busybox sh /data/adb/bt-a2dp-boot.sh </dev/null >/dev/null 2>&1 &` 后返回；
- `boot` 等 `hci0`（必要时 `insmod /data/local/tmp/hci_smd.ko` + 写 `hcismd_set=1`）、确保 `btusb` 未加载、按 pid 文件杀旧进程，最后 `exec busybox sh /data/adb/bt-a2dp-guard.sh` 在前台进入守护循环；
- `guard` 写 `/data/local/tmp/bt_a2dp_guard.pid`，`while true` 跑 `/data/local/tmp/bt_a2dp serve $MAC /data/local/tmp/bt_pcm.fifo >> /data/local/tmp/bt_a2dp.log 2>&1 </dev/null`，退出 `sleep 3` 重启；
- 开机自启依赖 Magisk `service.d` 正常执行；换设备/改 MAC 时改脚本顶部 `DEV`。

### B4. USB 蓝牙适配器的结论

CSR `0a12:0001`（`btusb.ko`）能初始化、能配对成功并保存 key，但重连时发送 key 后立刻 `disconn_complete reason=0x05` 认证失败，反复复现——固件缺陷，**不要推荐**。测试时若切过 USB 蓝牙，务必 `rmmod btusb`、恢复 `bt_keys.txt`（板载的备份 `bt_keys.wcnss.bak`）再 `insmod hci_smd.ko`。换回板载后若音箱拒 PSM 25，仍按上面「音箱断电重启」处理。

## 场景 C：让小智的 TTS/音乐走蓝牙而不是原 USB Speaker

APK 侧已改造好（`E:/cc10-build/usbxiaozhi-repo`，包 `com.cc10.xiaozhi`，产物 `app/build/lite19.apk`）：

- `BtAudio.streaming()`：同时校验 `/data/local/tmp/bt_a2dp.pid` 的进程存活 **且** `bt_a2dp.state == streaming`（只读 state 会被残留的 streaming 误导，播放进程会打开无人读的 FIFO 卡死）。
- `BtAudio.openSink()`：`su 0 sh -c "echo F > bt_ctl.fifo 2>/dev/null; exec busybox cat > bt_pcm.fifo"`，**只写 raw PCM，不写 WAV 头**；USB 回退分支（`tinyplay -D <card>`）才写 44 字节流式 WAV 头。
- `XzPlayer`（云端 TTS 24k→48k 立体声）与 `RootMp3Player`（本地快答/音乐，含 wav/mp3/m4a 解码重采样到 48k 立体声）启动时按 `BtAudio.streaming()` 二选一，`btMode` 标记，结束时等 800ms 尾音；`playWavRoot()` 同样优先蓝牙且跳过 RIFF 头。
- `XiaozhiBridge.wakeFlow()` 播放唤醒提示后 `sleep(bt ? 1350 : 900)`，避免把提示音录进麦克风。
- 改完 APK 构建安装：

```bash
cd E:/cc10-build/usbxiaozhi-repo && bash app/build.sh
MSYS_NO_PATHCONV=1 adb -s $D install -r app/build/lite19.apk
```

## 验收（每次改完都要闭环跑一遍）

1. 链路：`bt_a2dp.state == streaming`；`ps` 里 `bt_a2dp serve`、`bt-a2dp-guard.sh`、`usbmic-gain.sh` 都在；`dmesg | grep "0x041c tx timeout"` 无输出。
2. 蓝牙出声：`busybox timeout 20 /data/local/tmp/bt_a2dp tone d4:4b:b6:11:18:7a 2 440` 音箱响。
3. 应用播报（不依赖用户说话）：`curl -s -X POST http://<ip>:8080/api/test -d '{"action":"local_voice","text":"天气怎么样"}'`，等 12–15 秒看
   - `logcat -d | grep CC10Assistant | grep -E "xz player start|root=|xz tts|root wav done|quick done"`，应看到 `root=bt-a2dp` / `bt=true`；
   - `/data/local/tmp/bt_a2dp.log` 出现 `pcm flush`，状态保持 `streaming`。
   若 `local_voice` 没触发，先确认 HTTP 8080 在听（内置 Web 控制台，`LiteWeb.java`）且 `ws_ready`。
4. 麦克风：`logcat` 的 `kws level peak` 随说话到数百以上；外放 `hey_google_tts_48k.wav` 应出现 `wake hit`。
5. 重启（可选但建议）：`adb reboot` → 等 40s + 20s → 再查 `lsmod`（hci_smd）、`bt_a2dp.state=streaming`、`tinymix -D 1` 音量仍为 16。

## 包里有什么

- `scripts/99c-bt-a2dp.sh`、`scripts/bt-a2dp-boot.sh`、`scripts/bt-a2dp-guard.sh`：蓝牙守护开机自启三件套（设备目标路径 `/data/adb/...` 与 `/data/adb/service.d/99c-bt-a2dp.sh`）。
- `scripts/usbmic-gain.sh`、`scripts/99d-usbmic-gain.sh`：麦克风增益持久化（开机后台每 5 秒拉回 16 + AGC）。
- `scripts/diag-xiaozhi-audio.sh`：一键只读诊断（推到设备后 `su -c 'busybox sh /data/local/tmp/diag-xiaozhi-audio.sh'`）。
- `references/architecture.md`：设备与源码事实、内核事件细节、编译/部署命令、已知失败记录。
- `references/troubleshooting.md`：症状→原因→修复速查表。
