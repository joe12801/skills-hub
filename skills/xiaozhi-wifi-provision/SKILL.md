---
name: xiaozhi-wifi-provision
description: "把一台运行 Linux（Debian + NetworkManager，wlan0 为 wcn36xx 等无线网卡）的随身 WiFi / 小智 AI 盒子改造成「小智 AI 风格 WiFi 配网」设备：没网时自动发出开放热点 Xiaozhi-<MAC后4位>，手机或电脑连上后经 192.168.4.1 门户选 WiFi 输密码，设备立即切回 STA 联网并关闭热点；联网后掉线超过 30 秒自动重回配网，装好 systemd 守护与开机自愈。包含离线给无 python3 的镜像装 python3、清理原厂残留热点（hostapd / dnsmasq-hotspot / hotspot / 10-wlan0.network / 4G-WIFI-green 回退脚本）、经 HTTP 门户提交 /state /scan /connect 远程配网、以及配网后重启验收。当用户说「把这台随身 WiFi 搞成小智配网」「配网热点」「Xiaozhi-XXXX 热点」「192.168.4.1 配网」「折腾随身 WiFi 联网」「小智配网」时使用；也用于排查配网热点被原厂热点抢占、门户打不开、退出 AP 后连不上 WiFi 等问题。不适用：设备 WiFi 硬件发射故障（认证帧无 ACK、TX timeout，需换机）、Android 手机热点、以及小智语音助手本身的音频/唤醒词部署（用 xiaozhi-linux-ops）。"
license: MIT
description_zh: "小智 AI 风格 WiFi 配网：Xiaozhi-XXXX 开放热点 + 192.168.4.1 选网门户 + 断线 30 秒自动回配网 + systemd 开机自愈；含无 python3 镜像离线安装、清理原厂抢占热点、HTTP 门户远程配网与重启验收。"
description_en: "Xiaozhi-style Wi-Fi provisioning for Linux pocket-WiFi devices: an open Xiaozhi-XXXX hotspot with a 192.168.4.1 captive portal to pick a network, auto-fallback after 30s offline, systemd autostart, offline python3 bootstrap, cleanup of stock hotspot leftovers, and HTTP portal automation."
metadata:
  version: 1.0.0
  display_name: 小智 WiFi 配网
  display_name_en: Xiaozhi Wi-Fi Provisioning
  author: joe12801
  tags:
    - xiaozhi
    - wifi
    - provisioning
    - captive-portal
    - networkmanager
    - wcn36xx
    - 随身wifi
    - 配网
---

# 小智 AI 风格 WiFi 配网

把一台 Linux 随身 WiFi / 小智盒子变成「开机没网就自己冒热点、手机选个 WiFi 就能联网」的配网设备，交互对齐小智 AI 硬件：开放热点 `Xiaozhi-<wlan0 MAC 后 4 位>`（大写，如 `Xiaozhi-91EC`）+ `192.168.4.1` 配网门户。

## 它包含什么

- **守护**：`xiaozhi-wifi-provision daemon`（systemd 常驻），开机等 NetworkManager 40 秒没连上已知 WiFi → 进配网；运行中 `wlan0` 掉线超过 30 秒 → 自动重回配网自愈。
- **配网热点 + 门户**：`wlan0` 切 AP（NM 连接 `xiaozhi-setup-ap`，静态 192.168.4.1/24）+ 脚本拉起的 `dnsmasq`（DHCP 192.168.4.10-100 + 万能 DNS 全部指向 192.168.4.1）+ 80 端口 HTTP 页面。任意未知路径 302 到 `http://192.168.4.1/`，手机/Windows 自动弹门户。
- **选网连接**：页面列出进 AP 前预扫的周边 WiFi（已保存标绿），选网输密码点连接 → 立即关热点切 STA → 约 10 秒连上正常联网；失败约十几秒后重冒热点并显示错误原因。支持手动输入隐藏 SSID、改已保存网络密码（失败自动还原旧 psk）。
- **安装脚本 `scripts/install.sh`**：装文件、按 MAC 改热点名、清理原厂抢占物并备份。
- 纯 Python 3 标准库，无第三方依赖。

