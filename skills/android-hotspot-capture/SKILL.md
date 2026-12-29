---
name: android-hotspot-capture
description: "Windows 开移动热点抓安卓手机 App 流量与协议逆向全流程：安装/修复 Wireshark、Npcap、VC++ Redist（1603）与 pktmon 免安装抓包，定位热点虚拟网卡（区分 Windows InterfaceIndex 与 tshark 序号），无线调试 adb pair/connect、APK/split APK 提取与多包安装，Root 机部署匹配版本 frida-server 并用 Frida 17 TLS keylog（SSL_CTX_set_keylog_callback）不装 CA 解密 HTTPS，非 Root 代理 CA 边界，原生 socket 追踪非标准协议，Frida 17 Java bridge 编译与 Cipher/Mac/MessageDigest 加解密 hook、RPC 主动调用加密函数，androguard 检索 DEX 定位签名/加密算法。当用户说「开热点抓包」「抓手机 App 的包」「安装抓包软件/Wireshark/Npcap」「热点抓包没流量/解不开 HTTPS」「keylog 抓密钥」「分析 App 接口/签名/sign/加密算法」「Frida hook Java/native 加密」「提取手机 APK 逆向协议」「还原私有 TCP 协议」时使用。不用于入侵他人设备或抓取未授权账号流量。"
description_zh: "Windows 移动热点抓包、抓包软件安装修复、Root Frida keylog 解密 HTTPS、非标准协议追踪、Java 加解密 hook/RPC 与 DEX 签名逆向的一体化流程。"
description_en: "End-to-end Android app traffic capture on a Windows mobile hotspot: Wireshark/Npcap/VC++ setup, pktmon fallback, Root frida-server + TLS keylog decryption, socket tracing, Frida 17 Java crypto hooks/RPC, and DEX signature reverse engineering."
license: MIT
agent_created: true
metadata:
  version: 1.0.0
  display_name: 安卓热点抓包与 App 协议逆向
  display_name_en: Android Hotspot Capture & Protocol RE
  author: joe12801
  tags:
    - android
    - hotspot
    - wireshark
    - tshark
    - pktmon
    - frida
    - tls-keylog
    - reverse-engineering
    - dex
    - crypto
---

# 安卓热点抓包与 App 协议逆向

把「Windows 开热点 → 手机连入 → 装抓包工具 → 按 Root/非 Root 选解密路线 → 抓包与 keylog 同步采集 → 域名归类 → Java/native 加解密定位 → DEX 验证 → 还原协议」整套实战流程标准化。优先直接调用 `{baseDir}/scripts/` 下已验证的脚本，不要每次从零重写临时脚本。

## 一、安全与账号铁律（每次动手前先读）

- **只抓本人或明确授权的设备与账号**。开热点后留意连入设备，发现陌生设备立即改热点密码或在系统设置中断开。
- **绝不点目标 App 内的「退出登录」**。很多 App（尤其短视频/内容类）退出后要求短信验证码才能重新登录，会直接打断实验并可能触发风控。要清内存态加密缓存，只做「切后台再进」「杀进程重开（先告知用户）」，不做退出登录、不清除 App 数据（除非用户明确确认）。
- **多设备强制指定序列号**：`adb devices -l` 看到多台设备时，所有 `adb` 命令和本技能脚本都显式带 `-s <serial>`（脚本 `--serial`）。未指定时脚本也会主动报错列出设备，不要绕过。
- **凭据与抓包产物不进仓库、不贴聊天**：`*.pcapng`、`*.keylog.txt`、`session*.json`、Cookie、`BDUSS`/`STOKEN`/`skey`、密码、短信验证码、私钥都属于敏感凭据。解密摘要与反汇编落本地文件后用 Read/Grep 按需读，不要整段 cat 到对话里。脚本不会打印 keylog 密钥行，也不要手动去打印。
- **Frida 退出默认 detach 保活 App**：本技能的 `tls_keylog.py`、`java_agent_runner.py`、`sock_trace.py` 结束时默认 `detach()`，不像旧教程脚本那样 `dev.kill(pid)` 杀掉 App。只有用户明确要求时才加 `--kill-on-exit`。
- **frida-server 默认只监听手机回环 `127.0.0.1`**，经 `adb forward` 给 PC 用；非必要不要改成 `0.0.0.0`（局域网任何人都能连上注入）。抓完按需执行 `frida_server_ctl.py stop`。
- **改动可恢复**：临时 `setenforce 0`、代理设置、hosts、热点开关、安装的软件，结束前向用户说明改了什么并恢复（SELinux 重启自动恢复 enforcing）。
- **遵守法律与平台规则**：产出协议客户端后先低频只读验证，遵守目标服务条款，不批量撞库、不绕过他人账号安全机制。

