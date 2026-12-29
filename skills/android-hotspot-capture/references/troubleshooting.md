# 踩坑速查与排障手册（热点 / 抓包工具 / ADB / Root Frida / TLS 解密）

遇到异常先按本表对号入座，多数问题都是实测踩出来的确定结论，不要凭直觉反复重装或重启。

## 目录
1. 移动热点与网卡类
2. 抓包软件安装类（Wireshark 1603、Npcap、VC++）
3. 抓不到流量 / 抓错接口 / 接口名乱码
4. pktmon 免安装抓包完整命令序列
5. ADB 连接与无线调试类
6. 非 Root 解密边界与代理 CA 证书问题
7. Root / frida-server / Frida 17 类
8. TLS keylog 有文件但解不出 HTTP 的排查矩阵
9. APK 安装与加固壳类

---

## 1. 移动热点与网卡类

### 1.1 `netsh wlan start hostednetwork` 报「无法启动承载网络」或「不支持承载网络」
- **原因**：很多 Win10 22H2 + 新驱动机器执行 `netsh wlan show drivers` 显示 `支持的承载网络: 否`，旧的 hostednetwork 模式已废弃。
- **正确做法**：打开 Windows 系统「设置 → 网络和 Internet → 移动热点」（或在终端执行 `start ms-settings:network-mobilehotspot`）开启「移动热点」。它走的是 **Microsoft Wi-Fi Direct Virtual Adapter**，不依赖老的承载网络。
- **注意**：系统移动热点依赖 ICS（Internet Connection Sharing）服务与防火墙规则，开启后网关默认是 `192.168.137.1`。如果开启开关后几秒自动弹回关闭，检查「Internet 连接共享」相关服务（`SharedAccess`）是否被禁用，以及电脑当前联网的物理网卡是否勾选了共享（通常开移动热点会自动配好 ICS）。

### 1.2 8188GU 等 USB 无线网卡开不了热点
- 部分廉价 USB 网卡（如 RTL8188GU）驱动只支持 STA（客户端）模式，不支持 AP/SoftAP。
- **但抓包不要求这块 USB 网卡开热点**：只要机器内置主网卡或另一块支持热点的网卡能开「移动热点」即可；8188GU 可以只当客户端联网，热点虚拟网卡照样能抓到连入手机的流量。

### 1.3 手机连上了热点但上不了网 / IP 不在 192.168.137.x
- 先确认 PC 自身联网正常（ICS 会把手机流量 NAT 到 PC 的上行网卡）。
- 手机若同时开了「智能网络切换 / WLAN+」（检测到 Wi-Fi 质量差自动切回移动数据），会在 App 运行时偷偷用 4G/5G 发请求，导致你抓不到！**测试前在手机 WLAN 高级设置里关闭「自动切换到移动数据 / WLAN+ / 智能选网」，或临时关掉手机移动数据只留 Wi-Fi**（推荐抓包测试时直接关移动数据，确保所有流量必经热点）。
- 手机开「随机 MAC」导致重连后 IP 变了：每次抓包前用 `find-iface` 或在热点已连接设备列表、以及 `adb shell ip -4 -o addr show wlan0` 重新确认 IP。

## 2. 抓包软件安装类

### 2.1 `winget install WiresharkFoundation.Wireshark` 退出码 `1603`
- **根因**：Wireshark 新版要求 **VC++ 2015-2022 Redistributable x64 >= 14.52.37025**。很多机器自带的是 14.40 或 14.44，安装器检测版本不足直接回滚报 1603。
- **坑中坑**：`https://aka.ms/vs/17/release/vc_redist.x64.exe` 目前版本只有 14.44，装了仍不够！必须用 **`https://aka.ms/vs/18/release/vc_redist.x64.exe`**。
- **自动处理**：直接跑 `hotspot_capture.py setup-tools --with-npcap`（内部已写死正确的 `vs/18` 链接，并处理 1603 重试）。
- **手工命令**（管理员 PowerShell）：
  ```powershell
  Invoke-WebRequest -Uri "https://aka.ms/vs/18/release/vc_redist.x64.exe" -OutFile "$env:TEMP\vc_redist.x64.exe"
  $p = Start-Process "$env:TEMP\vc_redist.x64.exe" -ArgumentList "/install","/quiet","/norestart" -Wait -PassThru
  # 退出码 0=成功，3010=成功需重启，1638=已有同等或更高版本，均视为成功
  $p.ExitCode
  winget install --id WiresharkFoundation.Wireshark -e --source winget --accept-source-agreements --accept-package-agreements --disable-interactivity
  ```
