#!/bin/bash
# Launch the dedicated Chrome with CDP on $GV_CDP_PORT (remote side).
# Idempotent: exits 0 immediately if CDP already answers.
# Env: GV_DIR, GV_PROFILE_DIR, GV_DISPLAY, GV_CDP_PORT, GV_CHROME_BIN
GV_DIR="${GV_DIR:-$HOME/.gv-tools}"
GV_PROFILE_DIR="${GV_PROFILE_DIR:-$HOME/.gv-profile}"
GV_DISPLAY="${GV_DISPLAY:-:99}"
GV_CDP_PORT="${GV_CDP_PORT:-9450}"
GV_CHROME_BIN="${GV_CHROME_BIN:-}"

if curl -s -m 3 "http://127.0.0.1:${GV_CDP_PORT}/json/version" | grep -q Browser; then
  echo "already running on ${GV_CDP_PORT}"
  exit 0
fi

find_chrome() {
  if [ -n "$GV_CHROME_BIN" ] && [ -x "$GV_CHROME_BIN" ]; then echo "$GV_CHROME_BIN"; return 0; fi
  for b in google-chrome google-chrome-stable chromium chromium-browser; do
    p=$(command -v "$b" 2>/dev/null)
    if [ -n "$p" ]; then echo "$p"; return 0; fi
  done
  for p in "$HOME"/.cache/ms-playwright/chromium-*/chrome-linux*/chrome; do
    if [ -x "$p" ]; then echo "$p"; return 0; fi
  done
  return 1
}
CHROME=$(find_chrome) || { echo "NO_CHROME: install chrome/chromium or set chrome_bin in config.json" >&2; exit 2; }

mkdir -p "$GV_PROFILE_DIR" "$GV_DIR/run"
export DISPLAY="$GV_DISPLAY"
export XDG_RUNTIME_DIR="$GV_DIR/run"
export PULSE_RUNTIME_PATH="$XDG_RUNTIME_DIR/pulse"
export PULSE_SERVER="unix:$XDG_RUNTIME_DIR/pulse/native"
nohup "$CHROME" --remote-debugging-port="$GV_CDP_PORT" --remote-allow-origins='*' \
  --user-data-dir="$GV_PROFILE_DIR" \
  --no-first-run --no-default-browser-check --disable-sync \
  --disable-gpu --disable-dev-shm-usage --no-sandbox \
  --disable-features=Translate,OptimizationHints \
  --window-position=960,0 --window-size=640,900 --lang=en-US \
  --disable-blink-features=AutomationControlled \
  --autoplay-policy=no-user-gesture-required \
  about:blank > "$GV_PROFILE_DIR/chrome.log" 2>&1 &
echo $! > "$GV_PROFILE_DIR/chrome.pid"
for i in $(seq 1 15); do
  sleep 1
  if curl -s -m 2 "http://127.0.0.1:${GV_CDP_PORT}/json/version" | grep -q Browser; then
    echo "started chrome pid $(cat "$GV_PROFILE_DIR/chrome.pid") bin=$CHROME"
    exit 0
  fi
done
echo "CHROME_START_FAILED: see $GV_PROFILE_DIR/chrome.log" >&2
exit 1