## 何时用 / 不用

用：用户要把新的随身 WiFi 或小智盒子配成配网设备；配网热点起不来/名字不对/门户打不开；配网后连不上 WiFi；需要远程（不接手机）验证配网门户。

不用：设备 WiFi 驱动能开热点但作为 STA 连不上任何 AP（见「铁律 4」硬件判据，直接建议换机）；小智语音助手本身的音频/唤醒词问题 → 用 `xiaozhi-linux-ops`。

## 四条铁律（踩过的坑，先记住）

1. **原厂热点和回退脚本是头号敌人，装之前先清干净。** 它们会抢 `wlan0` 和 `192.168.4.1`，表现是配网热点刚起来几分钟就被替换或门户 502。常见残留：
   - 老 OpenStick 镜像：`hostapd`（热点 `Openstick`）、`dnsmasq`、`/etc/NetworkManager/conf.d/99-unmanage-wlan0.conf`（把 wlan0 标成 unmanaged）、root crontab 里每 2 分钟 `killall wificonfig.sh; wificonfig.sh`（curl 百度失败就杀 8080 并起 `4G-WIFI-green` 热点）、NM 连接 `Hotspot`。
   - UFI003 新镜像（Debian 13.8 / 内核 6.12）：`dnsmasq-hotspot.service`、NM 小写 `hotspot` 连接、`/etc/systemd/network/10-wlan0.network`（networkd 一直给 wlan0 配 192.168.4.1/24）。
   `install.sh` 会自动停用/删除并备份到 `/root/xiaozhi-wifi-stock-backup.<时间戳>/`，但只做一次，装完必须按「验收清单」核对一遍。
2. **wcn36xx 在 AP 模式下不能扫描。** 门户列表来自进入配网前的预扫缓存，「重新搜索」只刷新缓存不触发扫描；搜不到的网络走「手动输入名称」。不要试图在 AP 模式下调 `nmcli device wifi rescan`，可能踢掉已连门户的客户端。
3. **退出 AP 后要擦屁股。** 偶发 `192.168.4.1/24` 残留到 STA 连接上（`ip addr` 同时有 192.168.2.x 和 192.168.4.1），脚本已有 `flush_stale_ap_ip()` 清理；NM 1.52 首次 `connect` 常报 `No network with SSID 'xx' found`（退出 AP 后首轮扫描未就绪），脚本已做「失败→删残留新配置→rescan→重试」；手动连时若报 `802-11-wireless-security.key-mgmt: property is missing` 或找不到网络，先 `nmcli device wifi rescan ifname wlan0` 再 `connect`，或给 `connect` 显式带 `bssid`。
4. **能开热点 ≠ WiFi 正常，连不上先看认证帧有没有回应。** 若 dmesg 出现 `wlan0: authentication with <bssid> timed out`、`wcn36xx: TX timeout` / `Spurious TX complete indication`，且换多个路由器、换 MAC、重开射频、重载 `wcn36xx` 模块、冷重启后仍一样，但贴脸连它自己发出的热点一切正常 → 是这台机器的射频发射/天线硬件故障，软件无解，直接建议退换。固件 `wcnss.*`、`WLANSS_qcom_wlan_nv.bin` 与正常机 md5 一致可佐证不是固件问题。

## 部署流程

以 PC 通过 USB RNDIS 直连设备为例（设备 IP 常见 `192.168.5.1` 或 `192.168.2.x`，SSH 账号因镜像而异，如 `user/1` 或 `root`）。`rsh.py` 类远程执行脚本按你本地环境自备，下面只写设备上要做的事。

### Step 0 — 先摸清镜像（不改动）

