# skills-hub

把真实跑通过的工作流固化成 AI 能直接执行的技能。**19 个技能，装上就能用，不用先读代码。**

新人只要走完下面四步，五分钟内就能让技能跑起来：**装 → 认 → 挑 → 开**。

```
本仓库 19 个技能
├── 账号与资源    sspanel-purchase · lovebits-netdisk
├── 小智音乐服务  meowmusic-deploy · meowmusic-ops · meowmusic-firmware · meowmusic-playback-triage
├── 基础设施      windows-remote-ops · fnos-nas-docker · service-autostart · cert-renew-cronfix · workbuddy-linux-headless
├── 流水线与接口  gha-selfhosted-fleet · gha-docker-deploy · web-api-error-contract
├── 工程与发布    github-opensource-launch · youtube-warp-unblock · container-registry-publish · fnos-fpk-release
└── 网络与节点    oci-node-autoswap
```

---

## 一、先搞清楚它是什么

一个「技能（skill）」就是一个自包含目录：

```
skills/<技能名>/
├── SKILL.md        # 什么时候触发 + 怎么做（AI 读的就是这个）
├── scripts/        # 可直接执行的脚本，不用手写命令
└── references/     # 接口细节、踩坑记录、故障案例库
```

装到技能目录后，AI 会根据你说的话自动判断该不该加载它——**你不需要记命令，说出你的意图就行**。但每个技能也都能脱离 AI 单独用，`scripts/` 里的脚本都是普通 shell / Python / PowerShell。

十九个技能的 `SKILL.md` 都遵守同一条底线：**开头写「何时使用 / 不适用」，正文列「铁律」，每条铁律后面跟着一次真实踩过的坑。** 所以照着做，等于跳过了我们踩过的所有弯路。

---

## 二、上手四步

### 步骤 0 · 检查环境

```bash
git --version          # 必需
bash --version         # 必需（Windows 用 Git Bash，不要用 cmd）
python3 -V             # 部分技能需要：sspanel / lovebits / meowmusic-ops
docker -v              # 部分技能需要：meowmusic / fnos / gha

pip install requests          # sspanel-purchase、lovebits-netdisk
pip install paramiko          # meowmusic-ops（密码 SSH）
```

不需要全装。**按你要用的技能装依赖**，对照第五节每个技能的「依赖」一行。

### 步骤 1 · 拿到仓库

```bash
# 有访问权限
git clone https://github.com/joe12801/skills-hub && cd skills-hub

# 私有仓库要带令牌
git clone https://<你的用户名>:<PAT>@github.com/joe12801/skills-hub
```

### 步骤 2 · 安装

```bash
# WorkBuddy（推荐，绝大多数人在用这个）
CODEBUDDY_SKILLS_DIR=~/.workbuddy/skills ./scripts/install.sh

# CodeBuddy
./scripts/install.sh

# 只装一个
CODEBUDDY_SKILLS_DIR=~/.workbuddy/skills ./scripts/install.sh windows-remote-ops

# 开发模式：软链安装，改源码立即生效
CODEBUDDY_SKILLS_DIR=~/.workbuddy/skills ./scripts/install.sh --link

# 覆盖同名旧版
CODEBUDDY_SKILLS_DIR=~/.workbuddy/skills ./scripts/install.sh --force
```

不想用脚本也行：把 `skills/<技能名>/` 整个目录**复制**到 `~/.workbuddy/skills/`（WorkBuddy）或 `~/.codebuddy/skills/`（CodeBuddy）下，完全等价。

### 步骤 3 · 确认装上了

```bash
./scripts/install.sh --list                       # 仓库里有哪些技能
ls ~/.workbuddy/skills/                           # 已装了哪些
head -3 ~/.workbuddy/skills/windows-remote-ops/SKILL.md   # 能看到 name/description 就对了
```

**装完要重启一次会话**，技能才会出现在可用列表里。这一步最容易忘，装完没反应先检查它。

### 步骤 4 · 第一次调用

不用背命令，直接说场景。例如：

| 你说 | 会发生什么 |
|---|---|
| 「帮我把这台 Windows 开远程桌面」 | 加载 `windows-remote-ops`，先做基线探测，再给你带 `-Apply` 的执行方案 |
| 「飞牛上 docker 起不来」 | 加载 `fnos-nas-docker`，跑体检脚本定位是服务层还是 dockermgr 层 |
| 「音箱一卡一卡的」 | 加载 `meowmusic-playback-triage`，先取证，不动代码 |
| 「CI 一直卡在 pending」 | 加载 `gha-docker-deploy`，先查是不是并发组被 queued job 占死了 |

**新人建议第一站选 `windows-remote-ops` 或 `fnos-nas-docker`**：这两个技能见效最快、不需要已有服务、跑完能立刻看到结果。

---

## 三、十九个技能全景

