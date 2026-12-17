---
name: cloud-vnc-desktop
description: 喺 Muse 云端 VM 装中文 XFCE 桌面 + TigerVNC + 网页版 noVNC，经 SSH 反向隧道去用户一部入口机（tailnet），俾用户用 VNC app 或手机浏览器远程控制云端桌面；含 Chrome 证书修复、systemd 长驻保活（桌面唔可以生喺 cron session）、TigerVNC blacklist、egress proxy 超时唔乱杀隧道、本地代理 18080 死咗自动拉返兼重启 WorkBuddy 客户端、手机 WorkBuddy 显示离线/成排 htch-runtime 离线、手机未开 Tailscale 连唔到入口、dpkg lock 等待，同 VM redeploy 后全自动恢复。用户想远程入 Muse 云端桌面、VNC/noVNC 连唔上要恢复、云桌面 WorkBuddy 显示在线但手机操作唔到或显示离线、或问云桌面保活时用。
---

# Cloud VNC Desktop（Muse 云端桌面 + VNC + 反向隧道）

2026-12-16 实测成套流程，2026-12-16 晚至 2026-12-17 朝早补埋保活
根因同修法（第 6 节系核心，照住做唔好 improvising）。所有脚本同记录放 `~/workspace/vnc-cloud/`
（README.txt 系运行记录，呢份 skill 系可复现做法）。占位符：
`<入口机>` = 用户一部长开嘅机（例子：138 Windows 服务器，Tailscale
`100.100.139.86`，系例子唔系写死）；`<入口端口>` 例子 `15901`；
多账号/多机时每部云 VM 分唔同入口端口同唔同 VNC 密码。

> **⚠️ 手机入云桌面第一前提：手机必须开咗 Tailscale。**
> 唔开/唔加 Tailscale，手机登入唔到云桌面——VNC app 同网页版
> noVNC 都入唔到，因为入口系 tailnet 地址。开咗 Tailscale
> 先入到。用户话手机连唔上，第一件事叫佢确认手机 Tailscale
> 已连上，先好查云端（见 6.7）。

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
  -geometry 1280x800 -depth 24 -desktop muse-cloud -UseBlacklist=0 \
  > ~/workspace/vnc-cloud/xtigervnc.log 2>&1 < /dev/null &
