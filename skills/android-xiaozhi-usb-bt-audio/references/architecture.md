# 架构与底层细节（android-xiaozhi-usb-bt-audio）

## 1. 设备与环境事实（参考机：160）

- 系统：Android 4.4.4，ARMv7（cortex-a7），内核 3.10.28，SELinux Permissive，Magisk（busybox 在 `/data/adb/magisk/busybox`，另有 `/data/local/tmp/busybox`）。
- 调试：`adb -s 192.168.2.160:5555`；`su -c '...'` 可用；系统 `sh` 缺 `tail/head/printf/md5sum/setsid/awk`；`su 0 sh` 会挂住。
- 小智应用：包名 `com.cc10.xiaozhi`，源码 `E:/cc10-build/usbxiaozhi-repo`，产物 `app/build/lite19.apk`（约 1.9MB，安装后 codePath `/data/app/com.cc10.xiaozhi-1.apk`）。内置 Web 控制台（`LiteWeb.java`）监听 8080：`/`、`/api/status`、`/api/logs`、`POST /api/test`（`{"action":"local_voice","text":"..."}` / `{"action":"hourly_now"}`）、`/api/remind`、`/api/restart`。
- 唤醒引擎：Porcupine，日志 tag `CC10Assistant`，关键行：`xz kws level src=MIC engine=porcupine peak=N`、`xz kws hit: ...`、`xz wake hit: ...`、`xz ws open/closed/reconnecting`、`xz player start rate=... root=bt-a2dp|tinyplay`、`xz tts done frames=...`、`xz tts drain ... root=bt`、`root wav done frames=... ok=true bt=true`、`xz quick done spoken=true`。
- 音频设备：`card0` 为板载 msm8x16；USB 声卡依插入顺序编号（`tinymix -D N`、`tinyplay -D N -d 0 file.wav`、`tinycap`）。实测两类 USB 音频：
  - 旧 USB 放音声卡（`card2`，带 Playback），曾也兼放提示音；若 `lsusb` 只见 `08bb:2902` 且 `stream0` 只有 Capture、无 Playback，说明放音设备不在。
  - 新 USB 麦克风（`card1`，`C-Media USB PnP Sound Device`，仅 Capture：`pcmC1D0c`，Format S16_LE，1ch，48000/44100）。
- 常见坑：重启后 `tinymix -D 1` 的 `Mic Capture Volume` 归 0（AGC 也复位），KWS 峰值只有 50–65，听不到人声；设为 16 + AGC On 后正常峰值 687–822。混音器控件：`0 BOOL Mic Capture Switch`、`1 INT Mic Capture Volume`、`2 BOOL Auto Gain Control`。控件序号换声卡会变，脚本应动态查找序号。

## 2. 板载蓝牙：WCNSS + 自研 `hci_smd` 驱动

- 驱动源码：`E:/cc10-build/kobj/hcismd-src/hci_smd.c`；产物 `E:/cc10-build/kobj/out/hcismd/hci_smd.ko`（约 13.3KB），部署 `/data/local/tmp/hci_smd.ko`。
- 原理：打开 `/dev/smd2`（APPS_RIVA_BT_CMD）、`/dev/smd3`（APPS_RIVA_BT_ACL），注册自定义 bus=7 的 HCI 设备 `hci0`；`insmod` 后必须 `echo 1 > /sys/module/hci_smd/parameters/hcismd_set` 才真正启动控制器。`btusb` 不能同时加载（会抢 hci0）。
- 原始问题：内核在 ACL 完成后发 `Read Remote Features (0x041b)`，双方都声明支持 SSP 时再发 `Read Remote Extended Features (0x041c)`；WCNSS 对 0x041c 回 `Command Disallowed (0x0c)`，Linux 3.10 的 `hci_cs_read_remote_ext_features()` 把它当失败 → `hci_proto_connect_cfm + hci_conn_drop` → 2 秒断链（`disconn_complete reason=0x16` 等）。
- 失败过的方案：屏蔽 `Read Local Features Complete (0x1003)` 里的 `LMP_SIMPLE_PAIR`（位值是 0x08，不是 0x01）→ 内核跳过 SSP，但 `Write_SSP_Mode` 被拒 0x0c、走非 SSP 后对端仍 0x16 断开。不要回退到这个方案。
- 最终方案（`hci_smd_send_frame` 发送路径拦截）：当 `bt_cb(skb)->pkt_type == HCI_COMMAND_PKT` 且 `skb->len >= 5` 且 opcode（LE 读 2 字节）== `0x041c`：
  1. `bt_skb_alloc(6, GFP_ATOMIC)` 构造 **Command Status** 事件注入内核（`bt_cb()->pkt_type = HCI_EVENT_PKT`，`skb_orphan`，`hci_recv_frame`）：数据 `[0x0f, 0x04, status=0x00, ncmd=0x01, opcode_lo=0x1c, opcode_hi=0x04]`。作用：`hci_cmd_status_evt()` 中 `opcode != NOP` 时 `del_timer(&hdev->cmd_timer)` 并 `hci_req_cmd_complete()`，避免 2 秒后 `hci0 command 0x041c tx timeout`。
  2. `bt_skb_alloc(15, GFP_ATOMIC)` 构造 **Read Remote Extended Features Complete** 事件：`[0x23, plen=13, status=0, handle_lo, handle_hi, page=1, max_page=1, features[0]=0x01(LMP_HOST_SSP), 其余 0]`，同上注入。作用：内核置 `HCI_CONN_SSP_ENABLED`，继续 `Remote Name (0x0419)` → 认证 → 加密。
  3. 该命令不再发给固件（`ret = 0; goto out;`），并记一条 `BT_INFO` 日志（`hci_smd: synthetic ext-features reply for handle 0x....`）。
