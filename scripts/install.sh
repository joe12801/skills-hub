#!/usr/bin/env bash
# 把 skills-hub 里的技能安装到本机 CodeBuddy 技能目录。
#
#   ./scripts/install.sh                 安装全部技能（复制）
#   ./scripts/install.sh sspanel-purchase 只装指定技能
#   ./scripts/install.sh --link          软链接安装（改源即生效，便于开发）
#   ./scripts/install.sh --list          列出仓库内技能
#   ./scripts/install.sh --force         覆盖已存在的同名技能
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC="$ROOT/skills"
DEST="${CODEBUDDY_SKILLS_DIR:-$HOME/.codebuddy/skills}"

MODE="copy"
FORCE=0
TARGETS=()

for arg in "$@"; do
  case "$arg" in
    --link) MODE="link" ;;
    --force) FORCE=1 ;;
    --list|-l) MODE="list" ;;
    -h|--help) sed -n '2,9p' "$0"; exit 0 ;;
    *) TARGETS+=("$arg") ;;
  esac
done

mapfile -t ALL < <(find "$SRC" -mindepth 1 -maxdepth 1 -type d -printf '%f\n' | sort)

if [ "$MODE" = "list" ]; then
  echo "仓库内技能（$SRC）："
  for s in "${ALL[@]}"; do
    desc=$(sed -n 's/^description: //p' "$SRC/$s/SKILL.md" | head -1)
    # 按字符（而非字节）截断，避免中文被切一半
    desc=$(python3 -c 'import sys; s=sys.argv[1]; print(s if len(s)<=60 else s[:59]+"…")' "$desc" 2>/dev/null || printf '%s' "$desc")
    printf '  %-24s %s\n' "$s" "$desc"
  done
  exit 0
fi

[ ${#TARGETS[@]} -eq 0 ] && TARGETS=("${ALL[@]}")
mkdir -p "$DEST"

for name in "${TARGETS[@]}"; do
  src="$SRC/$name"
  if [ ! -d "$src" ]; then
    echo "✗ 跳过 $name：仓库中不存在" >&2
    continue
  fi

  # 最简结构校验：必须有 SKILL.md 且 frontmatter 带 name/description
  if [ ! -f "$src/SKILL.md" ] || ! grep -q '^name:' "$src/SKILL.md" || ! grep -q '^description:' "$src/SKILL.md"; then
    echo "✗ 跳过 $name：SKILL.md 缺失或缺 name/description" >&2
    continue
  fi

  dst="$DEST/$name"
  if [ -e "$dst" ] || [ -L "$dst" ]; then
    if [ "$FORCE" -ne 1 ]; then
      echo "· 已存在 $dst（加 --force 覆盖）"
      continue
    fi
    rm -rf "$dst"
  fi

  if [ "$MODE" = "link" ]; then
    ln -s "$src" "$dst"
    echo "✓ 已软链 $name → $dst"
  else
    cp -R "$src" "$dst"
    echo "✓ 已安装 $name → $dst"
  fi
done

echo "完成。技能目录：$DEST"
echo "新技能通常需重启会话后才会出现在可用技能列表中。"
