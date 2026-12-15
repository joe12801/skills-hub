#!/bin/sh
# Runs ON the remote host (Linux desktop user, Chromium + WARP proxy).
# Restart Chromium with a given Muse profile behind the WARP proxy.
#
# Usage: sh /tmp/muse_profile.sh <TAG> [url]
#   TAG = suffix of ~/.config/chromium-muse-<TAG> (see muse-accounts.md "profile tag")
#   env: DUSER (desktop user), DNUM (display), CHROME (binary), WARP (proxy url)
TAG="$1"
URL="${2:-https://muse.ai/}"
DUSER="${DUSER:-joe1280}"
DNUM="${DNUM:-:1}"
CHROME="${CHROME:-/usr/bin/chromium}"
WARP="${WARP:-http://127.0.0.1:40000}"
if [ -z "$TAG" ]; then echo "usage: muse_profile.sh <TAG> [url]"; exit 1; fi
pkill -u "$DUSER" -f 'chromium.*chromium-muse' 2>/dev/null
sleep 2
PID=$(pgrep -u "$DUSER" -f xfce4-session | head -1)
DBUS=$(tr '\0' '\n' < /proc/$PID/environ | grep -a '^DBUS_SESSION_BUS_ADDRESS=' | cut -d= -f2-)
HOME_DIR=$(getent passwd "$DUSER" | cut -d: -f6)
runuser -u "$DUSER" -- env DISPLAY="$DNUM" TZ=America/New_York LANG=en_US.UTF-8 DBUS_SESSION_BUS_ADDRESS="$DBUS" setsid nohup "$CHROME" \
  --proxy-server="$WARP" \
  --remote-debugging-port=9222 --remote-allow-origins=* \
  --user-data-dir="$HOME_DIR/.config/chromium-muse-$TAG" \
  --no-first-run --no-default-browser-check --disable-dev-shm-usage \
  --window-size=1280,900 --window-position=0,0 --lang=en-US \
  --disable-blink-features=AutomationControlled \
  "$URL" >/tmp/chromium-muse-$TAG.log 2>&1 < /dev/null &
sleep 8
python3 /tmp/muse_driver.py state 2>&1 | head -3
