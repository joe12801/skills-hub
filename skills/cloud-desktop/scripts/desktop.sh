#!/bin/bash
# 只搭 VNC 虚拟桌面（Xvfb + openbox + x11vnc + Chrome）
# 用法: bash <skill>/scripts/desktop.sh
set -u
SKILL_DIR=$(cd "$(dirname "$0")/.." && pwd)
RES=${DESKTOP_RES:-1280x800x24}

echo "[*] 搭建虚拟桌面 ($RES)..."

if ! pgrep -x Xvfb >/dev/null 2>&1; then
  Xvfb :0 -screen 0 "$RES" -ac +extension GLX +render -noreset > /tmp/xvfb.log 2>&1 &
  sleep 2
fi
if ! pgrep -x openbox >/dev/null 2>&1; then
  DISPLAY=:0 openbox --sm-disable > /tmp/openbox.log 2>&1 &
  sleep 1
fi
if ! pgrep -x x11vnc >/dev/null 2>&1; then
  DISPLAY=:0 x11vnc -display :0 -listen 0.0.0.0 -rfbport 5900 -forever -shared -nopw -o /tmp/x11vnc.log > /tmp/x11vnc.stdout 2>&1 &
  sleep 2
fi
netstat -tln 2>/dev/null | grep -q ':5900 ' && echo "[OK] VNC 就绪 (端口 5900)" || echo "[!] VNC 启动失败，看 /tmp/x11vnc.log"

if ! pgrep -f "google-chrome.*no-sandbox" >/dev/null 2>&1; then
  DISPLAY=:0 google-chrome --no-sandbox --disable-gpu --window-size=1200,700 --window-position=40,50 about:blank > /tmp/chrome.log 2>&1 &
  echo "[OK] Chrome 已启动"
fi
echo "[OK] 桌面完成，DISPLAY=:0"

# 若已装 WorkBuddy 桌面端且未运行，自动拉起（容器重建/休眠恢复后）
if [ -x /usr/local/bin/wb-workbuddy ]; then
  WB=/home/ubuntu/.workbuddy
  # 登录态丢失则从冗余包恢复（免重新扫码）
  if [ ! -f "$WB/keyblob" ]; then
    ARCHIVE=$(ls -t /workspace/cloud-backup/workbuddy-login-*.tar.gz 2>/dev/null | head -1)
    if [ -n "$ARCHIVE" ]; then
      echo "[*] WorkBuddy 登录态丢失，从冗余包恢复: $(basename "$ARCHIVE")"
      bash "$SKILL_DIR/scripts/restore-workbuddy-login.sh" "$ARCHIVE" 2>&1 | tail -4
    else
      echo "[!] 登录态丢失且无备份，需重新扫码登录"
    fi
  fi
  if ! pgrep -x workbuddy >/dev/null 2>&1; then
    nohup /usr/local/bin/wb-workbuddy > /home/ubuntu/workbuddy-autostart.log 2>&1 &
    echo "[OK] WorkBuddy 桌面端已拉起"
  fi
fi