## 二、第 0 步：快速选型决策树

先问清或查明三件事：**① 手机有没有 Root（`su` 可用或 Magisk）？② 目标流量是标准 HTTPS，还是私有 TCP/UDP/自有加密？③ 目标是只看域名/时序，还是要接口明文与参数？**

```
目标：看某个安卓 App 的网络行为
│
├─ A. 只想知道「连了哪些服务器 / 什么时候发请求 / 大概多少流量」
│    └─ 非 Root 即可：Windows 热点 + tshark（无需 keylog）
│       看 DNS + TLS SNI + 目的 IP + 流量时序。热点虚拟网卡选对即可成功。
│
├─ B. 想看 HTTPS 明文（URL、Header、Body），且 App 走系统 BoringSSL/Conscrypt 或 Cronet 等标准 TLS 栈
│    ├─ 有 Root（推荐，成功率最高、不用装 CA、不怕证书固定 SSL Pinning）：
│    │    frida-server（版本 = PC frida 版本） + tls_keylog.py 抓 CLIENT_RANDOM
│    │    + tshark -o tls.keylog_file:... 离线解密（hotspot_capture.py record --keylog 一键完成）
│    │
│    └─ 无 Root：
│         方案 1（先试）：mitmproxy / Reqable 代理 + 用户 CA 证书。
│           边界：Android 7+（targetSdk≥24）App 默认不信任用户 CA（需 App networkSecurityConfig 放行或 debug 包）；
│           遇到 SSL Pinning 直接握手失败。此技能不提供绕过他人 App 安全机制的补丁包，优先建议用 Root 测试机。
│         方案 2：换一台可 Root 的测试机/旧手机/模拟器（注意部分 App 模拟器检测与架构差异）。
│
└─ C. 解开了 TLS 却没有 HTTP 明文，或根本不是 HTTP（长连接私有二进制、自定义加密 TCP/UDP）
     ├─ 先跑 sock_trace.py：看 socket 层对端 IP:端口、收发时序、帧头长度字段、心跳间隔、是否加密高熵。
     ├─ Java 层加密 → java_agent_runner.py + java_crypto_agent.js 抓 Cipher/Mac/MessageDigest 的 key/iv/输入输出，
     │   或用 RPC 主动调用 App 自身的加密/签名函数。
     └─ Native（.so）层加密 → DEX 找 System.loadLibrary / native 方法声明 → IDA/Ghidra/r2 或 Frida Interceptor
         定位 pack/unpack/encrypt 导出或 JNI 注册函数（详见 references/frida17_java_and_native.md）。
```

**关键认知（避免白忙几小时）**：
1. 现代 HTTPS 全是 **ECDHE 前向保密**，导出服务器 RSA 私钥**解不开**抓包流量，必须用客户端/服务端导出的会话密钥（NSS keylog 的 `CLIENT_RANDOM`）。
2. TLS keylog 只能解开 **TLS 这一层**。如果业务在 HTTPS body 里又做了一层 AES/RSA/自定义序列化（双层加密），解开 TLS 看到的仍是密文/Base64/hex，这时必须走 Java/native 加解密 hook。
3. Frida `SSL_CTX_set_keylog_callback` 只对 **hook 生效之后新建的 TLS 连接（SSL_CTX）** 输出密钥。已经建立并复用的长连接不会补发 keylog——所以抓登录/启动接口要用 `--mode spawn`（或确认可重启后先杀进程再抓），或抓之前让 App 触发新连接。

## 三、标准作业流程

约定下文 `SCRIPTS="{baseDir}/scripts"`（在 shell 里替换成实际绝对路径执行；Windows PowerShell 用 `$env:SCRIPTS` 或直接写全路径）。所有脚本均支持 `--help`。

### Phase 1：环境与抓包软件安装（Windows）

1. **只读体检**（检查热点网卡、tshark、Npcap、adb、Python `frida`/`androguard` 是否就绪）：
   ```bash
   python "{baseDir}/scripts/hotspot_capture.py" doctor
   ```
2. **安装 Wireshark / Npcap（自动处理 1603 与 VC++ 版本坑）**：
   ```bash
   python "{baseDir}/scripts/hotspot_capture.py" setup-tools --with-npcap
   ```
   - 原理与手工兜底：winget 包 `WiresharkFoundation.Wireshark` 首次安装常返回退出码 **1603**，原因是系统 VC++ Redist（如 14.40/14.44）低于 Wireshark 要求的 **14.52.37025**。`setup-tools` 会自动下载 `https://aka.ms/vs/18/release/vc_redist.x64.exe`（注意 `vs/17` 目前只有 14.44，不够用）并执行 `/install /quiet /norestart`（返回码 `0/3010/1638` 都算成功），然后重试 winget。
   - 安装 Wireshark 时若 Npcap 未装上，单独 `winget install --id Insecure.Npcap -e` 或重跑带 `--with-npcap` 的命令。Npcap 驱动安装/升级后若接口列表为空，重插网卡或重启一次。
   - **下载慢/被墙**：需要给 `winget` 配代理，或给 `setup-tools --proxy http://127.0.0.1:端口` 传本机代理用于下载 VC++ 安装包。
