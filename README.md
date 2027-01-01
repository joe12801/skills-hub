# Skills Hub

个人技能库：把一条条真实跑通过的工作流固化成可复用的技能，交给 AI 助手直接执行。

共 **60** 个技能。每个技能是一个独立目录，含 `SKILL.md`（触发条件与铁律）、`scripts/`（可执行脚本）、`references/`（接口与排障资料）。

## 安装

```bash
git clone https://github.com/joe12801/skills-hub.git
cd skills-hub

./scripts/install.sh                    # 安装全部技能
./scripts/install.sh quark-to-baidu     # 只装指定技能
./scripts/install.sh --list             # 列出仓库内技能
./scripts/install.sh --link             # 软链接安装（改源即生效，便于开发）
./scripts/install.sh --force            # 覆盖已存在的同名技能
```

默认装到 `${CODEBUDDY_SKILLS_DIR:-$HOME/.codebuddy/skills}`，可用环境变量改。新技能通常需要重启会话后才会出现在可用技能列表里。

## 打包成 .zip 上传

想在 WorkBuddy 里「添加技能 > 上传技能」安装，**必须打成 `.zip`**。上传入口只接受 `.zip` 文件或整个文件夹，`.skill` 会被前端直接拒掉（报「仅支持 .zip 文件或文件夹」）。

```bash
python3 scripts/pack_skill.py oci-tenant-lookup   # 打一个 → dist/oci-tenant-lookup.zip
python3 scripts/pack_skill.py --all               # 全量打包
python3 scripts/pack_skill.py oci-tenant-lookup --out ~/Downloads
```

包内以 `<技能名>/` 为根，直接拖进上传框即可，不用解压。zip 与 `.skill` 本质相同，区别只是扩展名和客户端是否放行——`.skill` 适合离线分发（解压到技能目录），`.zip` 适合上传安装。

打包前会按客户端真实规则做强校验，**任一项不过直接拒绝出包**：

| 校验 | 说明 |
|---|---|
| 扩展名 | 上传必须是 `.zip`；`.skill` 客户端不收 |
| frontmatter | 严格 YAML。必须有 `name` 和 `description`，`name` 与目录名一致；值里含半角 `: ` 必须加双引号，否则平台报「请用英文双引号包裹整个值」 |
| 字段位置 | `name`/`description`/`description_zh`/`description_en` 必须在**顶层**，放 `metadata` 下平台读不到 |
| 换行 | `SKILL.md` 必须 LF，CRLF 会导致解析失败 |
| 体积 | ≤50MB、条目 ≤500、单条目解压 ≤20MB、总解压 ≤20MB、压缩比 ≤1200 |
| 真实凭据 | `assets/config.json` 自动排除，不会入包 |
| 敏感信息 | GitHub PAT、CF Token、私钥、OpenAI key 等命中即失败 |
| 硬编码路径 | `C:/Users/xxx`、`/home/xxx` 这类本机路径会导致别人装上就跑不起来 |
| 语法 | 所有 `.py` 必须能通过 `compile()` |

## 技能清单

### 网盘与资源

