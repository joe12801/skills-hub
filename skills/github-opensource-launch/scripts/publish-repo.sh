#!/usr/bin/env bash
# 创建公开 GitHub 仓库并用「带外认证头」推送：token 绝不写入 .git/config 或 remote URL。
#
#   GH_TOKEN=<PAT> sh publish-repo.sh <owner> <repo> [项目目录]
#
# 依赖：git、curl、python3（解析 JSON）、base64。
# 前置：已在项目目录完成脱敏、.gitignore、首次 git commit（本脚本不替你写内容）。
# 幂等：仓库已存在则跳过创建；已有 origin 则不重复添加。
set -euo pipefail

OWNER="${1:?用法: publish-repo.sh <owner> <repo> [项目目录]}"
REPO="${2:?缺少 repo 名}"
DIR="${3:-.}"
: "${GH_TOKEN:?必须通过环境变量 GH_TOKEN 传入 PAT（不要写进命令行历史或文件）}"

cd "$DIR"
[ -d .git ] || { echo "错误：$DIR 尚未 git init，请先完成首次提交"; exit 2; }
git rev-parse --verify HEAD >/dev/null 2>&1 || { echo "错误：尚无 commit"; exit 2; }

API="https://api.github.com"

echo "== 1/5 确认身份 =="
LOGIN=$(curl -fsS -H "Authorization: token $GH_TOKEN" "$API/user" \
        | python3 -c 'import sys,json; print(json.load(sys.stdin).get("login",""))')
echo "   token 属于: $LOGIN"
[ "$LOGIN" = "$OWNER" ] || echo "   警告：token 登录名与 owner 不同，若无该 owner 权限创建会失败"

echo "== 2/5 检查仓库是否已存在 =="
CODE=$(curl -s -o /tmp/publish_repo_check.json -w '%{http_code}' \
       -H "Authorization: token $GH_TOKEN" "$API/repos/$OWNER/$REPO")
if [ "$CODE" = "200" ]; then
  PRIVATE=$(python3 -c 'import json;print(json.load(open("/tmp/publish_repo_check.json")).get("private"))')
  echo "   已存在: $OWNER/$REPO (private=$PRIVATE)，跳过创建"
  if [ "$PRIVATE" = "True" ]; then
    echo "   !! 该仓库当前是私有，外部访问会 404。如需公开请到仓库 Settings 修改，或用 REST API PATCH private=false"
  fi
else
  echo "   不存在，创建公开仓库（JSON 布尔 private=false，不用 gh -f private=false）"
  curl -fsS -X POST -H "Authorization: token $GH_TOKEN" \
       -H "Accept: application/vnd.github+json" "$API/user/repos" \
       -d "{\"name\":\"$REPO\",\"private\":false,\"description\":\"Self-hosted project\"}" \
       | python3 -c 'import sys,json; d=json.load(sys.stdin); print("   创建:", d.get("full_name"), "private=", d.get("private"), "branch=", d.get("default_branch"))'
fi
rm -f /tmp/publish_repo_check.json

echo "== 3/5 配置干净的 remote（不含 token）=="
CLEAN="https://github.com/$OWNER/$REPO.git"
if git remote get-url origin >/dev/null 2>&1; then
  CUR=$(git remote get-url origin)
  [ "$CUR" = "$CLEAN" ] || git remote set-url origin "$CLEAN"
else
  git remote add origin "$CLEAN"
fi
BRANCH=$(git rev-parse --abbrev-ref HEAD)
echo "   origin = $(git remote get-url origin)  branch = $BRANCH"

echo "== 4/5 带外认证头推送 =="
BASIC=$(printf 'x-access-token:%s' "$GH_TOKEN" | base64 -w0)
git -c "http.extraHeader=Authorization: Basic $BASIC" push -u origin "$BRANCH:$BRANCH"
# 远程有模板初始提交时，全新无协作者仓库可加 --force；本脚本默认不 force，安全优先。

echo "== 5/5 回查 =="
LOCAL=$(git rev-parse HEAD)
REMOTE=$(curl -fsS -H "Authorization: token $GH_TOKEN" "$API/repos/$OWNER/$REPO/commits/$BRANCH" \
         | python3 -c 'import sys,json; print(json.load(sys.stdin).get("sha",""))')
echo "   local  : $LOCAL"
echo "   remote : $REMOTE"
[ "$LOCAL" = "$REMOTE" ] && echo "   ✓ SHA 一致" || { echo "   !! SHA 不一致"; exit 3; }

echo
echo "完成：$CLEAN"
echo "提醒：token 未写入 .git/config；请尽快 revoke 聊天里明文出现过的 PAT。"