3. **免安装备选：系统自带 pktmon**（没管理员权限装 Wireshark、或临时应急时可用；抓包仍需管理员）：
   需要管理员 PowerShell（在本环境中直接调用 PowerShell 工具，不要在 Bash 里嵌套调用 `powershell` 命令——会被安全策略拦截）。完整命令序列见 `references/troubleshooting.md` 第 4 节。
4. **ADB 准备**：确认 `adb version` 可用（脚本会在 PATH、`C:\platform-tools\adb.exe`、Android SDK platform-tools 中自动查找，也可 `--adb` 指定）。装 Python 依赖：`python -m pip install frida frida-tools androguard loguru pyyaml`。

### Phase 2：开启 Windows 移动热点 & 手机接入

1. **开启移动热点**（Win10 22H2 常见坑）：
   - 老命令 `netsh wlan start hostednetwork` 在「支持的承载网络: 否」的机器上直接失败。**改用系统「设置 → 网络和 Internet → 移动热点」打开**（走 Wi-Fi Direct 虚拟适配器，无需承载网络支持）。可用 `ms-settings:network-mobilehotspot` 打开设置页让用户点一下，或指导用户手动开启。
   - USB 无线网卡（例如部分 8188GU）可能只能当客户端不能发热点，但**机器自带主网卡开热点**通常可行；手机 USB 共享网络/另一块网卡做上行也不影响开热点。
   - Windows 移动热点网关默认是 `192.168.137.1`（ICS）。手机连上热点后，在热点设置页「已连接的设备」里核对手机 IP（通常是 `192.168.137.x`），或用 ADB 查：
     ```bash
     adb -s <serial> shell ip -4 -o addr show wlan0
     ```
     注意：如果手机开了「随机 MAC / 私有地址」，重连热点后 IP 可能变化，抓包前重新确认手机 IP。
2. **验证抓包网卡定位正确（最容易抓空的环节）**：
   ```bash
   python "{baseDir}/scripts/hotspot_capture.py" find-iface
   ```
   - **必须抓 `192.168.137.1` 所在的「Microsoft Wi-Fi Direct Virtual Adapter」（热点虚拟网卡）**，不要抓物理以太网或手机上网用的客户端 WLAN（那里只有 PC 自己的流量）。
   - **Windows 的 `InterfaceIndex`（如 73）≠ `tshark -D` 的接口序号（如 5）**。`find-iface` 已按 `InterfaceGuid` 匹配 `tshark -D` 的 `\Device\NPF_{GUID}` 并直接返回设备路径，避开中文接口名（`本地连接* 13`）编码问题。抓包脚本默认自动调用这套定位，无需手填序号。

### Phase 3：无线 ADB、Root 检查与 APK 提取/安装

1. **连接手机 ADB**（优先 USB 一次配好，再转无线）：
   - USB 连接后：`adb -s <serial> tcpip 5555` → `adb connect <手机局域网IP>:5555`。
   - Android 11+ 无线调试（无需 USB 线、端口**不是** 5555）：手机「开发者选项 → 无线调试 → 使用配对码配对设备」给出 IP:配对端口 与 6 位配对码：
     ```bash
     adb pair <IP>:<配对端口> <配对码>
     adb connect <IP>:<连接端口>
     ```
     「连接端口」在无线调试首页，与配对弹窗端口不同。连上后 `adb devices -l` 确认。
2. **确认 Root 与包名**：
   ```bash
   adb -s <serial> shell "su -c id"          # 有 Root 返回 uid=0；无 Root 返回 permission denied / su not found
   adb -s <serial> shell getprop ro.build.type   # user 构建默认 ro.debuggable=0，不代表没 Root（看 su）
   adb -s <serial> shell pm list packages -3     # 列出第三方包，找到目标包名
   # 正在前台运行的 App 包名（部分 ROM 需 root 或 dumpsys 权限）：
   adb -s <serial> shell dumpsys activity activities | grep -i ResumedActivity
   ```
   注意：在 Windows Git Bash 下 `grep` 可用；如果走 PowerShell 工具则改用 `Select-String`。
