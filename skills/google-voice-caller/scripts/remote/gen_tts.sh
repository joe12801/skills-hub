#!/bin/bash
# edge-tts -> wav (48 kHz mono s16). Remote side.
# Usage: gen_tts.sh "<text>" <outname-without-ext> [voice] [rate]
# Prints: <wav path> then <duration seconds>
set -e
export PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin"
GV_DIR="${GV_DIR:-$HOME/.gv-tools}"
OUTDIR="$GV_DIR/wav"
mkdir -p "$OUTDIR"
TEXT="$1"
OUTNAME="$2"
VOICE="${3:-zh-CN-XiaoxiaoNeural}"
RATE="${4:--5%}"
if [ -z "$TEXT" ] || [ -z "$OUTNAME" ]; then
  echo "usage: gen_tts.sh <text> <outname> [voice] [rate]" >&2
  exit 2
fi
MP3="$OUTDIR/$OUTNAME.mp3"
WAV="$OUTDIR/$OUTNAME.wav"
rm -f "$MP3" "$WAV"
timeout 60 edge-tts --voice "$VOICE" --rate="$RATE" --text "$TEXT" --write-media "$MP3" >/dev/null 2>&1
ffmpeg -y -loglevel error -i "$MP3" -ar 48000 -ac 1 -sample_fmt s16 "$WAV"
echo "$WAV"
ffprobe -v error -show_entries format=duration -of csv=p=0 "$WAV"
