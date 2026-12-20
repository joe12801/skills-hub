#!/usr/bin/env bash
# start_cdp_chrome.sh —— Linux/VNC 桌面拉起带 CDP 的有头 Chrome/Chromium（Windows 见 start_cdp_chrome.bat）
# 用法（在 VNC 桌面的终端或 SSH 里执行均可，窗口会出现在 DISPLAY 对应的桌面）：
#   bash start_cdp_chrome.sh
# 环境变量：PDD_CDP_PORT（默认 9444）、PDD_DATA_DIR（默认 ~/.pdd-logistics）、
#           PDD_DISPLAY（默认 :99）、PDD_CHROME_BIN（指定浏览器可执行文件）
set -u
PORT="${PDD_CDP_PORT:-9444}"
DATA="${PDD_DATA_DIR:-$HOME/.pdd-logistics}"
PROFILE="$DATA/profile_xdesk"
LOG="$DATA/chrome_cdp.log"
mkdir -p "$PROFILE" "$DATA"

find_chrome() {
  if [ -n "${PDD_CHROME_BIN:-}" ] && [ -x "$PDD_CHROME_BIN" ]; then echo "$PDD_CHROME_BIN"; return 0; fi
  for b in google-chrome google-chrome-stable chromium chromium-browser chrome; do
    p="$(command -v "$b" 2>/dev/null)" && [ -n "$p" ] && { echo "$p"; return 0; }
  done
  for p in "$HOME"/.cache/ms-playwright/chromium-*/chrome-linux*/chrome; do
    [ -x "$p" ] && { echo "$p"; return 0; }
  done
  return 1
}

# 已有实例在线就直接复用
if curl -fsS -m 2 "http://127.0.0.1:$PORT/json/version" >/dev/null 2>&1; then
  echo "CDP $PORT already online"
  exit 0
fi

CHROME="$(find_chrome)" || { echo "未找到 Chrome/Chromium，可设置 PDD_CHROME_BIN 指定路径"; exit 1; }
if [ -z "${DISPLAY:-}" ]; then export DISPLAY="${PDD_DISPLAY:-:99}"; fi
echo "chrome=$CHROME display=$DISPLAY port=$PORT profile=$PROFILE"
setsid "$CHROME" \
  --remote-debugging-port="$PORT" \
  --user-data-dir="$PROFILE" \
  --no-first-run --no-default-browser-check --disable-sync \
  --disable-gpu --disable-dev-shm-usage --no-sandbox \
  --disable-features=Translate,OptimizationHints \
  --window-position=0,0 --window-size=480,900 \
  --lang=zh-CN \
  "about:blank" >>"$LOG" 2>&1 </dev/null &

for i in $(seq 1 40); do
  sleep 0.5
  if curl -fsS -m 2 "http://127.0.0.1:$PORT/json/version" >/dev/null 2>&1; then
    echo "CDP online: http://127.0.0.1:$PORT/json/version ($(date '+%H:%M:%S'))"
    exit 0
  fi
done
echo "Chrome 启动失败或超时，日志：$LOG"
tail -20 "$LOG" 2>/dev/null
exit 1