3. **提取目标 App 的 APK（含 split APK）到本地分析目录**：
   ```bash
   # 1) 查看所有 APK 路径（base.apk + split_config.arm64_v8a.apk + split_config.zh.apk 等）
   adb -s <serial> shell pm path <包名>
   # 2) 逐个 pull 到本地独立目录（例如 work/apks/<包名>/），不要 pull 到 git 仓库里
   adb -s <serial> pull /data/app/.../base.apk work/apks/pkg/base.apk
   ```
   - 没有 Root 也能 `adb pull` 已安装 App 的公开 APK（`/data/app/...` 的 apk 文件通常 world-readable），但 **`/data/data/<包名>/shared_prefs` 私有目录必须有 Root** 才能读。
   - **APK 要装进技能目录之外的临时工作目录**，体积可能几十~几百 MB，切勿拷进 `skills/` 目录导致打包超限。
4. **安装 APK 注意事项**：
   - 多 split 包必须用 `adb -s <serial> install-multiple base.apk split_config.arm64_v8a.apk ...` 一起装，只装 `base.apk` 会报缺 split 或 `INSTALL_FAILED_MISSING_SPLIT`。
   - 若与手机已有 App **签名不一致**报 `INSTALL_FAILED_UPDATE_INCOMPATIBLE`：**先停下来告知用户**，卸载重装会清空该 App 的本地登录态和草稿！优先换一台测试机/模拟器，或用与原版相同签名的包。
   - 降级安装加 `-d`（部分 ROM 仍拦截降级，先备份或换机）。

### Phase 4：抓包与 TLS Keylog 实战

所有抓包产物统一放在**当前工作区外的专用工作目录或工作区非 git 子目录**（例如 `./captures/`），确认 `.gitignore` 已排除 `*.pcapng` 与 `*.keylog.txt`。

#### 路线 A：非 Root 纯抓包（看域名、SNI、时序、流量分布）

```bash
python "{baseDir}/scripts/hotspot_capture.py" record \
  --serial <adb序列号> --duration 60 \
  --work-dir ./captures --package <包名>
```
- 不给 `--phone-ip` 时脚本会通过 `adb -s <serial> shell ip -4 -o addr show wlan0` 自动查手机 IP 并生成 BPF `host <IP>` 只抓这台手机；查不到时退化为热点 `192.168.137.0/24` 网段，除非显式加 `--allow-all-traffic`。
- 抓包期间让用户在手机上操作目标功能（冷启动、进入某页面、点某个按钮），每步记下大概时间点，方便和请求一一对应。

#### 路线 B：Root 机 TLS keylog 解密 HTTPS（推荐主流程）

1. **部署并启动 frida-server（版本自动对齐 PC `frida`）**：
   ```bash
   python "{baseDir}/scripts/frida_server_ctl.py" check --serial <serial>
   python "{baseDir}/scripts/frida_server_ctl.py" start --serial <serial> --download
   # 国内拉 GitHub 慢可加：--proxy http://127.0.0.1:<本机代理端口>
   ```
   - `start` 会把匹配 PC `frida.__version__` 的 `frida-server` push 到 `/data/local/tmp/frida-server`，以 `-l 127.0.0.1:27042 -D` 在手机上监听，然后用 `adb forward tcp:0 tcp:27042` 自动分配 PC 本地空闲端口（多手机互不冲突），最后输出：
     `FRIDA_ADDR=127.0.0.1:<本地端口>` 与 `--frida-addr 127.0.0.1:<本地端口>`。
   - **记下这个地址**，后面所有 `--keylog` / Java agent / sock_trace 命令都要带上 `--frida-addr 127.0.0.1:<本地端口>`（或者先在当前 shell 里 `export FRIDA_ADDR=127.0.0.1:<本地端口>`）。
   - 若 `attach` 失败或进程枚举异常且怀疑 SELinux 拦截，可追加 `--permissive --restart`（脚本会打印提醒，重启手机自动恢复 enforcing）。