| 技能 | 说明 |
|---|---|
| [`baidu-daily-random-transfer`](skills/baidu-daily-random-transfer) | 从列有百度网盘链接的网页取指定位置（默认第一个）链接，经浏览器转存到当天日期目录（/YYYY/MM/DD）；可设每天 8:00–22:00 之间随机一次自动执行（hook 每分钟轮询抽随机时刻），同一链接去重跳过，保存后进目录核对。附随机触发脚本模板与断电/登录中断续跑规则。 |
| [`quark-daily-random-transfer`](skills/quark-daily-random-transfer) | 从列有夸克网盘链接的网页取指定位置（默认第一个）链接，经浏览器转存到当天日期目录（/YYYY/MM/DD）；可设每天 8:00–22:00 之间随机一次自动执行（hook 每分钟轮询抽随机时刻），同一链接去重跳过，保存后进目录核对。附随机触发脚本模板与断电/登录中断续跑规则，与百度版各用独立 hook 和状态文件。 |
| [`netdisk-daily-random-transfer`](skills/netdisk-daily-random-transfer) | 百度 + 夸克合一版：从各自来源网页取指定位置（默认第一个）链接，经浏览器转存到当天日期目录（/YYYY/MM/DD）；两个网盘各设每天 8:00–22:00 之间随机一次自动执行（各自独立 hook、状态文件和去重），保存后进目录核对。附百度、夸克两个随机触发脚本模板。 |
| [`quark-to-baidu`](skills/quark-to-baidu) | 把夸克网盘的资源搬运到百度网盘：整目录/单文件/分享链接三种来源，自动下载+上传，支持断点续跑、同名跳过、失败重试。 |
| [`lovebits-netdisk`](skills/lovebits-netdisk) | 按片名搜索影视资源并同时转存到百度网盘和夸克网盘，两边都每部片子一条独立链接：百度线（lovebits/pansou → 转存 → 随机命名 → 分享文件 → 发 bdlink），夸克线（pansou quark 源 → 用 `--fids` 只存单个最优文件 → 影视总库 → 每部片子单独分享 → 发 qlink）。含 10 天有效期台账与到期清理、pansou 官方源/南大代理互兜底。回复按「百度网盘链接：」「夸克网盘链接：」分平台标注、每条链接间空行分隔。 |
| [`seedhub-baidu`](skills/seedhub-baidu) | 给片名，查 DuckDuckGo HTML 端点（摘要里自带百度网盘链接与提取码，无需浏览器、不受 Cloudflare 影响），验证文件内容后转存到当天日期目录（/YYYY/MM/DD）、生成永久分享短链。附百度网盘接口的真实坑：`errno:0` 不代表内容正确。 |
| [`seedhub-quark`](skills/seedhub-quark) | 给片名或分享链接，搜出网盘资源 → 验证内容 → 挑一条小体积 1080p → 返回一条能直接粘进 nPlayer / VLC 的 https 播放地址。**双通道**：夸克全程免登录给 HLS `.m3u8` 转码流（约 3h）；百度复用本机 `bdpan` CLI 登录态给**原画** dlink（约 8h）。两条都不转存。含两家的实测边界：夸克 `video_preview` 可播而 `file/download` 全 401；百度 dlink 必须追加 `&access_token=` 否则 403 `31045`，加完才 `302→CDN→206 video/mp4`。 |
| [`baidu-pan-share`](skills/baidu-pan-share) | 给片名，用 `curl_cffi` 纯 HTTP（Chrome TLS 指纹 + 浏览器请求头）直取 SeedHub 搜索页 → 影片页 → `/link_start` 返回的真实 `panLink`（几秒出结果，不开浏览器、不需要 Cookie），经百度网盘连接器校验内容 → 转存 `/YYYY/MM/DD` → 生成永久分享（`period:0` + 4 位密码）并回验；被 403 时 `--browser` 或 `seedhub_cookie.py` 有头 Chromium 过 Cloudflare 拿 `cf_clearance` 兜底（机房 IP 适用），`--check` 一条命令自检换机可行性。含 `make_dir` 必须显式 `rtype:0`、转存异步轮询、`errno` 对照、`cf_clearance` 绑定出口 IP+UA 等实测坑。 |
| [`quark-pan-share`](skills/quark-pan-share) | 给片名，lovebits 聚合接口 + SeedHub 纯 HTTP 双通道取夸克候选 → `quark_direct.py ls` 匿名验链 → quarkclouddrive CLI 转存 → 生成公开永久分享（`url-type 1` + `expired-type 1`，无提取码）→ 匿名回验。含 `share` 必须传 `browse` 返回的长格式 FID（`~1...|...`）、SeedHub 429 限流退避、`cf_clearance` 同机生成、换服务器部署边界等实测坑。 |
| [`xunlei-pan-share`](skills/xunlei-pan-share) | 给片名，SeedHub 纯 HTTP 取迅雷盘候选（`--platform xunlei`，失效比例高，`--limit 30` 起步）→ `xunlei_direct.py` 匿名自签 captcha 校验（`SENSITIVE_RESOURCE`/`EXPIRED` 等状态一目了然）→ `xunlei_login.py` 无头 Playwright 扫码登录（二维码截图发用户、自动切扫码视图、过期自动点刷新）→ `xunlei_api.py` 纯 HTTP 转存 `/YYYY/MM/DD` → `rename` → 永久分享（`expiration_days: -1` + 4 位提取码）→ 匿名回验。`access_token` 12 小时、`refresh_token` 长期自动续期不用重扫。含 captcha action 必须匹配 `<method>:<path>`、登录态 `meta.user_id` 必须填真实 uid、转存轮询 `trace_file_ids` 等实测坑。 |
| [`baidu-netdisk-app-login`](skills/baidu-netdisk-app-login) | 纯 Python 模拟百度网盘 App 登录：短信验证码或账号密码走完 `antireplaytoken → cap/init → 登录`，拿到 `BDUSS`/`STOKEN` 落盘成会话，之后直接调网盘接口（`loginStatus`、列目录）不用再登录。含 `sig` 签名、510 字节分块 RSA、按账号隔离的 `cuid`/`zid` 设备指纹、发码冷却、滑块与账号受限（`400706`）识别。 |

| [`sanyue-imghub-upload`](skills/sanyue-imghub-upload) | 把文件传到自建 Sanyue ImgHub（CloudFlare-ImgBed）图床：≤20MB 走单请求，更大自动按 16MB 分块上传并合并；支持指定目录、命名策略、渠道名，传完用 SHA256 回验，附后台容量/目录/删除。含两个实测坑：鉴权只认 `authCode` 请求头（带 `Authorization` 必 401）；分块 `uploadChannel` 写 `default` 会让合并阶段 500。 |

### 飞牛 fnOS / NAS

| 技能 | 说明 |
|---|---|
| [`fnos-nas-docker`](skills/fnos-nas-docker) | 在飞牛 fnOS（FNOS）上把 Docker 跑起来并可靠拉镜像——dockermgr 接管 daemon.json 导致的启动失败、/var/lib/docker 未初始化、Docker Hub 直连不通的加速与回退、大目录放系统盘被写满，以及写配置时容易把文件写成空的真实坑。 |
| [`fnos-fpk-release`](skills/fnos-fpk-release) | 把飞牛 fnOS 扩展打包成 FPK 并发布 GitHub Release、在 NAS 上安装：通用包与 ARM64/AMD64 预置大容量包、wheelhouse 随包、manifest 校验和、端口冲突时改端口重打包、SHA256 清单、appcenter-cli install-fpk 与安装后 healthz/sources/search 验证。 |

