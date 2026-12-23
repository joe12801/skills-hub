#!/system/bin/sh
# 只读诊断：输出 Android 4.4 小智设备的 USB 声卡/麦克风增益/蓝牙驱动与 A2DP 守护状态。
# 用法（设备端，root）：busybox sh /data/local/tmp/diag-xiaozhi-audio.sh
BB=/data/local/tmp/busybox
[ -x "$BB" ] || BB=/data/adb/magisk/busybox

echo "=== uptime"; $BB cat /proc/uptime
echo "=== asound/cards"; cat /proc/asound/cards
echo "=== dev/snd"; ls -l /dev/snd/ 2>/dev/null
echo "=== stream0 (per card)"
for c in /proc/asound/card*/stream0; do
  [ -f "$c" ] || continue
  echo "--- $c"
  $BB grep -E "Playback|Capture|Format|Channels|Rates" "$c"
done
echo "=== mixer per card"
for d in 1 2 3; do
  echo "--- card$d"
  tinymix -D $d 2>&1 | $BB grep -E "Mic Capture|Auto Gain|Master|PCM Playback" 
done
echo "=== lsusb"; $BB lsusb 2>/dev/null
echo "=== lsmod bt"; $BB lsmod 2>/dev/null | $BB grep -E '^hci_smd |^btusb '
echo "=== /sys/class/bluetooth"; ls -l /sys/class/bluetooth/ 2>/dev/null
echo "=== bt_a2dp.state"; $BB cat /data/local/tmp/bt_a2dp.state 2>/dev/null; echo
echo "=== bt_a2dp keys"; $BB cat /data/local/tmp/bt_keys.txt 2>/dev/null
echo "=== bt_a2dp log tail"; $BB tail -n 8 /data/local/tmp/bt_a2dp.log 2>/dev/null
echo "=== ps"; $BB ps 2>/dev/null | $BB grep -E "bt_a2dp serve|bt-a2dp-guard|usbmic-gain|com.cc10|tinyplay|tinycap" | $BB grep -v grep
echo "=== dmesg bt/audio tail"; $BB dmesg 2>/dev/null | $BB grep -iE "hci_smd|hci0|btusb|0x041c|usb.*audio|snd|btusb" | $BB tail -n 12
echo "=== CC10Assistant tail"
logcat -d -t 200 2>/dev/null | $BB grep CC10Assistant | $BB tail -n 20
echo "=== web status"
$BB wget -q -O - http://127.0.0.1:8080/api/status 2>/dev/null; echo