2. **一键同步抓包 + keylog + 自动解密摘要**：
   - 想抓**启动/登录阶段的新 TLS 连接**（keylog 只对 hook 后新连接有效，冷启动最稳）：
     先征得用户同意重启目标 App（`adb -s <serial> shell am force-stop <包名>` 只是结束进程，**不是退出登录**，多数 App 重开仍保持登录；个别 App 如有异常则改为手动点图标冷启动），然后用 `--keylog-mode spawn` 让 Frida 拉起并挂钩子。
   - 只想抓**当前已运行 App 的后续新请求**，不想重启 App：用 `--keylog-mode attach`（默认 `auto` 会优先 attach 已存在进程，可能漏掉已建立的长连接复用请求，见下方排查）。
   ```bash
   export FRIDA_ADDR=127.0.0.1:<本地端口>   # PowerShell: $env:FRIDA_ADDR="127.0.0.1:<本地端口>"
   python "{baseDir}/scripts/hotspot_capture.py" record \
     --serial <serial> --package <包名> --keylog \
     --keylog-mode spawn --duration 90 \
     --extra-bpf "not udp port 443" \
     --work-dir ./captures --frida-addr 127.0.0.1:<本地端口>
   ```
   - `--extra-bpf "not udp port 443"`：屏蔽 QUIC（UDP 443）流量，**促使很多 App 回退到 TCP TLS**，避免走 QUIC 导致 keylog/tshark 解不出 HTTP（QUIC 的密钥导出与 TLS over TCP 不同，且部分 Cronet QUIC 不走该 hook 点）。
   - 脚本会自动：定位热点网卡 → 启动 tshark（`-n -s 0 -a duration`）→ 并行拉起 `tls_keylog.py`（共享 `stop.flag` 同步停止）→ 结束优雅停 tshark → 自动调用 tshark 带 `tls.keylog_file` 解密并生成 4 个产物：
     - `*.pcapng`：原始抓包（含加密流量）
     - `*.keylog.txt`：NSS keylog（`CLIENT_RANDOM ...`，敏感，妥善保管）
     - `*.pcapng.phs.txt`：协议分层统计（Protocol Hierarchy）
     - `*.pcapng.domains.txt`：**SNI / Host 域名频次排行**（先读这个！）
     - `*.pcapng.http_summary.txt`：解密后的 HTTP/1.1 与 HTTP/2 请求/状态行摘要

3. **已有 pcapng 想重新解密/换 keylog 再解一次**：
   ```bash
   python "{baseDir}/scripts/hotspot_capture.py" analyze --pcap ./captures/xxx.pcapng --keylog ./captures/xxx.keylog.txt
   ```

4. **单独跑 keylog（例如先只研究密钥导出或配合外部抓包）**：
   ```bash
   python "{baseDir}/scripts/tls_keylog.py" --package <包名> --out ./captures/keylog.txt \
     --frida-addr 127.0.0.1:<本地端口> --mode auto --duration 120 --append
   ```
   - `--proc-name` 可精确指定子进程（如 `--proc-name com.example.app:push`），不传则自动覆盖主进程和所有 `<包名>:*` 子进程并每 2 秒扫描新进程/PID 变化。
   - `--module` 追加自定义 TLS so 关键字（默认已匹配 `ssl|cronet|conscrypt|boring|javacrypto|openssl`，不区分大小写）。

### Phase 5：读明文、域名归类与加解密定位

#### 5.1 域名与流量分类（先做，别一上来扎进单个请求）

读 `*.domains.txt` 与 `*.http_summary.txt`，把域名分成几类，**聚焦业务域名，忽略背景噪音**：

| 类别 | 常见特征 | 处理方式 |
|---|---|---|
| 核心业务 API | 自有主域名、`api.*` / `passport.*` / `*.com` 业务子域，请求带业务参数/token | **重点分析** |
| 账号/登录认证 | `passport`、`oauth`、`account`、`login`、`captcha`、`safe` 等路径 | 单独还原登录链（见 `references/protocol_reverse_flow.md`） |
| 图片/视频/下载 CDN | `cdn`、`video`、`img`、`vod`、`oss`、`cos`、`pstatp` 等大流量域名 | 通常只是媒体分发，初期可排除 |
| 统计/埋点/推送/广告 | `umeng`、`adjust`、`appsflyer`、`crashlytics`、`doubleclick`、`gecko`、`push`、`sensorsdata` | 标记为背景噪音，分析时过滤掉 |
| 系统/ROM 服务 | 厂商 push（小米/华为/OPPO/vivo）、系统时间校准 | 忽略 |

把 HTTP/1.1 与 HTTP/2 的完整请求头、body、响应体导出成文本（自动尝试 gzip/zlib 解压）：
```bash
python "{baseDir}/scripts/dump_streams.py" ./captures/xxx.pcapng \
  --keylog ./captures/xxx.keylog.txt \
  --out ./captures/http_dump.txt
# 只看某一条 TCP 流或自定义显示过滤器：
python "{baseDir}/scripts/dump_streams.py" ./captures/xxx.pcapng --keylog ./captures/xxx.keylog.txt --tcp-stream 12
```
然后在 `http_dump.txt` 上用 Grep 搜路径关键字（如 `login`、`init`、`sign=`、`token`），找到目标接口的请求方法、Content-Type、表单字段顺序、Header（`User-Agent`、`Cookie`、设备 ID 头）与响应 JSON 结构。

#### 5.2 参数还是密文？—— 判断加密发生在哪一层