### Docker 与 CI/CD

| 技能 | 说明 |
|---|---|
| [`container-registry-publish`](skills/container-registry-publish) | 把同一个 Docker 镜像以多架构 manifest 发布到 GHCR、Docker Hub 与阿里云 ACR：修 Dockerfile 运行时依赖（Node.js / PySocks / 非 root / HEALTHCHECK）、.dockerignore 白名单、buildx 双架构、GitHub Actions 用 secrets 分别登录三个 registry、验证三处 digest 一致。 |
| [`gha-docker-deploy`](skills/gha-docker-deploy) | 用 GitHub Actions 给自建服务搭「多架构构建 → 推多个镜像仓库 → 自托管 runner 拉取部署」的管线：构建与部署拆成两个 workflow 避免并发组互卡、镜像多源回退（ACR / Docker Hub / GHCR）、部署机连不上 github.com 时的四级文件兜底、部署后健康检查。 |
| [`gha-selfhosted-fleet`](skills/gha-selfhosted-fleet) | 用 GitHub Actions 自建 runner 把多台内网/自建主机变成自动部署目标——runner 安装为 systemd 服务、label 规划、矩阵工作流一次推多机、离线 runner 导致 job 永久 queued 的处置、以及国内拉 runner 包与拉镜像的四级回退。 |

### MeowMusic 音乐服务

| 技能 | 说明 |
|---|---|
| [`meowmusic-deploy`](skills/meowmusic-deploy) | 把 MeowMusicServer（喵喵音乐）部署到任意 Docker 主机：目录约定、devices.json 必须预建成文件、docker compose 或单容器启动、镜像源四级回退（Docker Hub / GHCR / 阿里云 ACR / 离线 save-load）、部署后四项校验、升级与回滚。 |
| [`meowmusic-ops`](skills/meowmusic-ops) | 远程运维已运行的 MeowMusic 实例：用密码 SSH 执行命令、定位部署目录、巡检容器与资源、拉新镜像重建容器、在无外网的主机之间离线传镜像、迁移 devices.json 与歌单数据。 |
| [`meowmusic-firmware`](skills/meowmusic-firmware) | 编译并烧录小智音箱的 ESP32-S3 固件（xiaozhi-music）：改 MUSIC_SERVER_URL 指向新的音乐服务器、用 PowerShell 加 ESP-IDF 编译、自动探测 CH340 串口、app-only 或整包烧录、串口验证。 |
| [`meowmusic-playback-triage`](skills/meowmusic-playback-triage) | 定位 ESP32 音箱的播放故障——无声、一卡一卡、每首都先等十几秒才出声、播一会就停、首曲播错、歌单只播前几首、换服务器后不工作、以及多台实例并存时分不清设备连的是哪台。 |

### Linux / Windows 运维

