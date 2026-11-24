#!/usr/bin/env bash
# 把已有的多架构镜像搬运到阿里云 ACR（或任何不接受 attestation 的 registry）。
#
#   sh mirror-to-acr.sh <源镜像:tag> <目标仓库地址> <tag>
# 例：
#   sh mirror-to-acr.sh docker.io/user/app:1.2.0 \
#      crpi-EXAMPLE.cn-guangzhou.personal.cr.aliyuncs.com/NAMESPACE/app 1.2.0
#
# 为什么需要它：buildx 默认输出的 OCI index 带 provenance attestation
# （application/vnd.oci.empty.v1+json），ACR 个人版会拒收。绕法是
# 「按子 digest 拉纯单架构镜像 → 推单架构标签 → docker manifest create 组合」。
#
# 前置：已 docker login 到源 registry 与目标 registry。
set -euo pipefail

SRC="${1:?用法: mirror-to-acr.sh <源镜像:tag> <目标仓库> <tag>}"
DST="${2:?缺少目标仓库地址（不含 tag）}"
TAG="${3:?缺少 tag}"

command -v docker >/dev/null 2>&1 || { echo "需要 docker" >&2; exit 2; }

echo "== 1/4 读取源 manifest 的子架构 digest =="
# 先把完整 inspect 存到变量，避免 pipefail + tar|grep 式的 SIGPIPE 误判
INSPECT=$(docker manifest inspect "$SRC" 2>/dev/null) || {
  echo "无法 inspect $SRC；确认已登录且该 tag 是多架构 manifest" >&2; exit 3; }

# 用 python 解析 JSON，取每个 platform 的 digest（跳过 attestation 项）
DIGESTS=$(printf '%s' "$INSPECT" | python3 -c '
import sys, json
d = json.load(sys.stdin)
out = []
for m in d.get("manifests", []):
    p = m.get("platform", {})
    arch, os_ = p.get("architecture"), p.get("os")
    # attestation 项的 platform 是 unknown/unknown，跳过
    if not arch or arch == "unknown" or os_ == "unknown":
        continue
    dg = m.get("digest", "")
    if dg:
        out.append(f"{os_}/{arch} {dg}")
print("\n".join(out))
')
[ -n "$DIGESTS" ] || { echo "未找到可用的单架构 digest" >&2; exit 3; }
printf '%s\n' "$DIGESTS"

echo
echo "== 2/4 按子 digest 拉纯单架构镜像并推单架构标签 =="
PARTS=()
while IFS=' ' read -r plat dg; do
  [ -z "${plat:-}" ] && continue
  arch="${plat#*/}"
  suffix="${arch}"
  # 仓库名去掉最后一个 :tag；registry 带端口时只去掉末尾 tag，不误伤端口
  repo_no_tag="${SRC%:*}"
  by_digest="${repo_no_tag}@${dg}"
  dst_single="${DST}:${TAG}-${suffix}"
  echo "  $plat -> $dst_single"
  docker pull --quiet "$by_digest"
  docker tag  "$by_digest" "$dst_single"
  docker push --quiet "$dst_single"
  PARTS+=("$dst_single")
done <<< "$DIGESTS"

[ "${#PARTS[@]}" -ge 1 ] || { echo "没有成功推送的单架构镜像" >&2; exit 3; }

echo
echo "== 3/4 组合 manifest list =="
docker manifest create --amend "${DST}:${TAG}" "${PARTS[@]}"
# 双架构时补 annotate（可选）：docker manifest annotate ... --arch arm64
docker manifest push "${DST}:${TAG}"
echo "  已推送 ${DST}:${TAG}"

echo
echo "== 4/4 验证 =="
docker manifest inspect "${DST}:${TAG}" | python3 -c '
import sys, json
d = json.load(sys.stdin)
plats = []
for m in d.get("manifests", []):
    p = m.get("platform", {})
    arch = p.get("architecture")
    if arch and arch != "unknown":
        plats.append(p.get("os", "?") + "/" + arch)
print("  架构:", ", ".join(plats) if plats else "(未解析到)")
'
echo
echo "完成。单架构标签 ${TAG}-amd64 / ${TAG}-arm64 也一并保留，便于排查。"
echo "注意：ACR 仓库默认私有，匿名 pull 前需到控制台改为公开。"