- **明文参数 + 一个 `sign` / `sig` / `token` 字段**：典型「参数排序拼接 + 盐 → MD5/SHA/HMAC」，跳到 5.4 DEX 静态定位签名函数。
- **body 整体是 hex 或 Base64，长度是 16 的倍数（或固定块倍数）**：典型 AES/DES（ECB/CBC），或 RSA 分块加密（如 128/256 字节倍数块），用 5.3 Java 加密 hook 直接抓 `Cipher` 的 `keyHex/ivHex/inText/outHex`。
- **解开 TLS 后完全没有 HTTP，只有未知 TCP/UDP 包**：用 `sock_trace.py` 看 socket 层字节与目标端口，判断是私有二进制协议还是自定义加密隧道：
  ```bash
  python "{baseDir}/scripts/sock_trace.py" --package <包名> --mode attach \
    --frida-addr 127.0.0.1:<本地端口> --duration 60 --ports 80,443,8080,8443 \
    --out ./captures/sock.jsonl
  ```
  `sock_trace.py` 看到的是 socket 层的字节（若 App 在 send 前已自行加密，这里看到的也是密文）。它主要用于看**对端分布、长短连接分工、心跳周期、帧长度头、首包握手特征**；它带一个显式可选参数 `--force-reconnect-after <秒>`（默认关闭），会对命中端口的 socket 调 `shutdown` 强制重连以触发握手包——**会短暂打断 App 连接，非必要不用，用前先告知用户**。

#### 5.3 Java 层加解密动态追踪（Frida 17 必看：默认没有全局 `Java`）

Frida 17 默认不再内置 Java bridge，直接写 `Java.perform(...)` 会报 `'Java' is not defined`。本技能用 **`frida-java-bridge` + esbuild 打包成单文件 bundle** 解决，`java_agent_runner.py` 已全自动处理（首次运行自动在 `~/.cache/android-hotspot-capture/java_bridge_env` 安装 `frida-java-bridge@7.1.0` 和 esbuild，npm 官方源失败自动切 npmmirror）。

所有 Java agent 源码**第一行必须写**：
```js
import Java from 'frida-java-bridge';
```

- **一键跑内置加解密模板**（自动 hook `javax.crypto.Cipher`、`Mac`、`MessageDigest`，输出 keyHex、ivHex、算法/模式、输入输出 hex 与可读文本；自动做有界缓存防止内存膨胀）：
  ```bash
  python "{baseDir}/scripts/java_agent_runner.py" \
    --src "{baseDir}/scripts/java_crypto_agent.js" \
    --package <包名> --mode spawn \
    --frida-addr 127.0.0.1:<本地端口> \
    --duration 90 --out-jsonl ./captures/crypto_events.jsonl
  ```
  - 若加密在子进程（如 `:push`、`:remote`）执行，加 `--proc-name <完整进程名>`。
  - 事件很多时用 `--match "Cipher|AES|doFinal"` 过滤打印，完整数据始终写入 `--out-jsonl` 供离线检索。
  - 抓到一对确定的 `keyHex + inText/inHex + outHex` 后，立刻在本地用 Python `cryptography` 或 `pycryptodome` **离线复算比对**：密文一致才算真正定位了算法、模式（ECB/CBC/GCM）、IV 与填充（PKCS5/PKCS7）。不要只看 algo 名字就猜参数。

- **RPC 主动调用 App 的加密/签名函数（最快拿到 100% 一致签名，无需理解全部算法细节）**：
  在自定义 agent 里 `Java.perform` 调目标类的静态方法或单例方法，把结果通过 `rpc.exports` 暴露；`java_agent_runner.py` 支持加载后直接调 RPC 并自动重试（类未加载时常用）：
  ```bash
  python "{baseDir}/scripts/java_agent_runner.py" \
    --src ./work/my_sign_agent.js --package <包名> --mode attach \
    --frida-addr 127.0.0.1:<本地端口> \
    --rpc signparams --args '["k1=v1&k2=v2"]' --rpc-retries 8 --duration 20
  ```
  完整可复用的 RPC agent 模板、类延迟加载重试、`System.identityHashCode` 关联 Cipher 状态、以及 native 层 hook 方法见 **`references/frida17_java_and_native.md`**。

#### 5.4 DEX 静态检索（定位 sign 盐值、密钥常量、加密入口与 native 方法）

依赖 `androguard`（本技能已适配 `androguard 4.1.4` 的 `from androguard.core.dex import DEX`，自动 `logger.remove()` 屏蔽刷屏日志）。直接从 APK zip 内按自然序读取 `classes.dex / classes2.dex ...`，不必解压整包；支持多 `--apk`（含 split APK）和 dump 下来头部损坏需修复 sha1/adler32 的 `.dex`。

