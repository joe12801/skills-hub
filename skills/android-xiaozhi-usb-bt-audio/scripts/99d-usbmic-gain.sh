#!/system/bin/sh
# Magisk service.d 启动器：后台派生麦克风增益持久化守护后立即返回
BB=/data/adb/magisk/busybox
$BB setsid $BB sh /data/adb/usbmic-gain.sh </dev/null >/dev/null 2>&1 &
sleep 1
exit 0
