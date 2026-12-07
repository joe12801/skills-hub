#!/bin/sh
# 小智 AI · 音频链路一键诊断
#
# 在目标机上运行，一次输出从应用层到内核层的全链路快照，并在末尾给结论。
# 只读，不修改任何配置。
#
# 用法：
#   sh diag-audio.sh            # 自动探测 PulseAudio 所属用户
#   sh diag-audio.sh 1000       # 指定 uid
#   sh diag-audio.sh 1000 xiaozhi   # 指定 uid + 服务名
#
# 传法：
#   RHOST=... RUSER=root RPASS=... python rput.py diag-audio.sh /tmp/diag-audio.sh
#   RHOST=... RUSER=root RPASS=... python rsh.py "sh /tmp/diag-audio.sh" 90

SVC="${2:-xiaozhi}"
PUID="${1:-}"

# 全局英文输出：老版本工具会本地化（"总用量"、pactl 的中文 info），
# 既影响可读性也影响 grep 解析。
export LC_ALL=C

# ---------- 找 PulseAudio 的 uid ----------
if [ -z "$PUID" ]; then
    for d in /run/user/[0-9]*/pulse; do
        [ -S "$d/native" ] && PUID=$(basename "$(dirname "$d")")
    done
fi
[ -z "$PUID" ] && PUID=1000
PUSER=$(getent passwd "$PUID" 2>/dev/null | cut -d: -f1)

# ---------- 以 pulse 所属用户身份跑命令 ----------
# 所有 pactl 必须带 XDG_RUNTIME_DIR + LC_ALL=C：
# 前者决定连哪个实例，后者避免老版本 pactl 输出中文导致解析失败。
pcmd() {
    if [ "$(id -u)" = "$PUID" ]; then
        XDG_RUNTIME_DIR="/run/user/$PUID" LC_ALL=C sh -c "$1" 2>&1
    elif [ -n "$PUSER" ]; then
        su "$PUSER" -c "XDG_RUNTIME_DIR=/run/user/$PUID LC_ALL=C $1" 2>&1
    else
        echo "(找不到 uid=$PUID 对应的用户，跳过)"
    fi
}

hr() { echo; echo "===== $* ====="; }

hr "0. 环境"
echo "host    : $(hostname 2>/dev/null)"
echo "kernel  : $(uname -r)"
echo "uptime  : $(uptime -p 2>/dev/null || uptime)"
echo "pulse   : uid=$PUID user=${PUSER:-未知}"

hr "1. ALSA 声卡"
if [ -r /proc/asound/cards ]; then
    cat /proc/asound/cards
    echo "--- usbid（USB 卡才有）---"
    for c in /proc/asound/card*/usbid; do
        [ -e "$c" ] && echo "  ${c%/usbid} = $(cat "$c")"
    done
    echo "--- pcm 设备 ---"
    cat /proc/asound/pcm 2>/dev/null | head -10
else
    echo "!! /proc/asound/cards 读不出来 —— 内核/USB 控制器可能已异常"
fi

hr "2. USB 层"
if command -v lsusb >/dev/null 2>&1; then
    timeout 8 lsusb 2>&1 || echo "!! lsusb 超时/卡住"
else
    echo "(没有 lsusb)"
fi
echo "--- maxchild（1 = 只有一个 USB 口，无法绕开 Hub）---"
cat /sys/bus/usb/devices/usb1/maxchild 2>/dev/null || echo "(读不到)"

echo "--- 本次开机 USB 音频相关报错 ---"
if command -v dmesg >/dev/null 2>&1; then
    ERRS=$(dmesg 2>/dev/null | grep -icE 'set_interface failed|active urbs|Cannot enable|cannot reset')
    echo "错误行数: ${ERRS:-0}"
    [ "${ERRS:-0}" -gt 0 ] && dmesg 2>/dev/null | grep -iE 'set_interface failed|active urbs|Cannot enable|cannot reset' | tail -8
else
    echo "(没有 dmesg 权限)"
fi

hr "3. PulseAudio"
echo "--- 进程 ---"
pgrep -a pulseaudio 2>/dev/null || echo "(没有 pulseaudio 进程)"
for p in $(pgrep -x pulseaudio 2>/dev/null); do
    ST=$(grep -m1 '^State:' /proc/$p/status 2>/dev/null)
    echo "  pid=$p $ST"
    case "$ST" in
        *Z*)
            echo "    !! 僵尸进程：会把 user@$PUID 卡在 deactivating，"
            echo "       处理 systemctl restart user@$PUID.service，不行就整机重启"
            ;;
        *R*|*S*) : ;;   # R=运行 S=空闲休眠，都正常
    esac
done
echo "--- socket ---"
ls -la "/run/user/$PUID/pulse/" 2>/dev/null | head -6
echo "--- pactl info ---"
pcmd 'pactl info' | head -8

echo "--- sinks ---"
pcmd 'pactl list sinks short'
echo "--- sources ---"
pcmd 'pactl list sources short'
echo "--- sink-inputs（有没有在放音，只看这个）---"
SI=$(pcmd 'pactl list sink-inputs short')
if [ -z "$SI" ]; then
    echo "  （空 —— 没有任何播放流）"
else
    echo "$SI"
fi

echo "--- 默认设备 / 静音 / 音量 ---"
pcmd 'pactl list sinks' | grep -E 'Name:|Mute:|Volume:|State:' | head -12
pcmd 'pactl info' | grep -E 'Default (Sink|Source)' 

hr "4. 声卡占用"
command -v fuser >/dev/null 2>&1 && fuser -v /dev/snd/* 2>&1 | head -10
for p in /proc/[0-9]*; do
    ls -l "$p/fd" 2>/dev/null | grep -q snd && echo "  占用: $p $(cat "$p/comm" 2>/dev/null)"
done | head -10

hr "5. 服务"
if systemctl list-unit-files 2>/dev/null | grep -q "^$SVC\.service"; then
    echo "$SVC: $(systemctl is-active "$SVC" 2>/dev/null)"
    systemctl show "$SVC" -p ExecStart --no-pager 2>/dev/null | head -2
    echo "--- 最近日志 ---"
    journalctl -u "$SVC" -n 12 --no-pager 2>/dev/null | cut -c1-220 | tail -12
else
    echo "(没有 $SVC.service)"
fi

hr "6. 结论"
HINTS=0
if [ ! -r /proc/asound/cards ] || ! grep -q '^ *[0-9]' /proc/asound/cards 2>/dev/null; then
    echo "* 声卡没枚举出来 → 先看 USB 报错；需要就断电重启，别在线复位"
    HINTS=1
fi
if [ "${ERRS:-0}" -gt 0 ]; then
    echo "* USB 端点异常（-110 / -71 / active urbs）→ 断电重启，禁止 authorized=0/1 在线复位"
    HINTS=1
fi
if ! pcmd 'pactl info' | grep -q 'Server Name'; then
    echo "* pactl 连不上 → pulse 卡死或僵尸；grep State /proc/<pid>/status 看是不是 Z"
    echo "  处理：systemctl restart user@$PUID.service，不行就整机重启"
    HINTS=1
fi
if [ -z "$SI" ]; then
    echo "* 没有播放流 → 重启应用；仍为空再查 sink 是否存在"
    HINTS=1
fi
if [ "$HINTS" = 0 ]; then
    echo "* 链路看起来是通的。若仍无声，检查 sink 的 Mute/Volume，以及应用是否指向了这个 sink"
fi

echo
echo "（本脚本只读，未做任何修改）"