常用命令（`--apk` / `--dex-dir` 写在子命令前后都可以，脚本已做兼容）：
```bash
# 1) 按参数字段名/盐值关键字找引用方法（带前后 12 条指令上下文，完整结果落盘）
python "{baseDir}/scripts/dex_search.py" --apk base.apk find-string "sign_key" --context 12 --out ./work/hits_sign_key.txt
python "{baseDir}/scripts/dex_search.py" --apk base.apk find-string "sign" --class-prefix Lcom/example/ --limit 10 --out ./work/hits_sign.txt

# 2) 按调用点找谁调用了某个方法（直接搜指令片段 ->方法名(，比建全量 XREF 快得多）
python "{baseDir}/scripts/dex_search.py" --apk base.apk find-string "->encryptString(" --context 15 --out ./work/hits_callers.txt
python "{baseDir}/scripts/dex_search.py" --apk base.apk find-string "Ljavax/crypto/Cipher;->doFinal(" --context 15 --out ./work/hits_dofinal.txt

# 3) 按方法名列候选类（encrypt / sign / decrypt / getSign）
python "{baseDir}/scripts/dex_search.py" --apk base.apk find-method encrypt --class-prefix Lcom/example/ --limit 40

# 4) 看某个类的字段与指定方法完整 smali 反汇编（--method clinit 看静态常量初始化，--static-values 看常量数组）
python "{baseDir}/scripts/dex_search.py" --apk base.apk show Lcom/example/util/SignUtils; --fields --out ./work/SignUtils.txt
python "{baseDir}/scripts/dex_search.py" --apk base.apk show Lcom/example/util/SignUtils; --method doSign --max-ins 400
```
技巧：
- `find-string` 同时匹配指令原始输出 `get_output()` 和 `const-string` 还原的真实字符串，所以搜 `"->encrypt("` 或 `"sign_key"` 都能命中。
- `--class-prefix` 用 Dalvik 斜杠格式 `Lcom/baidu/...`（结尾带 `/`），能大幅提速并过滤第三方库噪音。
- **加固壳识别**：如果搜到的目标类方法里全是 `const-string` 为空、反射调用 `Class.forName` / `loadDex`、类名形如 `Lcom/netease/nis/wrapper/...` 或 `com.stub.StubApp`，说明 APK 加壳了。此时静态 DEX 看不到真实代码，两条路：
  ① **运行期内存 dump DEX**：Root + Frida 在 `DexClassLoader`/`InMemoryDexClassLoader` 或 `libart` 的 `DefineClass` 处 dump 真实 dex 到本地文件（这些 dump 出的 dex 有时 sha1/adler32 被抹或部分擦除，本脚本 `parse_dex` 自带 `fixed_header` 兜底修复，然后 `--dex-dir` 传入目录检索）；
  ② **不做静态死磕，直接动态 hook**：用 Java hook 抓 `String`/`MessageDigest`/`Cipher` 入参出参，或用 `Interceptor.attach` 跟 native 导出函数。

## 四、收尾恢复与成果固化

1. **收尾清理**（抓完或实验结束时逐项执行并告知用户）：
   - 停止 frida-server（可选）：`python "{baseDir}/scripts/frida_server_ctl.py" stop --serial <serial>`（若改过 `--local-port` 转发，用 `adb -s <serial> forward --list` 查看后用 `adb -s <serial> forward --remove tcp:<port>` 清理）。
   - 检查无残留 `tshark` / `tls_keylog.py` 后台进程（脚本正常结束会自动清理，异常中断时检查任务管理器）。
   - 如设过系统代理/Wi-Fi 代理、改过 hosts、开过 `setenforce 0`（重启恢复），确认恢复原状。
   - 是否关闭 Windows 移动热点：**先问用户**（有时用户还要继续用手机联网），不要擅自关掉导致用户手机断网。
2. **协议结论落盘规范**（方便新会话或后续写客户端接手）：
   - 在工作目录写一份 `PROTOCOL_NOTES.md`，记录：目标包名与**精确版本号**（`adb shell dumpsys package <包名> | grep versionName`）、域名分工表、接口 URL/方法/Header/参数顺序、签名公式（伪代码 + 1 组真实输入输出样例，注意样例里的 token/密码/手机号要脱敏）、加密算法模式与密钥来源（硬编码/服务端下发/握手协商/`shared_prefs`）、错误码表、风控与限速观察。
   - 会话 Cookie/token 与设备指纹（如 `cuid`/`zid`/`device_id`）只保存在本机非仓库目录（如 `~/.cache/<项目名>/`），权限收紧，不进 git、不进 Skill 目录。
3. **复用边界提醒（写纯 Python 客户端前必读）**：
   - 签名和加密参数正确只是第一步。服务端常校验 **设备指纹一致性**（同一账号频繁换 `cuid`/`device_id` 会触发验证码或封控，建议一账号固定一套设备指纹）、**IP/地域稳定性**（机房 IP 易触发滑块或 `400706` 类风控）、**请求时序与心跳**。
   - 先用**低频、只读接口**（如拉配置/列表）验证 Python 复刻是否被服务端接受；写操作（发消息、转账、删除）必须用户明确授权。
