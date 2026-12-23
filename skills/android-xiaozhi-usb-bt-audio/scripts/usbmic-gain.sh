#!/system/bin/sh
# 把 USB 声卡的麦克风采集音量拉回最大（Android 4.4 重启后常被重置为 0），并打开 AGC。
# 每 5 秒巡检一次，遍历 card 1..3，兼容换卡/换麦克风后序号变化。
BB=/data/adb/magisk/busybox
while true; do
  for d in 1 2 3; do
    tinymix -D $d >/dev/null 2>&1 || continue
    idx=$(tinymix -D $d 2>/dev/null | $BB awk '/Mic Capture Volume/{print $1; exit}')
    if [ -n "$idx" ]; then
      cur=$(tinymix -D $d 2>/dev/null | $BB awk '/Mic Capture Volume/{print $NF; exit}')
      [ "$cur" != "16" ] && tinymix -D $d $idx 16 >/dev/null 2>&1
    fi
    idx2=$(tinymix -D $d 2>/dev/null | $BB awk '/Auto Gain Control/{print $1; exit}')
    if [ -n "$idx2" ]; then
      cur2=$(tinymix -D $d 2>/dev/null | $BB awk '/Auto Gain Control/{print $NF; exit}')
      [ "$cur2" != "On" ] && tinymix -D $d $idx2 1 >/dev/null 2>&1
    fi
  done
  $BB sleep 5
done
