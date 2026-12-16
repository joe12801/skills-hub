---
name: cloud-vnc-desktop
description: 喺 Muse 云端 VM 装中文 XFCE 桌面 + TigerVNC，经 SSH 反向隧道去用户一部入口机（tailnet），俾用户用 VNC 远程控制云端桌面；含 Chrome 证书修复、隧道僵死 watchdog 同 VM redeploy 后全自动恢复。用户想远程入 Muse 云端桌面、或 VNC 连唔上要恢复时用。
---

# Cloud VNC Desktop（Muse 云端桌面 + VNC + 反向隧道）

2026-12-16 实测成套流程。所有脚本同记录放 `~/workspace/vnc-cloud/`
（README.txt 系运行记录，呢份 skill 系可复现做法）。占位符：
`<入口机>` = 用户一部长开嘅机（例子：138 Windows 服务器，Tailscale
`100.100.139.86`，系例子唔系写死）；`<入口端口>` 例子 `15901`；
多账号/多机时每部云 VM 分唔同入口端口同唔同 VNC 密码。

## 1. 前提同拓扑（点解要绕路）

- Muse 云 VM（Ubuntu 24.04，x86_64，root，home `/home/hatch`）**冇公网
  入站 IP**；内置 Tailscale 系 client-only 出站：唔接受入站、唔 host
  服务、唔帮其他机路由。所以用户**唔可以直接 VNC 云嘅 Tailscale IP**
  （例子 `100.91.9.56`），连唔通唔系配置错，系设计如此。
- 出口系会轮换嘅美国 Fastly 数据中心 IP（egress proxy，MITM 重签 TLS）。
  影响：国内站可能地区限制、Google/微信等登录易触发验证；唔好喺呢度
  登录微信（封号风险），唔好帮用户注册账号绕验证。
- 拓扑（全部出站，入口只限 tailnet）：

```
用户本地机 (VNC viewer, Tailscale)
  -> <入口机 Tailscale IP>:<入口端口>          例 100.100.139.86:15901
  -> 入口机 netsh portproxy -> 127.0.0.1:<入口端口>   (防火墙只准 100.64.0.0/10)
  -> SSH 反向隧道 -R <入口端口>:127.0.0.1:5901  (云主动连去入口机)
  -> 云 Xtigervnc :1  127.0.0.1:5901 (VncAuth)
```

- 前提：入口机长开、装咗 Tailscale、SSH 可达（云嘅公钥已装入入口机
  authorized_keys；例子 key `~/.ssh/id_ed25519_win_remote`，用户
  `administrator`）。入口机原有 portproxy/服务唔好郁（例子
  `*:3066 -> 127.0.0.1:3065`）。
- 云连 tailnet/SSH 嘅唯一路：经 runtime egress proxy CONNECT。
  直接 SSH 去 100.x 会 "Operation not permitted"，SSH 公网 IP 会被
  proxy reset。见第 5 节 ProxyCommand。

## 2. 装桌面（XFCE 中文 + 五笔）

唔好 `apt-get update`（喺呢个 VM 会挂）；直接 `apt-get install -y`
可以用缓存索引。唔好装 snap 过渡包 `chromium-browser`/`firefox`
（snap 喺 VM 入面用唔到）；Muse 自己个浏览器 binary 都唔好攞嚟
当桌面 Chrome（喺 VNC display 起唔到）。

```sh
apt-get install -y xfce4 xfce4-terminal thunar mousepad xarchiver \
  xfce4-screenshooter dbus-x11 tigervnc-standalone-server \
  language-pack-zh-hans fonts-noto-cjk \
  fcitx5 fcitx5-chinese-addons fcitx5-table-wubi-large
```

- 中文：`LANG=zh_CN.UTF-8`、`LANGUAGE=zh_CN:zh` 写入启动脚本；
  图标（回收站/文件系统/主文件夹）要显示中文先算好。