```sh
cat /etc/debian_version; uname -r; which python3 || echo NO_PY3
cat /sys/class/net/wlan0/address; cat /proc/device-tree/model 2>/dev/null; echo
ip -br link | head; ip -br addr show wlan0
systemctl list-units --all --no-pager | grep -iE 'hostapd|dnsmasq|hotspot|provision'
nmcli -t -f NAME,TYPE,DEVICE con show
ls /etc/systemd/network/ /etc/NetworkManager/conf.d/ 2>/dev/null
crontab -l 2>/dev/null | grep -i wificonfig
```

记下 wlan0 MAC（决定热点名，如 `02:00:a1:52:e5:c9` → `Xiaozhi-E5C9`）。**不要对未知镜像直接重启 NM/网络**：RNDIS 走的是 USB，但 NM 重启期间 SSH 会断。

### Step 1 — 没 python3 就离线装

配网脚本只要 Python 3 标准库。给无 python3、无外网的 Debian 13 arm64 镜像离线安装（9 个 deb，两轮 dpkg 解依赖）：

```sh
mkdir -p /tmp/pydeb && cd /tmp/pydeb   # 本地先上传这 9 个 deb:
# media-types libpython3.13-minimal python3.13-minimal libpython3.13-stdlib
# libpython3.13 python3.13 libpython3-stdlib python3-minimal python3
DEBIAN_FRONTEND=noninteractive dpkg -i *.deb 2>&1 | tail -6
DEBIAN_FRONTEND=noninteractive dpkg -i *.deb 2>&1 | tail -8   # 第二遍补齐依赖
which python3; python3 --version
```

### Step 2 — 上传并运行安装脚本

把本技能 `scripts/` 下四个文件传到设备同一目录（如 `/tmp/wp`），然后：

```sh
cd /tmp/wp && sh install.sh
```

- **安装会重启 NetworkManager，可能断开当前 SSH/RNDIS。** 稳妥做法是用 systemd-run 托管，日志落文件再重连看：
  ```sh
  rm -f /tmp/wp-install.log
  systemd-run --unit=xz-wp-install --collect --property=Type=oneshot \
    /bin/sh -c 'cd /tmp/wp && sh install.sh > /tmp/wp-install.log 2>&1'
  ```
- 等 40–60 秒看 `cat /tmp/wp-install.log`，应出现重启 NM 后的状态表与「安装完成」。

### Step 3 — 验收（必做）

```sh
systemctl is-active xiaozhi-wifi-provision                 # active
systemctl is-enabled xiaozhi-wifi-provision                # enabled
xiaozhi-wifi-provision status                              # 阶段 + 热点名 + 门户地址
ls /etc/NetworkManager/system-connections/                 # 有 xiaozhi-setup-ap，没有 hotspot / Hotspot
systemctl is-active hostapd dnsmasq dnsmasq-hotspot 2>&1   # 都是 inactive（不存在会报 not-found）
ls /etc/systemd/network/ | grep wlan0                      # 为空
```

### Step 4 — 配网（网页或 HTTP 接口）

方式 A（真实手机/电脑）：连开放热点 `Xiaozhi-XXXX`（无密码）→ 自动弹出门户，或浏览器开 `http://192.168.4.1/` → 点目标 WiFi → 输密码 → 连接 → 等约 10 秒热点消失、设备连上目标网络。

方式 B（脚本/无人值守，PC 先连上配网热点或从设备本机 curl）：

```sh
curl -s http://192.168.4.1/state                     # {"phase":..., "networks":[...]}
curl -s 'http://192.168.4.1/scan?refresh=1'          # 查看预扫列表
curl -s -X POST http://192.168.4.1/connect \
  -H 'Content-Type: application/json' \
  -d '{"ssid":"<SSID>","password":"<PASSWORD>","hidden":false}'
```