- 事件顺序很重要：先 Command Status 再 Complete；只发 Complete 会留下 `cmd_timer` 超时并干扰后续连接状态。
- 构建（cc10 内核交叉编译环境，zig 编译器脚本）：
  ```bash
  cd E:/cc10-build/kobj && bash -c "source E:/cc10-build/kobj/kbuild_zig28.sh && kcc E:/cc10-build/kobj/hcismd-src/hci_smd.c E:/cc10-build/kobj/out/hcismd/hci_smd.o hci_smd"
  python E:/cc10-build/kobj/mkmod.py hci_smd E:/cc10-build/kobj/out/hcismd/hci_smd.ko E:/cc10-build/kobj/out/hcismd/hci_smd.o
  ```
  签名/版本细节 `mkmod.py` 内部处理；`kcc` 定义在 `kbuild_zig28.sh`。
- 内核参考源码：`E:/cc10-build/hcismd-tool/kref/net_bluetooth_hci_event.c`（`hci_event_packet`、`hci_cmd_complete_evt`、`hci_cmd_status_evt`、`hci_remote_ext_features_evt`、`hci_remote_name_evt`）、`E:/cc10-build/hcismd-tool/kref/net_bluetooth_l2cap_sock.c`、常量在 `E:/cc10-build/kobj/linux28/include/net/bluetooth/{hci.h,hci_core.h}`。
- `hci_event_packet()` 逻辑：若 `hdev->sent_cmd` 且 `bt_cb(sent_cmd)->req.event == event` → `hci_req_cmd_complete(hdev, opcode, 0)`；`hci_cmd_status_evt` 在 `ev->status || (sent_cmd && !req.event)` 时也会调用 `hci_req_cmd_complete`。

## 3. 用户态 A2DP 工具 `bt_a2dp`（E:/cc10-build/hcismd-tool/bt_a2dp.c）

- 约 2000 行单 C 文件 + bluez-4.101 SBC 库（`sbc/`）；静态编译命令：
  ```bash
  cd E:/cc10-build/hcismd-tool
  E:/cc10-build/zig/zig-windows-x86_64-0.13.0/zig.exe cc -target arm-linux-musleabi -mcpu=cortex_a7 -static -Os -s -I. -Isbc -o bt_a2dp bt_a2dp.c sbc/sbc.c sbc/sbc_primitives.c sbc/sbc_primitives_armv6.c sbc/sbc_primitives_neon.c -lm
  ```
