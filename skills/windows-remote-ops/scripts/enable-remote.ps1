<#
.SYNOPSIS
    在一台 Windows 上开通远程运维通道（RDP / OpenSSH）。

.DESCRIPTION
    幂等：重复执行不会报错。默认只做探测，加 -Apply 才真正改动。
    改动前会自动导出一份防火墙备份到桌面。

.PARAMETER EnableRdp
    开启远程桌面（注册表 + 防火墙 + Remote Desktop Users 组）。

.PARAMETER EnableSsh
    安装并启动 OpenSSH Server，同时放行 22 端口。

.PARAMETER PublicKey
    要写入 administrators_authorized_keys 的公钥（一行，ssh-ed25519 开头）。

.PARAMETER Apply
    真正执行改动。不加时只打印将要做什么。

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File enable-remote.ps1
    powershell -ExecutionPolicy Bypass -File enable-remote.ps1 -EnableRdp -EnableSsh -Apply

.NOTES
    需要管理员权限。空密码账户请先设密码，否则网络登录会被策略拦截。
#>
[CmdletBinding()]
param(
    [switch]$EnableRdp,
    [switch]$EnableSsh,
    [string]$PublicKey = "",
    [switch]$Apply
)

$ErrorActionPreference = 'Stop'

function Test-Admin {
    $p = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
    return $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Write-Step($msg) {
    if ($Apply) { Write-Host "[执行] $msg" -ForegroundColor Cyan }
    else        { Write-Host "[预览] $msg" -ForegroundColor DarkCyan }
}

if (-not (Test-Admin)) {
    Write-Host "需要管理员权限。请右键 PowerShell -> 以管理员身份运行。" -ForegroundColor Red
    exit 1
}

Write-Host "=== 基线 ===" -ForegroundColor Yellow
Write-Host ("主机名     : " + $env:COMPUTERNAME)
Write-Host ("系统       : " + (Get-CimInstance Win32_OperatingSystem).Caption)
Write-Host ("当前用户   : " + [Security.Principal.WindowsIdentity]::GetCurrent().Name)

# 空密码检查：命中则后续网络登录必然失败，提前说清楚
$blank = Get-LocalUser | Where-Object { $_.Enabled -and $_.PasswordRequired -eq $false }
if ($blank) {
    Write-Host ("[警告] 以下启用的账户不需要密码，远程登录会被 LimitBlankPasswordUse 策略拒绝：" + (($blank | Select-Object -Expand Name) -join ', ')) -ForegroundColor Red
    Write-Host "       先给这些账户设置密码，再做远程。" -ForegroundColor Red
}

$rdpState = (Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Terminal Server' -Name fDenyTSConnections).fDenyTSConnections
Write-Host ("RDP 当前   : " + $(if ($rdpState -eq 0) { '已允许' } else { '已禁用' }))
$sshdSvc = Get-Service sshd -ErrorAction SilentlyContinue
Write-Host ("sshd 当前  : " + $(if ($sshdSvc) { $sshdSvc.Status } else { '未安装' }))

if (-not $Apply) {
    Write-Host "`n以上为预览。加 -Apply 才会真正修改。" -ForegroundColor Yellow
}

if ($Apply -and ($EnableRdp -or $EnableSsh)) {
    # 改动前先备份防火墙
    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
    $bak = Join-Path ([Environment]::GetFolderPath('Desktop')) "firewall-backup-$stamp.wfw"
    Write-Step "导出防火墙备份 -> $bak"
    netsh advfirewall export "$bak" | Out-Null
    Write-Host ("[完成] 防火墙已备份: " + $bak) -ForegroundColor Green
}

if ($EnableRdp) {
    Write-Step "允许远程连接（fDenyTSConnections=0）"
    if ($Apply) {
        Set-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Terminal Server' -Name fDenyTSConnections -Value 0 -Type DWord
        Set-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Terminal Server\WinStations\RDP-Tcp' -Name UserAuthentication -Value 1 -Type DWord
    }

    Write-Step "启用远程桌面防火墙规则（TCP/UDP/Shadow）"
    if ($Apply) {
        $names = @('RemoteDesktop-UserMode-In-TCP','RemoteDesktop-UserMode-In-UDP','RemoteDesktop-Shadow-In-TCP')
        foreach ($n in $names) {
            if (Get-NetFirewallRule -Name $n -ErrorAction SilentlyContinue) {
                Enable-NetFirewallRule -Name $n -ErrorAction SilentlyContinue
            }
        }
        # 兜底：规则名在非英文系统上可能不同，按显示组再开一次
        Enable-NetFirewallRule -DisplayGroup '远程桌面' -ErrorAction SilentlyContinue
    }

    Write-Step "把当前用户加入 Remote Desktop Users"
    if ($Apply) {
        $me = [Security.Principal.WindowsIdentity]::GetCurrent().Name
        try { Add-LocalGroupMember -Group 'Remote Desktop Users' -Member $me -ErrorAction Stop }
        catch { Write-Host "  （已存在或组名不同，忽略）" -ForegroundColor DarkGray }
    }
}

if ($EnableSsh) {
    $cap = Get-WindowsCapability -Online -Name 'OpenSSH.Server~~~~0.0.1.0' -ErrorAction SilentlyContinue
    if ($cap -and $cap.State -ne 'Installed') {
        Write-Step "安装 OpenSSH Server（可能耗时 1~3 分钟）"
        if ($Apply) { Add-WindowsCapability -Online -Name $cap.Name | Out-Null }
    } else {
        Write-Host "[跳过] OpenSSH Server 已安装" -ForegroundColor DarkGray
    }

    Write-Step "sshd 设为自动启动并运行"
    if ($Apply) {
        Set-Service sshd -StartupType Automatic
        if ((Get-Service sshd).Status -ne 'Running') { Start-Service sshd }
    }

    Write-Step "放行 22 端口"
    if ($Apply) {
        if (-not (Get-NetFirewallRule -Name 'sshd' -ErrorAction SilentlyContinue)) {
            New-NetFirewallRule -Name 'sshd' -DisplayName 'OpenSSH Server' -Enabled True `
                -Direction Inbound -Protocol TCP -Action Allow -LocalPort 22 | Out-Null
        } else {
            Enable-NetFirewallRule -Name 'sshd'
        }
    }

    if ($PublicKey -ne '') {
        $f = 'C:\ProgramData\ssh\administrators_authorized_keys'
        Write-Step "写入公钥到 $f 并收紧 ACL"
        if ($Apply) {
            $key = $PublicKey.Trim()
            $exists = $false
            if (Test-Path $f) {
                $exists = (Get-Content $f -ErrorAction SilentlyContinue) -contains $key
            }
            if (-not $exists) {
                $key | Out-File -FilePath $f -Encoding ascii -Append
            }
            # sshd 会忽略权限过宽的密钥文件
            icacls $f /inheritance:r /grant 'Administrators:F' /grant 'SYSTEM:F' | Out-Null
            Restart-Service sshd
        }
    } else {
        Write-Host "[提示] 未提供 -PublicKey，稍后手工写入 C:\ProgramData\ssh\administrators_authorized_keys" -ForegroundColor Yellow
    }
}

if ($Apply) {
    Write-Host "`n=== 验证 ===" -ForegroundColor Yellow
    $rdp = Get-NetTCPConnection -LocalPort 3389 -State Listen -ErrorAction SilentlyContinue
    Write-Host ("3389 监听 : " + $(if ($rdp) { 'YES' } else { 'NO' }))
    $ssh = Get-NetTCPConnection -LocalPort 22 -State Listen -ErrorAction SilentlyContinue
    Write-Host ("22   监听 : " + $(if ($ssh) { 'YES' } else { 'NO' }))
    $svc = Get-Service sshd -ErrorAction SilentlyContinue
    Write-Host ("sshd 服务 : " + $(if ($svc) { $svc.Status } else { '未安装' }))
    Write-Host "`n从发起端测试： nc -vz <本机IP> 3389 / 22" -ForegroundColor Green
}
