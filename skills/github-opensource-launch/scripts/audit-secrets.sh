#!/usr/bin/env bash
# 只读敏感信息扫描：在 git init / git add 之前跑，输出命中文件与行号，不改任何文件。
#   sh audit-secrets.sh [项目目录，默认当前目录]
#
# 退出码：0 = 未发现高危模式；1 = 发现高危模式（需人工确认后再决定是否提交）
# 说明：正则只做「疑似」提示，命中不等于泄密（例如文档里讲 token 格式）。
set -uo pipefail

ROOT="${1:-.}"
cd "$ROOT" 2>/dev/null || { echo "目录不存在: $ROOT" >&2; exit 2; }

# 只扫「可能入库」的文本文件，排除运行时数据、缓存、版本库内部
SCAN_GLOBS=( '*.md' '*.py' '*.sh' '*.ps1' '*.cmd' '*.bat' '*.json' '*.yml' '*.yaml' \
             '*.txt' '*.html' '*.js' '*.ts' '*.ini' '*.cfg' '*.toml' '*.example' \
             'Dockerfile' '.env.example' '.gitignore' '.gitattributes' )
EXCLUDE_DIRS=( data downloads logs .git .pytest_cache __pycache__ node_modules venv .venv dist build )

find_args=( . -type f )
for d in "${EXCLUDE_DIRS[@]}"; do find_args+=( -not -path "./$d/*" ); done
name_args=( '(' )
first=1
for g in "${SCAN_GLOBS[@]}"; do
  if [ "$first" -eq 1 ]; then name_args+=( -name "$g" ); first=0; else name_args+=( -o -name "$g" ); fi
done
name_args+=( ')' )
find_args+=( "${name_args[@]}" )

FILES=$(find "${find_args[@]}" 2>/dev/null | sort)
[ -z "$FILES" ] && { echo "没有可扫描的文本文件"; exit 0; }

# 高危：真实凭据特征（示例占位符如 YOUR_KEY / example.com 不会命中）
PATTERN='ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|dckr_pat_[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN (RSA |OPENSSH |EC )?PRIVATE KEY-----|xox[baprs]-[A-Za-z0-9-]{10,}'
# 中危：私有基础设施标识、本机绝对路径、私有数据文件。
# 注意：这里只放通用模式，绝不硬编码某个用户的域名/命名空间/账号。
# 如需检测自己组织的专属标识，在项目里另建一份本地规则文件并用 AUDIT_EXTRA_PATTERN 传入。
SOFT='[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}|[A-Za-z]:[\\/]{1,2}Users[\\/]|/@appcenter/|service\.log|cookies[^ /]*\.(bak|txt)|_profile_backup|_clipboard_raw|\.workbuddy[\\/]'
[ -n "${AUDIT_EXTRA_PATTERN:-}" ] && SOFT="${SOFT}|${AUDIT_EXTRA_PATTERN}"

hits=0
echo "=== 高危模式（真实凭据特征）==="
while IFS= read -r f; do
  out=$(grep -nE "$PATTERN" "$f" 2>/dev/null | grep -viE 'YOUR_|EXAMPLE|PLACEHOLDER|<[^>]+>|example\.com|dummy|xxxxxxxx|ghp_\.\.\.' || true)
  if [ -n "$out" ]; then
    echo "--- $f"
    printf '%s\n' "$out" | head -8
    hits=$((hits+1))
  fi
done <<< "$FILES"
[ "$hits" -eq 0 ] && echo "（无）"

echo
echo "=== 中危模式（私有基础设施 / 绝对路径 / 私有数据文件）==="
while IFS= read -r f; do
  out=$(grep -nE "$SOFT" "$f" 2>/dev/null | grep -viE 'example\.com|127\.0\.0\.1|0\.0\.0\.0|localhost|192\.168\.[0-9]+\.[0-9]+' || true)
  if [ -n "$out" ]; then
    echo "--- $f"
    printf '%s\n' "$out" | head -6
  fi
done <<< "$FILES"

echo
echo "=== 待忽略的运行时文件（应全部被 .gitignore 排除）==="
find . -maxdepth 3 -type f \( -name '*.log' -o -name '*.mp3' -o -name '.env' -o -name 'cookies*' \
     -o -name '*.bak' \) -not -path './.git/*' 2>/dev/null | head -30
while IFS= read -r f; do
  if git check-ignore -q "$f" 2>/dev/null; then echo "  [ignored] $f"; else echo "  [!! 未忽略] $f"; fi
done < <(find . -maxdepth 3 -type f \( -name '*.log' -o -name '*.mp3' -o -name '.env' -o -name 'cookies*' -o -name '*.bak' \) -not -path './.git/*' 2>/dev/null | head -30)

echo
echo "=== 被 gitignore 排除的敏感文件抽查 ==="
for f in .env data/cookies.txt data/cookies.before-reimport.bak data/service.log data/_clipboard_raw.txt; do
  [ -e "$f" ] || continue
  if git check-ignore -q "$f" 2>/dev/null; then echo "  OK  被忽略: $f"; else echo "  危险 未忽略: $f"; hits=$((hits+1)); fi
done

echo
if [ "$hits" -gt 0 ]; then
  echo "结论：发现 $hits 处高危项，先处理再 git init。中危与未忽略项需人工确认。"
  exit 1
fi
echo "结论：未发现高危凭据特征。仍请人工核对中危项与 git add --dry-run 输出。"
exit 0