- raw HCI：`socket(AF_BLUETOOTH=31, SOCK_RAW, BTPROTO_HCI=1)`，`bind` sockaddr_hci{hci_dev=0}，`setsockopt(SOL_HCI, HCI_FILTER)`，`flt.type_mask = 1UL<<4`（只要事件；调试可 |1<<2 抓 ACL），`HCIDEVUP _IOW('H',201,int)`。
- L2CAP：`SOCK_SEQPACKET`，`struct sockaddr_l2`（packed 12 字节），先 `O_NONBLOCK` 再 `connect`，用 `poll` 等 `SO_ERROR`。AVDTP PSM=25，AVRCP PSM=23。
- 配对（SSP，用户态代答）：`IO_CAPABILITY_REPLY 0x042b` = bdaddr[6] + cap=0x03(NoInputNoOutput) + oob=0 + auth=0x04(GENERAL_BONDING)；`USER_CONFIRM_REPLY 0x042c`；`LINK_KEY_REPLY 0x040b`；`LINK_KEY_NEG_REPLY 0x040c`；`PIN_CODE_REPLY 0x040d`；保存 `Link Key Notify 0x18` 到 `/data/local/tmp/bt_keys.txt`（格式 `mac keyhex type`，例 `d4:4b:b6:11:18:7a <32位十六进制link key> 4`（例：`00112233445566778899aabbccddeeff`）），重连时收到 Link Key Request 回该 key。
- AVDTP/A2DP 信令：2 字节头 `(tid<<4)|(ptype<<2)|mtype` + signal id；Discover(0x01)、GetCap(0x02)、SetConf(0x03)、Open(0x06)、Start(0x07)、Close(0x08)、Suspend(0x09)。
  - Discover 响应每 SEP 2 字节：`{seid<<2|inuse<<1, type<<3|media<<4}`；
  - GetCap 请求 `seid<<2`；SetConf：远端 seid<<2 + 本地 seid=1<<2 + `{0x01,0x00}` + `{0x07,0x06}` + media_type=0 + codec=0 + 4 字节 SBC caps；Open 后再建一条 PSM25 媒体通道，再 Start。
- SBC caps 位布局：`c[0]` 高半字节频率（0x10=48k、0x20=44.1k、0x40=32k、0x80=16k），低半字节声道模式（0x01 joint stereo、0x02 stereo、0x04 dual、0x08 mono）；`c[1]` 高半字节 block length（0x10=16、0x20=12、0x40=8、0x80=4），bits3-2 subbands（0x04=8、0x08=4），bits1-0 alloc（0x01 loudness、0x02 SNR）；`c[2]` min bitpool，`c[3]` max bitpool。天猫精灵回 `ff ff 02 40` → 本次选定：48000Hz joint stereo、16 blocks、8 subbands、bitpool 51（min 2 / max 64 夹取），`sbc_get_frame_length=115`，`sbc_get_codesize=512`，frames_per_pkt=(672-13)/115=5，每帧 128 采样/声道，48k 时 RTP 时序戳每包 +`128*frames`。
- RTP 包：12 字节头 `{0x80,0x60,seq_be16,ts_be32,ssrc=1_be32}` + 1 字节 payload header（低 4 位 = frame count）+ N 帧 SBC（每帧 115B，包 payload 约 672B）。
- `serve` 模式要点：
  - `signal(SIGPIPE, SIG_IGN)`；`mkfifo` 并 `chmod 0666` 两条 FIFO：PCM `/data/local/tmp/bt_pcm.fifo`、控制 `/data/local/tmp/bt_ctl.fifo`；`O_RDWR|O_NONBLOCK` 打开，避免 open 阻塞与 EOF。
  - 状态机：每轮 `state=connecting` → `connect_and_pair()`（失败写日志、sleep 8s 再试）→ `setup_avdtp()`（失败 `close_avdtp()`、sleep 8s）→ `state=streaming` → `run_stream()`（`continuous=1`，输入 48000/2ch，从 PCM FIFO 读 s16le 转 SBC 发 RTP）；退出后 `close_avdtp()`、`state=connecting`、sleep 1。
  - 空闲保活：预编码一包全静音 SBC（`sil_pkt[700]`）；当源缓冲无数据时整包发静音，保持链路不断、不泄漏连接。
  - `'F'` 控制：drain PCM FIFO 并清空内部环形缓冲/重采样残留（`[a2dp] pcm flush`），避免上一次播放的陈旧音频串到下一次。
  - 统计日志每 50 包在 verbose 或 duration 模式打印，避免长时间运行刷爆日志。
- 模式：`scan [sec]`、`pair <mac>`、`tone <mac> [sec] [freq]`、`play <mac> <pcm|-> [--rate N] [--channels N] [--continuous]`、`serve <mac> [fifo]`。
- 目标音箱 MAC：`d4:4b:b6:11:18:7a`（天猫精灵）。

## 4. 小智 APK 的蓝牙输出改造（E:/cc10-build/usbxiaozhi-repo）

- 新增 `app/src/com/cc10/xiaozhi/BtAudio.java`：
  - 常量：`FIFO=/data/local/tmp/bt_pcm.fifo`、`CTL=/data/local/tmp/bt_ctl.fifo`、`STATE=/data/local/tmp/bt_a2dp.state`、`PID=/data/local/tmp/bt_a2dp.pid`、`BB=/data/adb/magisk/busybox`。
  - `streaming()`：`su 0 sh -c` 读 pid 文件，要求 pid 非空且 `/proc/<pid>` 存在且 STATE 内容 == `streaming` 才回显 `streaming`（修复过：只读 state 会被残留状态骗）。
  - `openSink()`：`ProcessBuilder("su","0","sh","-c","echo F > "+CTL+" 2>/dev/null; exec "+BB+" cat > "+FIFO)`，返回进程，向其 stdin 写 raw PCM。
