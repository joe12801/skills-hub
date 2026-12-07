#!/bin/bash
# 备份 WorkBuddy 桌面端登录态（避免容器重建后重新扫码登录）
# 用法: bash <skill>/scripts/backup-workbuddy-login.sh
set -u
WB=/home/ubuntu/.workbuddy
WS_BK=/workspace/cloud-backup
mkdir -p "$WS_BK"

STAMP=$(date +%Y%m%d-%H%M)
OUT="$WS_BK/workbuddy-login-$STAMP.tar.gz"

echo "========== WorkBuddy 登录态备份 =========="

# 核心登录凭证 + 用户数据（约 1M，排除 391M 的 binaries/cache/logs）
FILES=(
  keyblob device-id device-id.machine login-device-nonce
  models.json settings.json failover.json user-state.json last-launch.json
  ioa-im-override.json epoch-marker-3573.json
)

# 用户数据目录名含账号 ID，用通配符动态匹配（不硬编码具体用户）
USER_DIRS=$(cd "$WB" && ls -d user-*-personal 2>/dev/null || true)

tar -czf "$OUT" -C "$WB" \
  "${FILES[@]}" \
  local_storage \
  app/session \
  $USER_DIRS 2>/dev/null

chmod 600 "$OUT"
echo "[OK] 备份: $OUT ($(du -h "$OUT" | cut -f1))"
echo "----- 包内清单 -----"
tar -tzf "$OUT" | head -25
echo ""
echo "[!] 含登录凭证（keyblob/Cookies），权限 600，切勿外传或上传公开仓库"
echo "[!] 恢复: bash <skill>/scripts/restore-workbuddy-login.sh <该包路径>"
