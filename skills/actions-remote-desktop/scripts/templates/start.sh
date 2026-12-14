#!/usr/bin/env bash
# 启动无头 XFCE 桌面 + noVNC，经 nginx Basic Auth 反代后由 cloudflared 暴露。
set -uo pipefail

log() { echo "[desktop] $*"; }

DURATION="${DURATION:-180}"
[ "$DURATION" -gt 330 ] && DURATION=330
RES="${RES:-1600x900x24}"
BASIC_USER="${BASIC_USER:-vncuser}"
BASIC_PASS=$(python3 -c "import secrets,string;print(''.join(secrets.choice(string.ascii_letters+string.digits) for _ in range(10)))")
echo "::add-mask::$BASIC_PASS"
echo "BASIC_USER=$BASIC_USER" >> "${GITHUB_ENV:-/dev/null}"
echo "BASIC_PASS=$BASIC_PASS" >> "${GITHUB_ENV:-/dev/null}"

# ---------- 1. VNC server (无密码，仅监听回环) ----------
DISPLAY_NUM=1
RFB_PORT=5901
export DISPLAY=:${DISPLAY_NUM}

Xtigervnc :${DISPLAY_NUM} -geometry "$RES" -depth 24 -rfbport ${RFB_PORT} \
  -SecurityTypes None -AlwaysShared -localhost yes \
  -desktop "Actions Desktop" > /tmp/vnc.log 2>&1 &
sleep 4

if ! (ss -ltn 2>/dev/null || netstat -ltn 2>/dev/null) | grep -q ":${RFB_PORT}"; then
  log "VNC 未监听 ${RFB_PORT}"
  cat /tmp/vnc.log || true
  exit 1
fi
log "VNC 已监听 ${RFB_PORT}"

# ---------- 2. 桌面环境 ----------
xdpyinfo -display :${DISPLAY_NUM} > /dev/null 2>&1 && log "X 显示就绪" || log "X 显示告警"
dbus-launch --exit-with-session startxfce4 > /tmp/xfce.log 2>&1 &
sleep 10

# 等窗口真正出现（最多 40s）
WINDOWS=0
for i in $(seq 1 20); do
  WINDOWS=$(DISPLAY=:${DISPLAY_NUM} wmctrl -l 2>/dev/null | wc -l)
  [ "$WINDOWS" -gt 0 ] && break
  sleep 2
done
log "XFCE 窗口数: ${WINDOWS}"
if [ "$WINDOWS" -eq 0 ]; then
  log "XFCE 未起来，查看日志"
  tail -30 /tmp/xfce.log || true
  # 退一步：直接起窗口管理器 + 面板，保证有可用桌面
  log "回退：直接启动 xfwm4 + xfce4-panel"
  DISPLAY=:${DISPLAY_NUM} xfwm4 > /tmp/xfwm4.log 2>&1 &
  sleep 2
  DISPLAY=:${DISPLAY_NUM} xfce4-panel > /tmp/panel.log 2>&1 &
  sleep 5
  WINDOWS=$(DISPLAY=:${DISPLAY_NUM} wmctrl -l 2>/dev/null | wc -l)
  log "回退后窗口数: ${WINDOWS}"
fi

# ---------- 3. Chrome ----------
google-chrome --no-sandbox --disable-dev-shm-usage --no-first-run \
  --no-default-browser-check --disable-features=Translate \
  --disable-gpu --disable-software-rasterizer \
  --window-size=1580,860 --window-position=10,40 \
  --user-data-dir="$HOME/.chrome-profile" \
  "${START_URL:-about:blank}" > /tmp/chrome.log 2>&1 &
sleep 8
if pgrep -f google-chrome > /dev/null; then
  log "Chrome 运行中"
  DISPLAY=:${DISPLAY_NUM} wmctrl -l 2>/dev/null | head -5 || true
else
  log "Chrome 未启动"
  tail -20 /tmp/chrome.log || true
fi

# ---------- 4. noVNC / websockify ----------
NOVNC_WEB=/usr/share/novnc
websockify --web=${NOVNC_WEB} 6080 127.0.0.1:${RFB_PORT} > /tmp/websockify.log 2>&1 &
sleep 3
if curl -fsS -o /dev/null "http://127.0.0.1:6080/vnc.html"; then
  log "noVNC 已就绪"