| 技能 | 版本 | 一句话 | 依赖 | 入口 |
|---|---|---|---|---|
| [sspanel-purchase](skills/sspanel-purchase/SKILL.md) | 1.2.0 | 机场面板：邮箱不存在自动注册（默认密码 12345678）、登录、查余额、扫码充值、买套餐、返回订阅地址 | `python3` `requests` | `panel.py` |
| [lovebits-netdisk](skills/lovebits-netdisk/SKILL.md) | 1.0.0 | 资源站搜片 → 转存百度网盘 → 清洗文件名 → 发短链 | `python3` `requests` + 网盘连接器 | `lb.py` |
| [meowmusic-deploy](skills/meowmusic-deploy/SKILL.md) | 1.0.0 | 把音乐服务部署到任意 Docker 主机，装完自动四项校验 | `docker` `curl` | `deploy-verify.sh` |
| [meowmusic-ops](skills/meowmusic-ops/SKILL.md) | 1.1.0 | 已跑实例的日常运维：巡检、更新镜像、跨机传镜像、迁数据 | `python3` `paramiko` `docker` | `rsh.py` |
| [meowmusic-firmware](skills/meowmusic-firmware/SKILL.md) | 1.0.0 | 改音箱服务器地址、编译 ESP32-S3、自动探口烧录 | `PowerShell` `ESP-IDF` `esptool` | `flash.ps1` |
| [meowmusic-playback-triage](skills/meowmusic-playback-triage/SKILL.md) | 1.1.0 | 播放故障取证：9 步证据链 + 9 个真实案例 | `docker` `curl` `ffprobe` | `triage.sh` |
| [windows-remote-ops](skills/windows-remote-ops/SKILL.md) | 1.0.0 | 开通 RDP + SSH 免密，备份还原防火墙与服务配置 | `PowerShell` `OpenSSH` | `enable-remote.ps1` |
| [fnos-nas-docker](skills/fnos-nas-docker/SKILL.md) | 1.0.0 | 飞牛 fnOS 上把 Docker 跑起来、拉得动镜像 | `docker` `bash` | `fnos-docker-doctor.sh` |
| [gha-selfhosted-fleet](skills/gha-selfhosted-fleet/SKILL.md) | 1.0.0 | 多台主机接进 Actions：runner 常驻 + 矩阵一次推多机 | `gh` `docker` | `install-runner.sh` |
| [gha-docker-deploy](skills/gha-docker-deploy/SKILL.md) | 1.0.0 | 单个项目的构建 → 部署流水线：多架构推多仓库、四级文件兜底 | `GitHub Actions` `docker` | `templates/deploy-selfhosted.yml` |
| [web-api-error-contract](skills/web-api-error-contract/SKILL.md) | 1.0.0 | 修「只报网络错误 / Unexpected token」这类错误契约问题 | 任意前后端 | `audit.sh` |
| [github-opensource-launch](skills/github-opensource-launch/SKILL.md) | 1.0.0 | 本地项目脱敏开源推 GitHub：敏感扫描、忽略加固、公开仓库、token 不落盘 | `bash` `git` `curl` | `audit-secrets.sh` |
| [youtube-warp-unblock](skills/youtube-warp-unblock/SKILL.md) | 1.0.0 | yt-dlp 被风控的诊断：WARP 换出口、cookie 是否必须、绝不删浏览器 cookie | `yt-dlp` `WARP` `Node.js` | `warp-doctor.sh` |
| [service-autostart](skills/service-autostart/SKILL.md) | 1.0.0 | 常驻程序开机自启：nssm / systemd、崩溃重启、PATH 补全、日志轮转 | `nssm` 或 `systemd` | `install-service.ps1` |
| [container-registry-publish](skills/container-registry-publish/SKILL.md) | 1.0.0 | 双架构镜像推 GHCR / Docker Hub / 阿里云 ACR，digest 对齐 | `docker` `buildx` `Actions` | `templates/build-push.yml` |
| [fnos-fpk-release](skills/fnos-fpk-release/SKILL.md) | 1.0.0 | 飞牛 FPK 打包发布：三架构、checksum、端口冲突重打包、安装验证 | `bash` `tar` `gh` | `check-fpk.sh` |
| [oci-node-autoswap](skills/oci-node-autoswap/SKILL.md) | 1.0.0 | 节点被国内封锁自动换 IP/端口：端口优先递增、用尽才换 IP、新 IP 国内验证、CF DNS + 面板库同步 | `python3` `paramiko` `pymysql` `oci` | `node_auto_swap.py` |
| [cert-renew-cronfix](skills/cert-renew-cronfix/SKILL.md) | 1.0.0 | 批量修复 acme.sh 证书续期失效：cron HOME 为空根因、SSH 批量诊断续期验证 | `python3` `paramiko` | `batch_fix.py` |
| [workbuddy-linux-headless](skills/workbuddy-linux-headless/SKILL.md) | 1.0.0 | 无桌面服务器装 WorkBuddy：Xvfb + x11vnc 远程桌面、systemd 常驻、截屏验收 | `python3` `paramiko` `Xvfb` `x11vnc` | `install-workbuddy-headless.sh` |

机器可读索引在 [skills.json](skills.json)（含全部触发词），脚本要按名称检索技能时读它。

---

## 四、按场景挑技能

**先看这张表，别硬套。** 每个技能都写了「不适用」的情况，走错门会白忙一场。

