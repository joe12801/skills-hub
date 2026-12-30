#!/bin/bash
# 快手极速版领金币统一入口（NAS / Linux cron 用，支持多账号隔离调度）
# 部署位置：放在 <BASE_DIR>/run.sh，同目录下有 runner.py、scripts/ks_coins.py、venv/ 与 data/；
# 也可通过环境变量 KS_BASE_DIR 显式指定 <BASE_DIR>。
#
# 单号用法（默认主号 <BASE_DIR>/data，与旧版完全一致）:
#   ./run.sh daily [--rounds 5] [--jitter 600] [--box-max-wait 60]
#   ./run.sh extra-light [--jitter 600]
#   ./run.sh status | signin | box | watch | claim-video | native-extra | h5-extra | extra | doctor
#
# 多账号用法（锁/日志/状态/代理按账号隔离，--account/--all 放在子命令前后均可）:
#   ./run.sh --account acc2 status                 # 指定子号（accounts/acc2），输出该号原始 JSON
#   ./run.sh --all daily --rounds 5 --jitter 600   # 主号+所有 enabled 子号串行跑，号间默认随机错峰 60~180s
#   ./run.sh --all status --account-gap 3,8        # 多号只读查余额，自定义号间间隔秒数
#   ./run.sh accounts [--pretty]                   # 账号列表（脱敏）
#   ./run.sh accounts-doctor [--pretty] [--fix-permissions]   # 指纹撞车/凭证/权限体检（零网络）
#   ./run.sh init-account acc2 --from-dir /path/to/dir --proxy http://127.0.0.1:7891
#   ./run.sh gen-fingerprint --model fuxi --out /tmp/fp.json    # 纯离线生成独立设备指纹（零网络）
#   ./run.sh bind-fingerprint acc2 --from-dir /path/with/ql --model fuxi [--enabled]
#                                                            # 用新指纹走 quickLogin 免短信绑定子号（绝不发短信）
#   ./run.sh rebind-token acc2 [--enabled]                    # 沿用该子号既有指纹免短信刷新过期 token
#
# 锁说明：单实例互斥锁由 runner.py 按「账号粒度」持有（仅写任务加锁；status/doctor 只读不加锁），
# 避免多号共用一个全局 .run.lock 导致互相误阻塞或 --all 模式锁粒度过粗。
HERE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BASE_DIR="${KS_BASE_DIR:-$HERE_DIR}"

if [ -f "$BASE_DIR/scripts/ks_coins.py" ]; then
  # NAS / Linux 标准部署布局
  cd "$BASE_DIR" || exit 1
  mkdir -p "$BASE_DIR/logs"
  export PYTHONUNBUFFERED=1
  if [ -x "$BASE_DIR/venv/bin/python" ]; then
    exec "$BASE_DIR/venv/bin/python" "$BASE_DIR/runner.py" "$@"
  fi
  _PY="${PYTHON:-python3}"
  command -v "$_PY" >/dev/null 2>&1 || _PY=python
  exec "$_PY" "$BASE_DIR/runner.py" "$@"
fi

# 兼容在 Skill 包内原位执行 <skill>/deploy/nas/run.sh（自动向上定位 <skill>/scripts/ks_coins.py）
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
  export PYTHONUNBUFFERED=1
  exec "$_PYBIN" "$HERE_DIR/runner.py" "$@"
fi

echo '{"ok":false,"error":"ks_coins.py_not_found","hint":"check BASE_DIR layout or set KS_BASE_DIR"}'
exit 1
