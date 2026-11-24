#!/usr/bin/env bash
# FPK 发布前自检：列出包内容、校验 manifest、核对 checksum、检查端口与 wheelhouse。
#
#   sh check-fpk.sh <xxx.fpk> [期望端口]
#
# 只读，不解包到磁盘（用 tar -tf / tar -xOf）。退出码 0=通过，1=存在问题。
# 关键：先把 tar listing 存进变量再 grep，绝不 `set -o pipefail` 配 `tar | grep`
# （grep 提前命中会让 tar 吃 SIGPIPE，脚本以 141 误判失败）。
set -uo pipefail

FPK="${1:?用法: check-fpk.sh <xxx.fpk> [期望端口]}"
WANT_PORT="${2:-}"
[ -f "$FPK" ] || { echo "文件不存在: $FPK" >&2; exit 2; }

fail=0
ok()   { printf '  [OK]   %s\n' "$*"; }
warnf(){ printf '  [WARN] %s\n' "$*"; }
fatal(){ printf '  [FAIL] %s\n' "$*"; fail=$((fail+1)); }

echo "=== 基本信息 ==="
SIZE=$(stat -c %s "$FPK" 2>/dev/null || stat -f %z "$FPK" 2>/dev/null || echo 0)
printf '  文件: %s\n  体积: %s bytes (%.1f MB)\n' "$FPK" "$SIZE" "$(awk -v s="$SIZE" 'BEGIN{printf "%.1f", s/1048576}')"
[ "$SIZE" -gt 1024 ] && ok "体积非空" || fatal "体积异常小"

echo
echo "=== 包内容（先把 listing 存下来，再做任何 grep）==="
LIST=$(tar -tf "$FPK" 2>/dev/null) || { echo "无法列出 tar 内容，可能不是合法 FPK" >&2; exit 2; }
COUNT=$(printf '%s\n' "$LIST" | grep -c . || true)
echo "  条目数: $COUNT"
printf '%s\n' "$LIST" | head -15 | sed 's/^/    /'
[ "$COUNT" -gt 5 ] && ok "条目数正常" || warnf "条目数偏少，确认是否漏打文件"

echo
echo "=== manifest ==="
MAN=$(printf '%s\n' "$LIST" | grep -iE '(^|/)manifest\.(json|yml|yaml)$|manifest\.json$' | head -1)
if [ -n "$MAN" ]; then
  ok "找到 $MAN"
  MTEXT=$(tar -xOf "$FPK" "$MAN" 2>/dev/null || true)
  printf '%s' "$MTEXT" | head -25 | sed 's/^/    /'
  # checksum 字段存在性（不校验具体值，因格式各异）
  printf '%s' "$MTEXT" | grep -qiE 'checksum|sha256|md5' \
    && ok "manifest 含校验和字段" \
    || warnf "manifest 未见 checksum 字段，安装可能不校验完整性"
  if [ -n "$WANT_PORT" ]; then
    if printf '%s' "$MTEXT" | grep -q "$WANT_PORT"; then ok "manifest 声明端口 $WANT_PORT"
    else warnf "manifest 未声明端口 $WANT_PORT（若刚改过端口，确认已重打包）"; fi
  fi
else
  fatal "包内未找到 manifest"
fi

echo
echo "=== SHA256 旁文件 ==="
if [ -f "$FPK.sha256" ]; then
  EXPECT=$(awk '{print $1}' "$FPK.sha256" | head -1)
  ACTUAL=$(sha256sum "$FPK" 2>/dev/null | awk '{print $1}' || shasum -a 256 "$FPK" | awk '{print $1}')
  echo "  清单: $EXPECT"
  echo "  实际: $ACTUAL"
  [ "$EXPECT" = "$ACTUAL" ] && ok "SHA256 一致" || fatal "SHA256 不一致 —— 改过包内容必须重算清单"
else
  warnf "没有 .sha256 旁文件；发布时建议生成"
fi

echo
echo "=== 预置依赖（大容量包重点）==="
WHL=$(printf '%s\n' "$LIST" | grep -ci '\.whl$' || true)
if printf '%s\n' "$LIST" | grep -qi 'wheelhouse\|prebuilt\|base_image'; then
  ok "包内含预置依赖目录"
  [ "$WHL" -gt 0 ] && ok "含 $WHL 个 .whl（离线安装用）" \
    || fatal "声明了预置依赖但包内没有 .whl —— 检查是否只打了压缩包、或放错目录"
  # .whl 必须与 manifest 在同级可达位置
  printf '%s\n' "$LIST" | grep -i '\.whl$' | head -3 | sed 's/^/    /'
else
  ok "通用包（在线拉依赖），无预置 wheelhouse"
fi

echo
echo "=== 架构标识 ==="
case "$(basename "$FPK")" in
  *arm64*|*aarch64*) echo "  ARM64 包 —— 只能装到 ARM64 机型" ;;
  *amd64*|*x86_64*)  echo "  AMD64 包 —— 只能装到 x86_64 机型" ;;
  *) echo "  通用包 / 未标注架构" ;;
esac

echo
echo "=== 结果 ==="
[ "$fail" -eq 0 ] && echo "  ✓ 自检通过，可以发布" || echo "  ✗ $fail 项失败，修复后重打包并重算 checksum"
exit "$fail"
