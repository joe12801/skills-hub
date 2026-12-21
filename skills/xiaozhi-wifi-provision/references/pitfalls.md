# 小智 WiFi 配网 · 实测记录与排障手册

本文是 `xiaozhi-wifi-provision` 在四台真实设备上部署时踩过的坑与判读依据。脚本本身已经把这些修正固化进去；需要手工排查或移植到新镜像时对照这里。

## 1. 已实测的设备与镜像差异

| 设备类型 | 系统 / 内核 | wlan0 / 初始状态 | 关键差异与处理 |
| --- | --- | --- | --- |
| 小智盒子（老 Debian 11 + NM） | Debian 11 | 已有小智运行 | 原厂 `4G-WIFI-green` cron 回退热点：`killall -9 wificonfig.sh ; /root/wificonfig.sh`，每 2 分钟 `curl 百度` 非 200 就杀 8080 进程并起 `4G-WIFI-green`（密码 12345678）抢占热点，`Xiaozhi-XXXX` 门户最多 2 分钟就被替换。`install.sh` 注释 crontab 中 `wificonfig.sh` 行、改名为 `wificonfig.sh.disabled`、删 NM `Hotspot` 连接 |
| 随身 WiFi · OpenStick 原始镜像 | Debian 13 trixie | `openstick-debian` 主机名，RNDIS `192.168.5.1` | 自带 `hostapd`（加密热点 `Openstick`）、`dnsmasq`（wlan0 上 192.168.4.10-200）、`/etc/NetworkManager/conf.d/99-unmanage-wlan0.conf`（wlan0 被标 unmanaged），且**没有 python3**。需先离线装 python3.13（9 个 deb），`install.sh` 检测到 hostapd 启用或该 conf 存在时统一停用并备份到 `/root/xiaozhi-wifi-stock-backup.<ts>/`，再重启 NM 接管 wlan0 |
| 随身 WiFi · UFI003 新镜像（Debian 13.8 / 内核 6.12.1-msm8916） | 新镜像 | 同样无 python3、RNDIS `192.168.5.1` | 额外多出 `dnsmasq-hotspot.service`（占 192.168.4.x 的 DHCP/DNS）、NM 小写 `hotspot` 连接（Openstick WPA 热点）、`/etc/systemd/network/10-wlan0.network`（networkd 一直给 wlan0 配 192.168.4.1/24）。`install.sh` 已扩展为同时清理这三项并按同一备份目录留档 |
| 随身 WiFi · 硬件发射故障机（`JZ01-45-V33` / `thwc,ufi001c`） | Debian 13.8 / 6.12.1-msm8916 | 与 UFI003 同新镜像 | 配网软件全部装好、AP/门户正常，但**作为 STA 连任何 AP 都认证超时**。最终判定射频发射/天线硬件故障，软件无解，建议退换。判据见 §5 |

### 离线装 python3（无外网镜像）

从 Debian 13 arm64 软件源取 9 个包：`media-types`、`libpython3.13-minimal`、`python3.13-minimal`、`libpython3.13-stdlib`、`libpython3.13`、`python3.13`、`libpython3-stdlib`、`python3-minimal`、`python3`，传到设备同一目录后跑两轮：

```sh
cd /tmp/pydeb
DEBIAN_FRONTEND=noninteractive dpkg -i *.deb 2>&1 | tail -6
DEBIAN_FRONTEND=noninteractive dpkg -i *.deb 2>&1 | tail -8   # 第二遍补齐依赖
which python3 && python3 --version
```

第一遍常因依赖未就绪只配置一半，必须跑第二遍。

## 2. 安装阶段的坑

- **安装会重启 NetworkManager，可能瞬间断开 SSH / RNDIS。** 通过 SSH 直接 `sh install.sh` 时，如果中途 NM 重启断了 SSH，脚本可能半途而废。用 systemd 托管成一次性任务更稳：
  ```sh
  systemd-run --unit=xz-wp-install --collect --property=Type=oneshot \
    /bin/sh -c 'cd /tmp/wp && sh install.sh > /tmp/wp-install.log 2>&1'
  ```
  之后轮询设备是否重新可连，再看 `/tmp/wp-install.log`。