4. **沉淀专用 Skill 与新会话交接**：
   - 某个 App 的协议一旦跑通，按 `skill-creator` 规范为其新建独立技能（例如 `skills/<app>-protocol/`），把协议常量、字段表、脱敏后的 Python 客户端放进去，`SKILL.md` 里引用本技能作为「抓包与重抓方法」的前置参考。
   - 如果当前会话上下文变长，提醒用户：本技能已安装到用户级目录 `~/.workbuddy/skills/android-hotspot-capture/`，**开新会话后可直接说「用 `android-hotspot-capture` 技能继续分析某 App 的某某接口」**，新会话会自动加载技能列表（当前已打开的会话技能列表不会热刷新，但在当前会话里也可直接按本文件路径执行脚本）。

## 五、资源索引

### scripts/（命令行可直接运行，均支持 `--help`）

| 脚本 | 用途 | 关键子命令/参数 |
|---|---|---|
| `hotspot_capture.py` | Windows 环境体检、热点虚拟网卡定位、Wireshark/Npcap 安装与 1603 自动修复、同步抓包+keylog、自动解密摘要 | `doctor` / `find-iface` / `setup-tools` / `record` / `analyze` |
| `frida_server_ctl.py` | Root 机 frida-server 版本检查、自动下载解压匹配版本、push、启动（默认回环监听）、adb forward 与连接验证 | `check` / `start`（`--download --proxy --restart --permissive`）/ `stop` |
| `tls_keylog.py` | Frida 16/17 TLS keylog 采集器：自动发现并 hook 多进程/新 PID，流式去重写文件不打印密钥，结束 detach 保活 | `--package --out --mode {auto,spawn,attach} --proc-name --module --frida-addr --stop-file --append` |
| `keylog.js` | 被 `tls_keylog.py` 加载的 native hook（`Process.enumerateModules` + `enumerateExports` 找 `SSL_new` 与 `SSL_CTX_set_keylog_callback`，兼容 Frida 17） | 由 `tls_keylog.py` 自动注入，无需单独运行 |
| `dump_streams.py` | 从 pcapng（可选 keylog）导出解密后的 HTTP/1.1 与 HTTP/2 明文、Header 与 Body（自动解压 gzip/zlib） | 位置参数 `pcap`；`--keylog --tcp-stream --filter --out --max-body` |
| `sock_trace.py` | native libc socket 层追踪（`send/sendto/write`、`recv/recvfrom/read`、`connect` + `getpeername`），看非标准协议对端、帧格式与心跳 | `--pid` 或 `--package --proc-name --mode`、`--ports --duration --out --force-reconnect-after` |
| `java_agent_runner.py` | Frida 17 Java bridge 环境准备（自动装 esbuild + frida-java-bridge）、源码打包、注入运行、RPC 调用与 JSONL 落盘 | `--src` 或 `--bundle`、`--package` 或 `--pid`、`--rpc --args --rpc-retries`、`--match --out-jsonl` |
| `java_crypto_agent.js` | 即开即用的 Java 加解密追踪 agent（Cipher/Mac/MessageDigest 的 key/iv/输入输出），可直接用 `java_agent_runner.py --src` 编译运行 | 被 `java_agent_runner.py` 调用 |
| `dex_search.py` | 基于 androguard 的 APK/DEX 快速检索：找字符串/调用点、看类反汇编与字段初值、按方法名搜类，自动修复损坏 DEX 头 | `--apk`（可多次）/`--dex-dir`；子命令 `find-string` / `show` / `find-method` |

### references/（遇到对应问题或阶段时按需读取，不必一次全读）

| 文档 | 什么时候读 |
|---|---|
| `references/troubleshooting.md` | 热点打不开、抓不到包/抓错网卡、`InterfaceIndex` 与 tshark 序号不一致、中文接口名乱码、Wireshark 1603/VC++ 版本、pktmon 完整用法、ADB 无线调试端口、非 Root ECDHE 解不开、keylog 为 0、Frida 17 API 报错、加固壳与 QUIC 等所有踩坑速查 |
| `references/frida17_java_and_native.md` | 需要写自定义 Java hook/RPC 主动调签名函数（含类未加载延迟重试、byte[] 与字符串转换）、native 层加密/JNI 函数定位、`JNIEnv` 常用 vtable 索引时阅读 |
| `references/protocol_reverse_flow.md` | 拿到明文或部分密文后，系统性还原登录链与业务流程、识别 MD5/SHA/HMAC/RSA/AES/ECB 特征、提取 `shared_prefs` 密钥、处理设备指纹与风控限速、安全保存会话时阅读 |
