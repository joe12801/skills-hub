# skills-hub

一个轻量的 CodeBuddy 技能仓库：把跑通过的真实工作流固化成技能，随取随用。

每个技能都是一个自包含目录，包含 `SKILL.md`（触发条件 + 流程）、`scripts/`（可直接执行的代码）、`references/`（接口与规范细节）。安装后由 CodeBuddy 按上下文自动加载。

## 已收录技能

| 技能 | 版本 | 能力 | 依赖 |
|---|---|---|---|
| [gha-docker-deploy](skills/gha-docker-deploy/SKILL.md) | 1.0.0 | GitHub Actions 构建 + 自托管部署管线：构建与部署拆两个 workflow（避免并发组互卡）、多架构推多 registry、镜像多源回退（ACR/Hub/GHCR）、部署机连不上 github.com 时的四级文件兜底、健康检查 | `GitHub Actions`、`docker`、`curl` |
| [web-api-error-contract](skills/web-api-error-contract/SKILL.md) | 1.0.0 | 修前后端错误契约不一致（`Unexpected token ... is not valid JSON`、只报「网络错误」）：服务端统一 JSON 错误、客户端先 text 再 parse、中间件不遗漏、错误文案面向用户 | 任意前后端 |
| [sspanel-purchase](skills/sspanel-purchase/SKILL.md) | 1.1.0 | SSPanel-UIM 面板登录、查余额套餐、充值下单出二维码（微信/支付宝）、轮询到账、扣余额买套餐，并返回各协议订阅地址（含 Trojan） | `python3`、`requests` |
| [lovebits-netdisk](skills/lovebits-netdisk/SKILL.md) | 1.0.0 | lovebits.uk 资源站登录、按片名搜索百度网盘链接，转存到本人网盘、清洗推广文件名、生成手机可识别的分享短链 | `python3`、`requests`、百度网盘连接器 |
| [meowmusic-deploy](skills/meowmusic-deploy/SKILL.md) | 1.0.0 | 把 MeowMusic 音乐服务部署到任意 Docker 主机：目录约定、`devices.json` 预建、compose/单容器、镜像四源回退（含离线 `save/load`）、部署后四项校验 | `docker`、`docker compose`、`curl` |
| [meowmusic-ops](skills/meowmusic-ops/SKILL.md) | 1.1.0 | 远程运维已运行实例：密码 SSH 执行、定位部署目录、巡检、拉新镜像重建、跨机离线传镜像、迁 `devices.json`；多实例并存时先确认哪台真有人播 | `python3`、`paramiko`、`docker` |
| [meowmusic-firmware](skills/meowmusic-firmware/SKILL.md) | 1.0.0 | 小智音箱 ESP32-S3 固件改服务器地址、PowerShell + ESP-IDF 编译、串口自动探测、app-only/整包烧录、串口验证 | `PowerShell`、`ESP-IDF v5.5.4`、`esptool` |
| [meowmusic-playback-triage](skills/meowmusic-playback-triage/SKILL.md) | 1.1.0 | 音箱播放故障定位：先确认设备连的是哪台实例，再用固定证据链（绑定/有无请求/缓存/冷热首字节对比/200-vs-206/转码 CPU/主机资源/链路）把日志特征映射到根因，附 9 个真实案例 | `docker`、`curl`、`ffprobe` |
| [windows-remote-ops](skills/windows-remote-ops/SKILL.md) | 1.0.0 | 给一台 Windows 开通并验证远程通道：RDP（注册表 + 防火墙 + 用户组）、OpenSSH 免密（Administrator 公钥的真实位置）、空密码拦截、防火墙与服务配置备份还原、生成双击即用的 `.rdp` | `PowerShell`、`OpenSSH`、`mstsc`、`bash` |
| [gha-selfhosted-fleet](skills/gha-selfhosted-fleet/SKILL.md) | 1.0.0 | 把多台自建主机接进 GitHub Actions：runner 装成 systemd 服务、label 规划、矩阵工作流一次推多机、离线 runner 导致 job 永久 queued 的处置、国内拉包与拉镜像的四级回退 | `gh`、`docker`、`bash` |
| [fnos-nas-docker](skills/fnos-nas-docker/SKILL.md) | 1.0.0 | 飞牛 fnOS 上把 Docker 跑起来并可靠拉镜像：dockermgr 接管配置导致的启动失败、`/var/lib/docker` 未初始化、Hub 不可用的四级回退、配置被 heredoc 写成空文件 | `docker`、`docker compose`、`bash` |

## 安装

本仓库为**私有**，两条获取路径：