- **Git Bash（MSYS）下传路径给设备要关路径转换。** `scp`/paramiko 上传时 `/tmp/xxx` 可能被 MSYS 转成 Windows 路径，远程实际落到别处；加 `MSYS_NO_PATHCONV=1` 或直接用 paramiko SFTP 写绝对路径。
- **客户端是 Python SFTP 时的目录权限**：先 `mkdir -p /tmp/pydeb /tmp/wp` 再上传，避免默认权限/父目录不存在导致后半段失败。
- **备份目录**：安装脚本清理原厂配置前会复制到 `/root/xiaozhi-wifi-stock-backup.<YYYYMMDD-HHMMSS>/`（含 `hostapd`、`dnsmasq.d`、`hotspot.nmconnection`、`10-wlan0.network`、`99-unmanage-wlan0.conf` 中实际存在的那些）。要恢复原厂热点，从这里拷回并重新 enable。
- **不要遗漏 `10-wlan0.network`**：只停 hostapd/dnsmasq 时，networkd 仍会给 wlan0 配 192.168.4.1/24，门户看起来能开，但 STA 连上 `yy` 后 IP 错乱或路由冲突。

## 3. 守护与门户工作细节

- **联网判定 `station_online()`**：只有 wlan0 处于 STA 且连着外部 WiFi 才算在线；`xiaozhi-setup-ap` 与 `Hotspot` 这类 AP 连接不算，否则开机时会把热点当已联网而不进配网。
- **进配网前先 `nmcli device set wlan0 autoconnect no`**，避免切 AP / 尝试连接期间 NM 后台抢连已保存 WiFi 造成状态误判；连上目标或退出配网时恢复 `yes`。
- **预扫缓存**：wcn36xx 在 AP 模式不能扫描（会干扰热点甚至踢客户端），列表只来自进 AP 前与后台定时预扫；门户「重新搜索」只刷新缓存。`/scan?refresh=1` 同理，不会在 AP 模式下触发硬件扫描。
- **dnsmasq 启动方式**：必须 `dnsmasq -d --conf-file=/run/xiaozhi-wifi/dnsmasq.conf`（带 `=`），写成 `--conf-file <path>` 会报 `junk found in command line`。配置里显式写：
  ```
  listen-address=192.168.4.1
  except-interface=lo
  ```
  否则当 NM 启用了 `dns=dnsmasq` 插件（占着 `127.0.0.1:53`）时，配网 dnsmasq 尝试绑 127.0.0.1 会 rc=2 启动失败，门户 DHCP/DNS 全失效。失败原因追加在 `/var/log/xiaozhi-wifi-dnsmasq.err`。
- **门户接口**（`http://192.168.4.1`）：
  - `GET /state` → 当前阶段、是否忙碌、最近错误、预扫网络列表（每项含 ssid / signal / secured / saved）
  - `GET /scan?refresh=1` → 触发缓存刷新并返回列表
  - `POST /connect`，`Content-Type: application/json`，body `{"ssid":"<name>","password":"<pw>","hidden":false}` → 立即切 STA 连接。连接期间 HTTP 连接会断，属正常，不要当成失败
  - 任意其他路径（含 `/generate_204`、`/connecttest.txt`）→ 302 到 `http://192.168.4.1/`，触发手机/Windows captive portal 弹窗
- **连接逻辑**：优先 `nmcli device wifi connect SSID password ... [hidden yes]`；若该 SSID 已有保存配置且本次密码留空，直接 `nmcli con up uuid ...`；已保存网络输新密码会更新 psk，失败则还原旧 psk；失败时新建的临时连接配置会被删除。
- **`nmcli con up xiaozhi-setup-ap` 偶发「基础网络连接已中断」**，守护会自动重试一次。

