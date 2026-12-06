#!/usr/bin/env bash
# =============================================================================
# 在云沙箱容器（无 systemd / 无 /dev/net/tun）中部署 Tailscale + SSH 远程访问
#
# 用法：
#   bash setup_tailscale_ssh.sh --ssh-user <用户名> --ssh-pass <密码> [--hostname <主机名>]
#
# 该脚本完成：
#   1. 安装 openssh-server（sshd）
#   2. 创建非 root SSH 用户并设置密码
#   3. 下载安装 Tailscale 官方静态二进制
#   4. 以「用户态网络」模式启动 tailscaled（适配无 TUN 设备的容器）
#   5. 输出 tailscale up 授权链接，等待用户在网页完成授权
#   6. 用 tailscale serve 把 tailnet 端口转发到本地 sshd
#
# 注意：本地 sshd 监听 2202，tailnet 暴露端口 2222，避免与内置 SSH 服务冲突。
# =============================================================================
set -euo pipefail

SSH_USER=""
SSH_PASS=""
HOSTNAME_OPT="cloud-sandbox"
TS_VERSION="1.104.7"
SSHD_PORT=2202
SERVE_PORT=2222
TAILSCALE_SOCKET="/run/tailscale/tailscaled.sock"
TAILSCALE_STATE="/var/lib/tailscale"

log() { echo "[setup] $*"; }

usage() {
  echo "用法: bash $0 --ssh-user <用户名> --ssh-pass <密码> [--hostname <主机名>]"
  exit 1
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --ssh-user) SSH_USER="$2"; shift 2 ;;
    --ssh-pass) SSH_PASS="$2"; shift 2 ;;
    --hostname) HOSTNAME_OPT="$2"; shift 2 ;;
    -h|--help) usage ;;
    *) echo "未知参数: $1"; usage ;;
  esac
done

[[ -z "$SSH_USER" || -z "$SSH_PASS" ]] && { echo "错误: 必须提供 --ssh-user 和 --ssh-pass"; usage; }

# --- 1. 安装 sshd ------------------------------------------------------------
log "安装 openssh-server ..."
apt-get update -qq >/dev/null 2>&1 || true
apt-get install -y -qq openssh-server >/dev/null 2>&1 || true
if ! command -v sshd >/dev/null 2>&1 && [ ! -x /usr/sbin/sshd ]; then
  echo "错误: sshd 安装失败"; exit 1
fi
mkdir -p /run/sshd

# --- 2. 创建非 root SSH 用户 -------------------------------------------------
# Tailscale SSH 默认策略禁止 root 登录，因此创建一个普通用户。
log "创建/更新 SSH 用户 '$SSH_USER' ..."
if ! id "$SSH_USER" >/dev/null 2>&1; then
  useradd -m -s /bin/bash "$SSH_USER"
fi
echo "${SSH_USER}:${SSH_PASS}" | chpasswd

# --- 3. 安装 Tailscale -------------------------------------------------------
if command -v tailscale >/dev/null 2>&1; then
  log "Tailscale 已安装，跳过下载"
else
  log "下载 Tailscale ${TS_VERSION} 静态二进制 ..."
  cd /tmp
  curl -sL -o ts.tgz "https://pkgs.tailscale.com/stable/tailscale_${TS_VERSION}_amd64.tgz"
  tar xzf "ts.tgz"
  cp "tailscale_${TS_VERSION}_amd64/tailscale" "tailscale_${TS_VERSION}_amd64/tailscaled" /usr/local/bin/
fi
tailscale version | head -1

# --- 4. 启动 tailscaled（用户态网络模式）------------------------------------
log "启动 tailscaled（userspace-networking）..."
mkdir -p "$TAILSCALE_STATE" "$(dirname "$TAILSCALE_SOCKET")"
# 关键：容器通常没有 /dev/net/tun，必须用 --tun=userspace-networking
if ! pgrep -x tailscaled >/dev/null 2>&1; then
  tailscaled --tun=userspace-networking --statedir="$TAILSCALE_STATE" --socket="$TAILSCALE_SOCKET" \
    >/tmp/tailscaled.log 2>&1 &
  sleep 3
fi
pgrep -x tailscaled >/dev/null 2>&1 || { echo "错误: tailscaled 启动失败，查看 /tmp/tailscaled.log"; exit 1; }

# --- 5. 输出授权链接 ---------------------------------------------------------
log "发起 tailscale up，请在网页完成授权 ..."
echo
echo "==================== 请在浏览器打开以下链接授权 ===================="
tailscale --socket="$TAILSCALE_SOCKET" up --hostname="$HOSTNAME_OPT" --timeout=10s 2>&1 | head -5 || true
echo "===================================================================="
echo
echo "授权完成后，运行：tailscale --socket=$TAILSCALE_SOCKET status 确认在线"
echo "（若链接过期，重新执行：tailscale --socket=$TAILSCALE_SOCKET up --hostname=$HOSTNAME_OPT）"

# --- 6. 启动 sshd ------------------------------------------------------------
log "启动 sshd（端口 $SSHD_PORT）..."
pkill -x sshd 2>/dev/null || true
/usr/sbin/sshd -D -p "$SSHD_PORT" -o PasswordAuthentication=yes >/tmp/sshd.log 2>&1 &

# --- 7. 配置 tailscale serve 端口转发 ---------------------------------------
# 授权完成后再执行这一步；这里给出命令供授权后运行。
log "授权完成后需执行端口转发命令："
echo "  tailscale --socket=$TAILSCALE_SOCKET serve --bg --tcp=$SERVE_PORT tcp://localhost:$SSHD_PORT"
echo
echo "用户连接命令：ssh ${SSH_USER}@<tailnet-ip> -p ${SERVE_PORT}"
log "初始化完成（等待网页授权）"