- 如果 VC++ 安装包下载慢，给它配代理或手动用浏览器/迅雷下载放到本地再静默运行；不要用来路不明的第三方「VC++ 合集包」。

### 2.2 Npcap 相关问题
- Npcap winget ID 是 `Insecure.Npcap`（不是 WiresharkFoundation.Npcap）。Wireshark 安装器通常自带 Npcap 组件，但如果用户在交互安装界面取消了 Npcap，tshark 就只能看到很少或 0 个接口。
- 单独安装：`winget install --id Insecure.Npcap -e`。
- Npcap 安装后 tshark `-D` 看不到 Wi-Fi Direct 虚拟接口：在管理员终端跑 `npcap` 服务检查 `Get-Service npcap`，必要时重启一次机器或禁用/启用对应网卡。

## 3. 抓不到流量 / 抓错接口 / 接口名乱码

### 3.1 抓错网卡（最常见）
- 必须抓 **`192.168.137.1` 所在的 `Microsoft Wi-Fi Direct Virtual Adapter`（名字常是 `本地连接* N`）**。
- 抓 PC 的物理以太网（`以太网`）或 PC 自己连路由器的 Wi-Fi（`WLAN`），抓到的只有 PC 自己的包，手机流量只是经过热点虚拟网卡做 NAT 转发，**不过物理 WLAN 网卡的上层协议栈明文路径**。手机 NAT 后从上行网卡出去时源 IP 已变成 PC 的 IP，也匹配不到手机原始 IP 过滤条件。

### 3.2 `InterfaceIndex` ≠ `tshark -D` 序号（重大实测坑）
- 实测同一台机器：`Get-NetAdapter` 里热点网卡 `InterfaceIndex = 73`，但 `tshark -D` 输出里它是 **`5. \Device\NPF_{25A3D28D-...}`**。
- 直接把 `73` 传给 `tshark -i 73` 会报接口不存在，或者更糟——**抓到了序号 73 对应的另一个无关接口**。
- **永远用 GUID 匹配**：从 `Get-NetAdapter` 拿 `InterfaceGuid`，在 `tshark -D` 的 `\Device\NPF_{GUID}` 中比对 `{GUID}`（忽略大小写），拿到完整 `\Device\NPF_{...}` 字符串传给 `tshark -i`。`hotspot_capture.py` 的 `resolve_tshark_iface()` 已实现这套逻辑。

### 3.3 PowerShell 输出中文乱码导致 JSON 解析失败 / 接口名匹配不上
- Windows PowerShell 5.1 默认控制台输出编码是 GBK（代码页 936），Python `subprocess.run(..., text=True)` 默认按 GBK 或 locale 解码容易拿到乱码或抛 `UnicodeDecodeError`。
- 本技能脚本的做法（自己写脚本时照抄）：
  - Python 调 PowerShell 时在命令前加 `[Console]::OutputEncoding=[Text.Encoding]::UTF8;`，并以 `encoding="utf-8", errors="replace"` 读取 stdout，用 `ConvertTo-Json -Depth 4 -Compress` 输出 JSON。
  - 给 tshark 传 `\Device\NPF_{GUID}` 纯 ASCII 路径而不是中文接口名 `本地连接* 13`，彻底绕开编码差异。

## 4. pktmon 免安装抓包完整命令序列

适用场景：没有 Wireshark/tshark，或暂时装不上。要求 **管理员权限 PowerShell**。抓出来先得到 `.etl`，再用系统自带 `pktmon etl2pcap` 转成 `.pcapng`，之后一样可用本技能的 `analyze` / `dump_streams.py` 分析（注意：pktmon 只抓包不产 keylog，解密仍需 Root Frida keylog）。

已在本机核对过参数的真实命令（管理员 PowerShell 执行）：
```powershell
# 1) 先查手机 IP（adb shell ip -4 -o addr show wlan0），假设手机 IP 是 192.168.137.52
# 2) 清掉旧过滤器并只加手机 IP 过滤器（-i 表示 IPv4 地址，双向匹配）
pktmon filter remove
pktmon filter add phone_hotspot -i 192.168.137.52

# 3) 开始抓包：--pkt-size 0 抓完整包（默认只抓前 128 字节，会截断 HTTP body！），--file-size 单位 MB
$etl = "$env:USERPROFILE\Desktop\capture_phone.etl"
$pcap = "$env:USERPROFILE\Desktop\capture_phone.pcapng"
pktmon start --capture --pkt-size 0 --file-name $etl --file-size 200

# 4) 让用户在手机上操作 60 秒后停止
pktmon stop

# 5) 转成标准 pcapng 供 Wireshark / tshark 使用
pktmon etl2pcap $etl --out $pcap

# 6) 抓完清理过滤器
pktmon filter remove
```
- pktmon 抓的是网络栈各层组件的包，包里可能出现重复（同一包在不同组件出现多次）或包含 loopback，分析时用 tshark 过滤 `(ip.src == 192.168.137.52 || ip.dst == 192.168.137.52)` 即可。
- 若系统不支持 `--pkt-size 0`（老版本 Windows 参数不同），先跑 `pktmon start --help` 确认当前系统支持的完整包长参数。

