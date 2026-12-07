# 音频链路排障

## 链路与断点

```
xiaozhi (user)  →  PulseAudio (/run/user/1000)  →  ALSA  →  USB 声卡  →  喇叭 / 麦克风
   应用层                 音频服务层                    内核层          硬件层
```

四层任意一层断掉，用户感知都是「没声音」。**从上往下逐层排除，不要跳步**，否则容易
把应用配置问题误判成硬件损坏（真实案例：先判了声卡坏，实际是 USB 端点卡死，断电重启即恢复）。

| 层 | 一句话判据 | 命令 |
|---|---|---|
| 应用 | 有没有 sink-input | `pactl list sink-inputs short` |
| 服务 | pactl 能不能连上 | `pactl info` |
| 内核 | 声卡在不在、dmesg 有无 USB 错 | `cat /proc/asound/cards` / `dmesg` |
| 硬件 | 供电、口位 | `lsusb -v` 看 `MaxPower` |

## 0. 一分钟定性

```bash
cat /proc/asound/cards
su <user> -c 'XDG_RUNTIME_DIR=/run/user/1000 LC_ALL=C pactl info' | head -5
su <user> -c 'XDG_RUNTIME_DIR=/run/user/1000 LC_ALL=C pactl list sink-inputs short'
dmesg | grep -icE 'set_interface|active urbs|Cannot enable'
```

四种组合对应四个方向：

| cards | pactl | sink-inputs | 方向 |
|---|---|---|---|
| 有 | 正常 | 空 | 应用侧没开输出 → §1 |
| 有 | refused | — | pulse 挂了/僵尸 → §2 |
| 有 | 正常 | 有但不响 | 音量/静音/路由 → §4 |
| 空/读不出 | — | — | 内核或硬件 → §3 |

## 1. 应用层：sink-inputs 为空

服务 `active`、source `RUNNING`、日志无报错，唯独没有播放流。这是最容易误判的一类。

**先确认配置**

```bash
cat /home/<user>/.config/xiaozhi/config.json | grep -E 'audio_backend|output_device'
```

`audio_backend` 必须是 `pulse`（走 PulseAudio）或 `alsa`（直连声卡），两者设备名格式不同，
混用会静默失败。

**再看日志里播放有没有真的打开**

```bash
journalctl -u xiaozhi | grep -E 'pulse 播放|播放已开|audio'
```

正常会有一行 `pulse 播放已开 rate=24000 device=默认`。没有这行 = 播放器没起来。

**手动播一段验证链路**

```bash
su <user> -c 'XDG_RUNTIME_DIR=/run/user/1000 paplay /usr/share/sounds/alsa/Front_Center.wav'
echo rc=$?
```

`rc=0` 且能听到 → 应用层问题；`rc=0` 但听不到 → 音量/路由问题；
命令卡住不返回 → 下层（ALSA）写阻塞，去 §3。

播放时另开一个窗口看 sink 状态，正常应走 `SUSPENDED → RUNNING → IDLE`：

```bash
su <user> -c 'XDG_RUNTIME_DIR=/run/user/1000 LC_ALL=C pactl list sinks | grep -E "Name:|State:|Mute:|Volume:"'
```

## 2. 服务层：pactl 连不上

### 2.1 Connection refused 但进程还在

```bash
pgrep -a pulseaudio
ss -xlp | grep pulse        # socket 文件还在
grep State /proc/$(pgrep -x pulseaudio)/status
```

socket 在、进程在、却全部 refused → PulseAudio 的内部线程已经卡死（通常是被 ALSA 写阻塞
拖住的），daemon 只是还没退出。**不要指望它自己恢复。**

### 2.2 僵尸进程连锁（最麻烦的一种）

强杀之后会恶化成一条链：

```
声卡端点卡死 → pulse 的 ALSA 线程阻塞 → pkill -9 → 进程变 Z
  → user@1000.service 卡在 deactivating (final-sigkill)，回收不掉
  → 从此 systemctl --user restart pulseaudio 永远失败
```

判断：

```bash
grep State /proc/<pid>/status          # State: Z
systemctl is-active user@1000.service  # deactivating / failed
```

处理顺序：

```bash
systemctl restart user@1000.service    # 先试这个
# 仍然 deactivating 或起不来 → 整机重启
```

### 2.3 设备列表里只有 auto_null

说明 pulse 起来了但没认出任何真实声卡。检查：

```bash
su <user> -c 'XDG_RUNTIME_DIR=/run/user/1000 LC_ALL=C pactl list sinks short'
ls /dev/snd/
```

`/dev/snd` 有设备但 pulse 没有对应 sink → 声卡被别的进程占着（见 2.4），
或 pulse 启动早于 USB 枚举（用 `scripts/wait-pulse.sh` + 重试解决）。

### 2.4 root 和 user 两套 pulse 抢同一块声卡

root 登录会额外起一个 PulseAudio，和 `user` 的抢 `/dev/snd/*`。禁掉 root 那份：

```ini
# /etc/systemd/user/pulseaudio.service.d/10-no-root.conf
[Unit]
ConditionUser=!root
```

同样要加到 `pulseaudio.socket.d/`。

### 2.5 查谁占着声卡

