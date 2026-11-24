#!/usr/bin/env bash
# 查看仓库全部 self-hosted runner 与最近几次部署结果
#
# 用法:
#   ./fleet-status.sh owner/repo
#   GH_TOKEN=ghp_xxx ./fleet-status.sh joe12801/MeowMusicServer-multisource
set -euo pipefail

REPO="${1:?用法: $0 <owner/repo>}"
command -v gh >/dev/null || { echo "需要 gh CLI" >&2; exit 1; }

echo "=== runners ==="
gh api "repos/${REPO}/actions/runners" \
  --jq '.runners[] | [.name, .status, (if .busy then "busy" else "idle" end), ([.labels[].name] | join(","))] | @tsv' \
  | awk -F'\t' 'BEGIN{printf "%-28s %-10s %-6s %s\n","NAME","STATUS","BUSY","LABELS"} {printf "%-28s %-10s %-6s %s\n",$1,$2,$3,$4}'

OFFLINE=$(gh api "repos/${REPO}/actions/runners" --jq '[.runners[] | select(.status!="online")] | length')
if [ "$OFFLINE" -gt 0 ]; then
  echo
  echo "[警告] 有 ${OFFLINE} 台 runner 不在线。离线期间推送会让 job 永久 queued（排队不受 timeout-minutes 限制）。"
  echo "       处理：修好它，或临时从 workflow 矩阵里移除。"
fi

echo
echo "=== 最近 5 次 run ==="
gh run list --repo "$REPO" --limit 5 \
  --json databaseId,workflowName,status,conclusion,createdAt,headBranch \
  --jq '.[] | [.databaseId, .workflowName, .status, (.conclusion // "-"), .headBranch, .createdAt] | @tsv' \
  | awk -F'\t' 'BEGIN{printf "%-12s %-24s %-12s %-10s %-12s %s\n","RUN_ID","WORKFLOW","STATUS","RESULT","BRANCH","CREATED"} {printf "%-12s %-24s %-12s %-10s %-12s %s\n",$1,$2,$3,$4,$5,$6}'

echo
echo "查看失败详情: gh run view <run-id> --log-failed --repo ${REPO}"