## 5. ADB 连接与无线调试类

### 5.1 Android 11+ 无线调试端口不是 5555，且有两个端口
- 开发者选项「无线调试」首页显示的 `IP 地址和端口`（如 `192.168.1.50:39123`）是 **`adb connect` 用的连接端口**，会随开关无线调试变化。
- 点「使用配对码配对设备」弹窗里的 `IP 地址和端口`（如 `192.168.1.50:42781`）是 **`adb pair` 用的配对端口**，与连接端口**不同**，且配对码有效期很短。
- 正确顺序：
  ```bash
  adb pair 192.168.1.50:42781 123456
  adb connect 192.168.1.50:39123
  adb devices -l
  ```
- 手机切热点后如果网段是 `192.168.137.x` 且 PC 与手机都在这个热点下，可以直接用 `192.168.137.x` 做无线 ADB，无需外网路由器。但若手机同时连了别的 Wi-Fi（部分手机热点只能开给别的设备，自身联网仍走别的 AP），无线调试绑定的是哪个接口的 IP 要看 `adb shell ip addr`。
- `adb connect` 显示 `unauthorized`：手机屏幕弹出的「允许 USB 调试吗？」要点「始终允许」并确定；不弹窗就执行 `adb kill-server && adb start-server` 再重试，或撤销手机开发者选项里的「撤销 USB 调试授权」。

### 5.2 多设备与序列号混乱
- 同一台手机同时通过 USB 和 Wi-Fi 连上 `adb devices` 时会出现两个序列号（一个 USB 序列号，一个 `IP:端口`）。两条连接都能用，但**同一时刻固定用一个 `-s <serial>`**，否则 `adb forward`、shell 和 push 可能落在不同连接上。

## 6. 非 Root 解密边界与代理 CA 证书问题

### 6.1 非 Root 热点抓包为什么只能看域名和时序
- 现代 HTTPS 使用 **TLS 1.2 ECDHE / TLS 1.3**，会话密钥由双方临时椭圆曲线私钥协商产生（前向保密），即使从服务器拿到证书对应的 RSA 私钥，**也无法从抓包里推算会话密钥**。Wireshark 首选项里填 `RSA keys list` 只对极老的 RSA 密钥交换有效，实战中基本无效。
- 非 Root 抓包能看到的有用信息：
  - DNS 查询域名（若 App 没走 DoH/DoT，或自建 DNS）；
  - TLS ClientHello 里的 **SNI（`tls.handshake.extensions_server_name`）**；
  - 目标 IP/端口、包大小、连接时长、请求时间间隔、流量突增时间点；
  - 结合用户点击操作的时间戳，可以推断「点哪个按钮调了哪台服务器」。

### 6.2 用 mitmproxy / Reqable / Charles 代理抓包的限制
- **Android 7+（API 24+，`targetSdkVersion >= 24`）**：App 默认**只信任系统 CA，不信任用户安装的 CA 证书**。把 mitmproxy 证书装到用户证书里，浏览器可能认，目标 App 直接报证书不受信任。App 只有在自己的 `res/xml/network_security_config.xml` 里显式 `<certificates src="user"/>` 或处于 `debug` 可调试构建时才信任用户 CA。
- **证书固定（SSL Pinning）**：App 在代码里写死了服务器证书公钥/证书哈希（如 OkHttp `CertificatePinner`、Cronet pin、native 自定义校验），即使装了 CA 也握手失败或立即断开。
- **证书透明度（CT）/ 双向 TLS（mTLS）**：部分金融类 App 校验证书透明度或要求客户端证书，普通 MITM 直接失败。
- 因此非 Root MITM 只适合「确认能走系统代理 + 信任用户 CA + 无 Pinning」的少数 App 或调试包；要稳定解 HTTPS，**优先用 Root 机 + Frida keylog（不装 CA、不改系统信任库、天然不受 Pinning 影响）**。

## 7. Root / frida-server / Frida 17 类

