#!/usr/bin/env bash
# 校验同一 tag 在多个 registry 上的 manifest digest 与架构是否一致。
#
#   sh verify-digests.sh <tag> <image1> <image2> [image3 ...]
# 例：
#   sh verify-digests.sh 1.2.0 \
#      ghcr.io/owner/app docker.io/user/app crpi-EXAMPLE.cn-guangzhou.personal.cr.aliyuncs.com/ns/app
#
# 依赖：docker、curl、python3。只读，不推送。
set -uo pipefail

TAG="${1:?用法: verify-digests.sh <tag> <image1> <image2> [image3...]}"
shift
IMAGES=("$@")
[ "${#IMAGES[@]}" -ge 2 ] || { echo "至少给两个镜像地址" >&2; exit 2; }

echo "=== tag: $TAG ==="
echo
printf '%-70s %-18s %s\n' "IMAGE" "DIGEST(short)" "ARCHS"
printf '%-70s %-18s %s\n' "----------------------------------------------------------------------" "------------------" "-------------------------"

declare -a DIGEST_LIST=()
for img in "${IMAGES[@]}"; do
  ref="${img}:${TAG}"
  out=$(docker manifest inspect "$ref" 2>/dev/null) || { printf '%-70s %-18s %s\n' "$ref" "ERROR" "inspect 失败（已登录？）"; continue; }
  # digest 取 inspect 里的首个可用值；不同 docker 版本字段略有差异，统一用 buildx imagetools 兜底
  dg=$(printf '%s' "$out" | python3 -c '
import sys, json
try:
    d = json.load(sys.stdin)
except Exception:
    print(""); raise SystemExit
print(d.get("digest", "") or "")
' 2>/dev/null)
  archs=$(printf '%s' "$out" | python3 -c '
import sys, json
try:
    d = json.load(sys.stdin)
except Exception:
    print("?"); raise SystemExit
a = []
for m in d.get("manifests", []):
    p = m.get("platform", {})
    x = p.get("architecture")
    if x and x != "unknown":
        a.append(x)
print(",".join(sorted(set(a))) if a else "single")
' 2>/dev/null)
  # 兜底：从 registry 直接取 Docker-Content-Digest
  if [ -z "$dg" ]; then
    dg=$(docker buildx imagetools inspect "$ref" 2>/dev/null | grep -m1 -iE '^Digest:' | awk '{print $2}' || true)
  fi
  short="${dg:0:18}"
  [ -z "$short" ] && short="(n/a)"
  printf '%-70s %-18s %s\n' "$ref" "$short" "$archs"
  DIGEST_LIST+=("$dg")
done

echo
echo "=== 结论 ==="
valid=0
for d in "${DIGEST_LIST[@]}"; do [ -n "$d" ] && valid=$((valid+1)); done
if [ "$valid" -lt 2 ]; then
  echo "  只拿到 $valid 个有效 digest，无法比对。确认已 docker login 各 registry。"
  exit 3
fi
uniq=$(printf '%s\n' "${DIGEST_LIST[@]}" | grep -v '^$' | sort -u | wc -l)
if [ "$uniq" -eq 1 ]; then
  echo "  ✓ 所有 registry 的 manifest digest 一致：${DIGEST_LIST[0]}"
else
  echo "  !! digest 不一致（$uniq 种）。若只是去掉了 attestation，属预期差异；"
  echo "     此时应进一步比对 amd64 / arm64 子镜像 digest 与镜像层是否相同。"
  exit 1
fi

echo
echo "补充：在目标机真实 docker pull 一次，才算最终验证通过。"
echo "      ACR 仓库默认私有，匿名 pull 前需在控制台改为公开。"