| 我想…… | 用这个 | 不要用 |
|---|---|---|
| 远程操控一台 Windows | `windows-remote-ops` | ~~meowmusic-ops~~（那是 Linux/NAS） |
| 飞牛 NAS 上装容器 / docker 起不来 / 拉镜像超时 | `fnos-nas-docker` | ~~meowmusic-deploy~~（它假设 Docker 已就绪） |
| 新机器从零装一套音乐服务 | `meowmusic-deploy` | ~~meowmusic-ops~~（那是对已有实例） |
| 给在跑的音乐服务更新镜像 / 看状态 | `meowmusic-ops` | — |
| 换音乐服务器地址，要重刷音箱 | `meowmusic-firmware` | ~~meowmusic-ops~~ |
| 音箱不出声 / 卡 / 歌单一首不播 | `meowmusic-playback-triage` | ~~meowmusic-firmware~~（先确认是服务端问题） |
| 给**一个项目**配 CI：push 完出镜像并部署 | `gha-docker-deploy` | ~~gha-selfhosted-fleet~~（那管的是机器） |
| 把**多台机器**变成部署目标 / runner 掉线 / job 卡 queued | `gha-selfhosted-fleet` | ~~gha-docker-deploy~~（那管的是流水线） |
| 前端只弹「网络错误」，控制台 `Unexpected token` | `web-api-error-contract` | —（不是网络问题，别去查 DNS） |
| 机场面板充值 / 买套餐 / 拿订阅 | `sspanel-purchase` | — |
| 资源站找片并转存到自己网盘 | `lovebits-netdisk` | — |
| 把跑通的项目开源推 GitHub / 仓库 404 / 清掉文档里的真实域名 | `github-opensource-launch` | —（不是配 CI，是发布前脱敏） |
| yt-dlp 报 bot 校验 / 云主机 IP 被拉黑 / 要不要 cookie | `youtube-warp-unblock` | ~~windows-remote-ops~~（那是远程通道） |
| 关掉终端就掉线 / 要开机自启 / SYSTEM 找不到 ffmpeg | `service-autostart` | ~~gha-docker-deploy~~（那管流水线） |
| 镜像同时推 GHCR / Docker Hub / 阿里云 ACR、ACR 登录或 provenance 报错 | `container-registry-publish` | ~~gha-docker-deploy~~（那管 workflow 编排与部署） |
| 打 ARM64/AMD64 的 FPK、推 Release、装到飞牛 | `fnos-fpk-release` | ~~fnos-nas-docker~~（那管 Docker 本身起不来） |
| 节点在国内访问不了、要自动换 IP/端口 | `oci-node-autoswap` | ~~youtube-warp-unblock~~（那是客户端出口被风控，不是节点被封） |
| 证书过期、写了 crontab 续期却没生效 | `cert-renew-cronfix` | —（先用只读脚本诊断 cron HOME，别直接改脚本） |
| 给无桌面的 Linux 服务器装 WorkBuddy / 要图形界面 | `workbuddy-linux-headless` | ~~service-autostart~~（那管进程自启，不管有没有 X） |

两个 GitHub Actions 技能最容易选错，记一句：**`gha-selfhosted-fleet` 管「机器进得来」，`gha-docker-deploy` 管「流水线跑得通」**。两台以上机器 + 一次推多台，是前者；单项目构建推镜像再部署一台，是后者。

**小智音乐这四个是同一套系统的四个阶段**：部署 → 运维 → 固件 → 排障。按你当前所处的阶段选一个，别拿排障技能去改部署。判断不了就先跑排障技能的第 0 步（三个问题，30 秒缩小范围）。

**发布类三个别混**：`github-opensource-launch` 管「代码仓库怎么干净地公开」，`container-registry-publish` 管「镜像怎么进各个 registry」，`gha-docker-deploy` 管「workflow 怎么编排、部署机怎么兜底」。三件事常常连着做，但各自解决的是不同环节。`fnos-fpk-release` 与 `fnos-nas-docker` 的分工同理：前者打包安装扩展，后者修 Docker 本身。

---

## 五、逐个开：最短可用路径

下面每个技能都只用 `$SKILLS` 一个变量，先执行一次：

```bash
SKILLS=~/.workbuddy/skills        # CodeBuddy 用户改成 ~/.codebuddy/skills
```

### 1. windows-remote-ops — 给一台 Windows 开远程

```powershell
# 目标机，管理员 PowerShell。先不带 -Apply 预览，确认无误再加 -Apply 执行
powershell -ExecutionPolicy Bypass -File $SKILLS\windows-remote-ops\scripts\enable-remote.ps1 `
  -EnableRdp -EnableSsh -PublicKey "ssh-ed25519 AAAA..." -Apply

# 改动前先备份（防火墙 .wfw + sshd_config + RDP 注册表 + 自动生成 RESTORE.md）
powershell -ExecutionPolicy Bypass -File $SKILLS\windows-remote-ops\scripts\backup-firewall.ps1
```

```bash
# 本机：生成双击即用的 .rdp（CRLF 行尾，已验证）
sh $SKILLS/windows-remote-ops/scripts/make-rdp.sh 100.106.18.71 Administrator ~/Desktop/win.rdp
```

**必须知道的坑**：Administrator 的公钥**不在** `C:\Users\Administrator\.ssh\`。`Match Group administrators` 把它指到了 `C:\ProgramData\ssh\administrators_authorized_keys`，且 ACL 只允许 Administrators + SYSTEM，否则 sshd 静默忽略，症状是永远 `Permission denied (publickey)`。**空密码账户会同时拒绝 RDP 和 SSH，而报错完全不提密码**——先设密码。

细节见 [references/pitfalls.md](skills/windows-remote-ops/references/pitfalls.md)。

### 2. fnos-nas-docker — 飞牛上把 Docker 跑起来

```bash
sudo sh $SKILLS/fnos-nas-docker/scripts/fnos-docker-doctor.sh    # 一次输出 10 项体检结果
```

**必须知道的坑**：
- 别手改 `/etc/docker/daemon.json`，它由 `dockermgr` 托管，改了会被覆盖。
- 看到 `dockermgr.conf load failed` + `/var/lib/docker` 不存在 → **不是配置错，是 Docker 从没被启用过**，去飞牛「应用中心 → Docker」点启用，别手工补目录。
- `echo "$PASS" | sudo -S tee <<EOF` 会把配置写成 **0 字节文件**且不报错，heredoc 被前一个管道吃掉了。

细节见 [references/pitfalls.md](skills/fnos-nas-docker/references/pitfalls.md)。

### 3. gha-selfhosted-fleet — 多台机器自动部署

```bash
# 1) 取注册令牌（1 小时有效，用完即废）
TOKEN=$(gh api -X POST repos/owner/repo/actions/runners/registration-token --jq .token)