**路径一：有仓库权限（协作者）**

```bash
git clone <repo-url> skills-hub && cd skills-hub

./scripts/install.sh                    # 安装全部技能（复制到 ~/.codebuddy/skills）
./scripts/install.sh sspanel-purchase   # 只装某个
./scripts/install.sh --link             # 软链安装：改源码即时生效
./scripts/install.sh --list             # 列出仓库内技能
./scripts/install.sh --force            # 覆盖同名旧版本
```

**路径二：拿到 zip 包（无仓库权限）**

```bash
unzip skills-hub.zip -d skills-hub && cd skills-hub
CODEBUDDY_SKILLS_DIR=~/.workbuddy/skills ./scripts/install.sh
```

或者更直接：把 `skills/<技能名>/` 整个目录复制到 `~/.workbuddy/skills/`（WorkBuddy）
或 `~/.codebuddy/skills/`（CodeBuddy）下，效果相同。

自定义安装目录：`CODEBUDDY_SKILLS_DIR=/path/to/skills ./scripts/install.sh`。
装完把 `config.example.json` 复制成 `config.json` 填凭据；`requests` 需自行 `pip install`。
安装完成后通常需要重启会话，技能才会出现在可用列表中。

## sspanel-purchase 速览

```bash
cd ~/.codebuddy/skills/sspanel-purchase/scripts

python3 panel.py login --email you@example.com --password '******'
python3 panel.py info                          # 余额 / 等级 / 到期
python3 panel.py plans                         # 套餐 id、价格、流量、周期
python3 panel.py recharge --amount 20 --type weixin --qr ./qr.png
python3 panel.py wait --order 2026... --timeout 120
python3 panel.py buy --shop 1
python3 panel.py sub --protocol trojan         # 拿 Trojan 订阅地址
```

设计要点：

- **纯 HTTP，不点按钮**。面板前端会间歇性卡死、点击不跳转，接口层始终可用。
- **到账以面板余额为准**。支付网关的查询接口会滞后，不能作为唯一判据。
- **二维码 5 分钟过期**，过期即重新下单；二维码金额可能带对账尾数，必须按页面金额支付。
- **内置重试**。站点存在随机 TLS 握手超时，默认 3 次指数退避（`SSPANEL_RETRIES` / `SSPANEL_TIMEOUT` 可调）。

接口细节与踩坑记录见 [skills/sspanel-purchase/references/api.md](skills/sspanel-purchase/references/api.md)。

## lovebits-netdisk 速览

```bash
cd ~/.codebuddy/skills/lovebits-netdisk
cp config.example.json config.json     # 填站点账号密码（config.json 已被 .gitignore 排除）

cd scripts
python3 lb.py login                    # 验证登录
python3 lb.py search 潜伏6             # 打印网盘链接 + 提取码
python3 lb.py search 英雄 --json       # 机器可读，便于逐条比对
```

之后由 Agent 走连接器完成转存 → 改名 → 分享。设计要点：

- **搜索必须用移动端 UA**。后端按 UA 过滤，桌面 UA 对任何关键词都返回空数组，极易误判成"站点没数据"。
- **转存是异步的**。拿到 `task_id` 只能报"已提交"，必须 `taskquery` 到 `status=success`。
- **分享前必须清洗文件名**。资源站文件普遍带 `【微博@xxx】`「更多请关注公众号：xxx」这类推广标签。
- **只发 `/s/1...?pwd=` 短链**。`netdisk/share?surl=` 那版在手机微信/网盘 App 里点不动。

接口清单、错误码与踩坑记录见 [skills/lovebits-netdisk/references/api.md](skills/lovebits-netdisk/references/api.md)。

## gha-docker-deploy 速览

```bash
# 校验仓库里的 workflow：YAML 能否解析 + 触发条件 + 关键防护项
sh ~/.workbuddy/skills/gha-docker-deploy/scripts/check-workflows.sh .github/workflows

# 两个现成模板，复制到 .github/workflows/ 改几处 env 即可
#   scripts/templates/build-push.yml         多架构 + 三 registry
#   scripts/templates/deploy-selfhosted.yml  四级兜底 + 多源回退 + 健康检查
```

设计要点，每条都对应一次真实故障：