```bash
fuser -v /dev/snd/* 2>&1
for p in /proc/[0-9]*; do ls -l $p/fd 2>/dev/null | grep -q snd && echo "$p $(cat $p/comm)"; done
```

## 3. 内核层：USB 端点卡死

### 3.1 典型 dmesg

```
usb 1-1.2: 1:0/1:1/2:0/2:1: usb_set_interface failed (-110)
usb 1-1-port2: cannot reset (err = -71)
usb 1-1-port2: Cannot enable. Maybe the USB cable is bad?
timeout: still 12 active urbs on EP #82
```

错误码含义：

| 码 | 名字 | 含义 |
|---|---|---|
| `-110` | ETIMEDOUT | 控制传输超时，设备不应答 |
| `-71` | EPROTO | 协议错误，端口复位失败 |
| `-19` | ENODEV | 设备已消失 |

`still N active urbs on EP #xx` 是关键：端点上有未完成的 URB，内核不会释放 PCM 句柄，
**任何进程都打不开这个设备**（表现为 `aplay` 卡住、`Device or resource busy`）。

端点编号能定位方向：

- `EP #1`（0x01）→ **播放**端点，坏在这里就是「能听不能说」
- `EP #82`（0x82）→ **采集**端点

### 3.2 处置：断电重启，别在线复位

```bash
# 绝对不要这么做
echo 0 > /sys/bus/usb/devices/1-1.2/authorized
echo 1 > /sys/bus/usb/devices/1-1.2/authorized
```

在「单 USB 口 + Hub」的板子上（`cat /sys/bus/usb/devices/usb1/maxchild` 返回 `1`），
复位会让 Hub 先掉线，`ci_hdrc` 控制器进入异常状态，之后 `lsusb` 卡住、
`cat /proc/asound/cards` 返回 EBUSY，只能整机重启。

**正确做法：`reboot` 或断电。** 重启后声卡通常会枚举到另一个端口号
（如 `1-1.2` → `1-1.1`），`dmesg` 错误计数归零。

### 3.3 声卡名会变，脚本别写死

解绑重绑之后卡名会从 `Device` 变成 `U0x8bb0x2902`，`amixer` 报
`cannot get min/max values for control`，字符串描述符读不出。

按 usbid 定位，不依赖卡号或厂商字符串：

```bash
for c in /proc/asound/card*/usbid; do
    [ "$(cat "$c")" = "08bb:2902" ] && echo "${c%/usbid}"      # → /proc/asound/card1
done
```

PulseAudio 设备名同理，用前缀匹配：`alsa_output.usb-*` / `alsa_input.usb-*`。

## 4. 音量、静音、路由

```bash
su <user> -c 'XDG_RUNTIME_DIR=/run/user/1000 LC_ALL=C pactl list sinks | grep -E "Name:|Mute:|Volume:|State:"'
```

- `Mute: yes` → `pactl set-sink-mute <name> 0`
- 音量过低 → `pactl set-sink-volume <name> 80%`
- 播放流跑到了错误的 sink → `pactl move-sink-input <id> <sink>`

采集侧增益不足（KWS 命中不稳）时，先看硬件增益是否已到顶，再考虑软件增益：

```bash
amixer -c 1 sget 'Mic Capture Volume'
```

已到 `+23.81dB` 仍偏小 → 用环境变量 `XIAOZHI_INPUT_GAIN=8`（x8 软件增益），
别继续拧 `amixer`。

## 5. pactl 14.2 兼容写法

老 Debian 上的 `pactl` 14.2 缺少新子命令，且输出本地化：

| 想用 | 实际 |
|---|---|
| `pactl get-default-sink` | 不存在 |
| `pactl get-sink-volume` | 不存在 |
| `pactl info` | 输出中文，脚本解析会挂 |

统一改用：

```bash
LC_ALL=C pactl list sinks          # 自己解析 Name:/Mute:/Volume:
LC_ALL=C pactl list sinks short    # 第一列 id，第二列 name
LC_ALL=C pactl list sink-inputs short
```

取默认 sink：

```bash
LC_ALL=C pactl info | awk -F': ' '/^Default Sink:/ {print $2}'
```

## 6. 恢复阶梯

按代价从小到大，前一步无效再走下一步：

| 级别 | 动作 | 适用 |
|---|---|---|
| 1 | `systemctl restart xiaozhi` | 应用侧没开输出 |
| 2 | `systemctl --user restart pulseaudio` | pulse 线程卡死但未僵尸 |
| 3 | `systemctl restart user@1000.service` | pulse 僵尸、user 管理器卡住 |
| 4 | `systemctl reboot` / 断电 | USB 端点卡死、控制器异常 |

第 4 级之前**不要**做任何 USB 在线复位尝试，那只会把可恢复状态变成必须重启。

## 7. 硬件侧隐患

`lsusb -v` 里如果 Hub 和声卡都标 `MaxPower 100mA`，正好卡在单口上限，音频链路会不稳。
排查顺序：**换 Hub 口 → 换带外部供电的 Hub → 换声卡**（CM108 / PCM2704，双 3.5mm 口）。

廉价随身 WiFi 盒子多是单节锂电 + 廉价 PMIC，断电瞬间电压跌落会把 USB 设备打进异常状态，
这也是端点卡死的诱因之一。长期常驻建议配带源 Hub + 低电量优雅关机。