# 2) 装到目标机，注册成 systemd 服务
sudo sh $SKILLS/gha-selfhosted-fleet/scripts/install-runner.sh \
  --repo owner/repo --token "$TOKEN" --labels ARM64,nas --user joe1280 --dir /vol1/runner

# 3) 每次推送前看一眼，别让离线 runner 把 job 挂死
sh $SKILLS/gha-selfhosted-fleet/scripts/fleet-status.sh owner/repo
```

**必须知道的坑**：
- **离线 runner 会让 job 永久 `queued`**，而排队不受 `timeout-minutes` 约束，只能手动 cancel。
- **job 级 `if` 不能引用 `matrix.*`**（报 `Unrecognized named-value`）。要排除一台机器，把它从矩阵里删掉。
- runner 安装包**别续传**，断点续传会混段导致 `gzip: unexpected end of file`，删掉整包走代理重下。

矩阵写法见 [references/workflow-matrix.md](skills/gha-selfhosted-fleet/references/workflow-matrix.md)。

### 4. gha-docker-deploy — 给项目配构建 → 部署流水线

```bash
# 体检现有 workflow：YAML 能否解析 + 触发条件 + 关键防护项
sh $SKILLS/gha-docker-deploy/scripts/check-workflows.sh .github/workflows

# 两个模板直接抄进 .github/workflows/，改几处 env 即可
#   scripts/templates/build-push.yml          多架构 + 三 registry
#   scripts/templates/deploy-selfhosted.yml   四级兜底 + 多源回退 + 健康检查
```

**必须知道的坑**：
- **构建和部署必须是两个 workflow、两个并发组**。部署 job 卡在离线 runner 上会永远 `queued`，把并发组占死，之后每次 push 都是 `pending` 且 jobs 为空；`cancel-in-progress` 取消不掉 queued 的 job。
- **runner 能收到 job ≠ 部署机能访问 github.com**。前者走 `api.github.com`，后者走 `github.com:443`，经常只坏一个。所以依赖文件要四级兜底：checkout → Contents API → 本地缓存 → 部署目录存量。
- **checkout 要掐超时**。单次连接超时就是 134 秒、还会重试 3 次，不设 `timeout-minutes: 2` 就干等 7 分钟。

完整踩坑见 [references/pitfalls.md](skills/gha-docker-deploy/references/pitfalls.md)。

### 5. meowmusic-deploy — 从零部署音乐服务

```bash
# 目标机上：建目录，devices.json 必须先建成「文件」
mkdir -p /opt/meowmusic && cd /opt/meowmusic
mkdir -p data/files data/cache
[ -f data/devices.json ] || echo '{"devices":{}}' > data/devices.json

curl -O https://raw.githubusercontent.com/joe12801/MeowMusicServer-multisource/main/deploy/docker-compose.yml
curl -o .env https://raw.githubusercontent.com/joe12801/MeowMusicServer-multisource/main/deploy/.env.example
docker compose pull && docker compose up -d

sh $SKILLS/meowmusic-deploy/scripts/deploy-verify.sh meow-music 2233   # 四项全过才算完
```

**必须知道的坑**：
- `devices.json` 路径不存在时，Docker 会把挂载点建成**同名目录**，绑定表永远写不进去，音箱一直「未绑定」。
- `PLAYLIST_SONGS_MAX` 别超 150，198 首会让 ESP32 内存不足，表现为「歌单拉到了但零音频请求」。
- 拉不动 `docker.io` 是常态，按 Hub → GHCR → 阿里云 ACR → 离线 `save/load` 四级回退。

完整流程见 [SKILL.md](skills/meowmusic-deploy/SKILL.md)。

### 6. meowmusic-ops — 运维已跑的实例

```bash
# 巡检快照
python3 $SKILLS/meowmusic-ops/scripts/rsh.py probe 192.168.2.221 --port 2222 --user joe1280 -p "$PASS"