- **构建与部署必须两个 workflow、两个并发组**。部署 job 卡在离线 runner 上会永远 `queued`，把整个 workflow 的并发组占死，之后每次 push 的 run 都是 `pending` 且 jobs 为空；`cancel-in-progress` 取消不掉 queued 的 job，只能 `force-cancel`。
- **部署机连不上 github.com ≠ runner 离线**。runner 能收到 job 说明 `api.github.com` 通，而 git 走的是 `github.com:443`。所以依赖文件要做四级兜底：checkout → Contents API → 本地缓存 → 部署目录存量。
- **checkout 要掐超时**。单次连接超时就是 134 秒、还会重试 3 次，不设 `timeout-minutes: 2` 就干等 7 分钟。
- **只 pull 主服务镜像**。`docker compose pull` 不带服务名会把第三方 sidecar 一起拉，任何一个拉不动就拖死整条部署。

## web-api-error-contract 速览

```bash
# 扫全仓：服务端纯文本错误 + 前端裸 res.json()
sh ~/.workbuddy/skills/web-api-error-contract/scripts/audit.sh .
```

设计要点：

- **服务端错误一律 JSON**。`http.Error` / `res.send("text")` 返回的是 text/plain，前端 `res.json()` 必炸，真实原因（邮箱已注册）被一句「网络错误」盖住。
- **客户端先 text 再 try parse**。这层兜住的不只是自己的服务端，还有网关 502 的 HTML 错误页。
- **中间件最容易漏**：限流 429、鉴权 401、panic 500 都是独立函数，改 handler 时想不起来。
- **文案三段式**：发生了什么 + 为什么 + 下一步做什么。`email already exists` → 「该邮箱已注册过，请直接登录」，后面再挂一个「去登录 →」。

## meowmusic 系列速览

四个技能是同一套「自建音乐服务 + 小智音箱」按任务阶段切开的：**部署 → 运维 → 固件 → 排障**。
按当前阶段选一个，不要拿排障技能去改部署。

```bash
# 1. 新机器部署，装完跑四项校验
sh ~/.workbuddy/skills/meowmusic-deploy/scripts/deploy-verify.sh meow-music 2233

# 2. 日常巡检 / 更新（密码走 -p 或 MEOW_SSH_PASS，不落盘）
python3 ~/.workbuddy/skills/meowmusic-ops/scripts/rsh.py probe 192.168.2.221 \
  --port 2222 --user joe1280 -p "$PASS"

# 3. 换服务器地址后重编并烧录（自动探测 COM 口）
powershell -File ~/.workbuddy/skills/meowmusic-firmware/scripts/flash.ps1 \
  -Mode app -ServerUrl "http://192.168.2.221:2233"

# 4. 播不出来先取证，别先改代码
sh ~/.workbuddy/skills/meowmusic-playback-triage/scripts/triage.sh \
  meow-music 2233 192.168.2.226
```

设计要点，每一条都对应一次真实故障：

- **音频响应必须是 `200 + Content-Length`**。换成 `http.ServeContent` 后固件带 `Range: bytes=0-` 会拿到 206，而它把「读到 0 字节」当成下载结束，表现就是播几秒停一下。分流只看 Range 语义，**不要用 UA 判断设备**。
- **`devices.json` 必须先建成文件**。路径不存在时 Docker 会把挂载点建成同名目录，绑定表永远写不进去。
- **转码必须让路**。`nice -n 19` + `-threads 1`，播放中跳过预热，启动预热延迟 10 分钟——否则「已经缓存过的歌」也会卡，因为卡在发送侧不是取链侧。
- **歌单下发上限 150**。ESP32 一次性解析整包 JSON，198 首会内存不足，症状是「歌单拉到了但零音频请求」。
- **`rsh.py` 上传前先 `mkdir -p`**。NAS 运维账号常无 home 目录，目标目录刚被清理时 SFTP 会直接 `ENOENT`。

故障库（8 个案例：198 首无声、206 分段、预热抢 CPU、首曲播错、换机未绑定、汽水开关、首播超时、镜像过期）见
[skills/meowmusic-playback-triage/references/known-issues.md](skills/meowmusic-playback-triage/references/known-issues.md)。

## 基础设施三件套速览

`windows-remote-ops` / `gha-selfhosted-fleet` / `fnos-nas-docker` 覆盖"把机器接进来 → 让它能跑容器 → 让它能自动更新"这条链路，三者互相独立，可单独使用。