- 输入法：fcitx5，profile `~/.config/fcitx5/profile` 设
  `DefaultIM=wubi-large`（用户用五笔；同时留 keyboard-us、pinyin），
  Ctrl+Space 切换。所有 GUI 启动带
  `GTK_IM_MODULE=fcitx QT_IM_MODULE=fcitx XMODIFIERS=@im=fcitx`。
- 壁纸：唔好留黑底 openbox（用户话恐怖）。放图
  `~/workspace/vnc-cloud/wallpaper.jpg`，xfconf 设 image-style 5
  (zoom-fill)，所有 workspace。
- 启动脚本 `desktop.sh`：`DISPLAY=:1`、上面 locale/fcitx env、
  `XDG_RUNTIME_DIR=/tmp/runtime-root`、杀 openbox、
  `setsid nohup dbus-launch --exit-with-session xfce4-session`，
  等 5 秒再 `setsid nohup fcitx5 -d`，日志落 vnc-cloud 目录。
- 冇 GPU、冇 /dev/kvm：桌面同 Chrome 系 CPU 软件渲染，播片会 lag；
  唔好承诺装虚拟 Windows（QEMU 模拟慢到用唔到），要跑 Windows
  程序先问边个、考虑 Wine。

## 3. 装 VNC（只绑 localhost）

```sh
mkdir -p ~/workspace/vnc-cloud ~/.vnc
# 密码：随机生成，写 pass.txt chmod 600；唔入 memory/skill/日志/报告
vncpasswd -f < ~/workspace/vnc-cloud/pass.txt > ~/.vnc/passwd
chmod 600 ~/.vnc/passwd ~/workspace/vnc-cloud/pass.txt
setsid nohup Xtigervnc :1 -rfbport 5901 -localhost \
  -SecurityTypes VncAuth -PasswordFile ~/.vnc/passwd \
  -geometry 1280x800 -depth 24 -desktop muse-cloud \
  > ~/workspace/vnc-cloud/xtigervnc.log 2>&1 < /dev/null &
```

- `-localhost` 必须：VNC 唔直接暴露任何网络，只经反向隧道入。
- 俾用户嘅连接信息：`<入口机 Tailscale IP>:<入口端口>`（有啲 viewer
  要双冒号 `IP::<端口>`），唔使用户名/token，密码当面俾一次。

## 4. Chrome（官方 deb + 代理 + 证书修复）

- 装官方 deb（`https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb`），
  deb 留喺 vnc-cloud 目录俾 redeploy 后重装。设默认浏览器：
  `xdg-settings set default-web-browser google-chrome.desktop`、
  `~/.config/xfce4/helpers.rc` WebBrowser=google-chrome、dock
  launcher 直接行 `browser.sh`（唔系咁点 dock 图标会报
  「无法执行默认网络浏览器。输入/输出错误。」）。
- `browser.sh` 要点：`DISPLAY=:1`、中文 locale、fcitx env、
  `--password-store=basic`（唔加会弹 keyring 设密码窗）、
  `--no-sandbox --disable-dev-shm-usage --lang=zh-CN --no-first-run`、
  独立 profile `chrome-profile/`、`--proxy-server=http://127.0.0.1:18080`。
- 代理转发 `proxy_fwd.py`：Chrome 用唔到 egress proxy 嘅凭证，
  所以本地 127.0.0.1:18080 做 forwarder，runtime 由 env
  `HTTPS_PROXY` 读上游、注入 Proxy-Authorization。**凭证唔写死
  入任何脚本/文件**。browser.sh 启动前探 18080，冇先拉起。
- 证书坑 `ERR_CERT_AUTHORITY_INVALID`：egress proxy MITM CA
  （`/usr/local/share/ca-certificates/hatch-egress-ca.crt`）喺系统
  store（curl 正常），但 runtime 俾嘅 `~/.pki/nssdb` 系只读挂载、
  Chrome 唔认。修复：writable HOME + 自有 NSS DB，browser.sh
  `export HOME=.../vnc-cloud/chrome-home`（其余路径用绝对路径）：