# 任意命令 / 上传 / 下载
python3 $SKILLS/meowmusic-ops/scripts/rsh.py exec <host> --port 2222 --user joe1280 -p "$PASS" -- 'docker ps'
python3 $SKILLS/meowmusic-ops/scripts/rsh.py put  <host> ./img.tar.gz /vol1/tmp/img.tar.gz -p "$PASS"
```

**必须知道的坑**：部署目录**没有统一约定**，猜错就会在空目录里 `up -d` 起一个全新实例、连到空数据卷。动手前先确认 compose 路径、数据路径、当前镜像。**多实例并存时先认机器**——对着没人播的空实例调优是最常见的白忙一场。密码走 `-p` 或 `MEOW_SSH_PASS`，不落盘。

### 7. meowmusic-firmware — 改地址并重刷音箱

```powershell
powershell -File $SKILLS\meowmusic-firmware\scripts\flash.ps1 -Mode ports     # 先看串口
powershell -File $SKILLS\meowmusic-firmware\scripts\flash.ps1 -Mode build -ServerUrl "http://192.168.2.221:2233"
powershell -File $SKILLS\meowmusic-firmware\scripts\flash.ps1 -Mode app       # 只刷 app，保留 WiFi 与绑定
powershell -File $SKILLS\meowmusic-firmware\scripts\flash.ps1 -Mode full      # 整包救砖
```

**必须知道的坑**：服务器地址只有一个单点 —— `main/server_config.h` 的 `MUSIC_SERVER_URL`，所有接口由它拼接，**不要逐个改 URL**。改完先 grep 一遍有没有别处硬编码旧地址。`-Mode app` 保留 NVS，装好的 WiFi 和绑定不会丢。

### 8. meowmusic-playback-triage — 播放出问题先取证

```bash
sh $SKILLS/meowmusic-playback-triage/scripts/triage.sh meow-music 2233 192.168.2.226

# 判断「每首都要等十几秒」是不是冷启动转码：同一个 URL 连测两次
sh $SKILLS/meowmusic-playback-triage/scripts/ttfb-compare.sh 谁明浪子心 王杰
```

**必须遵守**：**先取证，别先改代码。** 三个问题 30 秒缩小范围——单曲能播吗？是「从来没有声音」还是「有声音但断续」？是「每首都先干等十几秒」还是「播到一半断续」？前两种和后两种的根因完全不同。

**最有用的一招**：同一个 `/stream_live` URL 连测两次，第一次 `21.4s`（Cache miss，整首转码）、第二次 `0.107s`（命中缓存）——200 倍差距直接说明是冷启动转码，跟网络无关。

9 个真实案例见 [references/known-issues.md](skills/meowmusic-playback-triage/references/known-issues.md)。

### 9. sspanel-purchase — 面板充值与买套餐

```bash
cd $SKILLS/sspanel-purchase/scripts

python3 panel.py login --email you@example.com --password '******'
python3 panel.py login --email new@example.com  # 邮箱不存在会自动注册（密码 12345678）
python3 panel.py info                      # 余额 / 等级 / 到期
python3 panel.py plans                     # 套餐 id、价格、流量、周期
python3 panel.py recharge --amount 20 --type weixin --qr ./qr.png
python3 panel.py wait  --order 2026... --timeout 120
python3 panel.py buy   --shop 1
python3 panel.py sub   --protocol trojan   # 拿 Trojan 订阅地址
```

**自动注册**：`login` 先试登录，接口回「邮箱不存在」就自动建号再登录，密码统一 `12345678`（`--no-register` 可关）。站点无邮箱验证、无图形验证码，注册即生效；也因此**注册后不要再登一次**，会 302 回 HTML。

**必须知道的坑**：面板前端（Vue + jQuery）会间歇卡死、点了不跳转，但**接口一直可用**，所以全程走 HTTP 不点按钮。**二维码只有 5 分钟有效期**，过期就重新下单；**到账以面板余额为准**，网关的 `checkOrder` 会滞后。金额和套餐必须先跟人确认，二维码必须本人扫。

接口清单见 [references/api.md](skills/sspanel-purchase/references/api.md)。

### 10. lovebits-netdisk — 资源站搜片转存网盘

```bash
cp $SKILLS/lovebits-netdisk/config.example.json $SKILLS/lovebits-netdisk/config.json
# 填站点账号密码（config.json 已被 .gitignore 排除，不要提交）

cd $SKILLS/lovebits-netdisk/scripts
python3 lb.py login                 # 验证登录
python3 lb.py search 潜伏6          # 打印网盘链接 + 提取码
python3 lb.py search 英雄 --json    # 机器可读，便于逐条比对
```

后续「转存 → 改名 → 分享」由 AI 走百度网盘连接器完成。

**必须知道的坑**：**搜索必须用移动端 UA**，桌面 UA 对任何关键词都返回空数组，极易误判成「站点没数据」（`lb.py` 已内置 iPhone UA）。**转存是异步的**，拿到 `task_id` 只能说「已提交」，必须 `taskquery` 到 `status=success`。**分享只给 `/s/1...?pwd=` 短链**，`netdisk/share?surl=` 在手机微信里点不动。

接口与错误码见 [references/api.md](skills/lovebits-netdisk/references/api.md)。

### 11. web-api-error-contract — 让失败原因显示出来

```bash
# 扫全仓：服务端纯文本错误 + 前端裸 res.json()
sh $SKILLS/web-api-error-contract/scripts/audit.sh .
```

**必须知道的坑**：看到 `Unexpected token 'e', "email alre"... is not valid JSON` 这种报错，**不是网络问题**——服务端返回了纯文本「email already exists」，前端拿它当 JSON 解析。修法三条：服务端**所有**错误（含参数校验、鉴权、限流、panic 兜底）都返 JSON；客户端别裸 `res.json()`，先 `text()` 再 `try JSON.parse`；返回给用户的是中文人话，打到日志的是原文。

审计清单见 [references/checklist.md](skills/web-api-error-contract/references/checklist.md)。

### 12. github-opensource-launch — 把项目干净地公开

```bash
sh $SKILLS/github-opensource-launch/scripts/audit-secrets.sh .   # 先扫描，再 git init
GH_TOKEN=<PAT> sh $SKILLS/github-opensource-launch/scripts/publish-repo.sh <owner> <repo> .
```

**必须知道的坑**：`gh repo create -f private=false` 会把 `false` 当**字符串**传，仓库变私有、外部访问 404，要用 `-F private=false` 或 REST API 的 JSON 布尔。`data/cookies.before-reimport.bak` 这类备份最容易漏出 `.gitignore`，用「目录默认全忽略 + 白名单放行」。LICENSE 末尾加合规声明会让 GitHub 识别成 `NOASSERTION`，补充内容拆到 `NOTICE.md`。token 只走 `http.extraHeader`，不写 `.git/config`。

细节见 [references/pitfalls.md](skills/github-opensource-launch/references/pitfalls.md)。

### 13. youtube-warp-unblock — yt-dlp 被风控先诊断

```bash
sh $SKILLS/youtube-warp-unblock/scripts/warp-doctor.sh 40000
sudo sh $SKILLS/youtube-warp-unblock/scripts/setup-warp-linux.sh
python3 $SKILLS/youtube-warp-unblock/scripts/cookie-editor-to-netscape.py \
  --input exported.json --out data/cookies.txt --verify
