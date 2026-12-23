#!/system/bin/sh
# Magisk service.d 启动器：派生蓝牙 A2DP 引导守护后立即返回
BB=/data/adb/magisk/busybox
$BB setsid $BB sh /data/adb/bt-a2dp-boot.sh </dev/null >/dev/null 2>&1 &
sleep 1
exit 0
