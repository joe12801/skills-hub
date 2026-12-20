#!/bin/bash
# Refresh Google Voice cookies from the logged-in Chrome on THIS server.
# Run daily by cron. Logs to $GV_DIR/refresh.log
export PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin"
GV_DIR="${GV_DIR:-$HOME/.gv-tools}"
OUTD="$GV_DIR/out"
LOG="$GV_DIR/refresh.log"
ts() { date '+%Y-%m-%d %H:%M:%S'; }
say() { echo "[$(ts)] $*" >> "$LOG"; }

cd "$GV_DIR" || exit 1
mkdir -p "$OUTD"
say "--- refresh start (user=$(whoami) host=$(hostname))"

# 1) make sure Chrome (CDP) is alive
if ! curl -s -m 5 "http://127.0.0.1:${GV_CDP_PORT:-9450}/json/version" | grep -q Browser; then
  say "chrome not running, launching"
  bash "$GV_DIR/launch_chrome.sh" >/dev/null 2>&1
  sleep 8
fi
if ! curl -s -m 5 "http://127.0.0.1:${GV_CDP_PORT:-9450}/json/version" | grep -q Browser; then
  say "FAIL chrome CDP unreachable"
  exit 1
fi

# 2) backup + export cookies
[ -s "$OUTD/cookies.json" ] && cp -f "$OUTD/cookies.json" "$OUTD/cookies.prev.json"
printf '%s' '[{"op":"cookies","name":"cookies"}]' > "$GV_DIR/steps_cookie.json"
RES=$(timeout 90 python3 "$GV_DIR/act.py" "$GV_DIR/steps_cookie.json" 2>&1 | tail -4 | tr '\n' ' ')
say "act: $RES"
if [ ! -s "$OUTD/cookies.json" ]; then
  say "FAIL cookies.json missing or empty"
  exit 1
fi

# 3) structural check of core cookies
CHK=$(GV_DIR="$GV_DIR" python3 - <<'PY'
import json, os, time
gv = os.environ.get("GV_DIR") or os.path.expanduser("~/.gv-tools")
ck = json.load(open(os.path.join(gv, "out", "cookies.json")))
core = ["SID", "HSID", "SSID", "APISID", "SAPISID", "__Secure-1PSID", "__Secure-3PSID"]
missing = [n for n in core if not any(x["name"] == n and "google" in x["domain"] for x in ck)]
exps = [x["expires"] for x in ck if x["name"] in core and "google" in x["domain"] and x.get("expires", -1) > 0]
soon = [x["name"] for x in ck if x.get("expires", -1) > 0 and x["expires"] - time.time() < 7 * 86400]
print("count=%d missing=%s core_min_exp=%s expiring_7d=%d" % (len(ck), missing, time.strftime("%Y-%m-%d", time.localtime(min(exps))) if exps else "session", len(soon)))
PY
)
say "check: $CHK"
case "$CHK" in
  *"missing=[]"*) ;;
  *) say "FAIL missing core cookies"; exit 1 ;;
esac

# 4) verify the session over plain HTTP
VER=$(GV_DIR="$GV_DIR" timeout 40 python3 "$GV_DIR/ck_verify.py" 2>&1 | grep VERIFY | tail -1)
say "verify: $VER"
case "$VER" in
  *"status=200"*"login_redirect=False"*) ;;
  *) say "FAIL verify: $VER"; exit 1 ;;
esac

say "OK $CHK | $VER"

# keep log small
if [ "$(wc -l < "$LOG")" -gt 3000 ]; then
  tail -n 1500 "$LOG" > "$LOG.tmp" && mv -f "$LOG.tmp" "$LOG"
fi
exit 0
