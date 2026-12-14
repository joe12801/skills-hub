#!/usr/bin/env bash
# 启动无头 XFCE 桌面 + noVNC，经 nginx Basic Auth 反代后由 cloudflared 暴露。
set -uo pipefail

log() { echo "[desktop] $*"; }

DURATION="${DURATION:-180}"
[ "$DURATION" -gt 330 ] && DURATION=330
RES="${RES:-1600x900x24}"

# ---------- 0. 凭据（固定、已知） ----------
# 优先用 workflow 传入的 VNC_USER / VNC_PASS；没传才退化为随机密码。
BASIC_USER="${VNC_USER:-}"
BASIC_PASS="${VNC_PASS:-}"
if [ -z "$BASIC_USER" ]; then
  BASIC_USER="vncuser"
fi
if [ -z "$BASIC_PASS" ]; then
  BASIC_PASS=$(python3 -c "import secrets,string;print(''.join(secrets.choice(string.ascii_letters+string.digits) for _ in range(10)))")
  log "未指定密码，已生成随机密码"
fi

# Basic Auth 的凭据会被拼进 URL 查询串，只允许 URL 安全字符。
# 出现 @ : / ? # & % 空格 等字符时浏览器会解析错，导致「密码对但连不上」。
if ! printf '%s' "$BASIC_USER" | grep -qE '^[A-Za-z0-9._-]+$'; then
  log "用户名含不安全字符，仅允许 A-Za-z0-9._- ，已回退为 vncuser"
  BASIC_USER="vncuser"
fi
if ! printf '%s' "$BASIC_PASS" | grep -qE '^[A-Za-z0-9._-]+$'; then
  SAFE_PASS=$(printf '%s' "$BASIC_PASS" | tr -cd 'A-Za-z0-9._-')
  if [ "${#SAFE_PASS}" -lt 6 ]; then
    SAFE_PASS=$(python3 -c "import secrets,string;print(''.join(secrets.choice(string.ascii_letters+string.digits) for _ in range(10)))")
  fi
  log "密码含不安全字符，已过滤为 URL 安全形式"
  BASIC_PASS="$SAFE_PASS"
fi
echo "::add-mask::$BASIC_PASS"
log "桌面凭据: ${BASIC_USER} / ${BASIC_PASS:0:2}***"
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

# ---------- 3. Chrome（默认打开 muse.ai） ----------
google-chrome --no-sandbox --disable-dev-shm-usage --no-first-run \
  --no-default-browser-check --disable-features=Translate \
  --disable-gpu --disable-software-rasterizer \
  --remote-debugging-port=9222 --remote-allow-origins=* \
  --window-size=1580,860 --window-position=10,40 \
  --user-data-dir="$HOME/.chrome-profile" \
  "${START_URL:-https://muse.ai/}" > /tmp/chrome.log 2>&1 &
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
websockify --web=${NOVNC_WEB} 127.0.0.1:6080 127.0.0.1:${RFB_PORT} > /tmp/websockify.log 2>&1 &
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
    # CDP 必须同样加认证：Chrome 调试端口等于浏览器完全控制权（可读 Cookie、
    # 已登录会话），裸暴露到公网域名上等于把账号交出去。
    server {
        listen 127.0.0.1:9223;
        auth_basic "CDP";
        auth_basic_user_file __HTPASSWD__;
        location / {
            proxy_pass http://127.0.0.1:9222;
            proxy_http_version 1.1;
            proxy_set_header Upgrade $http_upgrade;
            proxy_set_header Connection $connection_upgrade;
            proxy_set_header Host 127.0.0.1:9222;
            proxy_read_timeout 3600s;
            proxy_buffering off;
        }
    }
}
NGX
  sed -i "s|__HTPASSWD__|$HTPASSWD|" /tmp/nginx-vnc.conf
  chmod 600 "$HTPASSWD"
  nginx -c /tmp/nginx-vnc.conf > /tmp/nginx-start.log 2>&1 || { log "nginx 启动失败"; cat /tmp/nginx-start.log; }
  sleep 2
  CODE=$(curl -s -o /dev/null -w '%{http_code}' -u "${BASIC_USER}:${BASIC_PASS}" "http://127.0.0.1:6081/vnc.html" 2>/dev/null || echo 000)
  NOAUTH=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:6081/vnc.html" 2>/dev/null || echo 000)
  if [ "$CODE" = "200" ] && [ "$NOAUTH" = "401" ]; then
    GPORT=6081
    log "网关就绪: 6081 (Basic Auth 生效：无凭据 401 / 有凭据 200)"
  else
    # 绝不静默降级为无密码：隧道是公开域名，裸奔等于把桌面交给互联网。
    log "Basic Auth 网关异常 (认证=$CODE 无认证=$NOAUTH)"
    cat /tmp/nginx-error.log 2>/dev/null | tail -10 || true
    cat /tmp/nginx-start.log 2>/dev/null | tail -10 || true
    exit 1
  fi