else
  log "noVNC 不可达"
  cat /tmp/websockify.log || true
  exit 1
fi

# ---------- 5. nginx Basic Auth 反代 ----------
HTPASSWD=/tmp/.htpasswd
if command -v openssl > /dev/null 2>&1; then
  printf '%s:%s\n' "$BASIC_USER" "$(openssl passwd -apr1 "$BASIC_PASS")" > "$HTPASSWD"
  chmod 600 "$HTPASSWD"

  cat > /tmp/nginx-vnc.conf <<'NGX'
worker_processes 1;
error_log /tmp/nginx-error.log warn;
pid /tmp/nginx.pid;
events { worker_connections 1024; }
http {
    access_log /tmp/nginx-access.log;
    map $http_upgrade $connection_upgrade { default upgrade; '' close; }
    server {
        listen 127.0.0.1:6081;
        auth_basic "VNC Desktop";
        auth_basic_user_file __HTPASSWD__;
        location / {
            proxy_pass http://127.0.0.1:6080;
            proxy_http_version 1.1;
            proxy_set_header Upgrade $http_upgrade;
            proxy_set_header Connection $connection_upgrade;
            proxy_set_header Host $host;
            proxy_read_timeout 3600s;
            proxy_send_timeout 3600s;
            proxy_buffering off;
        }
    }
}
NGX
  sed -i "s|__HTPASSWD__|$HTPASSWD|" /tmp/nginx-vnc.conf
  chmod 644 "$HTPASSWD"
  nginx -c /tmp/nginx-vnc.conf > /tmp/nginx-start.log 2>&1 || { log "nginx 启动失败"; cat /tmp/nginx-start.log; }
  sleep 2
  CODE=$(curl -s -o /dev/null -w '%{http_code}' -u "${BASIC_USER}:${BASIC_PASS}" "http://127.0.0.1:6081/vnc.html" 2>/dev/null || echo 000)
  if [ "$CODE" = "200" ]; then
    GPORT=6081
    log "网关就绪: 6081 (Basic Auth, 已认证 200)"
  else
    log "Basic Auth 网关异常 (code=$CODE)，回退直连 6080"
    cat /tmp/nginx-error.log 2>/dev/null | tail -10 || true
    GPORT=6080
    BASIC_USER=""
    BASIC_PASS=""
  fi
else
  log "无 openssl，跳过 Basic Auth，直连 6080"
  GPORT=6080
  BASIC_USER=""
  BASIC_PASS=""
fi
echo "GPORT=$GPORT" >> "${GITHUB_ENV:-/dev/null}"

# ---------- 6. 隧道（cloudflared 重试 + SSH 隧道兜底） ----------
CF_PID=""
TUNNEL=""

