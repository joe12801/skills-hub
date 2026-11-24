#!/bin/sh
# 冷/热首字节对比：判断"每首歌都要等十几秒"是不是冷启动转码
#
# 用法（在跑容器的宿主机上）:
#   sh ttfb-compare.sh 谁明浪子心 王杰
#   sh ttfb-compare.sh 谁明浪子心 王杰 2233 meow-music
#
# 原理:
#   同一个 /stream_live URL 连请求两次。第一次必然 Cache miss（要整首转码），
#   第二次命中缓存。两次 TTFB 的差距就是"用户实际等待的前置时间"。

SONG=${1:?"用法: $0 <歌名> [歌手] [端口] [容器名]"}
SINGER=${2:-}
P=${3:-2233}
C=${4:-meow-music}
BASE="http://127.0.0.1:$P"

urlenc() { printf '%s' "$1" | od -An -tx1 | tr -d ' \n' | sed 's/../%&/g'; }

U="$BASE/stream_live?song=$(urlenc "$SONG")"
[ -n "$SINGER" ] && U="$U&singer=$(urlenc "$SINGER")"

echo "URL: $U"
echo

echo "== 第 1 次（冷：Cache miss，需要完整转码）=="
curl -sS -o /dev/null --max-time 180 \
  -w '  http=%{http_code}  ttfb=%{time_starttransfer}s  total=%{time_total}s  size=%{size_download}B\n' "$U"

echo "== 第 2 次（热：命中缓存）=="
curl -sS -o /dev/null --max-time 60 \
  -w '  http=%{http_code}  ttfb=%{time_starttransfer}s  total=%{time_total}s  size=%{size_download}B\n' "$U"

echo
echo "== 容器侧日志（对应上面两次请求）=="
docker logs "$C" --since 10m 2>&1 \
  | grep -aE 'Stream Live|\[Cache\]|transcod' | tail -12 | cut -c1-200

echo
cat <<'EOF'
判读:
  冷 ≈20s / 热 ≈0.1s  → 整首转码后才返回（music_cache 策略）。每首新歌必等，缓存过秒开。
  冷热都 >10s        → 上游取链或下载慢（音源 API 全挂 / 跨境链路）。
  冷 1~3s / 热 0.1s  → 正常。

注意: 不要为了这个 20 秒直接回滚成 chunked 推流——那会把 ESP32 断流带回来。
EOF
