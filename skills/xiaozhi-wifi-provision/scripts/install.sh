#!/bin/sh
# 安装/更新 小智 AI 风格 WiFi 配网（AP 热点 Xiaozhi-XXXX + 192.168.4.1 选网门户）
# 用法：sudo sh install.sh
set -e
[ "$(id -u)" = "0" ] || { echo "请用 root 运行: sudo sh $0"; exit 1; }
D="$(cd "$(dirname "$0")" && pwd)"

NM_FILE=/etc/NetworkManager/system-connections/xiaozhi-setup-ap.nmconnection

install -m 755 "$D/xiaozhi-wifi-provision.py" /usr/local/bin/xiaozhi-wifi-provision
install -m 644 "$D/xiaozhi-wifi-provision.service" /etc/systemd/system/xiaozhi-wifi-provision.service

if [ ! -f "$NM_FILE" ]; then
  MAC=$(cat /sys/class/net/wlan0/address 2>/dev/null || echo "02:00:a1:00:00:00")
  SUF=$(echo "$MAC" | tr -d ':' | tr 'a-f' 'A-F' | sed 's/^.*\(....\)$/\1/')
  SSID="Xiaozhi-$SUF"
  install -m 600 "$D/xiaozhi-setup-ap.nmconnection" "$NM_FILE"
  sed -i "s/^ssid=.*/ssid=$SSID/" "$NM_FILE"
fi
chmod 600 "$NM_FILE"
nmcli con reload >/dev/null 2>&1 || true

# 停用老固件的 4G-WIFI-green 回退热点：它会每 2 分钟 curl 百度失败就杀 8080 进程并抢占 AP，和配网门户冲突
if crontab -l >/dev/null 2>&1; then
  crontab -l | sed -E 's|^([^#].*wificonfig\.sh.*)$|#\1|' | crontab - || true
fi
if [ -f /root/wificonfig.sh ]; then
  cp -a /root/wificonfig.sh "/root/wificonfig.sh.bak.$(date +%Y%m%d-%H%M%S)" 2>/dev/null || true
  chmod -x /root/wificonfig.sh 2>/dev/null || true
  mv /root/wificonfig.sh /root/wificonfig.sh.disabled
fi
nmcli con delete "Hotspot" >/dev/null 2>&1 || true

# OpenStick 原始镜像（自带 hostapd「Openstick」热点 + dnsmasq + NM 把 wlan0 标成 unmanaged）：
# 这些都会和配网 AP / 门户抢 wlan0 与 192.168.4.1，这里统一备份并停用，让 NM 接管 wlan0。
if [ -f /etc/NetworkManager/conf.d/99-unmanage-wlan0.conf ] || systemctl is-enabled hostapd >/dev/null 2>&1; then
  BK="/root/xiaozhi-wifi-stock-backup.$(date +%Y%m%d-%H%M%S)"
  mkdir -p "$BK"
  systemctl disable --now hostapd >/dev/null 2>&1 || true
  systemctl disable --now dnsmasq >/dev/null 2>&1 || true
  # 部分 OpenStick 固件（如 UFI003 新镜像）用的是 dnsmasq-hotspot.service + NM 的 hotspot 连接 + networkd 的 10-wlan0.network
  systemctl disable --now dnsmasq-hotspot >/dev/null 2>&1 || true
  rm -f /etc/systemd/system/multi-user.target.wants/dnsmasq-hotspot.service 2>/dev/null || true
  cp -a /etc/NetworkManager/system-connections/hotspot.nmconnection "$BK/" 2>/dev/null || true
  nmcli con delete hotspot >/dev/null 2>&1 || true
  if [ -f /etc/systemd/network/10-wlan0.network ]; then
    cp -a /etc/systemd/network/10-wlan0.network "$BK/" 2>/dev/null || true
    rm -f /etc/systemd/network/10-wlan0.network
  fi
  cp -a /etc/hostapd "$BK/" 2>/dev/null || true
  cp -a /etc/dnsmasq.d "$BK/" 2>/dev/null || true
  if [ -f /etc/NetworkManager/conf.d/99-unmanage-wlan0.conf ]; then
    mv /etc/NetworkManager/conf.d/99-unmanage-wlan0.conf "$BK/"
  fi
  echo "已停用原始 Openstick 热点并备份到 $BK"
  systemctl restart systemd-networkd 2>/dev/null || true
  systemctl restart NetworkManager 2>/dev/null || true
  sleep 2
fi

systemctl daemon-reload
systemctl enable --now xiaozhi-wifi-provision
sleep 3
systemctl --no-pager -l status xiaozhi-wifi-provision | head -10
echo "安装完成。手动进入配网热点： xiaozhi-wifi-provision portal 600"
