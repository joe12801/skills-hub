#!/bin/bash
# 快手极速版领金币统一入口（NAS / Linux cron 用）
# 部署位置：放在 <BASE_DIR>/run.sh，同目录下有 runner.py、scripts/ks_coins.py、venv/ 与 data/；
# 也可通过环境变量 KS_BASE_DIR 显式指定 <BASE_DIR>。
# 用法:
#   ./run.sh daily [--rounds 5] [--jitter 900] [--box-max-wait 60]
#   ./run.sh extra-light [--jitter 600]   # 轻量附加任务（native-extra + h5-extra），不跑视频轮次
#   ./run.sh status | signin | box | watch | claim-video | native-extra | h5-extra | extra | doctor
HERE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BASE_DIR="${KS_BASE_DIR:-$HERE_DIR}"
if [ ! -f "$BASE_DIR/scripts/ks_coins.py" ]; then
  # 兼容在 Skill 包内原位执行 <skill>/deploy/nas/run.sh（不走 flock，直接转交 runner.py）
  _SKILL_ROOT="$(cd "$HERE_DIR/../.." && pwd)"
  if [ -f "$_SKILL_ROOT/scripts/ks_coins.py" ]; then
    if [ -n "${PYTHON:-}" ]; then
      _PYBIN="$PYTHON"
    elif uname -s 2>/dev/null | grep -qiE 'mingw|msys|cygwin'; then
      _PYBIN=python
    else
      _PYBIN=python3
      command -v "$_PYBIN" >/dev/null 2>&1 || _PYBIN=python
    fi
    export KS_BASE_DIR="$BASE_DIR"
    exec "$_PYBIN" "$HERE_DIR/runner.py" "$@"
  fi
fi
cd "$BASE_DIR"

mkdir -p "$BASE_DIR/logs"
exec 9>"$BASE_DIR/.run.lock"
if ! flock -n 9; then
  echo '{"ok":true,"skipped":"already_running"}'
  exit 0
fi

export KS_DATA_DIR="${KS_DATA_DIR:-$BASE_DIR/data}"
export PYTHONUNBUFFERED=1
exec "$BASE_DIR/venv/bin/python" "$BASE_DIR/runner.py" "$@"
