# 踩坑记录（Windows 远程）

每一条都对应一次真实失败，按"症状 → 真实原因 → 处置"排列。

## 1 空密码 = 两条路全断

**症状**：RDP 提示"由于网络错误，连接被中断"或凭据无效；SSH 报 `Permission denied`。两条路同时不通，但报错都不提密码。

**原因**：安全策略 `LimitBlankPasswordUse=1`（默认）禁止空密码账户做任何网络登录。`net user Administrator` 显示 `Password required  No`。

**处置**：先设密码。查哪些账户是空密码：

```powershell
Get-LocalUser | Where-Object { $_.Enabled -and $_.PasswordRequired -eq $false } | Select Name,PasswordRequired
```

## 2 Administrator 的公钥放错位置

**症状**：公钥已写入 `C:\Users\Administrator\.ssh\authorized_keys`，权限也调过，仍然 `Permission denied (publickey)`。`sshd -d` 调试输出里能看到它压根没读那个文件。

**原因**：`sshd_config` 末尾的 `Match Group administrators` 把 administrators 组的 `AuthorizedKeysFile` 改成了 `__PROGRAMDATA__/ssh/administrators_authorized_keys`。Administrator 属于该组，只认后者。

**处置**：写 `C:\ProgramData\ssh\administrators_authorized_keys`，并收 ACL：

```powershell
icacls C:\ProgramData\ssh\administrators_authorized_keys /inheritance:r /grant 'Administrators:F' /grant 'SYSTEM:F'
Restart-Service sshd
```

**验证**：`ssh -vvv win` 里应出现 `Offering public key` → `Server accepts key`。若走到 `Authentications that can continue: publickey` 就还是文件没被读。

## 3 权限过宽 → sshd 直接忽略密钥文件

**症状**：文件内容、位置都对，仍然拒绝。

**原因**：OpenSSH 对 `administrators_authorized_keys` 要求只有 Administrators 与 SYSTEM 可写，继承来的其他 ACE 会让它判定为不安全并跳过（不报错）。

**处置**：上面那条 `icacls`，`/inheritance:r` 必须带。

## 4 RDP 顶掉本地会话

**症状**：远程连上后，对方说"我的屏幕黑了/被锁了"。

**原因**：Windows 客户端版本默认单会话，RDP 登录会把 console 会话踢到锁屏。

**处置**：动手前告知用户；需要同时在线时用 `mstsc /admin`（控制台会话）或改用 SSH。

## 5 防火墙三条规则少一条

**症状**：能连上，但剪贴板/音频/多显示器重定向异常，或连接偶发超时。

**原因**：只开了 `RemoteDesktop-UserMode-In-TCP`，漏了 UDP 与 Shadow。

**处置**：

```powershell
Enable-NetFirewallRule -Name 'RemoteDesktop-UserMode-In-TCP','RemoteDesktop-UserMode-In-UDP','RemoteDesktop-Shadow-In-TCP'
```

非英文系统上规则名可能是本地化的，用 `-DisplayGroup '远程桌面'` 兜底。

## 6 .rdp 文件不生效 / 中文乱码

**症状**：双击没反应，或打开后内容变成一行乱码。

**原因**：写成了 LF 行尾或 UTF-8 BOM。mstsc 只认 CRLF，且对 BOM 敏感。

**处置**：`scripts/make-rdp.sh` 用 `printf '...\r\n'` 生成纯 ASCII + CRLF。

## 7 Git Bash 的 scp 卡住

**症状**：`scp file win:/path` 停在 `Sending file modes` 不动，几十分钟没进度。

**原因**：MinGW 版 scp 走 sftp 子系统时与 Win32-OpenSSH 的 sftp-server 路径不匹配。

**处置**：用原生 sftp 批处理模式：

```bash
printf 'lcd /c/path\nget /C:/Users/Administrator/Desktop/file.txt out.txt\nbye\n' > /tmp/b.txt
sftp -b /tmp/b.txt win
```

注意远端路径要写成 `/C:/Users/...`（斜杠开头 + 盘符），写 `C:/Users/...` 会变成相对路径报 not found。

## 8 从 Bash 里调 PowerShell 被安全策略拦

**症状**：`ssh win "powershell -Command ..."` 或 `cmd /c ...` 被本机策略拒绝（`Command blocked for security`）。

**原因**：本地工具层禁止从 Bash 转调 PowerShell/cmd，防止绕过命令校验。

**处置**：换成不经过 powershell.exe 的写法：

- `curl` 会命中 PowerShell 的 `Invoke-WebRequest` 别名 → 用 **`curl.exe`**
- `netstat` / `arp` / `ping` / `pktmon` 本身就是 exe，直接 `ssh win "netstat -an"` 可用
- 中文输出是 GBK，处理时 `iconv -f gb18030 -t utf-8`，或直接让命令输出机器可读格式

## 9 中文输出在管道里变二进制

**症状**：`ssh win "arp -a" | grep xxx` 输出 `Binary file (standard input) matches`。

**原因**：GBK 编码里含 0x00 附近的字节，被 grep 当作二进制。

**处置**：`tr -d '\000' | iconv -f gb18030 -t utf-8 -c`；能改输出格式的优先改成结构化输出（如 `-json`）。

## 10 跨境隧道下 RDP 体验极差

**症状**：能连，但画面一格一格刷新，鼠标漂移。

**原因**：Tailscale 走 DERP 中继（实测香港节点 200ms+，上行 27KB/s、下行 300KB/s），带宽撑不住 RDP 图形。

**处置**：

- 日常运维走 SSH，只在必须看图形界面时用 RDP
- 尝试打通 UDP 41641 直连，能显著降低延迟
- .rdp 里关壁纸/主题/动画（`make-rdp.sh` 已默认）

## 11 时间不同步导致 NLA 失败

**症状**：凭据正确，但 RDP 报"身份验证错误，要求的函数不受支持"。

**原因**：客户端与服务端时间差超过 5 分钟，Kerberos/NLA 校验失败。

**处置**：目标机 `w32tm /resync`，并确认 `Windows Time` 服务在跑。