```bash
# 1. Windows 开远程（目标机，管理员 PowerShell）
powershell -ExecutionPolicy Bypass -File ~/.workbuddy/skills/windows-remote-ops/scripts/enable-remote.ps1 \
  -EnableRdp -EnableSsh -PublicKey "ssh-ed25519 AAAA..." -Apply

# 改动前备份（防火墙 / sshd / RDP 规则 + 生成 RESTORE.md）
powershell -ExecutionPolicy Bypass -File ~/.workbuddy/skills/windows-remote-ops/scripts/backup-firewall.ps1

# 生成双击即用的 .rdp（CRLF + 纯 ASCII）
sh ~/.workbuddy/skills/windows-remote-ops/scripts/make-rdp.sh 100.106.18.71 Administrator ~/Desktop/win.rdp

# 2. 飞牛 Docker 体检（一次输出判断根因所需的全部信息）
sudo sh ~/.workbuddy/skills/fnos-nas-docker/scripts/fnos-docker-doctor.sh

# 3. 把 runner 装到 NAS 上（token 在任意有权限的机器上取）
TOKEN=$(gh api -X POST repos/owner/repo/actions/runners/registration-token --jq .token)
sudo sh ~/.workbuddy/skills/gha-selfhosted-fleet/scripts/install-runner.sh \
  --repo owner/repo --token "$TOKEN" --labels ARM64,nas --user joe1280 --dir /vol1/runner

# 每次推送前看一眼，别让离线 runner 把 job 挂死
sh ~/.workbuddy/skills/gha-selfhosted-fleet/scripts/fleet-status.sh owner/repo
```

设计要点，每条都对应一次真实失败：

- **空密码的 Windows 会同时拒绝 RDP 和 SSH**，而报错完全不提密码。先设密码再谈远程。
- **Administrator 的公钥不在 `C:\Users\Administrator\.ssh\`**。`Match Group administrators` 把它指到了 `C:\ProgramData\ssh\administrators_authorized_keys`，且 ACL 必须只有 Administrators + SYSTEM，否则 sshd 静默忽略。
- **job 级 `if` 不能引用 `matrix.*`**（会报 `Unrecognized named-value`）。要排除一台机器，把它从矩阵里删掉。
- **离线 runner 会让 job 永久 queued**，排队不受 `timeout-minutes` 约束，只能手动 cancel。
- **飞牛不要手改 `/etc/docker/daemon.json`**，它由 `dockermgr` 托管；`dockermgr.conf load failed` + `/var/lib/docker` 缺失时，去管理界面启用，别手工补目录。
- **写配置别用 `echo "$PASS" | sudo -S tee <<EOF`**，heredoc 会被前一个管道吃掉，结果写出 0 字节文件且不报错。

## 仓库结构

```
skills-hub/
├── skills.json                 # 机器可读索引（名称/版本/触发词/依赖）
├── skills/
│   ├── gha-docker-deploy/      # CI 构建 + 自托管部署
│   │   ├── SKILL.md
│   │   ├── scripts/check-workflows.sh
│   │   ├── scripts/templates/{build-push,deploy-selfhosted}.yml
│   │   └── references/pitfalls.md
│   ├── web-api-error-contract/ # 前后端错误契约
│   │   ├── SKILL.md
│   │   ├── scripts/audit.sh
│   │   └── references/checklist.md
│   ├── sspanel-purchase/
│   │   ├── SKILL.md
│   │   ├── scripts/panel.py
│   │   └── references/api.md
│   ├── lovebits-netdisk/
│   │   ├── SKILL.md
│   │   ├── config.example.json
│   │   ├── scripts/lb.py
│   │   └── references/api.md
│   ├── meowmusic-deploy/       # 部署 + 四项校验
│   ├── meowmusic-ops/          # 远程运维 + 跨机传镜像
│   ├── meowmusic-firmware/     # ESP32 编译烧录
│   ├── meowmusic-playback-triage/  # 播放故障取证
│   ├── windows-remote-ops/     # Windows RDP + SSH 免密 + 配置备份
│   ├── gha-selfhosted-fleet/   # Actions runner 集群 + 矩阵部署
│   └── fnos-nas-docker/        # 飞牛 fnOS 的 Docker 修复与加速
├── scripts/
│   └── install.sh              # 安装 / 软链 / 列表 / 覆盖
└── README.md
```

> 安装目录默认 `~/.codebuddy/skills`。WorkBuddy 的用户级技能目录是 `~/.workbuddy/skills`，
> 用 `CODEBUDDY_SKILLS_DIR=~/.workbuddy/skills ./scripts/install.sh` 即可装到那边。

## 新增技能

1. 建目录 `skills/<skill-name>/`，写 `SKILL.md`，frontmatter 必须含 `name` 与 `description`（description 要写清楚**何时触发**）。
2. 可执行逻辑放 `scripts/`，接口细节放 `references/`，不要把长文档塞进 SKILL.md。
3. 在 `skills.json` 与本文表格中登记。
4. `./scripts/install.sh --link <skill-name>` 自测，验证通过后提交。

## License

MIT
