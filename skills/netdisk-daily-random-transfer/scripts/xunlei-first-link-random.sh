#!/usr/bin/env bash
set -euo pipefail
source "$HATCH_HOOK_RUNTIME"

# Daily random trigger between 08:00 and 22:00 Asia/Shanghai.
# State: ~/hooks/state/xunlei-first-link-random.json
#   {"date":"YYYY-MM-DD","target_minute":480..1319,"fired_date":"YYYY-MM-DD"|null}
# Set START_DATE to the first scheduled date (YYYY-MM-DD), e.g. tomorrow
# when today was already done manually. Empty means start today.

STATE_FILE="$HOME/hooks/state/xunlei-first-link-random.json"
START_DATE=""

decision="$(STATE_FILE="$STATE_FILE" START_DATE="$START_DATE" HATCH_HOOK_DRY_RUN="${HATCH_HOOK_DRY_RUN:-0}" python3 - <<'PY'
import json, os, random
from datetime import datetime
from zoneinfo import ZoneInfo

state_file = os.environ["STATE_FILE"]
start_date = os.environ["START_DATE"]
dry = os.environ.get("HATCH_HOOK_DRY_RUN") == "1"
now = datetime.now(ZoneInfo("Asia/Shanghai"))
today = now.strftime("%Y-%m-%d")
minute = now.hour * 60 + now.minute

state = {}
try:
    with open(state_file, encoding="utf-8") as f:
        state = json.load(f)
except Exception:
    state = {}

def save(s):
    if dry:
        return
    os.makedirs(os.path.dirname(state_file), exist_ok=True)
    tmp = state_file + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False)
    os.replace(tmp, state_file)

if today < start_date:
    print(json.dumps({"action": "silent", "reason": "before start date", "date": today}))
    raise SystemExit

if state.get("date") != today:
    # New day: pick today's random target minute in [08:00, 22:00).
    state = {**state, "date": today, "target_minute": random.randint(480, 1319), "fired_date": None}
    save(state)

target = int(state.get("target_minute", 480))
target_hhmm = f"{target // 60:02d}:{target % 60:02d}"

if dry:
    print(json.dumps({"action": "silent", "reason": "dry run", "date": today, "target_time": target_hhmm}))
    raise SystemExit

if state.get("fired_date") == today:
    print(json.dumps({"action": "silent", "reason": "already fired today", "date": today, "target_time": target_hhmm}))
    raise SystemExit

if minute < 480 or minute >= 1320:
    print(json.dumps({"action": "silent", "reason": "outside 08:00-22:00 window", "date": today, "target_time": target_hhmm}))
    raise SystemExit

if minute < target:
    print(json.dumps({"action": "silent", "reason": "waiting for today's random time", "date": today, "target_time": target_hhmm}))
    raise SystemExit

state["fired_date"] = today
save(state)
print(json.dumps({"action": "wake", "reason": "daily random time reached", "date": today, "target_time": target_hhmm}))
PY
)"

action="$(printf '%s' "$decision" | jq -r '.action')"
reason="$(printf '%s' "$decision" | jq -r '.reason')"
payload="$(printf '%s' "$decision" | jq -c '{date: .date, target_time: (.target_time // null)}')"

log "xunlei-first-link-random poll" "$decision"

if [ "$action" = "wake" ]; then
  wake "$reason" "$payload"
else
  silent "$reason" "$payload"
fi