```

**必须知道的坑**：环境里注入的 `HTTP_PROXY` 出口往往仍是同一个云厂商 IP，**走了代理等于没换**，要用 WARP 官方客户端的 SOCKS5。**绝不删浏览器 cookie、绝不用 `--cookies-from-browser`**（Chrome v20 App-Bound Encryption 会让账号被退出），只用 Cookie-Editor 从运行中的浏览器导出。先拿公开视频做无 cookie 解析，多数场景**根本不需要 cookie**。

细节见 [references/pitfalls.md](skills/youtube-warp-unblock/references/pitfalls.md)。

### 14. service-autostart — 关掉终端不掉线

```bash
# Linux
sudo sh $SKILLS/service-autostart/scripts/install-service.sh myapi \
  /opt/myapi /opt/myapi/.venv/bin/python run.py
```

```powershell
# Windows（管理员）
powershell -ExecutionPolicy Bypass -File $SKILLS\service-autostart\scripts\install-service.ps1 `
  -ServiceName MyApi -AppDir "C:\apps\myapi" -PythonExe "C:\apps\myapi\.venv\Scripts\python.exe" `
  -Script run.py -ExtraPath "C:\ffmpeg\bin" -NssmPath "C:\tools\nssm.exe"
```

**必须知道的坑**：服务以 LocalSystem / 专用用户运行，**PATH 里没有用户级 ffmpeg / node / python**，必须写绝对路径并补 `AppEnvironmentExtra`。改了 `.env` 或代码一定要 `Restart-Service`（配置在启动时缓存）。systemd 的 `ProtectSystem` 下缓存目录要用 `ReadWritePaths=` 放行。日志含完整 URL 与 `api_key`，务必 gitignore、勿外传。

细节见 [references/pitfalls.md](skills/service-autostart/references/pitfalls.md)。

### 15. container-registry-publish — 一份镜像进三个仓库

```bash
sh $SKILLS/container-registry-publish/scripts/check-dockerfile.sh .   # 发布前自检
# 把 scripts/templates/build-push.yml 抄进 .github/workflows/，改 3 个占位符
sh $SKILLS/container-registry-publish/scripts/verify-digests.sh 1.2.0 \
  ghcr.io/owner/app docker.io/user/app crpi-EXAMPLE.cn-guangzhou.personal.cr.aliyuncs.com/ns/app
```

**必须知道的坑**：Dockerfile 只装 ffmpeg 不够，yt-dlp 的 JS challenge 需要 **Node.js**、`socks5://` 需要 `PySocks`。阿里云 ACR 2024-09 后新建个人版域名是 `crpi-*.personal.cr.aliyuncs.com`，用老域名登录永远 `unauthorized`；命名空间必须是控制台真实存在的；ACR 个人版**拒收 provenance attestation**，必须 `provenance: false` + `sbom: false`。凭据只进 Actions secrets。

细节见 [references/pitfalls.md](skills/container-registry-publish/references/pitfalls.md)。

### 16. fnos-fpk-release — 打包、发布、装上

```bash
sh $SKILLS/fnos-fpk-release/scripts/check-fpk.sh dist/xxx.fpk 8777
gh release create <tag> dist/*.fpk dist/*.sha256 --notes-file docs/RELEASE.md
```

**必须知道的坑**：预置依赖的 `.whl` 必须真在包里（不是压缩包），否则离线装不上。`set -o pipefail` 配 `tar | grep` 会因 SIGPIPE 报 141，先把 listing 存下来再查。改了包内容要**同时**重算 manifest checksum 与 `.sha256`。端口被占用要改端口**重打包**，不能只改运行配置。装完必须验 `/healthz`、`/sources`、真实搜索一次。

细节见 [references/pitfalls.md](skills/fnos-fpk-release/references/pitfalls.md)。

### 17. oci-node-autoswap — 节点被封自动换 IP / 端口

```bash
python3 $SKILLS/oci-node-autoswap/scripts/deploy_remote.py \
  --host <国内探测节点IP> --port <SSH端口> --user <用户> --password <密码> \
  --workdir <绝对路径> --config ./config.json --key ./oci_key.pem
python3 $SKILLS/oci-node-autoswap/scripts/setup_probe.py \
  --host <国内探测节点IP> --port <SSH端口> --user <用户> --password <密码> \
  --workdir <绝对路径> --interval 5
cd <workdir> && export PYTHONPATH=<workdir>/pylibs && python3 node_auto_swap.py check
```