| 技能 | 说明 |
|---|---|
| [`windows-remote-ops`](skills/windows-remote-ops) | 给一台 Windows 开通并验证远程运维通道——远程桌面（RDP）与 OpenSSH 免密登录，含空密码/无公网 IP/防火墙/Administrator 公钥位置等真实拦路虎的处置，以及改动前的防火墙与服务配置备份还原。 |
| [`service-autostart`](skills/service-autostart) | 把一个由终端启动的常驻程序（Python Web API / 代理 / 下载器）注册成开机自启的系统服务，关掉终端、注销登录、重启机器都不掉线：Windows nssm（LocalSystem、Automatic、崩溃 5 秒重启、日志轮转、PATH 补全）与 Linux systemd（专用用户、Restart=always、journald、沙箱）两套模板，以及改配置后必须重启服务、日志可能含密钥等注意事项。 |
| [`cert-renew-cronfix`](skills/cert-renew-cronfix) | 批量诊断并修复 Linux 服务器上 acme.sh/Let's Encrypt 证书自动续期失效的问题。 |
| [`workbuddy-linux-install`](skills/workbuddy-linux-install) | 在**已有 VNC/远程桌面**的 Linux 服务器上装 WorkBuddy 中国版并配成开机自启：官网无 Linux 入口时从官方更新接口取真实包地址并校验 SHA256、非 root 用户跑 Electron、XDG autostart 与菜单项参数修正、复用包内 CLI。与 `workbuddy-linux-headless` 分工：那个给无桌面机器造虚拟屏，这个复用现成会话。 |
| [`workbuddy-linux-headless`](skills/workbuddy-linux-headless) | 在**完全没有桌面**的 Linux 服务器（headless VPS、ARM 小主机、NAS）上装 WorkBuddy 桌面版，并用 Xvfb + x11vnc 提供可远程操作的图形界面：Xvfb 必须禁 GLX 否则普通用户段错误、Electron 必须 `--no-sandbox --disable-gpu-sandbox`、验收看截图颜色数而非服务 active、登录要另装浏览器。 |
| [`xiaozhi-linux-ops`](skills/xiaozhi-linux-ops) | 小智 AI 语音助手在嵌入式 Linux（随身 WiFi 盒子、开发板、旧手机 Mobian）上的部署与音频排障：四层链路故障树（应用 / PulseAudio / 内核 USB / 硬件）、唤醒词与打断词必须独立词表、告别语只休眠不退出、systemd 开机自启、蓝牙 A2DP 音箱。含「服务全绿但 sink-inputs 为空」的判据，以及**禁止在线复位 USB**（会把控制器拖死）的硬约束。 |
| [`xiaozhi-wifi-provision`](skills/xiaozhi-wifi-provision) | 把 Linux 随身 WiFi / 小智盒子改成「小智 AI 风格配网」：没网自动发开放热点 `Xiaozhi-<wlan0 MAC 后4位>` + `192.168.4.1` 选网门户，手机选网输密码后切回 STA 联网并关热点，掉线 30 秒自动重回配网，systemd 守护开机自愈。含无 python3 镜像离线装 python3.13、清理原厂抢占热点（`hostapd` / `dnsmasq-hotspot` / NM `hotspot` / `10-wlan0.network` / `4G-WIFI-green` 回退 cron）、HTTP 门户 `/state` `/scan` `/connect` 远程配网与重启验收；附 NM 1.52 首连扫描未就绪、退出 AP 残留 `192.168.4.1`、`dnsmasq --conf-file=` 写法，以及「能开热点但 STA 连任何路由器都认证超时 → 射频硬件故障」的七步判据。 |
| [`android-xiaozhi-usb-bt-audio`](skills/android-xiaozhi-usb-bt-audio) | 安卓 4.4 随身WiFi 上小智（`com.cc10.xiaozhi`）的 USB 声卡与蓝牙音频修复：USB 麦克风/放音识别、重启后 `Mic Capture Volume` 归零导致不唤醒的增益持久化脚本；板载 WCNSS 蓝牙 `hci_smd` 对 `0x041c` 回 0x0c 导致 ACL 2 秒断链的根治——拦截该命令并注入 `Command Status(0x0f)` + 合成 `Read Remote Extended Features Complete(0x23, LMP_HOST_SSP)`；raw-HCI 的 `bt_a2dp`（自研 SSP 配对、AVDTP/A2DP、SBC 编码、`serve` 常驻 + `pcm flush` + 静音保活 + 断线重连）推流到天猫精灵音箱及开机自启三件套；小智 APK 优先蓝牙 FIFO 输出、不可用回退 USB `tinyplay`。含 USB 蓝牙适配器（CSR 0a12:0001）可配对但重连必 0x05 失败的结论与恢复步骤。 |
| [`cloud-vnc-desktop`](skills/cloud-vnc-desktop) | 喺 Muse 云端 VM（冇公网入站、Tailscale client-only）装中文 XFCE 桌面 + TigerVNC（只绑 localhost、`-UseBlacklist=0`）+ 网页版 noVNC（websockify 只绑 localhost、入口只限 tailnet），经 SSH 反向隧道去用户入口机俾用户用 VNC app 或手机浏览器远程控制；**手机必须开 Tailscale 先入到**；含 egress MITM CA 修 Chrome 证书、五笔、**systemd 长驻保活（桌面唔可以生喺 cron session，cron 只 ensure）**、proxy 超时唔乱杀、本地代理 18080 死咗自动拉返兼重启 WorkBuddy 客户端、手机 WorkBuddy 显示离线/成排 htch-runtime 离线、VNC 密码 8 字符上限、dpkg lock 等待同 redeploy 全自动恢复，验收分三层。 |
| [`actions-remote-desktop`](skills/actions-remote-desktop) | 用 **GitHub Actions 免费额度**起一台带 Chrome 的临时云桌面：TigerVNC（`SecurityTypes None` + 回环）+ noVNC + nginx Basic Auth + Cloudflare quick tunnel，隧道地址与随机密码在 job **运行中**写回仓库 `latest.json` 所以不必等跑完；配 `vnc_ctl.py` 走 RFB 协议程序化截图/点击/打字。含 6 轮实跑踩出的坑：TigerVNC 1.15 无任何密码工具、Ubuntu 26.04 移除 `garcon` 导致 apt 全盘失败、缺 `xfce4-settings` 时桌面是活着的空灰屏、`@` 输成 `2` 是 keysym 语义误解、FramebufferUpdate 跨 WebSocket 帧需字节级缓冲。**验证码这类短时效环节必须让用户自己在桌面里填**，中间转述必然过期。 |

### 网络与代理

| 技能 | 说明 |
|---|---|
| [`oci-node-autoswap`](skills/oci-node-autoswap) | 为 Oracle Cloud(OCI) 代理节点搭建"被国内封锁时自动更换 IP 和端口"的完整系统，支持单节点与全量多节点(几十上百个)统一调度；另含节点重装系统(替换启动卷)工具。 |
| [`oci-tenant-lookup`](skills/oci-tenant-lookup) | 按 IP 反查 Oracle Cloud(OCI) 租户与实例：四层取证（前缀推断 → 本地快照 → 面板节点表 → worker 历史 dump → OCI API 实连比对 VNIC），输出四级置信度。未命中必报扫描覆盖度，缺 pem 标 `MISSING_KEY` 不静默跳过。附批量反查出 CSV、节点 TLS 证书 + Trojan 隧道 204 探活。 |
| [`youtube-warp-unblock`](skills/youtube-warp-unblock) | 诊断并解决 yt-dlp / YouTube 下载被风控拦截：区分「机房出口 IP 被拉黑」与「缺登录 cookie」两种根因，用 Cloudflare WARP 官方 SOCKS5 换出口，用 Cookie-Editor 导出 JSON 转 Netscape cookies.txt（绝不删浏览器 cookie、绝不用 cookies-from-browser），并给出「是否一定需要 COOKIE」的判断方法。 |

