---
name: windows-remote-ops
description: 给一台 Windows 开通并验证远程运维通道——远程桌面（RDP）与 OpenSSH 免密登录，含空密码/无公网 IP/防火墙/Administrator 公钥位置等真实拦路虎的处置，以及改动前的防火墙与服务配置备份还原。当用户说「远程控制这台 Windows」「帮我开远程桌面」「用 SSH 连过去」「对方机器要装什么」「远程连不上」时使用。
agent_created: true
---

# Windows 远程运维通道

## 何时使用
- 要把一台 Windows 变成可远程操控的机器（RDP 或 SSH）
- 远程连不上：RDP 报凭据/网络错、SSH 报 `Permission denied (publickey)`
- 改完防火墙/服务后要能一键回滚

不适用：Linux/NAS 的 SSH（那是普通 ssh + 密钥）；远程桌面里要跑图形自动化（用 computer-use 类能力）。

## 四条铁律

1. **先探测，再改设置。** 先确认网络路径（内网直连 / Tailscale / 公网端口映射）和目标端口状态，否则改完也连不上，还会误判成配置问题。
2. **空密码是最大拦路虎。** Windows 默认 `LimitBlankPasswordUse=1`，空密码账户**禁止**任何网络登录——RDP 和 SSH 会同时失败，且报错完全不提"密码为空"。先让用户设密码。
3. **改防火墙前先导出。** `netsh advfirewall export` 出 `.wfw`，同时在远端留一份还原说明。这是唯一能整包回滚的手段。
4. **RDP 单会话。** 远程桌面连上去会**顶掉**对方正在用的本地会话（console），对方的屏幕会锁定。动手前告诉用户。

## 1 基线探测（30 秒，先分清是哪一层不通）

在**发起端**执行：

```bash
ping -c 3 <目标IP>                      # ICMP 通不通（很多机器禁 ping，不通不代表死了）
nc -vz -w 3 <目标IP> 3389               # RDP
nc -vz -w 3 <目标IP> 22                 # SSH
```

判据表：

| 现象 | 结论 | 下一步 |
|---|---|---|
| ping 通、3389 拒绝（Connection refused） | 服务没开或没监听 | 第 2 节开 RDP |
| ping 通、3389 超时 | 被防火墙丢包 | 第 5 节加规则 |
| 3389 通、客户端报凭据错 | 账户/密码/NLA 问题 | 查空密码（铁律 2）、`UserAuthentication` |
| 22 拒绝 | 没装 OpenSSH Server | 第 3 节 |
| 22 通、`Permission denied (publickey)` | 公钥放错位置 | 第 3.3 节 |
| 全都不通 | 没有可达路径 | 先解决组网（Tailscale / 端口映射） |

**没有公网 IP 的家宽怎么办**：装 Tailscale（`tailscale up`），用 `100.x.y.z` 直连，RDP/SSH 都走这条隧道，不用动路由器。隧道慢（实测跨境中继 200ms+、上行 27KB/s）时 RDP 会明显卡，改用 SSH 做命令行运维。

## 2 开远程桌面

在**目标机**上以管理员运行 `scripts/enable-remote.ps1 -EnableRdp`，或手工三步：

```powershell
# 1) 允许远程连接 + 要求 NLA（安全）
Set-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Terminal Server' -Name fDenyTSConnections -Value 0
Set-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Terminal Server\WinStations\RDP-Tcp' -Name UserAuthentication -Value 1

# 2) 防火墙放行（三条规则，缺 UDP 会掉音频/剪贴板重定向）
Enable-NetFirewallRule -DisplayGroup '远程桌面'
# 或精确指定：
# Enable-NetFirewallRule -Name 'RemoteDesktop-UserMode-In-TCP','RemoteDesktop-UserMode-In-UDP','RemoteDesktop-Shadow-In-TCP'

# 3) 确认账户在远程桌面用户组
Add-LocalGroupMember -Group 'Remote Desktop Users' -Member 'Administrator' -ErrorAction SilentlyContinue
```

验证：`netstat -ano | findstr :3389` 应看到 `LISTENING`；`Get-NetFirewallRule -DisplayGroup '远程桌面' | ft Name,Enabled,Direction,Action` 三行全 `True`。

