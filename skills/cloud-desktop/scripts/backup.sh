#!/bin/bash
# 备份 Tailscale 登录凭证和安装包到 skill 的 backup 目录（供 restore.sh 免授权恢复）
# 用法: bash <skill>/scripts/backup.sh
set -u
SKILL_DIR=$(cd "$(dirname "$0")/.." && pwd)
BK="$SKILL_DIR/backup"
mkdir -p "$BK"

# 1. 备份 state（含登录 profile，免授权关键）
if [ -f /var/lib/tailscale/tailscaled.state ]; then
  cp -a /var/lib/tailscale/tailscaled.state "$BK/tailscaled.state"
  chmod 600 "$BK/tailscaled.state"
  HAS=$(python3 -c "
import json
try:
    d=json.load(open('$BK/tailscaled.state'))
    print('yes' if d.get('_profiles') else 'no')
except Exception: print('no')" 2>/dev/null)
  echo "[OK] state 已备份 (凭证有效: $HAS)"
else
  echo "[!] 源 state 不存在，无法备份"
fi

# 2. 备份 deb 安装包（若备份目录还没有）
if ! ls "$BK"/tailscale_*.deb >/dev/null 2>&1; then
  echo "[*] 下载 deb 安装包到备份目录..."
  cd "$BK" && timeout 180 apt-get download tailscale 2>&1 | tail -3
fi
ls -lh "$BK"/tailscale_*.deb 2>/dev/null && echo "[OK] deb 已备份" || echo "[!] deb 备份失败（restore 时会在线装）"

echo "[OK] 备份完成: $BK"
