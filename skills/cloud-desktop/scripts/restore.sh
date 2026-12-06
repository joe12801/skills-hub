#!/bin/bash
# Tailscale + VNC 桌面一键恢复（免授权）
# 场景: 容器重建后，用备份的凭证恢复，无需用户重新点授权链接
# 用法: bash <skill>/scripts/restore.sh
set -u
SKILL_DIR=$(cd "$(dirname "$0")/.." && pwd)
BK="$SKILL_DIR/backup"

echo "========== Tailscale + VNC 一键恢复 =========="

# 1. TUN 设备
if [ ! -c /dev/net/tun ]; then
  mkdir -p /dev/net 2>/dev/null
  mknod /dev/net/tun c 10 200 2>/dev/null || true
  chmod 600 /dev/net/tun 2>/dev/null || true
fi
[ -c /dev/net/tun ] && echo "[OK] TUN 设备就绪" || echo "[!] TUN 缺失，将用 userspace 模式"

# 1.5 兜底：主备份(backup/)丢失时，从 /workspace/cloud-backup 的敏感包恢复
#     包内路径以 /root/.codebuddy 为根: models.json / skills/.../config.json / skills/cloud-desktop/backup/*
WS_BK="/workspace/cloud-backup"
if [ ! -f "$BK/tailscaled.state" ] && [ -d "$WS_BK" ]; then
  ARCHIVE=$(ls -t "$WS_BK"/sensitive-config-*.tar.gz 2>/dev/null | head -1)
  if [ -n "$ARCHIVE" ]; then
    echo "[*] 主备份缺失，尝试从冗余包恢复: $(basename "$ARCHIVE")"
    TMPD=$(mktemp -d)
    tar -xzf "$ARCHIVE" -C "$TMPD" 2>/dev/null
    if [ -f "$TMPD/skills/cloud-desktop/backup/tailscaled.state" ]; then
      cp "$TMPD/skills/cloud-desktop/backup/tailscaled.state" "$BK/tailscaled.state"
      chmod 600 "$BK/tailscaled.state"
      echo "[OK]   Tailscale 凭证已恢复"
    fi
    cp "$TMPD"/skills/cloud-desktop/backup/tailscale_*.deb "$BK/" 2>/dev/null || true
    if [ -f "$TMPD/models.json" ]; then
      cp "$TMPD/models.json" /root/.codebuddy/models.json && chmod 600 /root/.codebuddy/models.json
      echo "[OK]   models.json 已恢复"
    fi
    if [ -f "$TMPD/skills/third-party-model/scripts/config.json" ]; then
      mkdir -p /root/.codebuddy/skills/third-party-model/scripts
      cp "$TMPD/skills/third-party-model/scripts/config.json" /root/.codebuddy/skills/third-party-model/scripts/config.json
      chmod 600 /root/.codebuddy/skills/third-party-model/scripts/config.json
      echo "[OK]   第三方模型 config.json 已恢复"
    fi
    rm -rf "$TMPD"
    [ -f "$BK/tailscaled.state" ] && echo "[OK] 冗余包恢复完成" || echo "[!] 冗余包中无 Tailscale 凭证"
  else
    echo "[!] 主备份缺失且未找到冗余包，需走完整安装授权流程"
  fi
fi

# 2. 恢复登录凭证（免授权的关键）
mkdir -p /var/lib/tailscale
if [ -f "$BK/tailscaled.state" ]; then
  cp "$BK/tailscaled.state" /var/lib/tailscale/tailscaled.state
  chmod 600 /var/lib/tailscale/tailscaled.state
  HAS=$(python3 -c "
import json
try:
    d=json.load(open('/var/lib/tailscale/tailscaled.state'))
    print('yes' if d.get('_profiles') else 'no')
except Exception: print('no')" 2>/dev/null)
  [ "$HAS" = "yes" ] && echo "[OK] 登录凭证已恢复（含 profile，免授权）" || echo "[!] 凭证无 profile，可能需重新授权"
else
  echo "[!] 未找到备份 state，需走完整安装授权流程"
fi

# 3. 安装 Tailscale（若未装）
if ! command -v tailscale >/dev/null 2>&1; then
  echo "[*] 安装 Tailscale..."
  if [ -f "$BK"/tailscale_*.deb ]; then
    dpkg -i "$BK"/tailscale_*.deb 2>&1 | tail -3
    apt-get -f install -y >/dev/null 2>&1 || true
  else
    for i in 1 2 3 4 5; do
      curl -fsSL -m 60 https://tailscale.com/install.sh -o /tmp/ts-install.sh 2>/dev/null && break
      echo "  下载重试 $i"; sleep 2
    done
    [ -f /tmp/ts-install.sh ] && bash /tmp/ts-install.sh 2>&1 | tail -3
  fi
fi
command -v tailscale >/dev/null 2>&1 && echo "[OK] Tailscale: $(tailscale version 2>/dev/null | head -1)"

# 4. 启动 tailscaled（容器无 systemd）
if ! pgrep -x tailscaled >/dev/null 2>&1; then
  mkdir -p /run/tailscale
  nohup tailscaled --tun=userspace-networking \
    --state=/var/lib/tailscale/tailscaled.state \
    --socket=/run/tailscale/tailscaled.sock \
    > /tmp/tailscaled.log 2>&1 &
  echo "[*] tailscaled 启动 PID=$!"
  sleep 4
fi

# 5. 拉起网络（用恢复的凭证自动登录）
timeout 25 tailscale up 2>&1 | grep -vE "advertising routes" | head -4 || true
sleep 3

# 6. 搭桌面
bash "$SKILL_DIR/scripts/desktop.sh"

# 7. 输出连接信息
echo ""
echo "========== 连接信息 =========="
TS_IP=$(tailscale ip -4 2>/dev/null | head -1)
TS_NAME=$(tailscale status --json 2>/dev/null | python3 -c "import sys,json;print(json.load(sys.stdin).get('Self',{}).get('DNSName','?'))" 2>/dev/null)
echo "Tailscale IP : $TS_IP"
echo "Tailscale 名 : $TS_NAME"
echo "VNC 地址     : $TS_IP:5900 (无密码)"
echo "后端状态     : $(tailscale status --json 2>/dev/null | python3 -c "import sys,json;print(json.load(sys.stdin).get('BackendState','?'))" 2>/dev/null)"
echo "状态: $(tailscale status 2>&1 | head -1)"