```sh
mkdir -p ~/workspace/vnc-cloud/chrome-home/.pki/nssdb
certutil -d sql:$HOME/workspace/vnc-cloud/chrome-home/.pki/nssdb -N --empty-password
certutil -d sql:$HOME/workspace/vnc-cloud/chrome-home/.pki/nssdb \
  -A -t "CT,C,C" -n hatch-egress \
  -i /usr/local/share/ca-certificates/hatch-egress-ca.crt
```

  **唔好用 `--ignore-certificate-errors`** 糊弄。
- `--disable-http2` 必须加：HTTP/2 经 egress MITM proxy 部分站
  失败（baidu `ERR_EMPTY_RESPONSE`；curl --http2 失败、--http1.1 正常）。
- 桌面 Chrome profile 同 Muse 自己浏览器完全独立、唔共享登录；
  用户要登 Google/Gmail 自己入密码，唔好叫佢读出嚟，提醒轮换
  数据中心 IP 易触发验证。

## 5. 开隧道（云 -> 入口机反向转发）

- ProxyCommand 脚本 `~/workspace/ssh_tunnel_proxy.py`：读 env
  `HTTPS_PROXY`，端口 `:3128` 换 `:3130`（3130 先 route 到
  tailnet，3128 唔得），CONNECT 去目标，成功后桥 stdin/stdout。
  两个坑：① CONNECT header 后已经收到嘅字节（SSH banner）要转发
  唔好丢；② 桥接必须 unbuffered `os.read`/`os.write` + `select`，
  用 `BufferedReader.read(n)` 会等够 n 字节先转发、SSH banner
  交换直接卡死。
- `tunnel.sh`：死循环 + 10 秒重试，日志 `tunnel.log`：

```sh
while true; do
  ssh -i ~/.ssh/id_ed25519_win_remote \
    -o ProxyCommand="python3 /home/hatch/workspace/ssh_tunnel_proxy.py %h %p" \
    -o BatchMode=yes -o ConnectTimeout=30 -o StrictHostKeyChecking=accept-new \
    -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -o ServerAliveCountMax=3 \
    -N -R 15901:127.0.0.1:5901 administrator@<入口机 Tailscale IP>
  sleep 10
done
```

  （端口/用户/key 按实例换；`setsid nohup` 拉起。）
- 入口机（Windows 例子，SSH 入去做；唔好经用户本地 PC 打字中转）：
  portproxy 只绑 Tailscale IP、**唔好绑公网/`*`**，防火墙只准
  tailnet 源段：

```bat
netsh interface portproxy add v4tov4 listenaddress=<入口机 Tailscale IP> listenport=15901 connectaddress=127.0.0.1 connectport=15901
netsh advfirewall firewall add rule name=muse-cloud-vnc-15901 dir=in action=allow protocol=TCP localport=15901 remoteip=100.64.0.0/10
```

- 用户开新站会弹 Muse 安全批准（分享信息俾该域名），每个新域名
  一次、选「始终允许」后唔再弹；Muse 改唔到、唔可以代点，
  同用户讲清楚，唔好俾佢以为系你发嘅。

## 6. 自动恢复（唔使用户喊 Muse）

两个故障模式，实测过：

1. **隧道僵死**：ssh 子进程活着但转发死（约 22–28 分钟一次，
   疑似出口 IP 轮换），用户 VNC 断。杀 ssh 子进程（唔杀
   tunnel.sh 本身）-> 10 秒自动重连即恢复。
2. **VM redeploy/重启**：所有 setsid 进程死（Xtigervnc/XFCE/
   fcitx5/隧道/watchdog daemon），deb 装嘅嘢（Chrome、/opt 应用）
   冇咗；但 home/workspace 持久化（脚本、deb、Chrome profile、
   NSS DB、桌面图标、apt 装嘅桌面包实测仲喺）。cron 定义持久化。

机制（脚本喺 vnc-cloud 目录，照抄改占位符）：

- `tunnel_watchdog.sh`：daemon `--loop` 每 60 秒一查 + cron
  `vnc-tunnel-watchdog` 每 3 分钟静默兜底（拉起死咗嘅 daemon +
  跑一查，唔俾用户发消息）。flock 防重叠，日志 `watchdog.log`
  1MB 自截断。
