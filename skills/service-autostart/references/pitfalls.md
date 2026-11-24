# 服务化踩坑记录

## 1 后台任务 ≠ 开机自启

**症状**：在聊天工具 / IDE 里用后台任务启动 API，关掉客户端、注销、重启机器后服务就没了，远程域名 502 / 端口无监听。

**根因**：该进程属于客户端会话的进程树，随会话一起结束。`nohup`、`&`、`Start-Process` 都不能解决注销与重启后的恢复。

**处置**：交给服务管理器 —— Windows Service（nssm）/ systemd。两者都提供 Automatic 启动、崩溃重启、日志归集。

## 2 LocalSystem 下找不到 ffmpeg / node / python

**症状**：服务起来了，但业务请求失败，日志显示找不到 `ffmpeg` 或 `node`。

**根因**：服务以 `NT AUTHORITY\SYSTEM` 运行，PATH 与交互会话完全不同。用户级安装的 `C:\ffmpeg\bin`、`Program Files\nodejs`、工具内置 Python 都不在里面。

**处置**（两条都要）：
- `Application` 写 python.exe 的**绝对路径**
- `AppEnvironmentExtra` 显式补 `PATH=...`

```powershell
& nssm set MyApi AppEnvironmentExtra "PATH=C:\ffmpeg\bin;C:\Program Files\nodejs;C:\Windows\system32;C:\Windows"
```

或者在 `.env` 里把依赖写成绝对路径（如 `MUSIC_FFMPEG_PATH=C:/ffmpeg/bin/ffmpeg.exe`）。

## 3 改了 `.env` / 代码不生效

**症状**：改了配置，刷新页面 / 重新请求仍是旧值。

**根因**：配置在**进程启动时**读入并缓存到内存，热改磁盘文件不影响已运行进程。

**处置**：`Restart-Service MyApi`（Windows）/ `sudo systemctl restart myapi`（Linux）。改 unit 文件还要先 `systemctl daemon-reload`。

## 4 systemd `ProtectSystem` 把缓存目录变成只读

**症状**：服务启动后立即报 `Read-only file system`，写缓存失败。

**根因**：`ProtectSystem=full/strict` 下大部分文件系统只读。

**处置**：所有需要写的目录（数据、下载、日志、缓存）必须用 `ReadWritePaths=` 显式放行，并确保属主是服务专用用户。新增缓存目录时要同步改 unit + `daemon-reload` + restart。

## 5 日志含完整请求 URL（含 `api_key`）

**症状**：`data/service.log` 里能看到 `GET /api/search?q=...&api_key=...`。

**处置**：
- `*.log` 加入 `.gitignore`
- 配日志轮转（nssm `AppRotateBytes=10485760`；systemd 用 journald 自带轮转）
- 明确告知用户日志不要外传
- 对外提供域名时靠 Nginx 反代 + API Key，别把 8765 直接暴露公网

## 6 绝对路径指向「工具内置 Python」的长期风险

**症状**：服务指向某个工具版本化目录下的 python.exe（`.../versions/3.13.12/python.exe`）。

**根因**：该工具升级后旧版本目录可能消失，服务开机时找不到解释器直接起不来。

**处置**：优先用系统级 Python + 项目内 venv，路径稳定。若必须用工具内置解释器，记录好更新命令：

```powershell
& nssm set MyApi Application "<新 python.exe 路径>"
```

## 7 不要拿「模拟杀进程」验证崩溃重启

**症状**：想 kill 掉服务进程验证自动重启，普通管理员权限杀不掉 LocalSystem 进程。

**说明**：这是权限设计，不是配置失败。核对 `AppExit Default=Restart` + `AppRestartDelay` 即可，或用 `nssm` 的受控停止再观察。强行提权去杀生产服务反而有风险。

## 8 验证顺序

1. `sc query` / `systemctl is-active` → RUNNING / active
2. `curl /api/health` → 200
3. 关掉启动它的客户端 → 服务仍可访问
4. 注销登录 → 仍可访问
5. 重启机器 → 自动恢复
6. 日志里没有把密钥写进版本库

只做第 1 步就宣布「装好了」是最常见的过度乐观。