## 4. 退出 AP 后的两个已知竞态（已修）

1. **NM 1.52 首次连接报 `Error: No network with SSID 'xx' found.`**：`wcn36xx` 退出 AP 后首轮扫描结果还没返回。脚本现在失败后会清理残留新配置、`nmcli device wifi rescan ifname wlan0` 再重试（共重试 2 次）。手工排查时同样先 rescan 再 `nmcli device wifi connect <SSID> password <pw> ifname wlan0 bssid <BSSID>`。
2. **残留 AP 地址 `192.168.4.1/24`**：NM/驱动偶发不清理，STA 连上后 `ip addr` 同时出现 `192.168.2.x` 与 `192.168.4.1`。脚本在联网成功、退出配网和 monitor 阶段都调用 `flush_stale_ap_ip()` 删掉 192.168.4.x 地址。手工排查直接 `ip addr del 192.168.4.1/24 dev wlan0`。
3. 手动调 `nmcli con up yy` 偶发 `802-11-wireless-security.key-mgmt: property is missing`：这是配置在 AP 切换竞态中被写坏或扫描不到时的表象，不代表要重新配密码；rescan 后重试或等守护自动重试即可。

## 5. 如何判断「硬件 WiFi 发射故障」而不是配置问题

实测一台新镜像随身 WiFi，软件层全部正常：热点 `Xiaozhi-XXXX` 起来、PC 近距离连上拿 IP、门户 200、`/state` 正常。但只要以 STA 身份连任何 AP 就失败。逐步排除记录：

1. **门户选 `yy` 提交**：45 秒后失败 `association took too long`；wpa 日志 `SME: Trying to authenticate` 之后 `auth_failures` / `CONN_FAILED`；dmesg `wlan0: authentication with <bssid> timed out`。
2. **换 AP**：`yy` 的 4 个 BSSID、旁边另一个 2.4G 热点、以及 1 信道 AP 全部同样超时 → 不是某台路由器/信道/加密方式问题。
3. **冷重启**：开机约 12 秒首次自动连 `yy` 就直接认证超时 → 不是 AP 模式后遗症。
4. **换 MAC**（`cloned-mac-address`）、`nmcli radio wifi off/on`、重载 `wcn36xx` 模块：无效。
5. **固件对比**：`md5sum /lib/firmware/wcnss.* /lib/firmware/wlan/prima/*` 与正常机逐字节一致 → 非固件差异。
6. **打开驱动调试**（`echo 0xffffffff > /sys/module/wcn36xx/parameters/debug_mask`，用完写回 0）：看到 `TX_ACK status requested` → 约 100ms 后 `TX timeout` + `Spurious TX complete indication`；`hal rsp join status 0 tx_mgmt_power 1`。含义是认证管理帧已写进发送队列但硬件等不到 ACK → 发射链路/天线侧异常。
7. **对照**：同一台机器开 AP 时，贴脸的客户端能正常关联和通信 → 接收与小功率近距发射可用，只是够不到远端路由器。

结论：以上 7 条同时成立时，属**该机 WiFi 发射/天线硬件问题**，软件无解，直接建议退换同批次同型号设备；换新机后按 SKILL.md 流程重配即可。

## 6. 重启终验清单

```sh
uptime
systemctl is-active xiaozhi-wifi-provision NetworkManager
systemctl --failed --no-pager
ip -br addr show wlan0                 # 只有局域网 DHCP 地址，没有 192.168.4.1
xiaozhi-wifi-provision status          # 阶段 = 已联网监控中
ping -c1 -W3 223.5.5.5 | tail -1
timedatectl | head -4
```

另外在收尾时把时区设为 `Asia/Shanghai`（`timedatectl set-timezone Asia/Shanghai`；无外网时设备时钟可能仍停在镜像构建日期，联网 NTP 同步后自动校正）。
