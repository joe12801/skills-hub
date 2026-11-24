#!/usr/bin/env bash
# 把常驻程序注册成 systemd 开机自启服务（Linux，幂等）。
#
#   sudo sh install-service.sh <服务名> <应用目录> <python绝对路径> <入口脚本> [额外PATH]
# 例：
#   sudo sh install-service.sh myapi /opt/myapi /opt/myapi/.venv/bin/python run.py /usr/local/bin:/usr/bin:/bin
#
# 只做「建用户 + 写 unit + enable --now」，不改应用代码。可重复执行。
set -euo pipefail

NAME="${1:?用法: install-service.sh <服务名> <应用目录> <python绝对路径> <入口脚本> [额外PATH]}"
APPDIR="${2:?缺少应用目录}"
PYTHON="${3:?缺少 python 绝对路径}"
SCRIPT="${4:?缺少入口脚本，如 run.py}"
EXTRA_PATH="${5:-/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin}"

TPL="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/templates/app.service"
UNIT="/etc/systemd/system/${NAME}.service"

[ "$(id -u)" -eq 0 ] || { echo "请用 root 运行：sudo sh $0 ..." >&2; exit 1; }
[ -f "$TPL" ] || { echo "找不到模板 $TPL" >&2; exit 2; }
[ -d "$APPDIR" ] || { echo "应用目录不存在: $APPDIR" >&2; exit 2; }
[ -x "$PYTHON" ] || { echo "python 不可执行: $PYTHON" >&2; exit 2; }
[ -f "$APPDIR/$SCRIPT" ] || { echo "入口脚本不存在: $APPDIR/$SCRIPT" >&2; exit 2; }
command -v systemctl >/dev/null 2>&1 || { echo "该系统没有 systemd，请用 Windows/其它方案" >&2; exit 2; }

echo "== 1/5 专用用户 =="
if id "$NAME" >/dev/null 2>&1; then
  echo "   用户 $NAME 已存在"
else
  useradd --system --no-create-home --shell /usr/sbin/nologin "$NAME"
  echo "   已创建系统用户 $NAME"
fi

echo "== 2/5 数据目录与权限 =="
mkdir -p "$APPDIR/data" "$APPDIR/downloads" "$APPDIR/logs"
chown -R "$NAME:$NAME" "$APPDIR/data" "$APPDIR/downloads" "$APPDIR/logs"
# 源码可只读，但 .env 必须能被服务用户读到
if [ -f "$APPDIR/.env" ]; then chown root:"$NAME" "$APPDIR/.env"; chmod 640 "$APPDIR/.env"; fi
echo "   已放行 data / downloads / logs（对应 unit 的 ReadWritePaths）"

echo "== 3/5 生成 unit =="
sed -e "s|__NAME__|$NAME|g" \
    -e "s|__APPDIR__|$APPDIR|g" \
    -e "s|__PYTHON__|$PYTHON|g" \
    -e "s|__SCRIPT__|$SCRIPT|g" \
    -e "s|__EXTRA_PATH__|$EXTRA_PATH|g" \
    "$TPL" > "$UNIT"
chmod 644 "$UNIT"
echo "   写入 $UNIT"

echo "== 4/5 启用 =="
systemctl daemon-reload
systemctl enable "$NAME" >/dev/null 2>&1 || true
systemctl restart "$NAME"
sleep 2

echo "== 5/5 状态 =="
systemctl is-enabled "$NAME"
systemctl is-active "$NAME" || true
systemctl --no-pager -l status "$NAME" | head -12 || true

echo
echo "完成。常用命令："
echo "  journalctl -u $NAME -f          # 跟日志"
echo "  sudo systemctl restart $NAME    # 改 .env / 代码后必做"
echo "  sudo systemctl disable --now $NAME && sudo rm $UNIT   # 卸载"
echo
echo "提醒：ProtectSystem=full 下只有 ReadWritePaths 列出的目录可写；新增缓存目录要同步改 unit 并 daemon-reload。"