else
  log "缺少 openssl，无法建立 Basic Auth。拒绝以无密码方式暴露桌面。"
  exit 1
fi
echo "GPORT=$GPORT" >> "${GITHUB_ENV:-/dev/null}"

# ---------- 6. Cloudflare Quick Tunnel ----------
start_tunnel() {
  cloudflared tunnel --no-autoupdate --url "http://127.0.0.1:${GPORT}" > /tmp/cloudflared.log 2>&1 &
  CF_PID=$!
  TUNNEL=""
  for _ in $(seq 1 90); do
    TUNNEL=$(grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' /tmp/cloudflared.log | head -n1 || true)
    [ -n "$TUNNEL" ] && break
    sleep 2
  done
}

TUNNEL=""
start_tunnel
if [ -z "$TUNNEL" ]; then
  log "未获取到隧道地址"
  tail -40 /tmp/cloudflared.log || true
  exit 1
fi
log "隧道地址: $TUNNEL"
echo "TUNNEL=$TUNNEL" >> "${GITHUB_ENV:-/dev/null}"

# ---------- 6b. CDP 隧道（Chrome 9222，经 nginx 9223 加认证后再暴露） ----------
# 走 9223 而不是直连 9222：9222 无认证，不能上公网。
start_cdp_tunnel() {
  cloudflared tunnel --no-autoupdate --url "http://127.0.0.1:9223" > /tmp/cloudflared-cdp.log 2>&1 &
  CDP_PID=$!
  CDP_TUNNEL=""
  for _ in $(seq 1 60); do
    CDP_TUNNEL=$(grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' /tmp/cloudflared-cdp.log | grep -v api | head -n1 || true)
    [ -n "$CDP_TUNNEL" ] && break
    sleep 2
  done
}

CDP_TUNNEL=""
CDP_GATE_CODE=""
if curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:9223/json/version" 2>/dev/null | grep -q '^401$'; then
  CDP_GATE_CODE="401"
  log "CDP 网关已加认证 (9223: 无凭据 401)"
else
  log "CDP 网关异常，放弃暴露 CDP 隧道"
fi
if [ "$CDP_GATE_CODE" = "401" ]; then
  start_cdp_tunnel
else
  CDP_TUNNEL=""
fi
log "CDP 隧道地址: ${CDP_TUNNEL:-未获取（或已因未认证而跳过）}"
echo "CDP_TUNNEL=$CDP_TUNNEL" >> "${GITHUB_ENV:-/dev/null}"

# 自检：隧道可用性
sleep 5
if curl -s -o /dev/null -w '%{http_code}' -u "${BASIC_USER}:${BASIC_PASS}" "$TUNNEL/vnc.html" | grep -q -E '200|401'; then
  log "公网入口可达"
else
  log "公网入口自检未返回 200/401（继续）"
fi

export TUNNEL BASIC_USER BASIC_PASS CDP_TUNNEL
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
  if ! kill -0 "${CF_PID:-0}" 2>/dev/null; then
    log "cloudflared 退出，重启隧道"
    start_tunnel
    export TUNNEL
    echo "TUNNEL=$TUNNEL" >> "${GITHUB_ENV:-/dev/null}"
    [ -n "$TUNNEL" ] && python3 scripts/publish_status.py online || true
  fi
  if ! kill -0 "${CDP_PID:-0}" 2>/dev/null; then
    log "CDP cloudflared 退出，重启隧道"
    start_cdp_tunnel
    export CDP_TUNNEL
    echo "CDP_TUNNEL=$CDP_TUNNEL" >> "${GITHUB_ENV:-/dev/null}"
    [ -n "$CDP_TUNNEL" ] && python3 scripts/publish_status.py online || true
  fi
  if [ $(( ELAPSED % 600 )) -eq 0 ] && [ -n "$TUNNEL" ]; then
    python3 scripts/publish_status.py online || true
  fi
done

python3 scripts/publish_status.py offline || true
log "时长到期，桌面下线"