- `XzPlayer.java`：字段 `btMode`；`startRoot()` 若 `BtAudio.streaming()` 则 `openSink()`，否则 `tinyplay -D ... /proc/self/fd/0`；仅 USB 模式写 44 字节流式 WAV 头；`finish()` 收尾 `if (btMode) Thread.sleep(800)` 让守护把尾包发完；日志 `root=bt-a2dp` / `root=tinyplay`。
- `RootMp3Player.java`：`btMode`；`startInternal()` 同上二选一；`decodeLoop()`/`decodeWavLoop()` 结束关 stdin、等进程退出、`if (bt) sleep(800)`；保留 `GATE` 抢占与 `tinyplayCommand()` 回退。
- `XiaozhiBridge.wakeFlow()`：`svc.playWake()` 后 `sleep(BtAudio.streaming()?1350:900)`。
- `playWavRoot(path)`（本地提示音）：优先蓝牙，后台线程读 WAV 并定位 `data` 块后直写 PCM（无头）；失败回退 tinyplay。
- 关键不变量：蓝牙分支**绝不能写 WAV 头**（守护把 stdin 原样当 s16le 48k 立体声），USB 分支必须写 WAV 头（tinyplay 流式 stdin 要求）。
- 构建：`cd E:/cc10-build/usbxiaozhi-repo && bash app/build.sh`，产物 `app/build/lite19.apk`；安装 `adb -s <dev> install -r app/build/lite19.apk`。

## 5. 开机自启与脚本部署

- 设备路径：
  - `/data/local/tmp/hci_smd.ko`、`/data/local/tmp/bt_a2dp`、`/data/local/tmp/bt_keys.txt`（及 `.wcnss.bak`）、`hey_google_tts_48k.wav`、`test_melody.pcm`；
  - `/data/adb/bt-a2dp-boot.sh`、`/data/adb/bt-a2dp-guard.sh`、`/data/adb/usbmic-gain.sh`（0755）；
  - `/data/adb/service.d/99c-bt-a2dp.sh`、`/data/adb/service.d/99d-usbmic-gain.sh`（0755）。
- 运行产物：`/data/local/tmp/bt_a2dp.log`、`bt_a2dp.state`、`bt_a2dp.pid`、`bt_a2dp_guard.pid`、`bt_pcm.fifo`、`bt_ctl.fifo`。
- 排查 setsid 不启动：不要写 `setsid cmd &` 期望立即生效并继续脚本；稳妥写法是 `99c` 里 `busybox setsid busybox sh boot.sh </dev/null >/dev/null 2>&1 &`，而 `boot.sh` 末尾用 `exec busybox sh guard.sh` 前台进入循环（guard 自己再派生 `bt_a2dp serve` 子进程）。实测 reboot 后 `bt-a2dp-guard.sh`、`bt_a2dp serve`、`usbmic-gain.sh` 均能被拉活。
- reboot 验证流程：`adb reboot` → `sleep 40` → `wait-for-device` → `sleep 20` → 检查 `lsmod`、`/sys/class/bluetooth`、state、进程、`tinymix -D 1`、`logcat` 峰值。

## 6. USB 蓝牙适配器（不推荐）

- 设备：CSR 兼容 `0a12:0001` USB2.0-BT，驱动 `E:/cc10-build/kobj/out/btusb/btusb.ko`（也推到 `/data/local/tmp/btusb.ko`）。
- 实测：`insmod btusb.ko` 后 hci0 出现，能扫描、能建立 ACL、能触发并完成一次 SSP 配对（`bt_keys.txt` 保存新 key）；但重连时回发 key 后收到 `auth_complete 0x00`，随即音箱发 `disconn_complete reason=0x05`（认证失败），L2CAP 后续 `Connection refused`，多轮配对重连结果一致 → 该固件兼容性缺陷，无法靠软件修。
- 切回板载：`killall -9 bt_a2dp`、`rmmod btusb`、`insmod /data/local/tmp/hci_smd.ko`、`echo 1 > .../hcismd_set`、`cp /data/local/tmp/bt_keys.wcnss.bak /data/local/tmp/bt_keys.txt`，再拉起 `99c-bt-a2dp.sh`。
