# 症状 → 原因 → 修复速查

> 通用前置：所有 adb 命令带 `MSYS_NO_PATHCONV=1`；设备端命令包在 `su -c '...'`；工具用 `/data/local/tmp/busybox`。

## A. 麦克风 / 语音输入

| 症状 | 排查 | 原因 | 修复 |
|---|---|---|---|
| 小智没反应，叫唤醒词不识别 | `tinymix -D 1` 看 `Mic Capture Volume`；`logcat -d | grep "kws level"` | 重启后增益归零（值为 0），KWS 峰值只有 50–65 | `tinymix -D 1 <idx> 16`、AGC 开；部署 `usbmic-gain.sh` + `99d-usbmic-gain.sh` 持久化；确认 `peak` 到数百以上 |
| 换了新麦克风就不行 | `cat /proc/asound/cards`、`cardN/stream0`、`ls -l /dev/snd/` | 新麦克风成为新 card（旧序号变了）、增益默认 0；或小智仍对着旧 card | 找出新 card 的 capture 节点（`pcmC<N>D0c`），确认 `CC10Assistant` 打开的输入；增益脚本遍历 1..3 |
| 增益正常但偶尔不响应 | `logcat | grep -E "ws |wake"` | WS 正在重连（`xz ws closed` / `xz -> reconnecting` / `xz wake: ws not ready`） | 等重连或查 Wi-Fi/网络；不是麦克风问题 |
| 增益设了又掉回 0 | `ps | grep usbmic-gain` | 守护脚本没跑（开机后被杀/ awk 语法导致失败） | 手动 `sh /data/adb/usbmic-gain.sh` 看报错；脚本内用 `busybox awk` 且单引号包程序 |
| 外放测试音没声音 | `ls -l /dev/snd/`、`stream0` 有无 Playback | 放音声卡不存在（只插了 capture-only 的麦克风） | 插回带 Playback 的 USB 声卡，或改走蓝牙输出 |
| tinyplay 播放报错 | `tinyplay file.wav -D <card> -d 0` 直接运行看输出 | 设备号错 / 声卡不支持该格式（需 48k/16bit/pcm 或支持的重采样） | 用 `stream0` 列出的 Rates/Format 重采样；`-D` 用 `/proc/asound/cards` 的序号 |

## B. 板载蓝牙（WCNSS / hci_smd）

| 症状 | 排查 | 原因 | 修复 |
|---|---|---|---|
| 没有 hci0 | `lsmod | grep -E "hci_smd|btusb"`、`ls /sys/class/bluetooth/` | 驱动未加载；或 `btusb` 占了 | `rmmod btusb`；`insmod /data/local/tmp/hci_smd.ko; echo 1 > /sys/module/hci_smd/parameters/hcismd_set` |
| `dmesg` 每 2 秒 `hci0 command 0x041c tx timeout` | `dmesg | grep -E "0x041c|hci_smd"` | 驱动只注入了合成 Complete 事件，漏了 `Command Status (0x0f)` | 用带双事件注入的 `hci_smd.ko`（见 architecture §2），重编重推重载 |
| ACL 连上 2 秒就断，`disconn_complete reason=0x16` | dmesg / 工具日志 | 0x041c 被固件回 0x0c 当失败，或误用了非 SSP 路线 | 使用拦截 0x041c + Command Status + Complete(LMP_HOST_SSP) 的驱动；不要屏蔽 LMP 位 |
| ACL 正常，认证失败（`auth_complete` 非 0 或 `no link key`） | `bt_keys.txt` 是否存在/匹配当前控制器 | 换过控制器（如 USB 蓝牙）后 key 丢失或旧 key 不匹配 | 删 `bt_keys.txt`，让音箱进配对状态后 `bt_a2dp pair <mac>`；或恢复 `bt_keys.wcnss.bak` |
| `ACL connection failed status=0x02` 循环 | `bt_a2dp scan 8` 能否扫到目标 | 寻呼超时：音箱关着/休眠/太远/被手机等占用 | 让用户给音箱断电重启、靠近、断开其他设备；守护会自动重连 |
| ACL/认证/加密成功，但 PSM 25 被拒 | 工具日志 `Connection refused - Security block`，立刻 `authorization pending`；对照 `BT_PSM=23` 测试 | 音箱侧 A2DP 会话残留（上次没走 Close）或它认为仍被别的设备占用 | 给音箱断电重启一次，别长按配对键；设备这边不用改 |
| 音箱侧已重启仍拒 PSM 25 | `BT_PSM=23` 可连、`BT_PSM=25` 拒 | 极少见：音箱固件内 A2DP 状态未清 | 断电等待 10 秒再上电；再不行把音箱恢复到可配对/重新配对 |
| 守护无故消失 | `ps | grep bt_a2dp`；`bt_a2dp.pid` 里的 pid 是否还活着 | ACL 断开时写 socket 触发 SIGPIPE 杀进程 | 工具内 `signal(SIGPIPE, SIG_IGN)`；`BtAudio.streaming()` 校验 `/proc/<pid>` 存活 |
| 状态显示 `streaming` 但播放没声/卡死 | `cat bt_a2dp.state`、pid 是否存活 | 残留的 state 文件骗过了应用，应用打开无人读的 FIFO 阻塞 | 应用侧必须 `state==streaming && pid alive`；守护挂掉由 guard 3 秒后拉起 |
| 守护连上后很快掉，循环 `exited rc=...` | 看 `bt_a2dp.log` 尾 20 行 | 音箱休眠/关机；或 `pair` 未完成（`no link key notification seen`） | 先确认 key 已存在并成功 tone；必要时重新配对 |
| 开机后没自启 | `ls -l /data/adb/service.d/`、手工跑 `sh /data/adb/service.d/99c-bt-a2dp.sh` | 99c/boot/guard 某步挂了；`setsid ... &` 写法不对；没有 chmod 755 | 用包里的三件套；`boot` 末尾 `exec busybox sh guard.sh`；确认 `/sys/module/hci_smd/parameters/hcismd_set` 能写 |
| USB 蓝牙重连必失败 | `btusb` 加载后 `auth_complete 0x00` → `disconn reason=0x05` | 0a12:0001 CSR 固件缺陷，可配对不可重连 | 放弃该适配器，切回板载（rmmod btusb + insmod hci_smd + 恢复 key） |

