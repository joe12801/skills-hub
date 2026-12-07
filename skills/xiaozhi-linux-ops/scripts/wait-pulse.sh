#!/bin/sh
# 服务启动前等 PulseAudio 就绪，最多 60 秒。
# 用法：作为 systemd 的 ExecStartPre
#
# 为什么需要：systemd --user 里的 pulseaudio 比系统服务晚起，实测能差近 2 分钟，
# 光靠 After= 保证不了。pactl info 本身会触发 socket 激活，所以第一次探测
# 往往就能把它拉起来。
#
# 超时也放行（exit 0）：--backend pulse 会自己降级，不要卡死开机流程。

PUID="${PULSE_UID:-1000}"
export XDG_RUNTIME_DIR="/run/user/$PUID"
export HOME="${PULSE_HOME:-/home/$(getent passwd "$PUID" | cut -d: -f1)}"

i=0
while [ "$i" -lt 60 ]; do
    if pactl info >/dev/null 2>&1; then
        echo "wait-pulse: pulse 就绪，用时 ${i}s"
        exit 0
    fi
    i=$((i + 1))
    sleep 1
done

echo "wait-pulse: 60s 内未就绪，仍继续启动（pulse 后端会自愈）" >&2
exit 0