### 电话与语音

| 技能 | 说明 |
|---|---|
| [`google-voice-caller`](skills/google-voice-caller) | 用远程 Linux 服务器上已登录 Chrome 里的 Google Voice 自动外呼并播报语音：edge-tts 合成 → PulseAudio 虚拟麦克风（null-sink `gvmic` + remap 源 `virtmic`）注入 → CDP 驱动拨号、检测接通、延迟 11 秒跨过谷歌国际路由提示后循环播报约 45 秒、挂断；`gv.py` 一条命令完成 `setup / status / login / login-code / tts / call / hangup / cookies / billing / cron / act / sh`，含余额账单查询与服务器端 cron 每日刷新 Cookie。实测 +86 手机 $0.30/分钟、32 秒扣 $0.30；关键坑：页面出现「已通话时长」≠ 对方接听（先播约 8 秒英文路由提示才振铃），Chrome 会过滤 `*.monitor` 音源必须 remap，登录走 2SV 短信验证码。 |

### 硬件与嵌入式

| 技能 | 说明 |
|---|---|
| [`esp32s3-ble-hid`](skills/esp32s3-ble-hid) | 把 ESP32-S3 做成 **BLE HID 复合设备**（蓝牙键盘 + 鼠标 + 媒体/系统键 + 绝对坐标触摸屏），Android 手机不装 App、不 root 即被当成真实键鼠与触屏：arduino-esp32 4.x 新 BLE 库（`BLEServer`/`BLEHIDDevice`）复合 Report Map（ID1 键盘 8B / ID2 鼠标 4B / ID3 Consumer 2B / ID4 触摸屏 6B）、Just Works 绑定配对、`BLE.setMTU(517)` + 6~12ms 连接参数、串口 / 网页 / HTTP `/raw` / TCP 81 长连接指令（`TOUCH`/`HOLD`/`DRAG`/`KEY`/`TEXT`/`MEDIA`/`MOVE`/`CLICK`/`SCROLL`）、adb 只读验证 `dumpsys input` 与 `getevent -pl`。随包带完整固件（`firmware/`）、控制客户端 `hidctl.py` 与验证脚本 `verify_hid.py`。含关键踩坑：Pen 描述符被识别成 External Stylus 且无 ABS_X/Y、改描述符必须取消配对重配、X/Y 必须在 Generic Desktop 页（0x01:0x30/0x31）、Contact ID（0x0D:0x51）必须非恒定、MTU 必须在连接前设、`updateConnParams` 不能在 BLE 回调里发、旧鼠标模式 Android 指针加速 40ms 规则、发布固件用占位 `secrets.example.h` 编译防密钥泄漏。 |

### 开发与发布

| 技能 | 说明 |
|---|---|
| [`github-opensource-launch`](skills/github-opensource-launch) | 把一个正在本机运行、含真实配置的项目整理成可公开托管的 GitHub 仓库：敏感信息扫描与脱敏、加固 .gitignore（cookie 备份、日志、缓存、真实运维脚本）、补 LICENSE/NOTICE/CI/badge、创建公开仓库并用带外认证头推送（token 不落盘）、验证线上内容与 CI。 |
| [`web-api-error-contract`](skills/web-api-error-contract) | 修「前端只报网络错误 / Unexpected token ... is not valid JSON」这类前后端错误契约不一致的问题，并统一 API 错误格式。 |
| [`sspanel-purchase`](skills/sspanel-purchase) | 在 SSPanel-UIM 机场/游戏加速器面板上完成登录、查余额、充值下单（微信/支付宝扫码出二维码）、等待到账、扣余额购买套餐的完整流程。 |
| [`skill-install-check`](skills/skill-install-check) | 已安装技能自检：装完技能（或重启后）用一条命令确认到底装没装上。`scripts/check_skills.py` 纯标准库跨平台，逐层核验「目录存在（含软链断链）→ SKILL.md 存在 → frontmatter 合法（顶层 name 与目录名一致、description 非空且 ≥30 字、description_zh/en 不在 metadata 下、LF 换行）→ 目录内 .py 内存 compile 通过 → 已登记冒烟（protocol-orchestrator 的 route.py 判型）」，并区分「文件在 / 已启用 / 能触发」三层；支持全量扫描（自动跳过无 SKILL.md 的普通目录与 `*__skillhub` 备份目录）、指定技能名、`--dir` 指定目录与 `--json` 机器可读输出，退出码 0/1/2 可接 CI；只读不改技能目录、不落 `__pycache__`。附判定口径与失败项 → 原因 → 处理对照表。 |

### 电商与物流