## 3 开 OpenSSH 免密

### 3.1 装服务端
```powershell
Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0
Set-Service sshd -StartupType Automatic
Start-Service sshd
New-NetFirewallRule -Name sshd -DisplayName 'OpenSSH Server' -Enabled True -Direction Inbound -Protocol TCP -Action Allow -LocalPort 22 -ErrorAction SilentlyContinue
```

### 3.2 生成密钥（发起端）
```bash
ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519 -C "you@host"
```

### 3.3 公钥放哪（这一步 90% 的人会放错）

`C:\ProgramData\ssh\sshd_config` 末尾默认有：

```
Match Group administrators
       AuthorizedKeysFile __PROGRAMDATA__/ssh/administrators_authorized_keys
```

**Administrator 属于 administrators 组，所以它只认 `C:\ProgramData\ssh\administrators_authorized_keys`**，写进 `C:\Users\Administrator\.ssh\authorized_keys` 完全无效（症状就是一直 `Permission denied (publickey)`）。

```powershell
$f = 'C:\ProgramData\ssh\administrators_authorized_keys'
'<粘贴公钥一行>' | Out-File -FilePath $f -Encoding ascii -Append
# ACL 必须收紧，否则 sshd 直接忽略该文件
icacls $f /inheritance:r /grant 'Administrators:F' /grant 'SYSTEM:F'
Restart-Service sshd
```

发起端在 `~/.ssh/config` 里固定别名，避免每次敲一长串：

```
Host win
    HostName 100.106.18.71
    User Administrator
    IdentityFile ~/.ssh/id_ed25519
    IdentitiesOnly yes
```

之后 `ssh win "命令"` 即可。

## 4 备份与还原（改动前必做）

```powershell
# 防火墙整包
netsh advfirewall export "C:\Users\Administrator\Desktop\firewall-backup-$(Get-Date -f yyyyMMdd-HHmmss).wfw"
# 服务配置
Copy-Item C:\ProgramData\ssh\sshd_config C:\ProgramData\ssh\sshd_config.bak-$(Get-Date -f yyyyMMdd)
# 当前 RDP 规则留档（便于对照还原）
Get-NetFirewallRule -DisplayGroup '远程桌面' | Format-List * | Out-File rdp-rules.txt
```

还原：`netsh advfirewall import <file>.wfw`。`scripts/backup-firewall.ps1` 会一次性做完并把 `RESTORE.md` 写到桌面。

## 5 从发起端一键生成 RDP 快捷方式

`scripts/make-rdp.sh <host> [user] [out.rdp]` 生成双击即用的 `.rdp`，关键参数：

| 参数 | 值 | 原因 |
|---|---|---|
| `screen mode id` | `i:2` + 1920×1080 | 全屏时按缩放显示器会糊 |
| `authentication level` | `i:0` | 自签证书/内网机器不弹"证书不受信任" |
| `connection type` | `i:7` | 自动选 LAN/宽带 |
| `disable wallpaper`/`themes`/`menu anims` | `i:1` | 隧道下省带宽，明显更顺 |
| 文件编码 | **CRLF + 代码页 936**（中文 Windows） | 直接用 LF/UTF-8 会乱码甚至不生效 |

## 6 连不上时的排查顺序

1. 目标端口有没有 `LISTENING`（服务层）
2. 防火墙规则是否 `Enabled=True`（网络层）
3. 账户是不是空密码（策略层，最隐蔽）
4. 是不是用了 `Remote Desktop Users` 之外的普通用户（权限层）
5. SSH 公钥是否放进了 `administrators_authorized_keys`（位置层）
6. 客户端与服务端时间差 > 5 分钟 → NLA 直接失败（时间层）

## 参考
- `references/pitfalls.md` — 每一条都对应一次真实失败（空密码、公钥位置、scp 卡死、Bash 调 PowerShell 被拦等）
- `scripts/enable-remote.ps1` — 在目标机一次开通 RDP + SSH（带 `-WhatIf` 预览）
- `scripts/backup-firewall.ps1` — 防火墙/服务配置备份 + 生成 RESTORE.md
- `scripts/make-rdp.sh` — 生成可直接双击的 .rdp（CRLF/936）
