#!/system/bin/sh
# 开机加载板载 WCNSS 蓝牙驱动（hci_smd.ko）并拉起天猫精灵 A2DP 常驻推流守护
BB=/data/adb/magisk/busybox
LOG=/data/local/tmp/bt_a2dp.log

# 1) 等 WCNSS/SMD 就绪后加载自研 hci_smd.ko 并启用控制器
i=0
while [ $i -lt 90 ]; do
  if [ -d /sys/class/bluetooth/hci0 ]; then
    break
  fi
  if ! $BB lsmod 2>/dev/null | $BB grep -q '^hci_smd '; then
    $BB insmod /data/local/tmp/hci_smd.ko 2>/dev/null
    $BB sleep 1
  fi
  echo 1 > /sys/module/hci_smd/parameters/hcismd_set 2>/dev/null
  if [ -d /sys/class/bluetooth/hci0 ]; then
    break
  fi
  $BB sleep 1
  i=$((i+1))
done

# 2) 确保没有加载 USB 蓝牙驱动抢占 hci0
$BB lsmod 2>/dev/null | $BB grep -q '^btusb ' && $BB rmmod btusb 2>/dev/null

# 3) 停掉旧的守护/守护循环（按 pid 文件，避免 pkill 误伤包含同名字符串的脚本）
for pf in /data/local/tmp/bt_a2dp.pid /data/local/tmp/bt_a2dp_guard.pid; do
  if [ -f "$pf" ]; then
    old=$($BB cat "$pf" 2>/dev/null | $BB tr -cd '0-9')
    if [ -n "$old" ] && [ -d "/proc/$old" ]; then
      kill -9 "$old" 2>/dev/null
    fi
  fi
done
$BB sleep 1

# 4) 前台进入守护循环（由 99c-bt-a2dp.sh 在 service.d 中后台派生本脚本；
#    异常退出自动重启；音箱未开/未连上时内部自动重连）
echo "[$(/system/bin/date 2>/dev/null || echo t)] boot: launching bt_a2dp guard" >> $LOG
exec $BB sh /data/adb/bt-a2dp-guard.sh