```

- `-localhost` 必须：VNC 唔直接暴露任何网络，只经反向隧道入。
- `-UseBlacklist=0` 必须（2026-12-16 实测根因）：watchdog 每 60 秒
  做未认证 RFB banner 检查，TigerVNC 默认 blacklist（阈值 5）会将
  `127.0.0.1` 列入黑名单；而经隧道入嚟嘅用户全部以 `127.0.0.1`
  出现，结果 banner 检查照样 pass、用户真连就俾人踢「Too many
  security failures」。关 blacklist 唔等于冇密码：只绑 localhost +
  VncAuth 密码仍然要，呢个组合先安全。restore.sh 起 Xtigervnc
  要带埋呢个参数，唔好漏。
- 俾用户嘅连接信息：`<入口机 Tailscale IP>:<入口端口>`（有啲 viewer
  要双冒号 `IP::<端口>`），唔使用户名/token，密码当面俾一次。

## 4. Chrome（官方 deb + 代理 + 证书修复）

- 装官方 deb（`https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb`），
  deb 留喺 vnc-cloud 目录俾 redeploy 后重装。**持久化做法（2026-12-16
  实测）**：Chrome 同 WorkBuddy 解包去
  `~/workspace/vnc-cloud/apps/chrome/opt/google/chrome/chrome`、
  `~/workspace/vnc-cloud/apps/workbuddy/opt/WorkBuddy/workbuddy`，
  启动脚本优先用呢啲 workspace 路径，redeploy 后唔使重装都行得；
  系统包（XFCE/fcitx5/TigerVNC/openssh 等）嘅 deb 缓存喺
  `~/workspace/vnc-cloud/apt-cache/`（实测 756 个、471M），restore
  先离线 `dpkg --install --skip-same-version apt-cache/*.deb`，
  唔使等网络/apt 索引。记实：workspace 数据持久；`/opt`、`/usr`
  系统包同所有进程喺 redeploy 后都唔持久，要靠 restore 重建。
  设默认浏览器：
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
- `tunnel.sh`：死循环 + 10 秒重试，日志 `tunnel.log`。每次重连前
  先重读 `/run/muse-vnc-proxy.env`（tmpfs、chmod 600，cron ensure
  写入最新 egress proxy env；凭证每 session 唔同，唔好写死、
  唔好落 workspace/disk）：

```sh
while true; do
  if [ -f /run/muse-vnc-proxy.env ]; then
    set -a; . /run/muse-vnc-proxy.env; set +a
  fi
  ssh -i ~/.ssh/id_ed25519_win_remote \
    -o ProxyCommand="python3 /home/hatch/workspace/ssh_tunnel_proxy.py %h %p" \
    -o BatchMode=yes -o ConnectTimeout=90 -o StrictHostKeyChecking=accept-new \
    -o ExitOnForwardFailure=yes -o ServerAliveInterval=15 -o ServerAliveCountMax=4 \
    -o TCPKeepAlive=yes \
    -N -R 15901:127.0.0.1:5901 administrator@<入口机 Tailscale IP>
  sleep 10
done
```

  （端口/用户/key 按实例换。超时数值系实测拉长咗嘅：ProxyCommand
  CONNECT socket timeout 90 秒、ssh `ConnectTimeout=90`、watchdog
  e2e 检查 60 秒；旧值 20/30/10 秒喺 proxy 慢嗰阵全部误判超时、
  杀咗健康隧道。改咗 tunnel.sh 之後要重启 tunnel.sh 本身先生效，
  行紧嘅 bash loop 唔会自动读新参数；同理改 watchdog 脚本要重启
  systemd unit 先加载到新版。）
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

## 6. 保活同自动恢复（唔使用户喊 Muse）

### 6.1 第一铁律：桌面唔可以生喺 cron/agent session 入面

2026-12-17 朝早实测根因：watchdog 每 3 分钟由 cron session 跑，
佢 spawn 嘅所有进程（Xtigervnc/XFCE/隧道/WorkBuddy/watchdog loop，
setsid 都冇用，cgroup 先系关键）喺 session 一结束就俾 runtime
杀晒。症状好有标志性：`watchdog.log` 每约 3 分钟一轮
`RESTORE NEEDED ... xfce=MISSING` 跟住 `ok e2e`，桌面每轮只活
约 1 分钟，用户唔同 Muse 倾偈就断——唔系 VM 瞓觉，系进程
生错地方。

解法（已实施、已验证）：

- watchdog loop 同佢所有桌面子进程放去 systemd transient unit
  `muse-vnc-watchdog` 长驻（`systemd-run --unit=muse-vnc-watchdog
  --collect --property=Restart=always --property=RestartSec=5`，
  `EnvironmentFile=/run/muse-vnc-proxy.env`，`TZ=Asia/Shanghai`），
  进程喺 PID 1 下面，唔跟任何 agent session 生死。
- cron `vnc-tunnel-watchdog`（每 3 分钟、静默）**只做 ensure**：
  调用 `tunnel_watchdog.sh`，脚本发现自己唔喺 unit 入面就只确保
  unit 存在、写最新 proxy env 落 `/run` file，然后退出，
  **唔 spawn 任何桌面进程**（日志：`watchdog ensured under
  systemd; cron session spawns nothing`）。restore.sh 拉 watchdog
  都要行 `--ensure-systemd`，唔好直接 setsid loop（除非 systemd
  唔可用先 fallback，并要知嗰个 fallback 会俾 session 杀）。
- 三层兜底（2026-12-17 05:27 实施）：① systemd unit 60 秒 loop；
  ② 30 秒静默健康探针（hook，零 token），失败先自愈 ensure
  systemd，连续失败先唤醒 agent；③ `~/init.sh` 开机钩子 ensure
  systemd；cron 每 3 分钟系最后兜底。任何一层都唔好 spawn
  桌面去自己 session。
- 验证证据（唔好夸大）：05:11 改 systemd 后跨 cron 周期零空窗；
  05:17 用户路径全认证通过；桌面进程由 05:46 运行到 06:47 仍
  正常，期间 e2e 曾因 proxy 慢超时（见 6.3）但桌面冇死、隧道
  自己恢复。**唔好承诺永久唔断**：VM redeploy、proxy 长时间挂、
  入口机熄机仍然会断，保活保证嘅系「自己恢复、唔使用户喊」。

### 6.2 egress proxy env 会变：热更新，唔好重启 unit

- 每个 agent/cron session 嘅 proxy 凭证都唔同。cron ensure 将
  最新 env 写落 `/run/muse-vnc-proxy.env`（tmpfs、chmod 600，
  永不落 workspace/disk，唔入日志/报告）。
- unit 已经 active 嗰阵，env 变咗都**唔重启 unit/桌面**（试过
  重启，桌面每 3 分钟俾人弹一次）。watchdog 每轮重读 `/run`
  file，tunnel.sh 每次重连重读，新凭证下次重连自然生效。
  日志：`egress proxy env updated in /run file (no restart;
  applies on next tunnel reconnect)`。

### 6.3 隧道检查：超时唔杀，fast failure 先杀

每 60 秒一查：本地 `127.0.0.1:5901` RFB banner（timeout 5 秒），
再经 egress proxy CONNECT（3130）测端到端入口 RFB banner
（timeout 60 秒）。flock 防重叠（`.watchdog-v2.lock`，长命子进程
spawn 时 `9>&-`/`8>&-` 唔好继承 lock fd，试过继承锁死成个
watchdog），日志 `watchdog.log` 1MB 自截断。

- 本地唔通 / XFCE 冇 / Chrome、WorkBuddy 二进制冇 -> 跑
  `restore.sh`，之后复测本地，仲唔通就 loud log 等下一轮。
- 本地好、e2e 第一次失败 -> 隔 5 秒复测（防瞬时误杀）。
- **e2e 两次都系 TimeoutError/timed out -> 唔杀 ssh**，log
  `NOT killing ssh, recheck next cycle` 等下一轮。超时代表
  egress proxy/tailnet 路慢，杀隧道要经同一条慢路重连，只会
  更差（2026-12-16 16:34 实测：杀咗健康 ssh 之后成晚重连唔到）。
  真僵死嘅 ssh 会俾 ServerAlive（15 秒 x4）自己踢走。
- 只有 **fast failure**（proxy closed during CONNECT、refused、
  closed after 0 banner bytes 呢类即刻失败）连败两次，先当僵死：
  只杀 tunnel.sh 嘅 ssh 子进程（永不杀 tunnel.sh/Xtigervnc/
  桌面/Chrome），tunnel.sh 本身冇咗先拉起佢。
- **ssh 子进程年龄 <120 秒唔杀**（`ConnectTimeout=90`，仲
  connecting；杀咗会不断重置连接计时，proxy 慢嗰阵永远连唔上）。
  日志：`ssh child ... still connecting, not killing`。
- 恢复复测最多 6 次、每次 5 秒间隔；复测一超时就放 flock
  退出（旧版 loop 12 次 x 60 秒揸住 flock 约 13 分钟，挡晒
  其他检查）。

### 6.4 VM redeploy 恢复同 dpkg lock

redeploy 后所有进程死、`/opt` 同系统包冇咗，但 workspace 持久
（脚本、apps/ 解包应用、apt-cache/、Chrome profile、NSS DB、
桌面图标、cron 定义）。cron 最迟 3 分钟 ensure systemd，
restore 约 1 分钟（离线 dpkg 多 1–2 分钟），用户等几分钟用返
原地址原密码重连，唔好叫佢重启入口机/本地机。

- `restore.sh`（flock、幂等、静默写日志）：缺边样补边样——
  基础包先离线 dpkg apt-cache、唔得先 apt（唔 apt-get update，
  会挂）、`~/.vnc/passwd` 由 pass.txt 重建、Xtigervnc 带
  `-UseBlacklist=0`、desktop.sh、apps/ 冇先重装 deb（deb 冇咗
  先下载官方包 + sha256 校验，唔装来路不明包）、chrome-home
  NSS CA 重建、sshd.sh、tunnel.sh、watchdog 行 ensure-systemd、
  自动拉起 WorkBuddy 主界面（进程要真行、窗口要 mapped；净系
  二进制存在唔算；只喺新拉起嗰阵 raise 窗口，唔好每分钟抢
  用户焦点）、`xset s off -dpms s noblank` 关 screensaver。
- **dpkg lock（2026-12-16 19:35 实测）**：redeploy 后系统
  os-intent replay apt-get 长时间揸住
  `/var/lib/dpkg/lock-frontend`，直接 dpkg/apt 会 rc=2/100，
  XFCE/sshd 装唔到。restore.sh/sshd.sh 嘅做法：用 Python
  `fcntl.lockf` 等 lock，上限 300 秒；等到先装，lock race
  （等完俾 replay 抢返）就重试到 deadline；apt 带
  `-o DPkg::Lock::Timeout=300`；等唔到就 return 100 / exit 1
  **loud 失败**等 watchdog 下一轮重试，唔好扮成功、唔好杀
  replay、唔好删 lock file。sshd.sh 装完要验 `/usr/sbin/sshd`
  真存在、127.0.0.1:2222 真 listen，先算成功。
- **唔好喺 restore 运行期间改脚本**：bash 边行边读脚本文件，
  改动令读取偏移，会跳步甚至语法错（试过成轮跳过 Xtigervnc
  步骤）。要改就等一轮完、改完 `bash -n` 验语法、再等下一轮
  日志确认；改 tunnel.sh/watchdog loop 要重启对应进程/unit
  先加载新版（见第 5 节）。

### 6.5 本地代理 18080 死咗：WorkBuddy「在线但操作唔到」

2026-12-17 朝早实测。症状好有标志性：云桌面 WorkBuddy 已登录、
主界面正常，手机 app 见到设备绿点在线，但「正在切换到
htch-runtime…」一直转圈入唔到；云桌面截图确认**冇授权/确认
弹窗**，唔好当等授权处理。两个根因叠埋：

1. `proxy_fwd`（`127.0.0.1:18080`，Chrome/WorkBuddy 唯一出网
   路，见第 4 节）死咗冇人拉返。旧 `workbuddy.sh` 普通后台启动，
   冇 setsid、冇已运行检查；人手救返嗰份仲生喺 agent session
   cgroup，session 一完又死。watchdog 之前净 check WorkBuddy
   进程，唔 check 18080。日志特征：`workbuddy.log` 大量
   `ECONNREFUSED 127.0.0.1:18080`。遥测域名
   （galileotelemetry）超时只系统计上报，唔好俾佢误导诊断。
2. 代理一死，经佢嘅 TCP 连接全断，包括 WorkBuddy 长连接，
   而客户端唔识自己重连。所以净拉返代理唔够：主服务请求可以
   恢复 200，但手机切换请求可能根本到唔到云端客户端（日志冇
   切换/会话请求记录），绿点在线 ≠ 会话建立到。

修法（已实施、已实测，原则同 6.3 一致：超时唔乱杀、fast
failure 先郁）：

- `tunnel_watchdog.sh` 每轮 `ensure_proxy_fwd()`：经 18080 做
  CONNECT 探针（去 `www.workbuddy.cn:443`）。refused 即拉起；
  407（egress 凭证轮换失效）用新凭证重启；其他状态连续 2 次
  先重启；超时连续 3 次先重启（头一两次净 log 等下一轮，
  egress 慢唔好误杀）——慢失败门槛其后已提高到连续 10 轮，
  见下面漏洞同补法。新 `proxy_fwd` 以 setsid 生喺 systemd
  unit cgroup 入面；启动前一刻先重读 `/run/muse-vnc-proxy.env`
  攞当前凭证，凭证唔写死、唔入日志/报告（`/run` 嗰份都可能
  系旧凭证，407 就系证据，唔好照抄旧值）。
- 代理由死转生嗰轮，同轮重启一次 WorkBuddy 客户端（长连接
  已死，唔重启唔会上返线），600 秒冷却（状态记喺
  `.proxy-watch-state`）防代理抽风连环弹客户端。重启客户端
  唔等于登出，登录态喺 `~/.workbuddy`。
- `workbuddy.sh`：先读 `/run` 新凭证，18080 已有人听就唔重复
  拉，拉起用 setsid、日志落 `proxy_fwd.log`。
- **启用教训**：transient unit 运行时改唔到 `KillMode`
  （「Cannot set property KillMode」），为载入新 watchdog
  重启 unit 会令成个桌面 cgroup 弹一次（实测 07:07:58 弹、
  restore 约 1 分钟拉返，07:08:16 本地+e2e RFB ok）。
  唔好为载入脚本改动随便重启 unit，除非接受约一分钟中断；
  改脚本前仲要确认冇 restore 运行紧（见 6.4）。
- **漏洞同补法（2026-12-17 07:16/07:30 真实发生，07:42 起修）**：
  重启代理后当轮 probe 仍唔 ok（egress 慢）嗰阵，旧代码唔设
  「已复活」标记，之后 probe ok 嗰轮就唔补重启客户端——欠账俾
  人忘记，客户端长连接断咗都唔知。补法：①每次重启代理先写
  欠账文件 `.proxy-client-restart-pending`，唔理当轮 probe 结果；
  ②`proxy_client_guard.sh` 负责还账：欠账存在、或客户端进程
  比当前 `proxy_fwd` 老（年龄判断，旧代码欠落嘅账都捉到），
  而且 probe ok、600 秒冷却已过，先重启客户端；probe 唔 ok
  或冷却内就保留欠账下轮再试，唔丢账；③guard 由
  `health-check.sh`（hook 每 30 秒新鲜执行）调用，改完即生效，
  唔使重启 unit 弹桌面；watchdog 新代码亦委托同一 guard
  （unit 下次重启/redeploy 后生效）。guard 自己唔 spawn 长驻
  进程，杀完客户端由 systemd watchdog 拉起，所以喺 hook/agent
  session 行都安全。
- **慢失败门槛提高**：probe timeout/error 系 egress 上游慢，
  唔系本地 forwarder 死（07:25–07:35 e2e VNC 同期超时；杀
  `proxy_fwd` 后 probe 照样 timeout/error，ok 系自己返嚟，
  杀代理净系打断客户端连接，日志 ECONNREFUSED+timeout 洪水、
  18080 堆约 95 条卡住 ESTAB）。所以 timeout/error/其他状态
  要连续 10 轮（约 12–15 分钟）先最后手段重启代理；refused
  （代理死）同 407（凭证轮换）维持即时重启，嗰条已验证路径
  唔好郁。注意：watchdog loop 内存入面系旧代码，门槛改动要
  unit 下次重启/redeploy 先生效；在此之前 guard 还账逻辑已
  经由 health-check 生效，旧代码就算再杀代理，欠账都唔会丢。
  watchdog 侦测 refused、07:09:20 拉返（probe 200、新 pid
  喺 systemd cgroup），同轮重启客户端，日志 `v3/config` 200、
  `v2/report` 200，截图主界面已登录、无弹窗；其后两个周期
  无误杀、无重复代理/客户端进程。**手机端最终验证未完成**：
  三层验证（第 7 节）最后一层要用户手机退出旧切换画面、
  重新入 htch-runtime 实测（旧会话系重启前发起，可能卡死；
  仲转圈就杀 app 重开），用户确认操作到先算完全恢复。

### 6.6 网页版 noVNC（手机浏览器入桌面，2026-12-17 下午实测）

用户 VNC app 连唔上、要求手机直接开网页入桌面时加呢层，唔好
取代原 VNC 入口，两个入口并存、同一套 VncAuth 密码：

```
手机浏览器 (Tailscale)
  -> <入口机 Tailscale IP>:16080        例 100.100.139.86:16080
  -> 入口机 netsh portproxy -> 127.0.0.1:16080  (防火墙只准 100.64.0.0/10)
  -> SSH 反向隧道 -R 16080:127.0.0.1:6080
  -> 云 websockify 127.0.0.1:6080 (只 bind localhost)
  -> Xtigervnc 127.0.0.1:5901 (VncAuth)
```

- 软件：Ubuntu noble 官方包 noVNC 1.3.0 + websockify 0.10.0，
  解包持久化喺 `~/workspace/vnc-cloud/apps/novnc/`（同 Chrome/
  WorkBuddy 一样 redeploy 唔使重装），deb 亦放入 `apt-cache/`
  做离线后备；web root 加 `index.html` 跳转 `/` -> `vnc.html`。
  唔好装来路不明包。
- 启动 `novnc.sh`：`PYTHONPATH` 指去 apps/novnc 解包路径，
  `python3 -m websockify --web=<novnc web root> 127.0.0.1:6080
  127.0.0.1:5901`。进程生喺 systemd transient unit
  `muse-novnc`（Restart=always），唔生喺 cron/agent session
  （6.1 铁律同样适用）。
- 入口机：加之前查 16080 未占用；portproxy 只绑 Tailscale IP、
  防火墙规则（例 `muse-cloud-novnc-16080`）只准
  `100.64.0.0/10`，**冇开公网**。公网暴露要用户另行批准，
  唔好自作主张。隧道 `tunnel.sh` 加 `-R 16080:127.0.0.1:6080`；
  改完要重启 tunnel 本身先生效（第 5 节），重启嗰阵 pkill
  pattern 小心唔好匹配到自己个 shell（实测误杀过一次，隧道
  断咗唔够一分钟，桌面冇事）。
- 保活 `novnc_guard.sh`：探 `127.0.0.1:6080/vnc.html` HTTP 200；
  refused 先（重）启 `muse-novnc`，超时/其他状态等 10 个周期
  先重启（超时唔乱杀，同 6.3 一致）。由 `health-check.sh`
  每 30 秒新鲜执行调用（改完即生效）、watchdog 每轮亦调用
  （unit 下次重启/redeploy 生效）、`restore.sh` 第 6c 步
  redeploy 后拉起。
- 实测证据：本地 HTTP 200；经 tailnet 入口 HTTP 200；websocket
  upgrade 回 101、第一帧 payload 系 `RFB 003.008`（证明
  websocket 真连到 VNC 去到认证阶段，唔净系网页开到）；杀
  websockify 模拟故障，systemd 8 秒内自动拉返、HTTP 200
  恢复；用户手机浏览器 18:12 确认正常入到桌面（第 ③ 层
  过关）。俾用户网址 plain text 一行，唔好净系卡片。

### 6.7 手机连唔上：先分层，唔好乱重启云端

2026-12-17 下午实测，用户手机连唔上 VNC，查完云端同入口都通，
根因系手机未开 Tailscale：

- 入口系 tailnet 地址，手机未连 Tailscale 就一定连唔到，
  **VNC app 同网页 noVNC 都一样**，noVNC 解决唔到呢层，
  唔好俾用户以为装咗网页版就唔使 Tailscale。
- 分层证据：云端日志（xtigervnc.log）完全冇用户连接尝试、
  冇密码错误记录，只有 watchdog 巡检探针，即系连接根本冇去
  到云端，断喺用户设备去入口嗰段；watchdog e2e ok + 经入口
  全认证实测成功，即系云端/隧道/入口转发/密码都冇问题，
  唔好重启桌面。开咗 Tailscale 后 noVNC 即通，连接真去到
  云端（日志有认证记录、画面数据出）。
- **WorkBuddy 手机端唔行 Tailscale**，经腾讯服务器中转，
  同 VNC/noVNC 入口系两条完全唔同嘅路，唔好混淆：手机
  WorkBuddy 转圈/离线唔关 Tailscale 事（见 6.5/6.8），
  VNC 连唔上先查 Tailscale。
- 问用户攞证据顺序：用咩设备/app、报错截图原文、Tailscale
  有冇连上、地址端口有冇打啱（例 `100.100.139.86:15901`，
  有啲 app 分开填 IP 同端口，唔好填 5901）。云端先查日志
  有冇连接尝试，再决定郁边层。

### 6.8 手机 WorkBuddy 显示离线 / 成排 htch-runtime 离线

2026-12-17 18:12–18:18 实测。症状：手机选择设备列表成排
`htch-runtime` 全部显示离线，或者由转圈变直接显示离线；
云桌面截图主界面已登录、无批准弹窗。分清三件事：

- **成排离线设备系堆积，唔系故障**：每次 VM redeploy，
  云端 WorkBuddy 都注册一个新设备，旧注册就变离线留喺列表
  度堆积。唔好逐个试旧嘅；要入嘅系最新注册嗰个，佢在线
  先入到。
- **已登录 + 主服务 200 ≠ 长连接上线**（6.5 同一教训）：
  客户端进程活着、已登录、`v3/config`/`v2/report` 200、
  周期性 `edge-cloud/credentials` 请求，都只证明进程同
  普通请求通；手机嗰条长连接/设备注册可以已经断咗，云端
  日志冇手机切换/会话请求到达，手机就判定离线。唔系等
  批准，唔好叫用户等弹窗。
- 根因证据（嗰次）：egress 代理慢/唔稳，watchdog 18080
  探针多次 error（未到 10 次重启门槛，冇乱杀代理）、daemon
  日志多次 proxy CONNECT 未回就断、遥测持续超时；18080
  约 130 条 ESTABLISHED、全机 168 条 FIN-WAIT-2，慢 egress
  令连接堆积、长连接断咗又冇自己重新注册。
- 修法：证据支持先温和重启 WorkBuddy 客户端一次（唔重启
  桌面/VNC/隧道，唔登出），watchdog 自动用 `workbuddy.sh`
  拉返；重启后验日志有 `signedIn=true`、
  `conversation-sync/devices/online`、`devices/remote-view`
  注册类请求，18080 ESTABLISHED 跌返约 20 条，截图已登录
  无弹窗，watchdog 两轮本地+e2e RFB ok。
- **手机端最终验证未完成，唔好冒充**：重启后要用户杀手机
  app 重开、睇列表有冇一个 htch-runtime 变在线并入到，
  先算完全恢复；如果全部仲离线，攞时间对日志，先再判断
  手机旧会话/设备注册问题，唔好连环乱重启云端。

### 6.9 VNC 密码：唔记得点处理、8 字符上限

- 用户唔记得密码时，**唔好喺聊天文字/语音讲出密码值**
  （会留喺对话记录）；安全表单入嘅值入保险库读唔返，
  冇办法攞嚟改 VNC 密码，唔好俾呢个假选项。实际做法：
  用户自己设定新密码后，用 `vncpasswd -f` 更新
  `~/.vnc/passwd` 同 `pass.txt`（两个都 chmod 600）；
  TigerVNC 每次认证读 PasswordFile，改密码唔使重启桌面。
  `pass.txt` 放 workspace 持久位置，redeploy 后 restore
  由佢重建 passwd，新密码唔会俾 redeploy 洗走。
- **VncAuth 生效头 8 字符**（经典上限，passwd 文件 8 bytes）：
  设定 10 字符密码实测，入全串得、入头 8 位都得；有啲
  VNC app 只认 8 位嗰阵入头 8 位。讲清俾用户知，唔好
  令佢以为打错。
- 改完必须实测三样：新密码全串认证 OK、头 8 位 OK、旧
  密码认证失败（auth result 1）；再经 noVNC 入口 websocket
  认证入到 ServerInit。密码值唔入 skill/README/日志/报告。

### 6.10 保活实测补充（2026-12-17 下午）

- 13:37 VM 真 redeploy，无人值守自动恢复：13:39 桌面、
  WorkBuddy、18080 代理起返，VNC 入口端到端通，其后每分钟
  巡检 ok。即系「唔倾偈就断、要用户喊 Muse」嗰层真
  redeploy 实测过关，唔净系模拟故障。
- 17:03–17:07 egress 慢：watchdog 按新规则等够 10 轮先
  重启代理（唔乱杀），guard 补重启客户端，17:09 WorkBuddy
  自动拉返，巡检恢复 ok。慢 egress 期间 e2e 超时系预期，
  唔好手动杀隧道/代理（6.3/6.5 原则再验证一次）。

## 7. 验证清单（三层分开验，全部过先算完成）

分清三层，唔好用一层嘅成功冒充另一层：
**① 桌面活着**（本地进程+画面）≠ **② 隧道通**（端到端 RFB）
≠ **③ 用户连到**（真人 viewer 入到、见到画面）。

- [ ] ① 本地 RFB 认证：`rfb_test.py 127.0.0.1 5901`（读 pass.txt
      做 VncAuth DES 挑战）回 `RFB-AUTH-OK` + ServerInit 尺寸/名；
      Xtigervnc/XFCE/tunnel/WorkBuddy 进程喺 systemd unit 入面
      （`systemctl is-active muse-vnc-watchdog`、进程 ppid/cgroup
      唔系 cron session）。
- [ ] ① 保活跨周期：同一批桌面进程 PID 跨多个 cron 周期
      （至少跨 2–3 轮 3 分钟 cron）唔死，日志每分钟
      `ok local=[RFB 003.008] e2e=[RFB 003.008]` 或超时后自己
      恢复；如果每 3 分钟 `RESTORE NEEDED xfce=MISSING`，
      即系桌面又生返入 session，未搞掂。
- [ ] ② 端到端：经 proxy CONNECT `<入口机>:<入口端口>` 全认证
      （唔净系 banner，要过 VncAuth + ServerInit），证明
      blacklist 冇锁死用户路径。
- [ ] ① 截图亲眼睇：`DISPLAY=:1 import -window root shot.png`
      再读图——中文桌面、壁纸、dock、Chrome 开到 baidu/google
      冇证书警告、五笔图标、WorkBuddy 主界面。进程活着唔等于
      画面正常。
- [ ] ③ 用户真连到、见到同你截图一样嘅画面，先报完成；用户
      未确认之前只可以讲「服务端已验证，用户路径待确认」。
- [ ] 模拟故障实测自动恢复：杀 tunnel ssh 子进程、杀
      Xtigervnc 模拟 redeploy，watchdog 要自己恢复到端到端通；
      proxy 慢超时嗰阵要见到 `NOT killing ssh`，唔系乱杀。
- [ ] WorkBuddy 代理层：杀 `proxy_fwd`（18080），watchdog
      一轮内拉返（probe 200）、同轮重启客户端一次、日志主服务
      请求 200、截图已登录无弹窗，其后两周期无误杀/无重复
      进程（见 6.5）。呢层过咗只算云端恢复；手机操作到系
      第 ③ 层，要用户手机重新入 htch-runtime 实测确认，
      唔好用云端 200 冒充手机已通。
- [ ] noVNC 层：本地同经入口 HTTP 200、websocket 101 第一帧
      `RFB 003.008`、杀 websockify 后 systemd 自动拉返；
      用户手机浏览器（Tailscale 已连）入到见到桌面先算第 ③
      层过关（见 6.6/6.7）。
- [ ] 手机 WorkBuddy 离线：分清成排旧 htch-runtime 堆积
      离线 vs 最新注册都离线；云端已登录/主服务 200 唔算
      上线，要睇 devices/online 注册请求 + 用户手机列表
      有一个变在线并入到（见 6.8，未确认唔好冒充）。
- [ ] 断线排查顺序：用户设备 Tailscale 有冇连（VNC/noVNC
      先查呢样，见 6.7）-> 本地 5901 -> 本地 RFB 认证 -> systemd unit
      /进程 cgroup -> tunnel.sh/ssh 子进程年龄同状态 -> 端到端
      RFB -> 日志分 timeout 定 fast failure。本地好、e2e 超时
      = proxy/tailnet 慢，等佢自己恢复，唔好手动杀隧道；
      本地都唔通 = redeploy/restore 未完，睇 watchdog.log
      同 restore-apt.log（dpkg lock 等紧唔系死机）。

## 8. 撤销

```sh
# 云端（先停 systemd unit，唔停 cron ensure 会再拉起）
systemctl stop muse-vnc-watchdog
pkill -f tunnel.sh; pkill Xtigervnc; pkill xfce4-session
# noVNC（有装先做）：停 unit、tunnel.sh 删 -R 16080 后重启 tunnel
systemctl stop muse-novnc
# 入口机 (Windows, SSH 入去)
netsh interface portproxy delete v4tov4 listenaddress=<入口机 Tailscale IP> listenport=15901
netsh advfirewall firewall delete rule name=muse-cloud-vnc-15901
netsh interface portproxy delete v4tov4 listenaddress=<入口机 Tailscale IP> listenport=16080
netsh advfirewall firewall delete rule name=muse-cloud-novnc-16080
# 删 cron vnc-tunnel-watchdog、健康探针 hook、~/init.sh 入面 ensure 嗰行
```

## 9. 安全红线

- VNC 密码、代理凭证、token、cookie、密钥：唔入 skill/memory/
  README/日志/报告；密码只存 `pass.txt`（chmod 600），代理凭证
  只喺 runtime env 同 `/run` tmpfs file（chmod 600）读。
- VNC 只绑 127.0.0.1；入口 portproxy 只绑 Tailscale IP +
  防火墙限 `100.64.0.0/10`；永不绑公网。`-UseBlacklist=0`
  只可以同 localhost bind + VncAuth 一齐用。
- **保活唔准用呢啲方法（2026-12-17 用户已知悉、Muse 已拒绝，
  唔好再提议或偷偷开）**：① 唔装 muse-guardian（代码未过安全
  检查，含自动放行审批卡、明文存密码/cookie 等功能）；② 唔开
  任何「自动批准/自动放行」审批卡嘅工具，嗰样等于拆咗安全门；
  ③ 唔将 muse.ai 登录 cookie 交俾任何第三方续命服务，cookie
  等于账号锁匙；④ 唔装 muse-console/tcp-relay（网页控制台
  解决唔到 VM/session 问题，仲多攻击面，现方案已覆盖）。
  保活只用自己嘅 systemd + watchdog + 探针 + cron 兜底。
- 唔好经用户正用紧嘅本地 PC 做打字中转去入口机；直连，或者
  讲明要佢先将边个窗口带到前台。远程 GUI 打字前截图确认前台
  机器/账号，一次一部机。
- 账号登录（Google/WorkBuddy 等）用户自己入；装软件前若系统
  风险检查要求确认，讲清来源+校验值等用户亲口确认（用户已俾
  呢台云桌面默认安装完整权限，2026-12-16，但新机/新账号唔好
  默认套用）。
