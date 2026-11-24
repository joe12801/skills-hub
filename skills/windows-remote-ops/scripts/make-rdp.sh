#!/usr/bin/env bash
# 生成一个双击即用的 .rdp 快捷方式
#
# 用法:
#   ./make-rdp.sh <host> [user] [out.rdp]
#   ./make-rdp.sh 100.106.18.71 Administrator ~/Desktop/win.rdp
#
# 说明:
#   - 行尾必须是 CRLF，纯 ASCII，否则中文 Windows 会解析失败或乱码
#   - authentication level:i:0 跳过证书警告（内网/自签机器必需）
#   - 关掉壁纸/主题/动画，隧道（如 Tailscale）下明显更顺
set -euo pipefail

HOST="${1:?用法: $0 <host> [user] [out.rdp]}"
USER_NAME="${2:-Administrator}"
OUT="${3:-$HOME/Desktop/win-${HOST//[.:]/_}.rdp}"

WIDTH="${RDP_WIDTH:-1920}"
HEIGHT="${RDP_HEIGHT:-1080}"

# 用 CRLF 写，末尾不留空行
{
  printf 'screen mode id:i:2\r\n'
  printf 'use multimon:i:0\r\n'
  printf 'desktopwidth:i:%s\r\n' "$WIDTH"
  printf 'desktopheight:i:%s\r\n' "$HEIGHT"
  printf 'session bpp:i:32\r\n'
  printf 'full address:s:%s:3389\r\n' "$HOST"
  printf 'username:s:%s\r\n' "$USER_NAME"
  printf 'authentication level:i:0\r\n'
  printf 'prompt for credentials:i:0\r\n'
  printf 'negotiate security layer:i:1\r\n'
  printf 'connection type:i:7\r\n'
  printf 'networkautodetect:i:1\r\n'
  printf 'bandwidthautodetect:i:1\r\n'
  printf 'disable wallpaper:i:1\r\n'
  printf 'disable full window drag:i:1\r\n'
  printf 'disable menu anims:i:1\r\n'
  printf 'disable themes:i:1\r\n'
  printf 'allow font smoothing:i:1\r\n'
  printf 'audiomode:i:0\r\n'
  printf 'redirectclipboard:i:1\r\n'
  printf 'redirectprinters:i:0\r\n'
  printf 'autoreconnection enabled:i:1\r\n'
  printf 'compression:i:1\r\n'
} > "$OUT"

echo "已生成: $OUT"
echo "双击即可连接 $USER_NAME@$HOST:3389"
echo
echo "提示:"
echo "  - 连上会顶掉对方本地会话，对方屏幕将锁定"
echo "  - 留一个 SSH 兜底通道，避免 RDP 出问题时把自己锁在门外"
