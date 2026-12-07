# 踩坑清单

编号可 grep（`grep '^## P'`）。标 **禁止** 的是会造成不可逆损害的操作。

---

## P01 禁止：在线复位 USB 声卡

```bash
echo 0 > /sys/bus/usb/devices/1-1.2/authorized     # 禁止
echo 1 > /sys/bus/usb/devices/1-1.2/authorized     # 禁止
```

单 USB 口 + Hub 的板子上，Hub 先掉线，`ci_hdrc` 控制器进入异常状态：
`lsusb` 卡住、`cat /proc/asound/cards` 返回 EBUSY，只能整机重启。
解绑重绑（`unbind`/`rebind`）同理，会把卡名搞成 `U0x8bb0x2902`、字符串描述符读不出。

**正确做法**：`systemctl reboot` 或断电。

## P02 禁止：把服务状态当放音依据

`systemctl is-active xiaozhi` 返回 `active`、source `RUNNING`、日志干净，
但完全可以一点声音都没有——因为根本没有 sink-input。

**唯一判据**：

```bash
su <user> -c 'XDG_RUNTIME_DIR=/run/user/1000 pactl list sink-inputs short'
```

空 = 播放通道没建起来。

## P03 禁止：让「回待命」的逻辑 abort 客户端

`_start_wake()` 要求 `self.client.is_ready`。一旦 abort，麦克风在采、模型在跑，
但**永远不会听唤醒词**，表现为「说完再见就彻底哑了，只能重启」。

回待命走 `enter_standby()`（不断连接）；只有真关机才走 `enter_rest()`。

## P04 高：PulseAudio 僵尸会把 user 会话一起拖死

链条：声卡阻塞 → pulse 线程卡死 → `pkill -9` → 进程变 `Z` →
`user@1000.service` 卡在 `deactivating (final-sigkill)` → 之后 `systemctl --user restart`
永远失败。

判断 `grep State /proc/<pid>/status`，看到 `State: Z` 就 `systemctl restart user@1000.service`，
不行整机重启。**不要反复 pkill**，只会让链更长。

## P05 高：root 和 user 两套 PulseAudio 抢卡

root 登录会额外起一个 pulse，和 `user` 的抢 `/dev/snd/*`。加 drop-in 禁掉：

```ini
# /etc/systemd/user/pulseaudio.service.d/10-no-root.conf
[Unit]
ConditionUser=!root
```

`.socket` 也要加一份。

## P06 中：pactl 14.2 没有新子命令

`pactl get-default-sink` / `get-sink-volume` 不存在；`pactl info` 输出中文。
一律改用 `LC_ALL=C pactl list sinks` 自行解析。

## P07 中：root 跑 venv python 缺 numpy

`pyvenv.cfg` 里 `include-system-site-packages = true`，numpy 只装在
`/home/<user>/.local/lib/python3.x/site-packages`。
root 执行 `.venv/bin/python` 会 `ModuleNotFoundError: numpy`。

所有验证脚本用 `su <user> -c 'cd /home/<user>/xiaozhi-linux && .venv/bin/python ...'`。

## P08 中：唤醒词和打断词共用 keywords.txt

sherpa spotter 绑死一份词表，两个会互相覆盖；更隐蔽的是 `_SpotterCache` 以
「目录 + 词表内容」为键，**词表一变就重载模型**（2 秒起），播报开头两秒等于没在听。

→ 打断词独立目录 `models/kws-barge/`，`.onnx` 软链复用，`keywords.txt` 各自一份。

## P09 中：关键词不在 tokens.txt 里会静默跳过

sherpa 不报错、也不生效，你以为加上了其实没有。
每个词都必须能用 `wake_words.pinyin_of()` 拼出来，且 token 数为偶数。
加词后必须校验。

## P10 中：配置只在启动时读一次

`config.json` 的改动（`wake_word`、`barge_*`、`audio_backend`）全部要重启服务才生效。
重启后 KWS 还需约 9~10 秒才就绪。

