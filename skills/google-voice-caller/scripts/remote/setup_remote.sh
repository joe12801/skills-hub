#!/bin/bash
# Idempotent bootstrap of the remote box for google-voice-caller (remote side).
# Env: GV_DIR, GV_PROFILE_DIR, GV_DISPLAY, GV_CDP_PORT, GV_CHROME_BIN, GV_SUDO_PASS
# Installs: pulseaudio/pulseaudio-utils/ffmpeg (apt, via sudo if available),
#           playwright + edge-tts (pip --user), PulseAudio null-sink gvmic +
#           remap source virtmic, Chrome mic permission, dedicated Chrome.
GV_DIR="${GV_DIR:-$HOME/.gv-tools}"
GV_PROFILE_DIR="${GV_PROFILE_DIR:-$HOME/.gv-profile}"
GV_DISPLAY="${GV_DISPLAY:-:99}"
GV_CDP_PORT="${GV_CDP_PORT:-9450}"
GV_CHROME_BIN="${GV_CHROME_BIN:-}"
GV_SUDO_PASS="${GV_SUDO_PASS:-}"

mkdir -p "$GV_DIR/out" "$GV_DIR/run" "$GV_DIR/wav" "$GV_PROFILE_DIR"
chmod 700 "$GV_DIR/run"
export PATH="$HOME/.local/bin:$PATH"
export XDG_RUNTIME_DIR="$GV_DIR/run"
export PULSE_RUNTIME_PATH="$XDG_RUNTIME_DIR/pulse"
export PULSE_SERVER="unix:$XDG_RUNTIME_DIR/pulse/native"

priv() {
  if [ "$(id -u)" = "0" ]; then bash -c "$1"
  elif [ -n "$GV_SUDO_PASS" ]; then echo "$GV_SUDO_PASS" | sudo -S bash -c "$1" 2>/dev/null
  else bash -c "$1"; fi
}

# 1) system packages (only when missing)
NEED=""
command -v pulseaudio >/dev/null 2>&1 || NEED="$NEED pulseaudio"
command -v pactl >/dev/null 2>&1 || NEED="$NEED pulseaudio-utils"
command -v ffmpeg >/dev/null 2>&1 || NEED="$NEED ffmpeg"
if [ -n "$NEED" ]; then
  echo "installing apt packages:$NEED"
  priv "apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq$NEED" >/dev/null 2>&1 || echo "WARN: apt install failed:$NEED"
fi

# 2) python packages
python3 -c "import playwright" >/dev/null 2>&1 || { echo "installing playwright (python client)"; pip3 install --user --break-system-packages -q playwright 2>&1 | tail -2; }
command -v edge-tts >/dev/null 2>&1 || { echo "installing edge-tts"; pip3 install --user --break-system-packages -q edge-tts 2>&1 | tail -2; }
python3 -c "import requests" >/dev/null 2>&1 || pip3 install --user --break-system-packages -q requests 2>&1 | tail -2

# 3) pulseaudio + virtual microphone
if ! pgrep -x pulseaudio >/dev/null 2>&1; then
  pulseaudio --daemonize=yes --exit-idle-time=-1 --log-target="file:$GV_DIR/pulse.log" 2>/dev/null || true
  sleep 2
fi
if ! pactl info >/dev/null 2>&1; then
  echo "PULSE_FAIL: pactl info failed"
  exit 1
fi
pactl list short sinks | grep -q '[[:space:]]gvmic[[:space:]]' || pactl load-module module-null-sink sink_name=gvmic sink_properties=device.description=GVMic >/dev/null
pactl list short sources | grep -q '[[:space:]]virtmic[[:space:]]' || pactl load-module module-remap-source master=gvmic.monitor source_name=virtmic source_properties=device.description=VirtualMic >/dev/null
pactl set-default-sink gvmic
pactl set-default-source virtmic

# 4) Chrome mic permission (only safe while Chrome is NOT running: prefs get overwritten on exit)
if ! curl -s -m 3 "http://127.0.0.1:${GV_CDP_PORT}/json/version" | grep -q Browser; then
  GV_PROFILE_DIR="$GV_PROFILE_DIR" python3 - <<'PY'
import json, os
p = os.path.join(os.environ["GV_PROFILE_DIR"], "Default", "Preferences")
try:
    d = json.load(open(p))
except Exception:
    d = {}
v = d.setdefault("profile", {}).setdefault("default_content_setting_values", {})
v["media_stream_mic"] = 1
v["media_stream_camera"] = 1
os.makedirs(os.path.dirname(p), exist_ok=True)
json.dump(d, open(p, "w"))
print("chrome prefs patched: mic allowed")
PY
fi

# 5) dedicated Chrome
if [ -x "$GV_DIR/launch_chrome.sh" ]; then
  bash "$GV_DIR/launch_chrome.sh" || exit 1
else
  echo "launch_chrome.sh missing in $GV_DIR" >&2
  exit 1
fi

echo "--- summary"
echo "GV_DIR=$GV_DIR"
echo "SOURCES=$(pactl list short sources | awk '{print $2}' | tr '\n' ' ')"
echo "SINKS=$(pactl list short sinks | awk '{print $2}' | tr '\n' ' ')"
echo "EDGE_TTS=$(command -v edge-tts || echo missing)"
echo "FFMPEG=$(command -v ffmpeg || echo missing)"
echo "CDP=$(curl -s -m 5 "http://127.0.0.1:${GV_CDP_PORT}/json/version" | head -c 120)"
