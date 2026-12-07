#!/bin/bash
# 恢复 WorkBuddy 桌面端登录态（容器重建/休眠后免扫码）
# 用法: bash <skill>/scripts/restore-workbuddy-login.sh [指定备份包]
#   不传参则自动取 /workspace/cloud-backup/ 下最新的 workbuddy-login-*.tar.gz
set -u
WB=/home/ubuntu/.workbuddy
WS_BK=/workspace/cloud-backup

echo "========== WorkBuddy 登录态恢复 =========="

ARCHIVE="${1:-}"
if [ -z "$ARCHIVE" ]; then
  ARCHIVE=$(ls -t "$WS_BK"/workbuddy-login-*.tar.gz 2>/dev/null | head -1)
fi
if [ -z "$ARCHIVE" ] || [ ! -f "$ARCHIVE" ]; then
  echo "[!] 未找到登录态备份包，需重新扫码登录"
  exit 1
fi
echo "[*] 使用备份: $(basename "$ARCHIVE")"

# 若 WorkBuddy 正在运行，先停掉（避免写覆盖）
if pgrep -x workbuddy >/dev/null 2>&1; then
  for pid in $(pgrep -x workbuddy); do kill "$pid" 2>/dev/null || true; done
  sleep 3
  echo "[OK] 已停止 WorkBuddy"
fi

mkdir -p "$WB"
chown ubuntu:ubuntu "$WB"

# 解压恢复（保留包内原有路径结构）
tar -xzf "$ARCHIVE" -C "$WB"
chown -R ubuntu:ubuntu "$WB"
echo "[OK] 登录态已恢复: keyblob / device-id / local_storage / app/session / 用户数据"

# 重新拉起
nohup /usr/local/bin/wb-workbuddy > /home/ubuntu/workbuddy-autostart.log 2>&1 &
sleep 10
echo "===== 恢复后状态 ====="
echo "WorkBuddy 进程: $(pgrep -x workbuddy | wc -l) | 渲染: $(pgrep -f 'type=renderer' | wc -l)"
echo "[!] 若进程数 < 6，查看 /home/ubuntu/workbuddy-autostart.log"
