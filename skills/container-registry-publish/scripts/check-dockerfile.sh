#!/usr/bin/env bash
# Dockerfile / .dockerignore 静态自检：发布前跑，找出「能构建但跑不通」的隐患。
#   sh check-dockerfile.sh [项目目录]
# 只读，不改任何文件。退出码 0=通过（可能有 WARN），1=存在致命项。
set -uo pipefail

DIR="${1:-.}"
cd "$DIR" 2>/dev/null || { echo "目录不存在: $DIR" >&2; exit 2; }
[ -f Dockerfile ] || { echo "致命：没有 Dockerfile"; exit 1; }

fail=0
warn=0
note() { printf '  %s\n' "$*"; }
ok()   { printf '  [OK]   %s\n' "$*"; }
warnf(){ printf '  [WARN] %s\n' "$*"; warn=$((warn+1)); }
fatal(){ printf '  [FAIL] %s\n' "$*"; fail=$((fail+1)); }

echo "=== Dockerfile 运行时依赖 ==="
# 常见「容器里才暴露」的依赖，按项目需要勾选
grep -qE 'nodejs|node[0-9]|NODE_VERSION' Dockerfile \
  && ok "包含 Node.js（yt-dlp JS challenge 需要）" \
  || warnf "未见 Node.js；若应用用 yt-dlp 解 JS challenge，容器内会解析失败"
grep -qE 'ffmpeg' Dockerfile \
  && ok "包含 ffmpeg" \
  || warnf "未见 ffmpeg；若应用做音视频转码会失败"
if [ -f requirements.txt ]; then
  grep -qiE 'pysocks|socks' requirements.txt \
    && ok "requirements 含 PySocks（socks5:// 代理需要）" \
    || warnf "requirements 未见 PySocks；若用 socks5:// 代理会报 no module named socks"
fi

echo
echo "=== 容器运行形态 ==="
grep -qE 'HEALTHCHECK' Dockerfile && ok "有 HEALTHCHECK" || warnf "无 HEALTHCHECK，编排无法判断就绪"
grep -qE '^(USER|user) ' Dockerfile && ok "使用非 root 用户" || warnf "未见 USER，容器以 root 运行"
grep -qE '0\.0\.0\.0' Dockerfile \
  && ok "监听 0.0.0.0（端口映射可访问）" \
  || warnf "未见 0.0.0.0；若应用默认绑 127.0.0.1，容器端口映射访问不到"
grep -qE 'org\.opencontainers\.image' Dockerfile && ok "有 OCI labels" || warnf "无 OCI labels（GHCR 关联仓库会缺失）"
grep -qE '^(VOLUME|volume)' Dockerfile && ok "声明了数据卷" || warnf "未声明 VOLUME，缓存/数据随容器销毁"

echo
echo "=== .dockerignore 白名单 ==="
if [ ! -f .dockerignore ]; then
  fatal "没有 .dockerignore —— .env / cookies / 日志会进构建上下文甚至镜像层"
else
  ok "存在 .dockerignore"
  if head -3 .dockerignore | grep -qE '^\*'; then
    # 白名单式：首行 * 已排除全部，逐条 grep 反而会误报
    ok "采用白名单式（首行 * 排除全部，再 ! 放行）—— .env / cookies / 日志默认都在排除范围"
    for pat in '.env' 'cookies'; do
      grep -qi "$pat" .dockerignore && ok "另有显式规则提及 $pat" || true
    done
  else
    for pat in '.env' 'cookies' '.git' '.log' 'data'; do
      grep -qi "$pat" .dockerignore && ok "忽略 $pat" || warnf ".dockerignore 未覆盖 $pat"
    done
    warnf "建议改为白名单式：首行 * 再逐条 !放行，避免遗漏新增的敏感文件"
  fi
fi

echo
echo "=== 敏感文件是否会被打进上下文（抽查）==="
for f in .env data/cookies.txt data/service.log; do
  [ -e "$f" ] || continue
  if [ -f .dockerignore ] && grep -qE "$(basename "$f")|\.env|cookies|\.log|data" .dockerignore; then
    ok "$f 已被 .dockerignore 排除"
  else
    fatal "$f 存在但可能未被排除"
  fi
done

echo
echo "=== 结果 ==="
echo "  FAIL=$fail  WARN=$warn"
if [ "$fail" -gt 0 ]; then
  echo "  存在致命项，修复后再发布。WARN 项按项目实际情况判断是否可接受。"
  exit 1
fi
echo "  无致命项。WARN 项按项目实际情况判断（不是所有应用都需要 node/ffmpeg）。"
exit 0