### 7.1 PC 与手机 frida-server 版本不一致
- 报错类似 `unable to connect to remote frida-server: closed`、`protocol mismatch`、`version mismatch`。
- 规则：手机 `/data/local/tmp/frida-server --version` 必须与 PC `python -c "import frida; print(frida.__version__)"` **完全一致**（例如都是 `17.32.3`）。
- 用 `frida_server_ctl.py start --serial <s> --download` 自动下载对应 ABI（`arm64-v8a -> android-arm64`、`armeabi-v7a -> android-arm` 等）的 `frida-server-<ver>-android-<arch>.xz` 并用 Python 内置 `lzma` 解压，缓存到 `~/.cache/android-hotspot-capture/`（不会污染技能目录）。

### 7.2 Frida 17 找不到 `SSL_new`（`Module.getGlobalExportByName` 返回 null）
- Frida 17 改了全局符号查找行为，`Module.getGlobalExportByName('SSL_new')` 在 `libssl.so` 明明已加载的情况下仍可能返回 `null`（尤其模块以匿名 namespace 或 namespace 隔离加载时）。
- **已验证正确做法**：遍历 `Process.enumerateModules()`，对每个候选模块（名字匹配 `ssl|cronet|conscrypt|boring|javacrypto|openssl` 或用户 `--module` 指定）调 `mod.enumerateExports()`，在导出列表里匹配 `name === 'SSL_new'` 和 `name === 'SSL_CTX_set_keylog_callback'`。本技能 `keylog.js` 已这么做。

### 7.3 模块去重漏 hook
- 旧版脚本按 `mod.path` 去重，遇到匿名模块或 `path` 为空的内置模块会互相覆盖导致漏 hook。正确去重 key 是 **`mod.name + '@' + mod.base.toString()`**（名称 + 加载基址）。`keylog.js` 已采用。

### 7.4 keylog 文件是空的 / 行数很少 / 抓不到登录请求
- 最常见原因是 **keylog 只对 hook 之后新建的 `SSL_CTX` 生效**（`SSL_CTX_set_keylog_callback` 在 `SSL_new` 回调里给当前 ctx 注册）：
  - App 已经启动并建好了长连接（HTTP/2 连接复用、OkHttp 连接池），你 `--mode attach` 挂上去后，App 一直复用旧连接发请求 → **不会产生新的 `SSL_new` → 一条 keylog 也没有**。
  - 解决：
    1. 让用户在 App 里做**会开新连接的操作**（退出到首页重进某个全新域名、下拉刷新触发失败重试、开关一次飞行模式让旧连接断开重连——开关飞行模式不断 App 登录态，很好用）；
    2. 或征得同意后冷启动抓：`--mode spawn`（Frida 拉起 App 进程、在 Java/native 代码跑之前就注入 hook）；
    3. 如果 App 有桌面图标但 spawn 报 `front-door` / `unable to find a front-door activity`：说明 launcher Activity 别名或入口被隐藏（部分 App 有多个 activity-alias 指向同一图标，Frida 解析不到默认入口）。解决办法：**先手动点开 App（或 `adb shell monkey -p <包名> -c android.intent.category.LAUNCHER 1`），再用 `--mode attach`**。
- **多进程漏抓**：很多 App 的网络请求跑在 `:push`、`:remote`、`:patch`、`:core` 子进程里。本技能 `tls_keylog.py` 默认挂所有 `<包名>` 和 `<包名>:*` 进程并每 2 秒扫描新进程与重启后的新 PID；如果网络栈在某个完全不相干的独立进程名里（如 `com.xxx.web` 不以包名为前缀），可用 `--proc-name` 显式指定（用 `adb shell ps -A | grep <关键字>` 或 Frida `enumerate_processes` 查实际进程名）。
- **自定义 TLS 库未命中默认关键字**：App 自己静态编译/改名打包了 BoringSSL（如某些 `libxxx_net.so`、`libnetwork.so`），`keylog.js` 默认只匹配名字含 `ssl/cronet/conscrypt/boring/javacrypto/openssl` 的模块。用 `--module <so名子串>`（例如 `--module network` 或 `--module tnet`）追加关键字即可（hook 仍要求该 so 导出了 `SSL_new` 与 `SSL_CTX_set_keylog_callback`；若是静态链接隐藏了符号，要走符号偏移或加解密函数 hook）。

### 7.5 SELinux 与注入权限
- 部分 ROM（小米 MIUI/HyperOS、OPPO ColorOS 等）即使已 Root，SELinux enforcing 下 attach 或 ptrace 会偶发失败。
- `frida_server_ctl.py start --permissive --restart` 会临时 `su -c setenforce 0` 后重启 frida-server。**告知用户这是临时修改，手机重启自动恢复 enforcing**，抓完可手动 `adb -s <s> shell su -c setenforce 1` 提前恢复（恢复后已注入的 Frida 会话通常可继续，新 attach 可能再受限）。