## P11 中：`Restart=on-failure` 不覆盖正常退出

`q`、`sys.exit(0)`、说「关机」走 `enter_rest` 后的正常退出，都不算失败，systemd 不会拉起。
需要「退了也自动回来」就改 `Restart=always`。

## P12 中：脚本写死 ALSA 卡号

`amixer -c 1`、`grep -i "C-Media"` 这类写法换机器/换 USB 口就废，且解绑重绑后卡名会变。
按 usbid 探测：

```bash
for c in /proc/asound/card*/usbid; do
    [ "$(cat "$c")" = "08bb:2902" ] && echo "${c%/usbid}"
done
```

设备名用 `alsa_output.usb-*` / `alsa_input.usb-*` 前缀匹配。
**找不到输出就 `exit 1`**，别让后面的服务拿着 null 设备硬跑。

## P13 中：systemd 服务比 PulseAudio 起得早

`systemd --user` 里的 pulseaudio 比系统服务晚起，实测能差近 2 分钟，
光靠 `After=` 保证不了。加 `ExecStartPre=wait-pulse.sh`：主动连一次 socket 触发激活，
每秒重试，最多 60 秒，超时也放行（`--backend pulse` 会自己降级）。

## P14 中：不开 linger，没人登录就没有音频

```bash
loginctl enable-linger user
```

不开的话 `systemd --user` 不起，PulseAudio 也就不在，服务起来了也没声音。

## P15 低：软链模型目录不能进 git

`models/kws-barge/*.onnx` 是绝对路径软链，提交后克隆必断链。
`.gitignore` 整目录忽略，运行时自动重建。

## P16 低：TTS 会自己触发打断词

外放设备没有系统级回声消除，「等一下」「停一下」它自己念出来也会被拾到。
删词或调高 `keywords_threshold`。

## P17 低：开机有约 8.5 秒「聋」窗口

Qualcomm 平台声卡第一次打开 pulse 采集流的固有开销，不是 `module-suspend-on-idle`
导致的（关掉也没用）。属正常现象，别当故障查。

## P18 低：`_default_models_dir()` 与工作目录无关

```python
Path(__file__).parent.parent / "models"
```

从任何 cwd 启动，模型都在项目根的 `models/`。排查路径问题时别被 `WorkingDirectory` 带偏。

## P19 低：硬断电会损坏 journal

```
systemd-journald: File /var/log/journal/<id>/system.journal corrupted or uncleanly
shut down, renaming and replacing.
```

会自动重命名替换，不影响系统。但频繁硬断电有风险，且是 P01 的诱因之一。

---

# 远程运维坑

## P20 Git Bash 把路径参数转成 Windows 路径

```bash
ssh root@host 'cat /proc/asound/cards'          # 错：路径被改写
MSYS_NO_PATHCONV=1 ssh root@host 'cat /proc/asound/cards'   # 对
```

用 paramiko 脚本时同理，命令字符串里带 `/proc`、`/sys` 的都要加。

## P21 设备没有 SFTP 子系统

`paramiko` 的 `open_sftp()` 直接报 `Channel closed`。
→ 走 exec 通道 + base64 分块传文件（见 `scripts/rput.py` / `rget.py`）。

## P22 sshd 分配 pty 会卡住

`chan.get_pty()` 之后命令经常不返回（老 sshd + 非交互 shell）。
→ paramiko 里去掉 `get_pty()`，直接 `exec_command`。需要交互时再用 `RPTY=1` 打开。

## P23 引号嵌套地狱

在 `ssh 'su <user> -c "python3 -c \"...\""'` 这种多层嵌套里改代码，几乎必然转义出错。
→ 把脚本写成文件传上去执行（`rput.py` + `rsh.py`），不要内联。

## P24 验证前先确认服务真的重启了

`systemctl restart` 后立刻检查，经常还在 `activating`。KWS 就绪要 9~10 秒，
`pactl` 的 sink 也要几秒才出现。等待后再判断，否则会误判成「改了没生效」。