| 技能 | 说明 |
|---|---|
| [`pdd-logistics`](skills/pdd-logistics) | 拼多多手机 H5 订单物流与取件码：在虚拟桌面/真实有头 Chrome 里用手机号+短信验证码登录一次（H5 无扫码登录）→ CDP 导出 Cookie（`PDDAccessToken`）→ 纯 HTTP 请求服务端渲染的 `orders.html` 与 `goods_express.html` 并解析 `window.rawData`，**1.7 秒**拿完订单列表、快递公司、单号、轨迹与取件码（`store.cabinetData.code`，`traces[].pc` 同值）；物品名自动取简称 `shortName`（去掉开头营销词后取前 8 个字，含英文按整词，如「谷歌 Chromecast」「OPPO VOOC闪充充电器」）。`pdd_check.py` 一条命令完成重导 Cookie → 体检 → 过期时在窗口弹出手机登录页等用户登录 → 提取（默认 `--refresh --wait 900`）；支持 Windows 虚拟桌面（`start_cdp_chrome.bat`）与 Linux VNC/Xvfb 服务器（`start_cdp_chrome.sh`，已在 ARM Debian 12 + Xvfb 实测通过：全新 profile 自动切中国大陆 +86、真实点击展开表单，经「安全验证选收货人/地址」登录成功后提取 1.86s）。**多账号**：登录态是单个 `PDDAccessToken`，同 profile 只能登一个号，所以每账号独立环境——`PDD_ACCOUNT=<name>`（或 `--account <name>`）自动派生数据目录 `~/.pdd-logistics/accounts/<name>/`、独立 profile 与 CDP 端口（default 9444，新号 9445 起写入 `accounts.json` 固定，Linux 窗口横向并排）；`pdd_accounts.py list` 看账号状态，`pdd_all.py` 顺序批量提取并汇总 `~/.pdd-logistics/all_accounts.md`（实测两账号 default+b 共 6.7s，其中 b 账号 10 单 9 个取件码）。含实测坑：H5 无扫码入口、bash 起有头 Chrome 1 秒退出、命令行 `--user-agent` 含空格被拆成多个网址、9222 被用户 Chrome 占用、`local-network-access` 权限弹窗挡表单（原生 UI 需点一次 Block）、海外 IP 默认地区为当地需切中国大陆 +86、`el.click()` 点「手机登录」不生效需真实鼠标点击、协议要勾 `i.agreement-icon`、新设备会进 `psnl_verification.html` 安全验证、`Storage.getCookies` 只在 browser 级 CDP 会话可用、多多买菜（`PO-` 单）详情被服务端拦（活动太火爆，纯 HTTP 同样拿不到，提货码只能 App 看）。 |
| [`pdd-virtual-device-login`](skills/pdd-virtual-device-login) | 纯 Python 自造拼多多 App 完整设备指纹（etag/pdd_id_v1/lat/api_uid/mobile_id + Unicorn 离线执行 `libpdd_secure.so DeviceNative.info4` 现算 `anti-token`），走 `/api/sigerus/mobile/code/request` 发码与 `/api/sigerus/login_mobile` 短信登录，拿到独立 `access_token` 后不连 ADB、不借 App 签名、不依赖抓包文件即可调用订单、物流、多多果园领水滴/浇水/助力任务；浇水已复现 App 真实参数可真实涨进度，含新号 App 激活树苗五步 SOP 与 `tree-check` 判定、RC4 指纹算法、SO 符号地址、`tubetoken` 轮换链、`54001/40006/920002/40003` 排障与完整踩坑清单。 |

### 移动抓包与协议逆向

