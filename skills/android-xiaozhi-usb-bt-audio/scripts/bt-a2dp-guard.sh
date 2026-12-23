#!/system/bin/sh
# 蓝牙 A2DP 推流守护（bt_a2dp serve 常驻循环，异常退出 3 秒后自动重启）
BB=/data/adb/magisk/busybox
DEV=d4:4b:b6:11:18:7a
LOG=/data/local/tmp/bt_a2dp.log
PIDF=/data/local/tmp/bt_a2dp_guard.pid

echo $$ > $PIDF
while true; do
  echo "[$(/system/bin/date 2>/dev/null || echo t)] guard: starting bt_a2dp serve" >> $LOG
  /data/local/tmp/bt_a2dp serve $DEV /data/local/tmp/bt_pcm.fifo >> $LOG 2>&1 </dev/null
  echo "[$(/system/bin/date 2>/dev/null || echo t)] guard: bt_a2dp exited rc=$?" >> $LOG
  $BB sleep 3
done