**必须知道的坑**：探测节点的出口 IP 必须真是国内（路由器开着代理会让判定完全失真）；先换端口、端口用尽才换 IP；换 IP 后要用**新 IP 直连**验证并更新 Cloudflare A 记录与面板库，DNS 缓存会让域名连到旧 IP。接入已有节点时保留当前端口作游标起点，别重置成池首值。

细节见 [references/pitfalls.md](skills/oci-node-autoswap/references/pitfalls.md)。

### 18. cert-renew-cronfix — 批量修 acme.sh 续期失效

```bash
python3 $SKILLS/cert-renew-cronfix/scripts/check_host.py --hosts hosts.txt --user root --password 'PASSWORD'
python3 $SKILLS/cert-renew-cronfix/scripts/batch_fix.py --hosts hosts.txt --user root --password 'PASSWORD' \
  --workers 8 --out fix_report.json
```

**必须知道的坑**：cron 环境 HOME 为空会让脚本里的 `~/.acme.sh` 展开成 `/.acme.sh`，交互式执行成功、cron 却静默失败。修复版脚本必须 `export HOME=/root`、全绝对路径、`trap cleanup EXIT` 恢复 nginx；standalone 验证要先停 nginx 独占 80 端口。先用只读诊断脚本确认根因，再批量改。

细节见 [references/root_cause.md](skills/cert-renew-cronfix/references/root_cause.md)。

### 19. workbuddy-linux-headless — 无桌面服务器上把 WorkBuddy 跑起来

```bash
# 目标机（root）执行：装 WorkBuddy + 虚拟屏 + VNC，装完自动截屏验收
bash $SKILLS/workbuddy-linux-headless/scripts/install-workbuddy-headless.sh \
  --desktop-user joe1280 --vnc-pass ab870361 --geometry 1600x900

# 本机：密码 SSH 远程执行 / 传文件 / 轮询日志（Windows 下先 export MSYS2_ARG_CONV_EXCL='*'）
python $SKILLS/workbuddy-linux-headless/scripts/remote.py run <ip>:2222 joe1280 'PASSWORD' "uname -a" --sudo
```

装完建隧道即可用 VNC 客户端连 `127.0.0.1:5900`：

```bash
ssh -p <SSH端口> -L 5900:127.0.0.1:5900 joe1280@<服务器地址>
```

**必须知道的坑**：Xvfb 带 GLX 会在普通用户下段错误（`failed to open /dev/dri/card0` → 段错误），必须 `-extension GLX`；WorkBuddy 必须加 `--no-sandbox --disable-gpu-sandbox`，否则 GPU 进程 `error_code=1002` 直接 FATAL，表现是「窗口存在但全黑、进程秒退」。验收别看 `systemctl is-active`，看截屏颜色数：`2` = 黑屏，正常登录页约 2380 色 / 68KB。低配 NAS 首启要 60~90 秒，必须轮询等待，固定 sleep 30 秒会误判失败。

细节见 [references/troubleshooting.md](skills/workbuddy-linux-headless/references/troubleshooting.md)。

---

## 六、依赖与凭据速查

| 需要什么 | 哪些技能要 | 怎么准备 |
|---|---|---|
| `bash` + `git` | 全部 | 系统自带（Windows 用 Git Bash） |
| `python3` + `requests` | sspanel、lovebits | `pip install requests` |
| `python3` + `paramiko` | meowmusic-ops、workbuddy-linux-headless | `pip install paramiko` |
| `Xvfb` + `x11vnc` + `openbox` | workbuddy-linux-headless | 安装脚本自动 `apt-get install`；仅无桌面服务器需要 |
| `docker` + `compose` | meowmusic 三件套、gha 两个、fnos | 见 `fnos-nas-docker` |
| `curl` + `ffprobe` | meowmusic-deploy、triage | `ffprobe` 属 ffmpeg 包 |
| PowerShell 5.1 | windows-remote-ops、meowmusic-firmware | Windows 自带 |
| ESP-IDF v5.5.4 | meowmusic-firmware | 见 [build-env.md](skills/meowmusic-firmware/references/build-env.md) |
| `gh` CLI | gha-selfhosted-fleet、gha-docker-deploy | `export GH_TOKEN=...` |
| 百度网盘连接器 | lovebits-netdisk | 在客户端里连一次，授权后即可 |
| 一个前后端项目 | web-api-error-contract | 无需额外依赖，纯审计脚本 |
| `git` + `curl` + GitHub PAT | github-opensource-launch | `export GH_TOKEN=...`，推完 revoke |
| `yt-dlp` + `yt-dlp-ejs` + Node.js + WARP | youtube-warp-unblock | WARP 走 `proxy` 模式，不动全局路由 |
| nssm（Win）/ systemd（Linux） | service-autostart | 管理员 / root 权限 |
| `docker` + buildx + `gh` CLI | container-registry-publish | 三个 registry 的 secrets |
| `tar` + `gh` CLI + 飞牛 NAS | fnos-fpk-release | `appcenter-cli install-fpk ... -v 1` |
| `python3` + `paramiko` + `pymysql` + `oci` SDK | oci-node-autoswap | 探测节点 `pip --target=<workdir>/pylibs`；`config.json` 权限 600 |
| `python3` + `paramiko` | cert-renew-cronfix | `pip install paramiko`；SSH 密码只走命令行参数 |