| 技能 | 说明 |
|---|---|
| [`android-hotspot-capture`](skills/android-hotspot-capture) | Windows 开移动热点抓安卓 App 包与协议逆向全流程：自动安装/修复 Wireshark、Npcap、VC++ 1603（用 vs/18 的 14.52 版）与 pktmon 免安装备选；按 `InterfaceGuid` 匹配热点虚拟网卡（避开 `InterfaceIndex` ≠ `tshark -D` 序号与中文接口名坑）；无线调试配对、APK/split 提取与安装注意；Root 机自动对齐版本部署 frida-server（回环监听 + adb 自动分配本地转发端口），用 Frida 17 keylog 不装 CA 解密 HTTPS（兼容 Frida 17 无 `getGlobalExportByName` / 多进程自动重挂 / 默认 detach 保活 App）；`--keylog` 抓包与密钥同步启停并自动解密出域名排行与 HTTP/1.1+HTTP/2 摘要；自带 native socket 追踪、Frida 17 Java bridge esbuild 自动打包运行器、Cipher/Mac/MessageDigest 加解密 hook 与 RPC 主动调用、androguard DEX 检索工具，附全套踩坑手册、JNI 索引与登录链/签名/设备指纹逆向方法论。 |
| [`kuaishou-nebula-coins`](skills/kuaishou-nebula-coins) | 快手极速版（NEBULA，`14.11.40.12202`）纯 Python 签到、宝箱、看视频红包、推送签到、商城浏览、吃饭补贴、睡觉/起床打卡、连续打卡每日签到、直播多阶段（`61199`/`61244`）、同城/短剧/直播挂件、Kepler 内层直报与收藏/评论纯回执（`20040`/`20039` 零社区留痕）领金币：自带 Unicorn SO 离线签名（`sig`/`__NS_sig3`/`__NS_xfalcon`/`kas`）与最小化 APK，本地 Node 跑 `Jose` VM 生成 H5 `__NS_sig4`（无 node 自动跳过），`daily_extra_state.json` 按北京时间幂等防重。随包内置 `deploy/nas/` 编排器：v1.4.0 起支持多账号一号一独立目录/锁/日志/当日状态/独立代理（`KS_PROXY`）/回执开关，`--all` 串行随机错峰、10007 单号熔断、`accounts-doctor` 指纹撞车体检与 `init-account` 一键导入；**v1.5.0 新增 `scripts/ks_fingerprint.py` 独立虚拟设备指纹与免短信绑定**：离线生成 8 款真实机型自洽 profile（同步 `build_props`/`sys_props` 进 Unicorn 签名器，官方默认 `kaw`、`R_I_N_I` 初始画像、移除 `pUid` 防 preUserId 泄漏），用非主号子号已有 `quickloginToken` 调 `quickLogin` 换取服务端在新指纹上签发的 token，支持 `bind-fingerprint`/`gen-fingerprint`/`rebind-token`（保持 `did` 不变刷新）/`set-enabled`；硬编码接口白名单、绝不包含任何短信接口、遇 `400023`/滑块单次即停不重试、主号硬保护、绑定失败零落盘、验证失败自动禁用。任务客户端 `ks_coins.py` 不含任何登录/短信接口、Cookie 仅内存不落盘；明确不投币、不押注竞猜、不抽扣币转盘、不查征信借款、不碰第三方回调、不上报步数、不碰提现（`137`）与搜索 `176`；2026-12-30 实测单账号原生新任务 `totalCoin` `14395 → 24090`（+9695 逐笔到账）。v1.5.1 附带 `tools/u999/` 真机 XSpace（user 999）独立指纹 Frida harness、单次防重发登录抓包与内存会话凭证三件套离线组装自检工具（须显式 `KS_ADB_SERIAL`、不含短信重试、凭证只留本地） |

| [`protocol-orchestrator`](skills/protocol-orchestrator) | 协议还原调度中枢：把「把接口/页面交互变成可重复脚本」这类需求拆成多技能架构——先归口（形态/授权/产物/时间盒，授权门落 `work/<case>/scope.md`），再用 `scripts/route.py` 按 `references/routing.json`（强 +3 / 弱 +1 / 否决出局 / 阈值 3 / 平票外层优先）判型，路由到 `protocol-recovery`（接口签名）、`captcha-handling`（人机校验）等专项，专项缺失按模板就地生成或回落通用六步兜底；统一下发三段交付契约（本地运行→协议回放→验收报告）与检查点；含环境层四态阶梯（纯算法/代码执行/补环境/浏览器取证）、移动端判层、证据四标签与负结果判定、工作台装载自检、批量采集节奏、熔断规则（连续 403/限制登录/实名扫脸立即停机）。15 份 references 覆盖判型表、交付契约、授权门、经验回写与 AI 协作边界。 |
| [`protocol-recovery`](skills/protocol-recovery) | 接口协议与客户端行为复原方法论：用「AI 接管环境 + 最少人工样本 + 单变量差分 + 逐字节验证」把签名参数、加密字段、会话 token 与挑战式交互还原成纯协议实现。七步每步带检查点：接管环境（浏览器控制 + 抓包代理 + 改包重放）→ 采 3 组样本（2 成功 + 1 故意失败）→ 差分定位（`scripts/sample_diff.py` 统计字段形态 + 单变量扰动找强校验字段）→ 算法还原（前端钩子/解包/frida/黑盒拟合哈希与分组加密）→ 逐字节验证（`scripts/sign_verify.py` 要求离线 100% 一致 + 在线连续 ≥12 次）→ 纯协议固化（抄 `assets/protocol_client_template.py`，补环境只作退路）→ 迁移复用。覆盖网页、小程序/APP、native、黑盒四类目标，附七条原则与授权/合规边界。 |
| [`captcha-handling`](skills/captcha-handling) | 人机校验对齐（滑块拖拽 / 点选 / 字符 / 无感风控）：第一原则是优先降触发率（环境一致性、请求频率、会话复用）而不是堆通过率。五步：归口（授权/账号/产物 + 必现还是偶发）→ 判型（无感类立即转环境层，不在本技能里耗）→ 录 ≥3 次成功交互（起点终点坐标、采样点与时长、设备环境、判定字段）→ 参数化（位移由几何算出、时长落在成功区间且不恒定、保留「快—慢—微调」轨迹形状、事件序列与顺序对齐，验收标准为连续 10 次轨迹两两不同且都能过）→ 对照固化（参数与结果逐次记录、失败归因，接三段交付）。附 `references/forms.md` 录制字段清单与 `references/diagnostics.md` 失败归因、通过率口径与验收报告模板；明确不接打码平台、不做批量注册/撞库。 |
| [`protocol-trio`](skills/protocol-trio) | 协议还原三件套统一入口：把 `protocol-orchestrator`（调度）、`protocol-recovery`（接口协议还原）、`captcha-handling`（人机校验对齐）合成一个技能，装这一个等于装三个。`scripts/trio.py`：`plan` 复用 `routing.json` 打分判型（主模块 / 跨层子流程 / `--all` 全链阶段 / 移动端分支，支持 `--json`），`list` 列内置模块，`check` 9 项自检；三模块完整正文随包内置在 `modules/<name>/MODULE.md`，触发后只加载命中的模块正文以保持上下文隔离；统一主流程「归口授权 → 判型 → 分派 → 三段交付 → 经验回写」+ 11 条公共铁律。原三件套独立技能保留在仓库中，本技能为合并入口。 |

