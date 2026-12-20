#!/usr/bin/env bash
# start_cdp_chrome.sh —— Linux/VNC 桌面拉起带 CDP 的有头 Chrome/Chromium（Windows 见 start_cdp_chrome.bat）
# 用法（在 VNC 桌面的终端或 SSH 里执行均可，窗口会出现在 DISPLAY 对应的桌面）：
#   bash start_cdp_chrome.sh                    # 默认账号 default：CDP 9444，数据目录 ~/.pdd-logistics
#   PDD_ACCOUNT=b bash start_cdp_chrome.sh      # 账号 b：CDP 端口自动分配（9445 起），数据目录 ~/.pdd-logistics/accounts/b
# 环境变量：PDD_ACCOUNT（默认 default）、PDD_CDP_PORT（默认按账号自动分配）、
#           PDD_DATA_DIR（默认按账号自动分配）、PDD_DISPLAY（默认 :99）、PDD_CHROME_BIN（指定浏览器可执行文件）
set -u
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# 账号 -> 数据目录/端口 统一由 pdd_accounts.py 解析（与 python 脚本同一套规则，端口固定不变）
if command -v python3 >/dev/null 2>&1 && [ -f "$SCRIPT_DIR/pdd_accounts.py" ]; then
  eval "$(python3 "$SCRIPT_DIR/pdd_accounts.py" env "${PDD_ACCOUNT:-default}")"
fi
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
  echo "CDP $PORT already online (account=${PDD_ACCOUNT:-default} data=$DATA)"
  exit 0
fi

CHROME="$(find_chrome)" || { echo "未找到 Chrome/Chromium，可设置 PDD_CHROME_BIN 指定路径"; exit 1; }
if [ -z "${DISPLAY:-}" ]; then export DISPLAY="${PDD_DISPLAY:-:99}"; fi
# 多账号窗口并排：9444 -> x=0，9445 -> x=480，9446 -> x=960 …（避免多个 Chrome 窗口叠在一起）
WIN_X=$(( (PORT - 9444) * 480 ))
if [ "$WIN_X" -lt 0 ] || [ "$WIN_X" -gt 1120 ]; then WIN_X=0; fi
echo "chrome=$CHROME display=$DISPLAY port=$PORT account=${PDD_ACCOUNT:-default} profile=$PROFILE win_x=$WIN_X"
setsid "$CHROME" \
  --remote-debugging-port="$PORT" \
  --user-data-dir="$PROFILE" \
  --no-first-run --no-default-browser-check --disable-sync \
  --disable-gpu --disable-dev-shm-usage --no-sandbox \
  --disable-features=Translate,OptimizationHints \
  --window-position=$WIN_X,0 --window-size=480,900 \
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
