#!/bin/bash
# 只搭 VNC 虚拟桌面（Xvfb + openbox + x11vnc + Chrome）
# 用法: bash <skill>/scripts/desktop.sh
set -u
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