### 邮箱

| 技能 | 说明 |
|---|---|
| [`netease-mail-master-wzp`](skills/netease-mail-master-wzp) | 纯 Python 复刻网易邮箱大师（`com.netease.mobimail` 7.19.1）的 WZP 二进制协议，不依赖 IMAP/SMTP 收发 126/163 邮箱：`wzpa:loginone` 账号密码登录拿 `sid/cookie/host`，走 `serviceId=128` 的邮件 RPC 列文件夹/列邮件/取摘要/读 `text`+`html` 正文，`mbox:compose` 两步发信（deliver/save 草稿/schedule 定时）、删除、移动；新设备自动 `wzpmmc:appinit`（svc=152）登记 `masterfp/sdid` 避开 `OM_RETURN_RISK` 风控。含 key 201 握手 + `RSA_PUBKEY_MD5`、AES-128-CBC 固定 IV、`getMessageData` 流式分块等协议细节，以及带限速/错误分类/遇风控停止的多账号批量登录脚本。 |

### 账号注册

| 技能 | 说明 |
|---|---|
| [`us-apple-id-signup`](skills/us-apple-id-signup) | 在云端浏览器注册美国地区 Apple ID：助手填非密码资料（美国地区可配 +86 手机号），密码、图片验证码与邮箱/手机验证码由用户本人通过安全输入完成，最后核对地区与双重认证受信任号码。 |
| [`apple-id-account`](skills/apple-id-account) | Apple ID 账户管理：改邮箱（加新→验证→设主→删旧）、加/删手机号、改密码、改密保（发货格式 朋友/工作/父母）、开双重认证、查账户安全状态。云端浏览器 CDP + 浏览器内 fetch 混合：写操作走 UI（Apple 写 API 有 CSRF+设备指纹）、查询走 fetch 快 5-8 倍；密码经 stdin 传递不落盘。含 React 表单 setter、完整 pointer 事件、模态弹窗清理等实测坑。 |
| [`muse-signup`](skills/muse-signup) | 自动注册 Meta Muse（muse.ai）账号：临时邮箱收验证码，随机生成生日、英文姓名与密码；在远端美国主机的 Chromium 里先直连提交注册（避开 WARP 共享 IP 的 `registrationBlocked` 风控），再用同一 profile 切 WARP 代理通过地区校验进入应用。含 WARP 只能 `mode proxy` 连接（否则断 SSH）等实战坑。 |
| [`muse-invite`](skills/muse-invite) | 用另一个已登录的 Muse（muse.ai）账号兑换邀请码：切换远端主机 Chromium profile（WARP 代理）→ 查 `/api/hatch/invite` 拿邀请码 → 调 `/api/hatch/invite-code/redeem` 兑换 → 校验双方 `uses_left` 减 1、`has_redeemed_invite_code` 变 true。含失败 reason 对照表（already_redeemed / used_up / window_expired 等）与 profile 未登录时的重新登录流程。 |
| [`temp-mail-otp`](skills/temp-mail-otp) | 用自建 Cloudflare 临时邮箱提供「拿地址 → 收信 → 提取验证码」的能力，全程 HTTP 接口（`urllib`，零第三方依赖），不用浏览器点击。含一键创建邮箱并保存 jwt、轮询等码、按发件人/主题/关键词过滤；验证码解析用「关键词锚点 + 就近 + 噪音剔除」，能避开 CSS 色值 `#141823`、邮编 `CA 94025`、年份等假数字，支持 4/6/8 位、带空格、带连字符与前导零。附 `/admin/mails` 兜底通道（jwt 丢失时仍可读信）与完整接口契约。 |

## 约定

- **`SKILL.md` 是唯一入口**，frontmatter 必须带 `name` 和 `description`（`install.sh` 会校验，缺了直接跳过）。
- **`description` 写触发条件，不是功能简介**。助手靠它判断该不该用这个技能，所以要写清楚「用户说哪些话时用」「什么情况下**别**用」。
- **凭据不进仓库**。真实账号密码、Cookie、Token 放各自技能目录的 `config.json`，只提交 `config.example.json`；根 `.gitignore` 已排除 `config.json`、`*.log`、`qr*.png`、`.env`。
- **脚本要能独立跑**。技能里的 `scripts/*.py` 应该是纯命令行可执行的，不依赖助手上下文，这样排障时能直接 `python xxx.py --help`。

## 目录结构

```
skills-hub/
├── scripts/install.sh          # 安装脚本
├── skills/
│   └── <skill-name>/
│       ├── SKILL.md            # 必填：触发条件 + 铁律 + 用法
│       ├── scripts/            # 可执行脚本
│       └── references/         # 接口文档、排障手册
└── README.md
```

## License

见 [LICENSE](LICENSE)。