- 每查：先测本地 `127.0.0.1:5901` RFB banner，再经 egress proxy
  CONNECT（3130）测端到端 `<入口机>:<入口端口>` RFB banner。
  - 本地唔通 / XFCE 冇 / Chrome 等二进制冇 -> 先跑 `restore.sh`。
  - 本地好、端到端连败两次（隔 5 秒防瞬时误杀）-> 只杀
    tunnel.sh 嘅 ssh 子进程（永不杀 tunnel.sh/Xtigervnc/桌面/
    Chrome），等最多 60 秒复测；tunnel.sh 本身冇咗就拉起佢。
- `restore.sh`（flock、幂等、静默写日志）：缺边样补边样——
  基础 apt 包（唔 apt-get update）、`~/.vnc/passwd` 由 pass.txt
  重建、拉 Xtigervnc、desktop.sh、Chrome/其他 deb 由 vnc-cloud
  目录重装（deb 冇咗就下载官方 deb；第三方应用用官方更新接口
  攞直链 + sha256 校验先装，唔装来路不明包）、chrome-home NSS
  CA 重建、拉 tunnel.sh + watchdog daemon。
- redeploy 后时序：cron 最迟 3 分钟触发，恢复约 1 分钟（连 deb
  重装多 1–2 分钟）。用户乜都唔使做，等几分钟用返原地址原密码
  重连。同用户讲明呢点，唔好叫佢重启入口机/本地机。

## 7. 验证清单（全部过先算完成）

- [ ] 本地 RFB 认证：`rfb_test.py 127.0.0.1 5901`（读 pass.txt
      做 VncAuth DES 挑战）回 `RFB-AUTH-OK` + ServerInit 尺寸/名。
- [ ] 端到端：经 proxy CONNECT `<入口机>:<入口端口>` 读到
      `RFB 003.008` banner（或 rfb_test_proxy 版全认证）。
- [ ] 截图亲眼睇：`DISPLAY=:1 import -window root shot.png` 再读图——
      中文桌面、壁纸、dock、Chrome 开到 baidu/google 冇证书警告、
      五笔图标喺度。进程活着唔等于画面正常。
- [ ] 用户真连到、见到同你截图一样嘅画面，先报完成。
- [ ] 模拟故障实测自动恢复：SIGSTOP ssh 子进程模拟僵死、
      杀 Xtigervnc 模拟 redeploy，watchdog 要自己恢复到端到端通。
- [ ] 断线排查顺序：本地 5901 -> 本地 RFB 认证 -> tunnel.sh/ssh
      子进程状态 -> 端到端 RFB。本地好、入口即断 = 僵死隧道，
      杀 ssh 子进程；本地都唔通 = redeploy，跑 restore.sh。

## 8. 撤销

```sh
# 云端
pkill -f tunnel_watchdog.sh; pkill -f tunnel.sh; pkill Xtigervnc; pkill xfce4-session
# 入口机 (Windows, SSH 入去)
netsh interface portproxy delete v4tov4 listenaddress=<入口机 Tailscale IP> listenport=15901
netsh advfirewall firewall delete rule name=muse-cloud-vnc-15901
# 删 cron vnc-tunnel-watchdog
```

## 9. 安全红线

- VNC 密码、代理凭证、token：唔入 skill/memory/README/日志/报告；
  密码只存 `pass.txt`（chmod 600），代理凭证只喺 runtime env 读。
- VNC 只绑 127.0.0.1；入口 portproxy 只绑 Tailscale IP +
  防火墙限 `100.64.0.0/10`；永不绑公网。
- 唔好经用户正用紧嘅本地 PC 做打字中转去入口机；直连，或者
  讲明要佢先将边个窗口带到前台。远程 GUI 打字前截图确认前台
  机器/账号，一次一部机。
- 账号登录（Google/WorkBuddy 等）用户自己入；装软件前若系统
  风险检查要求确认，讲清来源+校验值等用户亲口确认（用户已俾
  呢台云桌面默认安装完整权限，2026-12-16，但新机/新账号唔好
  默认套用）。
