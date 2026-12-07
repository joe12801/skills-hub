# 部署与自启

## 一、硬件与环境假设

| 项 | 典型值 |
|---|---|
| 设备 | 4G 随身 WiFi 盒子 / 开发板 / 旧手机（Mobian） |
| 架构 | ARM，内核 5.x |
| USB | 常常**只有一个口**（`cat /sys/bus/usb/devices/usb1/maxchild` → `1`） |
| 声卡 | TI PCM2902（`08bb:2902`）、CM108、PCM2704 等 USB 音频 |
| 音频 | PulseAudio（user 会话，`/run/user/1000`） |
| 运行用户 | `<user>`（uid 1000），**不要用 root** |

**为什么不用 root 跑小智**：root 会拉起自己的 PulseAudio 实例，和 `user` 的抢
`/dev/snd/*`；且 venv 的 numpy 在 user 的 site-packages 里，root 跑会缺包。

## 二、从零部署

### 1. 依赖

```bash
apt install -y libopus0 pulseaudio-utils alsa-utils
cd /home/<user>/xiaozhi-linux
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

### 2. 声卡识别（`audio-setup.sh`）

开机时找到 USB 声卡并设为默认。**核心是按 usbid 找卡，不写死卡号**：

```bash
find_card() {
    for c in /proc/asound/card[0-9]*; do
        [ -e "$c/usbid" ] || continue      # 板载卡没有 usbid，不会误选
        printf '%s' "${c##*card}"
        return 0
    done
    return 1
}
```

然后按 `alsa_output.usb-*` / `alsa_input.usb-*` 前缀匹配 sink / source，
优先选同时有输入输出的（全双工），设为默认、取消静音、设音量。
**找不到输出就 `exit 1`**，别让后面的服务拿着 null 设备硬跑。

```bash
systemctl enable --now audio-setup.service
```

### 3. 等 PulseAudio（`wait-pulse.sh`）

```bash
#!/bin/sh
export XDG_RUNTIME_DIR=/run/user/1000
export HOME=/home/user
i=0
while [ $i -lt 60 ]; do
    if pactl info >/dev/null 2>&1; then
        echo "pulse 就绪，用时 ${i}s"; exit 0
    fi
    i=$((i + 1)); sleep 1
done
echo "pulse 60s 内未就绪，仍继续启动（pulse 后端会自愈）" >&2
exit 0
```

关键点：`pactl info` 本身会触发 socket 激活，所以第一次探测就能把 pulse 拉起来。
超时也 `exit 0`，不要卡死开机流程。

### 4. 用户会话常驻

```bash
loginctl enable-linger user
```

不开的话没人登录时 `systemd --user` 不起，PulseAudio 也就不在。

### 5. 服务单元

```ini
[Unit]
Description=Xiaozhi AI Voice Assistant
After=network-online.target sound.target bluetooth.service audio-setup.service
Wants=network-online.target bluetooth.service audio-setup.service

[Service]
Type=simple
User=<user>
WorkingDirectory=/home/<user>/xiaozhi-linux
Environment=XDG_RUNTIME_DIR=/run/user/1000
Environment=HOME=/home/user
# 硬件增益已到顶仍偏小时才加，x8 软件增益
Environment=XIAOZHI_INPUT_GAIN=8
ExecStartPre=/usr/local/bin/wait-pulse.sh
ExecStart=/home/<user>/xiaozhi-linux/.venv/bin/python -m xiaozhi_linux --backend pulse
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
```

```bash
systemctl daemon-reload && systemctl enable --now xiaozhi
```

### 6. 自启三道保险

| 环节 | 保障 |
|---|---|
| 服务自启 | `systemctl enable xiaozhi` |
| 声卡识别 | `audio-setup.service`（enabled） |
| 音频就绪 | `ExecStartPre=wait-pulse.sh`，最多 60s |
| 用户会话 | `loginctl enable-linger user` |

实测健康状态：**开机 7 秒服务 active**，`wait-pulse.sh` 用时 0 秒（linger 已提前拉起 pulse）。

验证开机自启：

```bash
systemctl is-enabled xiaozhi
journalctl -b -u xiaozhi --no-pager | head -10     # 应能看到本次开机的启动记录
```

## 三、配置文件

`/home/<user>/.config/xiaozhi/config.json`：

```json
{
  "audio_backend": "pulse",
  "wake": true,
  "wake_word": "小智小智",
  "barge_in": true,
  "barge_any_speech": false,
  "barge_words": "小智,小智小智,嘿小智,等一下,等等,停,停一下,暂停,打住,别说了,别念了"
}
```

| 配置 | 说明 |
|---|---|
| `audio_backend` | `pulse` 走 PulseAudio；`alsa` 直连声卡 |
| `wake_word` | 待命唤醒词，逗号分隔可多个 |
| `barge_in` | 播报中允许打断 |
| `barge_any_speech` | `true`=一开口就打断；`false`=只认 `barge_words` |
| `barge_words` | 打断词表，逗号/顿号分隔 |

改完必须 `systemctl restart xiaozhi`，并且 `chown user:user` 配置文件。

## 四、蓝牙音箱（A2DP）

小智默认输出到板载/USB 声卡。改用蓝牙音箱要同时改 PulseAudio 默认 sink 和
小智的 `output_device`。

### 1. 前提：音箱必须支持 A2DP Sink

```bash
bluetoothctl info <MAC> | grep -i uuid
```

看到 `0000110b`（A2DP Sink）才能放音。只有 `0000110e`（AVRCP）不够。
**没有 `0000111e`（HFP）/`00001108`（Headset）就说明它的麦克风在蓝牙层不可用**，
只能用小智所在设备的板载/USB 麦克风。

### 2. 配对与切换

```bash
bluetoothctl <<'EOF'
power on
agent on
default-agent
scan on
EOF
# 看到 MAC 后
bluetoothctl pair <MAC>
bluetoothctl trust <MAC>
bluetoothctl connect <MAC>
```

连接成功后 PulseAudio 会出现 `bluez_sink.<MAC 下划线化>.a2dp_sink`。

### 3. root 跑服务时的 PulseAudio 权限

小智以 root 跑、pulse 在 `user` 会话里时，需要让 root 能连过去：

```bash
mkdir -p /root/.config/pulse
cp /home/<user>/.config/pulse/cookie /root/.config/pulse/
```

服务单元里加：

```ini
Environment=PULSE_SERVER=unix:/run/user/1000/pulse/native
```

### 4. 掉线自动重连（看门狗）

D-Bus 的 `Connected` 信号在 bluez 上不可靠，**改轮询**：

```bash
busctl get-property org.bluez /org/bluez/hci0/dev_XX org.bluez.Device1 Connected
```

每 3 秒轮询一次，掉线 → 播提示音 → 重连 → 重启小智。
防抖要做成「延后排队」而不是「跳过」，否则掉线期间的事件会被永久丢弃，
表现为音箱回来后一直静音。

## 五、电源

廉价盒子的单节锂电 + 廉价 PMIC，断电瞬间电压跌落会把 USB 设备打进异常状态
（见 `pitfalls.md` P01 的诱因）。长期常驻建议：

- 用带外部供电的 Hub；
- 加低电量优雅关机脚本（读 `/sys/class/power_supply/*/capacity`，低于阈值走
  `systemctl poweroff`），别让它硬掉电。
