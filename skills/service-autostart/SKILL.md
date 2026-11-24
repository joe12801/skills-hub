---
name: service-autostart
description: 把一个由终端启动的常驻程序（Python Web API / 代理 / 下载器）注册成开机自启的系统服务，关掉终端、注销登录、重启机器都不掉线：Windows nssm（LocalSystem、Automatic、崩溃 5 秒重启、日志轮转、PATH 补全）与 Linux systemd（专用用户、Restart=always、journald、沙箱）两套模板，以及改配置后必须重启服务、日志可能含密钥等注意事项。当用户说「做成开机启动服务」「我关了 WorkBuddy 不就掉线了」「让它在后台一直跑」「重启后自动恢复」「SYSTEM 下找不到 ffmpeg」时使用。不适用于一次性任务（用计划任务 cron）或已由 Docker/K8s 托管的服务。
agent_created: true
---

# 把常驻程序注册成开机自启服务

**问题来源**：在聊天工具 / IDE 里用后台任务起的进程，属于该会话的进程树。关掉客户端、注销、重启机器就没了。要让服务真正独立，必须交给操作系统的服务管理器（Windows Service / systemd），而不是「后台运行」。

## 何时使用

- 「你做成开机启动服务吧，我关了 WorkBuddy 不就掉线了」
- 需要关终端、注销、重启后仍自动恢复
- 进程崩溃后要自动拉起
- 服务以 SYSTEM 身份运行时找不到 `ffmpeg` / `node` / `python`

不适用：一次性定时任务（用「任务计划程序」/ cron）；已由 Docker Compose / K8s 管理重启策略的容器；纯前台调试。

## 四条铁律

1. **用服务管理器，不用 `nohup` / 后台任务 / `&`。** 只有服务管理器能在注销和重启后拉起进程，并提供崩溃重启。
2. **服务进程的 PATH ≠ 你的 PATH。** LocalSystem / 专用用户下，用户级安装的 `ffmpeg`、`node`、`python` 全都不在 PATH 里。要么写**绝对路径**，要么显式补 `PATH`。
3. **改了 `.env` 或代码必须重启服务。** 配置在进程启动时读入并缓存，热改磁盘文件不会生效。
4. **日志会记录完整请求 URL（可能含 `api_key`）**。日志文件必须 gitignore、不外传，并配轮转。

## Windows：nssm

模板：`scripts/install-service.ps1`。以**管理员 PowerShell** 运行：

```powershell
powershell -ExecutionPolicy Bypass -File $SKILLS\service-autostart\scripts\install-service.ps1 `
  -ServiceName MyApi -AppDir "C:\path\to\app" -PythonExe "C:\path\to\python.exe" `
  -Script "run.py" -ExtraPath "C:\ffmpeg\bin;C:\Program Files\nodejs"
```

关键项（脚本已封装，逐条对应真实坑）：

| 项 | 值 | 为什么 |
|---|---|---|
| `Application` | python.exe **绝对路径** | 服务无交互 PATH |
| `AppDirectory` | 应用根目录 | `.env` / 相对路径从这里解析 |
| `AppParameters` | `-u run.py` | `-u` 让日志不缓冲，便于排障 |
| `AppEnvironmentExtra` | 补 `PATH=...` | SYSTEM 下找不到 ffmpeg / node |
| `AppStdout` / `AppStderr` | `data\service.log` | 统一日志 |
| `AppRotateFiles` / `AppRotateBytes` | `1` / `10485760` | 10MB 轮转，别撑爆磁盘 |
| `AppRestartDelay` | `5000` | 崩溃 5 秒后拉起 |
| `AppExit Default` | `Restart` | 任何非预期退出都重启 |
| `Start` | `SERVICE_AUTO_START` | 开机自启 |
| `ObjectName` | `LocalSystem` | 无需密码，权限足够 |

日常运维：

```powershell
Get-Service MyApi
Restart-Service MyApi            # 改 .env / 代码后必做
Get-Content data\service.log -Tail 50
nssm remove MyApi confirm       # 卸载
```

**坑**：若服务指向某个工具内置的 Python（版本化路径），该工具升级导致目录消失时服务会起不来。用 `nssm set MyApi Application "<新 python.exe 路径>"` 更新，或改成系统级 Python + venv。

**坑**：普通管理员杀不掉 LocalSystem 服务进程属正常，不要拿「模拟杀进程」来验证重启；核对 `AppExit Default=Restart` 配置即可。

## Linux：systemd

模板：`scripts/templates/app.service` + `scripts/install-service.sh`。

```bash
sudo sh scripts/install-service.sh myapi /opt/myapi /opt/myapi/.venv/bin/python run.py
sudo systemctl enable --now myapi
journalctl -u myapi -f
```

模板要点：

- **专用非 root 用户**（`User=myapi`），`WorkingDirectory` 指向应用根
- `Restart=always` + `RestartSec=5`，`EnvironmentFile` 读入 `.env`
- 日志交 `journald`（`StandardOutput=journal`），不自己写文件
- `NoNewPrivileges=true` / `ProtectSystem=strict` / `ReadWritePaths=` 只放行数据目录
- `After=network-online.target` + `Wants=network-online.target`

**坑**：`ProtectSystem=strict` 下整个文件系统只读，缓存目录必须用 `ReadWritePaths=` 显式放行，否则写缓存直接 `Read-only file system`。

**坑**：应用若监听 `127.0.0.1`，只能本机访问；对外要靠 Nginx 反代，别直接把端口暴露公网。

## 验证清单

```bash
# Windows
sc query MyApi | findstr STATE          # RUNNING
curl -s http://127.0.0.1:PORT/api/health

# Linux
systemctl is-enabled myapi             # enabled
systemctl is-active myapi              # active
curl -fsS http://127.0.0.1:PORT/api/health
```

再确认：关掉启动它的客户端后服务仍在、注销后仍在、重启机器后自动恢复；日志里没有把密钥外泄到版本库。

## 参考

- `references/pitfalls.md` — PATH 丢失、SYSTEM 权限、配置热改不生效、日志含密钥
- `scripts/install-service.ps1` — Windows nssm 一键注册
- `scripts/install-service.sh` + `scripts/templates/app.service` — Linux systemd 模板