## C. 小智应用播放通路

| 症状 | 排查 | 原因 | 修复 |
|---|---|---|---|
| 小智声音还在原 USB Speaker | `logcat | grep "root=\|bt="`；`bt_a2dp.state` | 应用是旧 APK（未含 BtAudio 分支）；或蓝牙未 `streaming` 自动回退 | 安装新 `lite19.apk`；确认 `state=streaming` 且 pid 存活 |
| `local_voice` 播报没触发 | `curl http://<ip>:8080/api/status`；看 `ws_ready` | HTTP 未监听/端口漂移（8081–8083）或 WS 未就绪 | 查实际端口（`LiteWeb` 顺延）、等 `ws_ready` 再测 |
| 蓝牙播报开头被截/有杂音 | `bt_a2dp.log` 有无 `pcm flush` | 上一段缓冲残留；或蓝牙分支误写了 WAV 头 | 确认 openSink 前 `echo F > bt_ctl.fifo`；蓝牙分支绝不写 WAV 头；结束等 800ms |
| 播放卡住、日志停在 openSink | `ps` 看 `bt_a2dp serve`；`cat /proc/<pid>/fd` | 守护已死但 state 残留 → 应用打开 FIFO 卡死 | 应用 `BtAudio.streaming()` 校验 pid；重启守护由 guard 负责 |
| 播报完过一会又没反应 | `dmesg | grep hci`、`bt_a2dp.log` | 音箱休眠或 ACL 掉链，守护在重连 | 等重连（state 回 streaming）；如长期 0x02 让用户给音箱上电/靠近 |

## D. 重启后整链路回归清单

1. `lsmod | grep hci_smd` 有输出，`ls /sys/class/bluetooth/` 出现 `hci0`。
2. `ps | grep -E "bt_a2dp serve|bt-a2dp-guard|usbmic-gain"` 三个都在。
3. `cat bt_a2dp.state` == `streaming`（若音箱没开则 `connecting`，开/重启音箱后会恢复）。
4. `tinymix -D 1` 的 `Mic Capture Volume` == 16、AGC On；`logcat` 的 `kws level peak` 能到数百。
5. `POST /api/test {"action":"local_voice","text":"天气怎么样"}` → 日志 `root=bt-a2dp`/`bt=true`、`bt_a2dp.log` 有 `pcm flush`、音箱出声。
6. `dmesg | grep "0x041c tx timeout"` 为空。
