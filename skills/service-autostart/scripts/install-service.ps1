<#
.SYNOPSIS
  用 nssm 把常驻程序注册成 Windows 开机自启服务（管理员 PowerShell）。

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File install-service.ps1 `
    -ServiceName MyApi -AppDir "C:\apps\myapi" `
    -PythonExe "C:\apps\myapi\.venv\Scripts\python.exe" -Script "run.py" `
    -ExtraPath "C:\ffmpeg\bin;C:\Program Files\nodejs" -NssmPath "C:\tools\nssm.exe"

.NOTES
  只做服务注册，不改应用代码。重复执行会先卸载同名服务再重建。
  所有带副作用的动作都要求显式传参，没有 -WhatIf 式的默认静默改动以外的行为。
#>
[CmdletBinding()]
param(
  [Parameter(Mandatory=$true)][string]$ServiceName,
  [Parameter(Mandatory=$true)][string]$AppDir,
  [Parameter(Mandatory=$true)][string]$PythonExe,
  [string]$Script = "run.py",
  [string]$ExtraPath = "",
  [Parameter(Mandatory=$true)][string]$NssmPath,
  [int]$Port = 0
)

$ErrorActionPreference = 'Stop'

function Assert-Admin {
  $id = [Security.Principal.WindowsIdentity]::GetCurrent()
  $p  = New-Object Security.Principal.WindowsPrincipal($id)
  if (-not $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw "请用管理员 PowerShell 运行本脚本"
  }
}
Assert-Admin

if (-not (Test-Path $NssmPath))   { throw "nssm 不存在: $NssmPath" }
if (-not (Test-Path $AppDir))     { throw "应用目录不存在: $AppDir" }
if (-not (Test-Path $PythonExe))  { throw "python 不存在: $PythonExe" }
if (-not (Test-Path (Join-Path $AppDir $Script))) { throw "入口脚本不存在: $AppDir\$Script" }

$logDir = Join-Path $AppDir 'data'
if (-not (Test-Path $logDir)) { New-Item -ItemType Directory -Path $logDir | Out-Null }
$logFile = Join-Path $logDir 'service.log'

Write-Host "== 1/4 清理同名旧服务 ==" -ForegroundColor Cyan
$existing = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
if ($existing) {
  & $NssmPath stop    $ServiceName 2>$null | Out-Null
  & $NssmPath remove  $ServiceName confirm 2>$null | Out-Null
  Write-Host "   已移除旧服务 $ServiceName"
}

Write-Host "== 2/4 注册 ==" -ForegroundColor Cyan
& $NssmPath install $ServiceName $PythonExe "-u $Script"
if ($LASTEXITCODE -ne 0) { throw "nssm install 失败" }

# 关键项：服务进程的 PATH 与交互会话完全不同
& $NssmPath set $ServiceName AppDirectory        $AppDir
& $NssmPath set $ServiceName AppParameters       "-u $Script"
& $NssmPath set $ServiceName DisplayName         "$ServiceName (managed)"
& $NssmPath set $ServiceName Description         "Managed by service-autostart skill"
& $NssmPath set $ServiceName Start               SERVICE_AUTO_START
& $NssmPath set $ServiceName ObjectName          LocalSystem

# SYSTEM 下找不到 ffmpeg / node / python 就靠这一行
if ($ExtraPath -ne '') {
  & $NssmPath set $ServiceName AppEnvironmentExtra "PATH=$ExtraPath;$env:SystemRoot\system32;$env:SystemRoot"
}

# 日志：统一文件 + 10MB 轮转（访问日志可能含 api_key，勿外传、勿入库）
& $NssmPath set $ServiceName AppStdout            $logFile
& $NssmPath set $ServiceName AppStderr            $logFile
& $NssmPath set $ServiceName AppRotateFiles       1
& $NssmPath set $ServiceName AppRotateOnline      1
& $NssmPath set $ServiceName AppRotateBytes       10485760

# 崩溃 5 秒后拉起；任何非预期退出都重启
& $NssmPath set $ServiceName AppRestartDelay      5000
& $NssmPath set $ServiceName AppExit Default Restart

Write-Host "== 3/4 启动 ==" -ForegroundColor Cyan
& $NssmPath start $ServiceName
Start-Sleep -Seconds 2

Write-Host "== 4/4 状态 ==" -ForegroundColor Cyan
Get-Service $ServiceName | Select-Object Name, Status, StartType | Format-Table -AutoSize
if ($Port -gt 0) {
  try {
    $r = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/api/health" -UseBasicParsing -TimeoutSec 5
    Write-Host "   health: HTTP $($r.StatusCode)"
  } catch {
    Write-Host "   health 未通过（服务可能仍在启动，看日志）：$logFile" -ForegroundColor Yellow
  }
}

Write-Host ""
Write-Host "完成。常用命令："
Write-Host "  Restart-Service $ServiceName          # 改 .env / 代码后必做"
Write-Host "  Get-Content '$logFile' -Tail 50"
Write-Host "  & '$NssmPath' remove $ServiceName confirm   # 卸载"
Write-Host ""
Write-Host "提醒：" -ForegroundColor Yellow
Write-Host "  1) 服务指向的是 python 绝对路径，若该解释器被升级/移动，用"
Write-Host "     & '$NssmPath' set $ServiceName Application '<新路径>' 更新"
Write-Host "  2) $logFile 含完整请求 URL，务必 gitignore 且不要外传"
Write-Host "  3) LocalSystem 进程普通管理员杀不掉属正常，核对 AppExit Default=Restart 即可"