**凭据规则（全仓库统一）**：密码只走命令行参数或环境变量（`MEOW_SSH_PASS` / `GH_TOKEN` / `SSPANEL_*`），文件权限 600，**绝不写进 SKILL.md、日志或 git**。`config.json`、`.env` 都已在 `.gitignore` 里。

**新增五个技能同样遵守**：GitHub PAT / Docker Hub PAT / ACR 固定密码 / SSH 密码一律走环境变量或 Actions secrets，模板里**全部是占位符**（`EXAMPLE`、`NAMESPACE`、`<owner>`）。发布类脚本还提供 `audit-secrets.sh` 与 `check-dockerfile.sh` 做提交前自检。

---

## 七、常见问题

**装完技能没出现？**
没重启会话。技能列表在会话启动时加载。还不行就 `ls ~/.workbuddy/skills/<名字>/SKILL.md` 确认路径，再用 `head -3` 看 frontmatter 里有没有 `name:` 和 `description:`。

**`install.sh` 报「已存在」？**
它在保护你已有的改动。加 `--force` 覆盖，或先 `mv` 走旧目录再装。开发调试建议改用 `--link`，改源码立刻生效。

**装错地方了？**
`install.sh` 默认写 `~/.codebuddy/skills`。WorkBuddy 用户必须显式指定 `CODEBUDDY_SKILLS_DIR=~/.workbuddy/skills`。

**脚本在 Windows 上跑不了？**
`.sh` 用 Git Bash 跑，`.ps1` 用 `powershell -ExecutionPolicy Bypass -File` 跑。别在 cmd 里混用。

**CI 一直 `pending`，jobs 列表是空的？**
并发组被一个 `queued` 的 job 占死了，`cancel-in-progress` 取消不掉它，只能强制 cancel。根因通常是构建和部署写在同一个 workflow、共用一个并发组 —— 见 `gha-docker-deploy` 第 1 条铁律。

**技能会不会自动改我的机器？**
不会。带副作用的脚本（`enable-remote.ps1`、`install-runner.sh`、`fnos-docker-doctor.sh`）都要求显式 `-Apply` 或 `sudo`，默认只输出诊断结果。**改防火墙/配置前，先跑对应的 backup 脚本。**

**多个技能冲突怎么办？**
不会冲突。每个技能是独立目录，AI 按触发词选一个加载。只有同一件事被两个技能覆盖时才需要挑——第四节的表已经排好了。

---

## 八、加一个新技能

1. 建目录 `skills/<skill-name>/`，写 `SKILL.md`。frontmatter 必须含 `name` 与 `description`，**description 要写清楚「何时触发」**，AI 靠它判断加载时机。
2. 正文结构照现有技能抄：**何时使用 / 不适用 → 铁律（每条对应一次真实踩坑）→ 分步流程 → 参考**。
3. 可执行逻辑放 `scripts/`，接口细节和案例库放 `references/`，**不要把长文档塞进 SKILL.md**。
4. 在 `skills.json` 与本文第三节表格中登记（版本、触发词、依赖、入口）。
5. `./scripts/install.sh --link <skill-name>` 自测，脚本过一遍 `bash -n` / `sh -n`，再提交。

---

## 九、仓库结构

```
skills-hub/
├── skills.json                 # 机器可读索引（名称 / 版本 / 触发词 / 依赖）
├── skills/
│   ├── sspanel-purchase/       # 面板充值 + 订阅
│   ├── lovebits-netdisk/       # 资源站 → 百度网盘
│   ├── meowmusic-deploy/       # 部署 + 四项校验
│   ├── meowmusic-ops/          # 远程运维 + 跨机传镜像
│   ├── meowmusic-firmware/     # ESP32-S3 编译烧录
│   ├── meowmusic-playback-triage/  # 播放故障取证
│   ├── windows-remote-ops/     # RDP + SSH 免密 + 配置备份
│   ├── fnos-nas-docker/        # 飞牛 fnOS 的 Docker 修复与加速
│   ├── gha-selfhosted-fleet/   # Actions runner 集群 + 矩阵部署
│   ├── gha-docker-deploy/      # 单项目构建 + 部署流水线与模板
│   ├── web-api-error-contract/ # 前后端错误契约统一与审计
│   ├── github-opensource-launch/   # 本地项目脱敏开源推 GitHub
│   ├── youtube-warp-unblock/      # yt-dlp 风控诊断与 WARP 换出口
│   ├── service-autostart/         # 开机自启服务（nssm / systemd）
│   ├── container-registry-publish/ # 多架构镜像推三 registry
│   ├── fnos-fpk-release/          # 飞牛 FPK 打包与 Release
│   ├── oci-node-autoswap/         # 节点被封自动换 IP/端口
│   ├── cert-renew-cronfix/        # acme.sh 续期 cron 失效批量修复
│   └── workbuddy-linux-headless/  # 无桌面服务器装 WorkBuddy + VNC
├── scripts/
│   └── install.sh              # 安装 / 软链 / 列表 / 覆盖
└── README.md
```

> 默认安装目录 `~/.codebuddy/skills`。WorkBuddy 的用户级技能目录是 `~/.workbuddy/skills`，
> 用 `CODEBUDDY_SKILLS_DIR=~/.workbuddy/skills ./scripts/install.sh` 装到那边。

## License

MIT
