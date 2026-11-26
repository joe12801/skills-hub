---
name: workbuddy-linux-headless
display_name: "无桌面 Linux 服务器装 WorkBuddy（远程桌面）"
description: 在没有桌面环境的 Linux 服务器（headless VPS、ARM 小主机、NAS）上安装 WorkBuddy 桌面版，并用 Xvfb + x11vnc 提供可远程操作的图形界面。当用户说「给这台服务器装 WorkBuddy」「装 workbuddy-linux」「服务器上跑 WorkBuddy」「无桌面的机器要图形界面」，或 WorkBuddy 报 Missing X server、窗口全黑、GPU process isn't usable、Xvfb 段错误时使用。
---

# 无桌面 Linux 服务器装 WorkBuddy

把 WorkBuddy 桌面版装到没有 X 的服务器上，并给一个能远程点的界面。
本体来自 [ziyue67/workbuddy-linux](https://github.com/ziyue67/workbuddy-linux)：脚本从腾讯官方 CDN 拉真实 deb/rpm（不托管二进制，x64/arm64 都有）。

## 何时使用

- 目标机是 Linux 服务器 / VPS / NAS，**`/usr/share/xsessions` 为空**（没有桌面）；
- 要在这种机器上装 WorkBuddy，并且**看得见界面**（登录、聊天，不是只要 CLI）；
- 已经在装、但卡在 `Missing X server or $DISPLAY`、黑屏、秒退。

## 不适用

- **机器本身有桌面**（GNOME/KDE/XFCE）：不需要 Xvfb 那一套，直接跑上游 `install.sh`，deb/rpm 会自动识别；
- **只想要命令行能力**：WorkBuddy 是 Electron 桌面应用，没有 headless 模式，纯 CLI 用不了；
- **要 Windows 远程桌面那种体验**：走 xrdp + XFCE，与本技能不同；
- **内存低于 2G 的机器**：Xvfb + VNC 常驻开销不小（应用本体 1.5G 磁盘），不建议。

## 铁律（每条都是实测踩出来的）

1. **Xvfb 必须 `-extension GLX`**。不改的话，普通用户跑 Xvfb 立刻段错误：日志里是 `failed to open /dev/dri/card0` 紧跟 `Segmentation fault at address 0x8`——glamor 去抢 DRI 设备，非 root 没权限。禁用 GLX 后 Chromium 会自动用 SwiftShader 软渲染，够用。
2. **WorkBuddy 必须 `--no-sandbox --disable-gpu-sandbox`**。不加就是「窗口存在但全黑、进程秒退」，日志里 `GPU process launch failed: error_code=1002` 连刷 9 次后 `FATAL: GPU process isn't usable. Goodbye.`。注意 `chrome-sandbox` 已是 setuid root，问题不在它，在受限的用户命名空间。
3. **验收看截屏颜色数，不看 `systemctl is-active`**。服务 active 只说明进程在。`import -window root x.png` 后 `identify -format %k`：`2` = 纯色黑屏（没渲染），几百以上 = 正常（登录页约 2380 色、68KB；全黑 PNG 只有 329B）。
4. **必须轮询等渲染，不要固定 sleep 就判定失败**。低配 NAS 上 WorkBuddy 首启要 60~90 秒，30 秒时看是纯色属于正常过程，早判会误报。
5. **`-screen 0` 必须带色深**：写 `1600x900` 会报 `Fatal server error: Invalid screen configuration`，要 `1600x900x24`。
6. **清 X 锁要用 root 权限的 `ExecStartPre=+`**。上次崩溃会留下 root 属主的 `/tmp/.X99-lock` 和 `/tmp/.X11-unix/X99`，普通用户删不掉，Xvfb 就一直起不来。
7. **`pkill -f "Xvfb :99"` 会自杀**：执行它的那个 shell 命令行里也含这串，于是把自己杀了（systemd 报 `fatal signal was delivered to the control process`）。用 `pkill -x Xvfb`，`pgrep -f` 则写成 `pgrep -f "[d]eploy.sh"`。
8. **`ss -lnt | grep -q` 在 `set -o pipefail` 下会假失败**：grep 命中即退出，ss 吃 SIGPIPE，管道返回非 0。改用 `grep -c` 或 `|| true`。
9. **VNC 只绑 `127.0.0.1`，靠 SSH 隧道进**。别为了省事开放公网：会被扫，而且 VNC 密码只有 8 位。
10. **VNC 密码只取前 8 位**，超长部分静默忽略，给用户交代密码时要说明。
11. **用户 home 可能不存在**（NAS 建用户不建目录），会导致应用写配置失败，先 `install -d -o <user> -g <grp>` 建好。

## 脚本

| 文件 | 作用 |
|---|---|
| `scripts/install-workbuddy-headless.sh` | 目标机上以 root 执行：装依赖 → 装 WorkBuddy → 配 Xvfb/openbox/x11vnc → 装 systemd 服务 → 轮询截屏验收 |
| `scripts/remote.py` | 本机执行：密码 SSH 远程跑命令 / 传文件 / 后台跑脚本并轮询日志（免 sshpass，内置 keepalive） |
| `references/troubleshooting.md` | 10 类症状对照表与诊断命令 |

```bash
# 目标机直接跑
bash install-workbuddy-headless.sh --desktop-user joe1280 --vnc-pass ab870361 --geometry 1600x900
# 只重建远程桌面、不重装 WorkBuddy
bash install-workbuddy-headless.sh --desktop-user joe1280 --skip-install
```

脚本幂等：已装 workbuddy 会跳过本体安装。

## 执行流程

### 第 0 步 探测

```bash
uname -m                                              # aarch64 / x86_64
[ -e /usr/share/xsessions ] && echo 有桌面 || echo 无桌面
command -v apt-get || command -v dnf
```

无桌面 + apt 系走完整流程。rpm 系先 `bash install.sh` 装本体，再把脚本里 `apt-get install` 换成
`dnf install xorg-x11-server-Xvfb x11vnc openbox xterm xdotool xdpyinfo dbus-x11 ImageMagick`。

SSH 非 22 端口时先扫（NAS 常见 2222）：
`for p in 22 2222 2022 22022; do timeout 3 bash -c "echo > /dev/tcp/<ip>/$p" 2>/dev/null && echo OPEN $p; done`

### 第 1 步 建立通道

```bash
export MSYS2_ARG_CONV_EXCL='*'    # Windows/Git Bash 必设，否则 /tmp 会被改写成 C:/...
python scripts/remote.py run <ip>[:port] <user> <pass> "uname -a" --sudo
```

长任务**不要**靠 `| tail` 等回显（输出被管道缓冲，跨境链路中途断掉，看起来像失败），改用：

```bash
python scripts/remote.py deploy <ip>[:port] <user> <pass> <本地脚本> /tmp/wbd/install.log
python scripts/remote.py log    <ip>[:port] <user> <pass> /tmp/wbd/install.log
```

### 第 2 步 安装

```bash
python scripts/remote.py push <ip> <user> <pass> scripts/install-workbuddy-headless.sh /tmp/install.sh
python scripts/remote.py run  <ip> <user> <pass> \
  "bash /tmp/install.sh --desktop-user <用户> --vnc-pass <8位> --geometry 1600x900" --sudo
```

多台机器就对每个 host 重复第 1、2 步，可并行。

### 第 3 步 验收

脚本已内置轮询（最多 120 秒）。手动复核：

```bash
sudo -u <user> env DISPLAY=:99 import -window root /tmp/s.png
identify -format "colors=%k size=%b\n" /tmp/s.png      # 期望 >2，约 2380 / 68KB
```

拿到图就 `remote.py pull` 回本地看一眼，确认是登录页而不是白屏/报错页。

### 第 4 步 交付

三项缺一不可：

1. 隧道：`ssh -p <SSH端口> -L 5900:127.0.0.1:5900 <user>@<ip>`（同时连多台就错开本地端口，第二台用 `-L 5901:...`）；
2. VNC 客户端连 `127.0.0.1:5900`；
3. VNC 密码（前 8 位）。

服务管理：`sudo systemctl status|restart workbuddy-vnc`；应用日志 `~/.vnc/workbuddy.log`。

## 参考

- 症状 → 原因 → 修法全表：[references/troubleshooting.md](references/troubleshooting.md)
- 生成的 systemd 单元与启动脚本见安装脚本第 4、5 节；改参数请重跑脚本，不要手改 `/usr/local/bin/workbuddy-vnc.sh`
