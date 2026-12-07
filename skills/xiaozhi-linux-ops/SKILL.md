---
name: xiaozhi-linux-ops
description: "小智 AI（xiaozhi-linux）在嵌入式 Linux 设备上的部署、音频排障与关键词调优。当用户提到小智/xiaozhi 没声音、能听不能说、麦克风不工作、USB 声卡、PulseAudio/pactl、唤醒词、打断词、告别语、蓝牙音箱、systemd 自启，或要在随身 WiFi 盒子、开发板、旧手机（Mobian）上跑语音助手时使用。含无 SFTP 环境的远程运维脚本与一键音频诊断。"
license: MIT
metadata:
  version: 1.0.0
  author: joe12801
description_zh: "小智 AI 在嵌入式 Linux 设备上的部署、音频排障与关键词调优：四层音频链路故障树（应用/PulseAudio/内核 USB/硬件）、唤醒词与打断词独立词表、告别语只休眠不退出、systemd 开机自启、蓝牙 A2DP 音箱。触发词：小智没声音、能听不能说、USB 声卡、pactl、唤醒词、打断词、告别语、蓝牙音箱。"
description_en: "Operate the xiaozhi AI voice assistant on embedded Linux: four-layer audio triage (app, PulseAudio, kernel USB, hardware), separate keyword tables for wake word and barge-in, farewell-as-standby semantics, systemd autostart, Bluetooth A2DP speaker. Trigger: no sound, pactl, USB sound card, wake word, interrupt keyword, systemd."
agent_created: true
---

# 小智 AI · Linux 设备运维

小智跑在资源受限的嵌入式 Linux 上，音频链路是 ALSA → PulseAudio（user 会话）→ 应用，
任意一环断掉的表现都是「没声音」，但根因和处理方式完全不同。本技能提供判据、诊断脚本
和已踩过的坑，避免重复试错。

## 三条铁律（先记住，能省一整晚）

1. **判断有没有在放音，只看 `pactl list sink-inputs short`，不要看 `systemctl is-active`。**
   服务 active、麦克风在采、日志干净，但 sink-inputs 为空 → 播放通道根本没建起来。
2. **不要对 USB 声卡做在线复位**（`echo 0/1 > .../authorized`、unbind/rebind、Hub 复位）。
   单 USB 口 + Hub 的板子上会把整个 `ci_hdrc` 控制器拖死，连 `/proc/asound/cards` 都读不出来。
   要复位就**断电重启**。
3. **所有音频命令必须以运行小智的那个用户身份执行**：
   `su <user> -c 'XDG_RUNTIME_DIR=/run/user/1000 LC_ALL=C pactl ...'`。
   root 会连到自己的实例或连不上；加 `LC_ALL=C` 是因为老版本 `pactl info` 输出本地化中文。

## 排障主流程

按顺序走，每一步都有明确判据。完整故障树和每条命令的解读见
`references/audio-triage.md`。

**Step 1 — 链路在哪断**

```bash
cat /proc/asound/cards                                                    # 声卡在不在
su <user> -c 'XDG_RUNTIME_DIR=/run/user/1000 pactl info'                    # pulse 通不通
su <user> -c 'XDG_RUNTIME_DIR=/run/user/1000 pactl list sink-inputs short'  # 有没有播放流
```

- `pactl` 报 **Connection refused** → pulse 卡死或僵尸，跳 Step 3
- `pactl` 正常但 **sink-inputs 为空** → 应用侧没开输出，重启小智；仍为空看 Step 2
- 有 sink-input 但不响 → `pactl list sinks` 查 `Mute` / `Volume`

**Step 2 — 内核 USB 层有没有报错**

```bash
dmesg | grep -iE 'usb 1-1|set_interface|urb|Cannot enable'
```

出现 `usb_set_interface failed (-110)`、`cannot reset (err = -71)`、
`still N active urbs on EP #xx` → USB 端点卡死，**断电重启**，别在线复位。