# 6a. cloudflared quick tunnel：429 限流是常态，必须重试
start_tunnel() {
  local attempt=0
  while [ "$attempt" -lt 4 ]; do
    attempt=$((attempt + 1))
    log "cloudflared 尝试 ${attempt}/4"
    : > /tmp/cloudflared.log
    cloudflared tunnel --no-autoupdate --url "http://127.0.0.1:${GPORT}" > /tmp/cloudflared.log 2>&1 &
    CF_PID=$!
    TUNNEL=""
    local i
    for i in $(seq 1 40); do
      TUNNEL=$(grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' /tmp/cloudflared.log | grep -v api | head -n1 || true)
      [ -n "$TUNNEL" ] && return 0
      if grep -qE 'quick tunnel provisioning failed|failed to request quick Tunnel' /tmp/cloudflared.log; then
        break
      fi
      sleep 2
    done
    kill "$CF_PID" 2>/dev/null || true
    wait "$CF_PID" 2>/dev/null || true
    CF_PID=""
    log "尝试 ${attempt} 未成功，日志尾部："
    tail -3 /tmp/cloudflared.log || true
    sleep 40
  done
  return 1
}

# 6b. 兜底：SSH 反向隧道（无需注册）
start_ssh_tunnel() {
  local host="$1" label="$2" pattern="$3"
  log "SSH 隧道尝试: ${label}"
  : > /tmp/ssh-tunnel.log
  ssh -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null \
      -o ServerAliveInterval=30 -o ServerAliveCountMax=3 \
      -o ExitOnForwardFailure=yes -o ConnectTimeout=20 \
      -R "80:127.0.0.1:${GPORT}" "$host" > /tmp/ssh-tunnel.log 2>&1 &
  SSHPID=$!
  local i
  for i in $(seq 1 45); do
    TUNNEL=$(grep -oE "$pattern" /tmp/ssh-tunnel.log | head -n1 || true)
    [ -n "$TUNNEL" ] && return 0
    if ! kill -0 "$SSHPID" 2>/dev/null; then
      log "${label} SSH 进程退出"
      tail -5 /tmp/ssh-tunnel.log || true
      return 1
    fi
    sleep 2
  done
  return 1
}

SSHPID=""
if start_tunnel; then
  log "cloudflared 隧道: $TUNNEL"
else
  log "cloudflared 全部尝试失败，切换 SSH 隧道"
  if start_ssh_tunnel "nokey@localhost.run" "localhost.run" 'https://[a-z0-9-]+\.lhr\.life'; then
    log "localhost.run 隧道: $TUNNEL"
  elif start_ssh_tunnel "serveo.net" "serveo.net" 'https://[a-z0-9-]+\.serveo\.net'; then
    log "serveo 隧道: $TUNNEL"
  fi
fi

if [ -z "$TUNNEL" ]; then
  log "所有隧道均失败"
  tail -20 /tmp/cloudflared.log 2>/dev/null || true
  tail -20 /tmp/ssh-tunnel.log 2>/dev/null || true
  exit 1
fi
log "隧道地址: $TUNNEL"
echo "TUNNEL=$TUNNEL" >> "${GITHUB_ENV:-/dev/null}"

# 自检：隧道可用性
sleep 5
if curl -s -o /dev/null -w '%{http_code}' -u "${BASIC_USER}:${BASIC_PASS}" "$TUNNEL/vnc.html" | grep -q -E '200|401'; then
  log "公网入口可达"
else
  log "公网入口自检未返回 200/401（继续）"
fi

export TUNNEL BASIC_USER BASIC_PASS
python3 scripts/publish_status.py online || log "状态发布失败（不致命）"

# 抓一张初始桌面截图，供核查是否真的渲染
sleep 2
if command -v import > /dev/null 2>&1; then
  import -display :${DISPLAY_NUM} -window root /tmp/desktop-initial.png 2>>/tmp/shot.log \
    && log "初始截图已生成: $(ls -l /tmp/desktop-initial.png | awk '{print $5}') bytes" \
    || log "初始截图失败"
  # 统计颜色数，判断是否纯色
  if [ -f /tmp/desktop-initial.png ]; then
    COLORS=$(convert /tmp/desktop-initial.png -format %k info: 2>/dev/null || echo 0)
    log "截图颜色数: ${COLORS}"
  fi
else
  log "缺少 imagemagick，跳过截图"
fi

# ---------- 7. 保活 ----------
TOTAL=$(( DURATION * 60 ))
ELAPSED=0
while [ "$ELAPSED" -lt "$TOTAL" ]; do
  sleep 60
  ELAPSED=$(( ELAPSED + 60 ))

  ALIVE=0
  [ -n "${CF_PID:-}" ] && kill -0 "$CF_PID" 2>/dev/null && ALIVE=1
  [ -n "${SSHPID:-}" ] && kill -0 "$SSHPID" 2>/dev/null && ALIVE=1

  if [ "$ALIVE" -eq 0 ]; then
    log "隧道进程已退出，重建"
    TUNNEL=""
    if start_tunnel; then
      log "cloudflared 隧道: $TUNNEL"
    elif start_ssh_tunnel "nokey@localhost.run" "localhost.run" 'https://[a-z0-9-]+\.lhr\.life'; then
      log "localhost.run 隧道: $TUNNEL"
    elif start_ssh_tunnel "serveo.net" "serveo.net" 'https://[a-z0-9-]+\.serveo\.net'; then
      log "serveo 隧道: $TUNNEL"
    fi
    export TUNNEL
    echo "TUNNEL=$TUNNEL" >> "${GITHUB_ENV:-/dev/null}"
    [ -n "$TUNNEL" ] && python3 scripts/publish_status.py online || true
  fi

  if [ $(( ELAPSED % 600 )) -eq 0 ] && [ -n "$TUNNEL" ]; then
    python3 scripts/publish_status.py online || true
  fi
done

python3 scripts/publish_status.py offline || true
log "时长到期，桌面下线"