### 7.6 Frida 17 默认没有全局 `Java`
- 报错 `ReferenceError: 'Java' is not defined`：Frida 17 把 Java bridge 拆出去了。
- 不要手写 `Java.perform` 直接 `session.create_script(code)`。必须用 `java_agent_runner.py`（它会用 esbuild 把 `import Java from 'frida-java-bridge'` 打包成 IIFE bundle 再加载），详见 `frida17_java_and_native.md`。

### 7.7 Python 调 Frida RPC 的 `script.exports` 兼容
- Frida 17 Python 绑定里 `script.exports` 是同步代理（`property` 返回 `self.exports_sync`），不同版本写法略有差异。本技能 `java_agent_runner.py` 统一写：
  `getattr(script, "exports_sync", None) or script.exports`，避免某些版本报 `'exports' is deprecated` 或直接找不到属性。

## 8. TLS keylog 有数据但解不出 HTTP 的排查矩阵

`hotspot_capture.py analyze` 在抓到 TCP 流量但解密 HTTP 数为 0 时，按以下顺序排查：

1. **keylog 里的 client_random 与 pcap 里的 ClientHello 对不上（时间错位 / 没覆盖到这条连接）**
   - 现象：keylog 有几百行，但 tshark 日志显示没有找到匹配的 session key。
   - 原因：抓包开始后才 attach，而 App 早在抓包前就建好了 TLS 连接（keylog 里记录的是其他无关连接的随机数）；或者 pcap 不是抓这段 keylog 时间窗内的包。
   - 解决：`record --keylog --keylog-mode spawn` 让抓包与 keylog **同时启动、同时停止**（脚本内部共享 `stop.flag`），并在抓包期间触发新连接。

2. **流量走了 QUIC（UDP 443）而不是 TCP TLS**
   - 现象：`phs.txt` 里 `quic` / `udp` 占比高，HTTP/2 是 0。
   - 解决：抓包加 `--extra-bpf "not udp port 443"` 过滤掉 UDP 443，促使 App 回退到 TCP HTTPS；同时确认 App 用的 QUIC 栈是否导出了 keylog 回调（Cronet QUIC 有些版本不走 `SSL_new` 回调）。

3. **App 没用标准 BoringSSL（如纯 native 自研 TLS、Go 的 `crypto/tls`、部分嵌入式 MQTT TLS 栈）**
   - Go 原生 `crypto/tls` 不调用 OpenSSL 的 `SSL_CTX_set_keylog_callback`（Go 有 `KeyLogWriter` 配置但闭源 App 不会开给你）。此时 keylog hook 抓不到是预期行为，需转 5.3 Java hook 或 native 收发函数 hook。

4. **解开 TLS 后 body 仍是一串 hex/base64 密文（TLS 内的第二层业务加密）**
   - 现象：`http_summary.txt` 已经有 `POST /xxx` 和 `200`，但 `http_dump.txt` 里 body 全是密文。
   - 这不是抓包失败！TLS 已经成功解开，现在要做的是**业务层加解密逆向**：用 `java_crypto_agent.js` 或 RPC 主动调（见 5.3 与 `protocol_reverse_flow.md`）。

## 9. APK 安装与加固壳类

- `INSTALL_FAILED_UPDATE_INCOMPATIBLE`：目标机器已装同名但签名不同的 App（常见原因：你自己用 jadx/apktool 重打包签名了，或第三方商店包与官方渠道签名不同）。**不要直接 `adb uninstall`**（会删光用户登录数据）！先询问用户；测试优先用未修改的官方 APK，或换干净测试机。
- `INSTALL_FAILED_MISSING_SPLIT` / 闪退提示缺资源：手机是 `arm64-v8a`、语言中文、dpi `xxhdpi` 等，对应 `split_config.arm64_v8a.apk`、`split_config.zh.apk`、`split_config.xxhdpi.apk` 必须和 `base.apk` 一起 `install-multiple` 全部装齐。
- **加固壳特征**：包里有 `libDexHelper.so`、`libshella-*.so`、`libnesec.so`、`libtup.so`，或 DEX 里大量 `Lcom/stub/`、`Lcom/netease/nis/wrapper/` 类，静态 `dex_search.py` 搜不到任何业务 `const-string`。转动态 hook 或内存 dump DEX（dump 后用 `--dex-dir` 跑 `dex_search.py`，损坏头已自动修复 sha1/adler32）。
