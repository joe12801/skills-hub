#!/bin/bash
# 完整安装 Tailscale + 授权 + 桌面（首次使用，或无备份凭证时）
# 关键: 授权等待进程必须后台常驻，不能用 timeout 杀掉，否则用户点链接时接收进程已死
# 用法: bash <skill>/scripts/setup.sh
set -u
SKILL_DIR=$(cd "$(dirname "$0")/.." && pwd)
BK="$SKILL_DIR/backup"

echo "========== Tailscale 完整安装 =========="

# 1. TUN 设备
if [ ! -c /dev/net/tun ]; then
  mkdir -p /dev/net 2>/dev/null
  mknod /dev/net/tun c 10 200 2>/dev/null || true
  chmod 600 /dev/net/tun 2>/dev/null || true
fi
[ -c /dev/net/tun ] && echo "[OK] TUN 设备就绪" || echo "[!] TUN 缺失"

# 2. 安装 Tailscale
if ! command -v tailscale >/dev/null 2>&1; then
  echo "[*] 安装 Tailscale（约 41MB，可能较慢）..."
  if [ -f "$BK"/tailscale_*.deb ]; then
    dpkg -i "$BK"/tailscale_*.deb 2>&1 | tail -3
    apt-get -f install -y >/dev/null 2>&1 || true
  else
    for i in 1 2 3 4 5 6; do
      curl -fsSL -m 60 https://tailscale.com/install.sh -o /tmp/ts-install.sh 2>/dev/null && [ -s /tmp/ts-install.sh ] && break
      echo "  下载重试 $i"; sleep 2
    done
    [ -f /tmp/ts-install.sh ] && bash /tmp/ts-install.sh 2>&1 | tail -5
  fi
fi
command -v tailscale >/dev/null 2>&1 && echo "[OK] Tailscale: $(tailscale version 2>/dev/null | head -1)" || { echo "[!] 安装失败"; exit 1; }

# 3. 启动 tailscaled
mkdir -p /var/lib/tailscale /run/tailscale
if ! pgrep -x tailscaled >/dev/null 2>&1; then
  nohup tailscaled --tun=userspace-networking \
    --state=/var/lib/tailscale/tailscaled.state \
    --socket=/run/tailscale/tailscaled.sock \
    > /tmp/tailscaled.log 2>&1 &
  echo "[*] tailscaled 启动 PID=$!"
  sleep 4
fi

# 4. 检查是否已登录（有凭证就直接拉起）
ALREADY=$(tailscale status --json 2>/dev/null | python3 -c "import sys,json;print(json.load(sys.stdin).get('BackendState'))" 2>/dev/null || echo "")
if [ "$ALREADY" = "Running" ]; then
  echo "[OK] 已登录，直接拉起网络"
  timeout 25 tailscale up 2>&1 | grep -vE "advertising routes" | head -3 || true
else
  # 5. 首次授权：后台常驻等待，把链接写到文件
  echo "[*] 需要授权。生成登录链接（后台常驻等待，勿用 timeout 杀掉）..."
  pkill -f "tailscale up" 2>/dev/null || true
  sleep 1
  : > /tmp/ts-auth-url.txt
  nohup tailscale up --qr > /tmp/ts-up.log 2>&1 &
  echo "[*] 授权等待进程 PID=$!"
  # 轮询等链接出现
  for i in $(seq 1 15); do
    URL=$(grep -oE 'https://login\.tailscale\.com/a/[a-f0-9]+' /tmp/ts-up.log 2>/dev/null | head -1)
    [ -n "$URL" ] && break
    sleep 1
  done
  if [ -n "$URL" ]; then
    echo "$URL" > /tmp/ts-auth-url.txt
    echo ""
    echo "========== 请点此链接授权 =========="
    echo "$URL"
    echo "==================================="
    echo "[*] 授权等待进程在后台常驻，点完链接后等我确认状态"
  else
    echo "[!] 未生成链接，查看 /tmp/ts-up.log"
  fi
fi

# 6. 搭桌面
bash "$SKILL_DIR/scripts/desktop.sh"

# 7. 输出状态
echo ""
echo "========== 当前状态 =========="
tailscale status 2>&1 | head -3
echo "Tailscale IP: $(tailscale ip -4 2>/dev/null | head -1)"
echo "VNC: $(tailscale ip -4 2>/dev/null | head -1):5900 (无密码)"
