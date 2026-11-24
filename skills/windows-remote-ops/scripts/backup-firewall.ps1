<#
.SYNOPSIS
    备份 Windows 远程相关配置（防火墙 / sshd_config / RDP 规则），并在桌面生成 RESTORE.md。

.PARAMETER OutDir
    备份目录，默认在内置备份目录下建时间戳子目录。

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File backup-firewall.ps1
    powershell -ExecutionPolicy Bypass -File backup-firewall.ps1 -OutDir D:\bak\win
#>
[CmdletBinding()]
param(
    [string]$OutDir = ""
)

$ErrorActionPreference = 'Continue'

if ($OutDir -eq "") {
    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
    $OutDir = Join-Path ([Environment]::GetFolderPath('Desktop')) "win-remote-backup-$stamp"
}
if (-not (Test-Path $OutDir)) { New-Item -ItemType Directory -Path $OutDir -Force | Out-Null }
$OutDir = (Resolve-Path $OutDir).Path
Write-Host "备份目录: $OutDir" -ForegroundColor Yellow

# 1) 防火墙整包（唯一能一次性还原全部规则的形式）
$wfw = Join-Path $OutDir ("firewall-$((Get-Date).ToString('yyyyMMdd-HHmmss')).wfw")
netsh advfirewall export "$wfw" | Out-Null
if (Test-Path $wfw) {
    Write-Host ("[OK] 防火墙: " + $wfw + " (" + [math]::Round((Get-Item $wfw).Length/1KB) + " KB)") -ForegroundColor Green
} else {
    Write-Host "[失败] 防火墙导出" -ForegroundColor Red
}

# 2) sshd 配置
$sshdCfg = 'C:\ProgramData\ssh\sshd_config'
if (Test-Path $sshdCfg) {
    Copy-Item $sshdCfg (Join-Path $OutDir 'sshd_config.bak') -Force
    Write-Host "[OK] sshd_config" -ForegroundColor Green
}

# 3) 远程桌面相关规则快照（便于对照）
Get-NetFirewallRule -DisplayGroup '远程桌面' -ErrorAction SilentlyContinue |
    Select-Object Name, DisplayName, Enabled, Direction, Action, Profile |
    Format-List | Out-File (Join-Path $OutDir 'rdp-firewall-rules.txt') -Encoding utf8

# 4) RDP 注册表键值
$rdpSnap = @(
    "fDenyTSConnections = " + (Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Terminal Server' -Name fDenyTSConnections).fDenyTSConnections,
    "UserAuthentication = " + (Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Terminal Server\WinStations\RDP-Tcp' -Name UserAuthentication).UserAuthentication,
    "PortNumber = " + (Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Terminal Server\WinStations\RDP-Tcp' -Name PortNumber).PortNumber
)
$rdpSnap | Out-File (Join-Path $OutDir 'rdp-registry.txt') -Encoding utf8

# 5) 还原说明
$restore = @"
# 远程配置还原说明

生成时间: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')
主机: $env:COMPUTERNAME

## 1. 防火墙（整包还原）

    netsh advfirewall import "$wfw"

会覆盖当前全部防火墙规则为备份时的状态。只想撤销单条规则时不要用这个，
改回 `Disable-NetFirewallRule -Name <规则名>`。

## 2. sshd 配置

    Copy-Item "$OutDir\sshd_config.bak" C:\ProgramData\ssh\sshd_config -Force
    Restart-Service sshd

## 3. 远程桌面开关

关闭远程桌面（还原到禁用）:

    Set-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Terminal Server' -Name fDenyTSConnections -Value 1

重新开启:

    Set-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Terminal Server' -Name fDenyTSConnections -Value 0
    Enable-NetFirewallRule -DisplayGroup '远程桌面'

## 4. 注意

- 关闭 RDP 前确认还有 SSH 或物理接触途径，否则会把自己锁在门外。
- 还原防火墙后，若规则名与备份时不同（系统语言/版本差异），用 rdp-firewall-rules.txt 逐条核对。
"@
$restore | Out-File (Join-Path $OutDir 'RESTORE.md') -Encoding utf8
Write-Host "[OK] RESTORE.md" -ForegroundColor Green
Write-Host "`n完成。把整个目录拷走留档。" -ForegroundColor Yellow