**Step 3 — pulse 是不是僵尸**

```bash
grep State /proc/$(pgrep -x pulseaudio)/status      # State: Z 就是僵尸
```

僵尸会把 `user@1000.service` 卡在 `deactivating`，导致 `systemctl --user restart pulseaudio`
永远失败。处理：`systemctl restart user@1000.service`，不行就整机重启。

**一键跑完以上三步**：把 `scripts/diag-audio.sh` 传上去执行，一次输出全链路快照。

## 远程运维

设备通常没有 SFTP 子系统，且 `chan.get_pty()` 在老 sshd 上会永久卡住。用本技能的脚本，
全部走 exec 通道，凭据从环境变量取：

```bash
export RHOST=192.168.2.x RUSER=root RPASS=***
python scripts/rsh.py "uptime; cat /proc/asound/cards" 60
python scripts/rput.py local.py /tmp/local.py
python scripts/rget.py /path/remote.py ./remote.py
```

Windows 上通过 Git Bash 调用时，命令里带 `/proc`、`/sys` 这类绝对路径必须加
`MSYS_NO_PATHCONV=1`，否则会被转成 `C:/Program Files/Git/proc/...`。

## 常见现象 → 处理

| 现象 | 判据 | 处理 |
|---|---|---|
| 完全没声音 | `sink-inputs` 为空 | 重启小智 → 仍空查 dmesg |
| 能唤醒不回话 | sink 的 `Mute`/`Volume` | 取消静音、调音量 |
| 喊了没反应 | 日志无 `kws 开始听唤醒词` | 连接未就绪；休眠逻辑不能 abort client |
| 打断不生效 | 日志 `打断监听已开（人声/唤醒词）` | 配 `barge_any_speech` |
| 它自己把话掐断 | 日志 `kws 命中: xxx` | 删口语类打断词或调高阈值 |
| 说再见后彻底哑了 | `systemctl is-active` | 走错 `enter_rest`，应走 `enter_standby` |
| 开机前 8 秒喊不醒 | 时间点对得上 | 正常现象，别当故障 |
| 服务正常退出后不回来 | `Restart=on-failure` | 改 `Restart=always` |

## 关键词相关

待命唤醒词、播报打断词、告别语是**三套独立机制**，改动方式和生效条件各不相同。
改词表、加打断词、调告别判定之前先读 `references/kws-and-farewell.md`，几个必踩的坑：

- 唤醒词和打断词**不能共用一份 `keywords.txt`**，要开独立模型目录（软链复用 .onnx）
- 新词必须能在 `models/kws/tokens.txt` 里拼出来，否则 sherpa **静默跳过**，不报错也不生效
- 配置只在启动时读一次，改完必须重启服务
- 告别语默认应当只休眠（`enter_standby`），**不能 abort client**，否则唤醒词永远起不来

## 参考资料

| 文件 | 内容 |
|---|---|
| `references/audio-triage.md` | 音频链路完整故障树、每步判据、pactl 14.2 兼容写法 |
| `references/kws-and-farewell.md` | 唤醒词/打断词/告别语的实现位置、改法、校验方法 |
| `references/pitfalls.md` | 踩坑清单（编号可 grep），含「绝对不能做」的几条 |
| `references/deploy.md` | 从零部署、systemd 单元、开机自启三道保险、蓝牙音箱 |

## 脚本

| 文件 | 用途 |
|---|---|
| `scripts/rsh.py` | SSH 执行命令（env 取凭据，pty 可选，合并 stderr） |
| `scripts/rput.py` / `rget.py` | base64 走 exec 通道传文件，无需 SFTP |
| `scripts/diag-audio.sh` | 在目标机一次跑完音频全链路诊断 |
| `scripts/wait-pulse.sh` | 服务启动前等 PulseAudio 就绪（最多 60s），可作 `ExecStartPre` |