提交后设备立即关闭热点并切回 STA，HTTP 连接会断，属正常。10–15 秒后应能 ping 通设备的新 IP、SSH 恢复、`xiaozhi-wifi-provision status` 显示「已联网监控中」。

### Step 5 — 重启终验

```sh
reboot   # 等它重新拿到 DHCP 后登回来
uptime; systemctl is-active xiaozhi-wifi-provision NetworkManager
ip -4 addr show wlan0 | grep inet                    # 有局域网 IP、没有 192.168.4.1
systemctl --failed --no-pager                        # 无 failed
ping -c1 -W3 223.5.5.5 | tail -1                     # 外网可达
timedatectl | head -4                                # 时区正确（建议 set-timezone Asia/Shanghai）
```

重启后自动连上目标 WiFi、`xiaozhi-wifi-provision` 无 failed 即验收通过。

## 日常命令

```sh
xiaozhi-wifi-provision status          # 阶段/联网情况/配网热点名/最近错误
xiaozhi-wifi-provision portal 600      # 手动进配网热点，600 秒没人配自动恢复原 WiFi（0=不自动恢复）
xiaozhi-wifi-provision restore         # 立即退出配网热点并恢复原 WiFi
xiaozhi-wifi-provision list            # 扫描并列出周围 WiFi（STA 状态下）
```

日志：`/var/log/xiaozhi-wifi-provision.log`、`/var/log/xiaozhi-wifi-dnsmasq.err`。

## 故障速查

| 现象 | 先查 | 处置 |
| --- | --- | --- |
| 热点几分钟后消失/改名（如 `4G-WIFI-green`、`Openstick`） | `crontab -l`、`systemctl is-active hostapd dnsmasq-hotspot`、`nmcli con show` | 重跑 `install.sh` 清理；确认备份目录里有被移走的文件 |
| 连上热点但门户打不开 / 不弹窗 | `xiaozhi-wifi-provision status`、`cat /var/log/xiaozhi-wifi-dnsmasq.err`、`ss -lntp \| grep -E ':80\|:53'` | dnsmasq 要 `--conf-file=<path>` 等号写法且显式 `listen-address=192.168.4.1`（防 NM `dns=dnsmasq` 占 127.0.0.1:53 导致 rc=2） |
| `/scan` 列表空或搜不到目标 WiFi | 门户 `/state` 里 `networks` | AP 模式不能扫；用页面「手动输入名称」（`hidden:true`）或退出配网先 `list` 扫一次再 `portal` |
| 提交后失败，热点若干秒后重现 | 门户顶部红字、`status` 最近错误、日志 | 密码错：重新输入；NM 1.52「No network with SSID found」：脚本已重试，仍失败则 `nmcli con up <uuid>` 或带 `bssid` 手动连 |
| 连上了网络但 `ip addr` 同时有 192.168.4.1 | `ip -br addr show wlan0` | 脚本应已清；手动 `ip addr del 192.168.4.1/24 dev wlan0` |
| 所有 AP 认证超时（dmesg `TX timeout`） | `dmesg \| grep -E 'authentication.*timed out\|TX timeout'` | 见铁律 4：多 AP+Cold reboot+重载驱动仍复现 → 硬件故障换机 |

更完整的按镜像分版本踩坑记录、各条证据与判读方法见 `references/pitfalls.md`。

## 文件

| 文件 | 作用 |
| --- | --- |
| `scripts/xiaozhi-wifi-provision.py` | 守护 + 门户 + CLI（纯标准库，单文件） |
| `scripts/xiaozhi-wifi-provision.service` | systemd 单元，`ExecStart=/usr/local/bin/xiaozhi-wifi-provision daemon` |
| `scripts/xiaozhi-setup-ap.nmconnection` | 配网 AP 连接模板（192.168.4.1/24，autoconnect=false），install 时改写 SSID |
| `scripts/install.sh` | 一键安装：拷文件、改热点名、清原厂残留并备份、enable --now |
