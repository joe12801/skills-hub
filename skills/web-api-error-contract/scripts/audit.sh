#!/usr/bin/env bash
# 审计「错误契约」问题：
#   1) 服务端用纯文本返回错误（前端解析会炸）
#   2) 前端裸 res.json()（遇到非 JSON 响应会炸）
#
#   sh audit.sh            # 扫当前目录
#   sh audit.sh ./src      # 扫指定目录
#
# 只做定位，不改代码。命中后逐个人工确认：是不是错误分支。
set -uo pipefail

ROOT="${1:-.}"
[ -d "$ROOT" ] || { echo "找不到目录：$ROOT"; exit 1; }

EXCL=(--exclude-dir=node_modules --exclude-dir=.git --exclude-dir=dist --exclude-dir=build --exclude-dir=vendor --exclude-dir=__pycache__)
total=0

section() { printf '\n=== %s ===\n' "$1"; }

hit() { # $1=命令输出
  if [ -z "$1" ]; then
    echo "  （无）"
  else
    echo "$1" | sed 's/^/  /'
    local n
    n=$(echo "$1" | wc -l | tr -d ' ')
    total=$((total + n))
  fi
}

section "Go：http.Error（返回 text/plain）"
hit "$(grep -rn "http\.Error(" --include=*.go "${EXCL[@]}" "$ROOT" 2>/dev/null)"

section "Node/TS：res.send / res.write 当错误返回"
hit "$(grep -rnE "res\.(send|write)\(|res\.status\([^)]*\)\.send\(" \
  --include=*.js --include=*.mjs --include=*.cjs --include=*.ts --include=*.tsx \
  "${EXCL[@]}" "$ROOT" 2>/dev/null | grep -viE "\.sendFile|\.sendStatus")"

section "Python：abort(4xx) / 纯文本 return"
hit "$(grep -rnE "\babort\(4[0-9][0-9]|return ['\"][^'\"]*error" \
  --include=*.py "${EXCL[@]}" "$ROOT" 2>/dev/null)"

section "前端：裸 response.json()（非 JSON 响应会抛异常）"
hit "$(grep -rnE "await +[A-Za-z_$][A-Za-z0-9_$]*\.json\(\)" \
  --include=*.html --include=*.js --include=*.jsx --include=*.ts --include=*.tsx --include=*.vue \
  "${EXCL[@]}" "$ROOT" 2>/dev/null)"

section "已统一的做法（供对照，不计入问题数）"
grep -rnE "jsonError\(|readResult\(|res\.status\([^)]*\)\.json\(\{[^}]*error" \
  --include=*.go --include=*.js --include=*.ts --include=*.html \
  "${EXCL[@]}" "$ROOT" 2>/dev/null | head -10 | sed 's/^/  /'

printf '\n--- 命中 %s 处，需人工确认是否属于错误分支 ---\n' "$total"
echo "提示：node/python 的命中里有正常响应，只看错误分支；前端命中若已包在 try/catch 里也要改成先 text 再 parse，否则错误信息会丢。"
