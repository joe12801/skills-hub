---
name: cloud-desktop
description: "在沙箱容器里搭建可通过 Tailscale 远程连接的 VNC 虚拟桌面（Xvfb + openbox + x11vnc + Chrome），并处理容器休眠重建后的免授权恢复。当用户说'搭云电脑''远程连桌面''VNC''Tailscale 连进来''桌面掉线了''恢复桌面''连进沙箱操作'时使用。含首次安装授权、凭证备份、一键恢复三个流程。"
license: MIT
metadata:
  version: 1.0.0
  author: joe12801
description_zh: "在沙箱容器里搭建可通过 Tailscale 远程连接的 VNC 虚拟桌面，并处理容器休眠重建后的免授权恢复。触发词：搭云电脑、远程连桌面、VNC、Tailscale、桌面掉线、恢复桌面。"
description_en: "Build a Tailscale-accessible VNC virtual desktop in the sandbox and restore it after container recreation without re-authorization. Trigger: cloud desktop, VNC, Tailscale, remote desktop, restore desktop."
---

# 云电脑桌面技能

在沙箱容器里搭一个可通过 Tailscale 从用户设备远程连接的 VNC 桌面，并解决容器休眠重建后的恢复问题。

## 三种场景

| 场景 | 脚本 | 说明 |
|---|---|---|
| **首次搭建** | `scripts/setup.sh` | 装 Tailscale + 生成授权链接 + 搭桌面。用户需点一次授权链接 |
| **容器重建后恢复** | `scripts/restore.sh` | 用备份凭证免授权恢复 Tailscale + 桌面，无需用户操作 |
| **只搭桌面** | `scripts/desktop.sh` | 仅起 Xvfb/openbox/x11vnc/Chrome，不动 Tailscale；若已装 WorkBuddy 会自动拉起并恢复登录态 |
| **更新备份** | `scripts/backup.sh` | 授权成功后调用，保存 Tailscale 凭证和安装包 |
| **备份 WorkBuddy 登录态** | `scripts/backup-workbuddy-login.sh` | 用户扫码登录 WorkBuddy 后调用，保存 keyblob/Cookies/用户数据到 `/workspace/cloud-backup/` |
| **恢复 WorkBuddy 登录态** | `scripts/restore-workbuddy-login.sh` | 登录态丢失时从冗余包还原，免重新扫码 |

`<skill-directory>` = 本 SKILL.md 所在目录。

## 工作模式

### 首次搭建
1. 运行 `bash <skill-directory>/scripts/setup.sh`
2. 如果输出了授权链接（形如 `https://login.tailscale.com/a/xxx`），**把链接完整发给用户**，让用户点开授权
3. 用户授权后，运行 `bash <skill-directory>/scripts/backup.sh` 保存凭证（以后可免授权恢复）
4. 把连接信息发用户：Tailscale IP、VNC 地址 `IP:5900`（无密码）、节点名

### 容器重建后恢复（用户说"掉线了/连不上了"）
1. 运行 `bash <skill-directory>/scripts/restore.sh`
2. 它会用 `backup/tailscaled.state` 里的凭证自动登录，无需用户授权
3. 若主备份 state 丢失，脚本自动从 `/workspace/cloud-backup/` 的冗余包恢复（同样免授权），无需人工介入
4. 把新的 Tailscale IP 和 VNC 地址发用户（IP 可能变）

## 关键知识（踩过的坑）

1. **授权等待进程不能杀**：`tailscale up --qr` 会阻塞等用户点链接。**绝不能用 `timeout` 包住它**——超时杀掉进程后，用户再点链接时接收进程已死，授权白点。必须用 `nohup ... &` 后台常驻。`setup.sh` 已处理。
2. **一次一个链接**：每次 `tailscale up` 生成新链接，旧链接作废。如果用户说"我点了但没连上"，多半是链接过期或等待进程被杀了，重新生成一次。
3. **容器无 systemd**：不能靠 systemctl，必须手动 `nohup tailscaled --tun=userspace-networking --state=... &` 启动。
4. **TUN 设备**：`--tun=userspace-networking` 模式兼容性最好；`/dev/net/tun` 通常在，但用 userspace 更稳。
5. **下载慢/502**：Tailscale 包 41MB，这个环境网络不稳，`setup.sh` 带 6 次重试；备份目录有 deb 安装包可免下载。
6. **持久化边界**：只有 `/root/.codebuddy/` 和 `/workspace` 跨容器重建持久化。所以备份必须放在 `<skill-directory>/backup/`（在 .codebuddy 下），**不要放 `/var/lib/tailscale`**（会被清空）。
7. **state 凭证识别**：`tailscaled.state` 里登录凭证在 `_profiles` 字段（base64），有它才能免授权。没有则必须重新授权。
8. **双层备份兜底**：凭证有两层。主备份在 `<skill-directory>/backup/`（.codebuddy 内，随沙箱持久）；冗余备份是 `/workspace/cloud-backup/sensitive-config-*.tar.gz`（权限 600，含凭证 + models.json + config.json + deb 安装包）。`restore.sh` 若发现主备份 state 丢失，会自动从冗余包取最新的一个恢复，仍免授权。测试过可正常拉起。**arball 含明文凭证，绝不可上传公开仓库或外传**；发布 skill 时只推脚本和 SKILL.md，不要推 backup/ 或冗余包。
9. **WorkBuddy 桌面端登录态**：装在 `/home/ubuntu/.workbuddy/`（ubuntu 用户下，Electron 不能 root 跑）。登录凭证核心是 `keyblob`（加密块）+ `device-id` + `local_storage/` + `app/session/`（含 Cookies）+ 用户数据目录。用 `backup-workbuddy-login.sh` 备份到 `/workspace/cloud-backup/workbuddy-login-*.tar.gz`（约 420K，权限 600）。`desktop.sh` 检测到 `keyblob` 丢失会自动从最新备份还原再拉起，免重新扫码。**扫码登录必须由用户本人完成**（微信/验证码，无 API 可代劳）；登录态备份含凭证，同样禁止外传或上公开仓库。
10. **Chrome 在服务器上的启动坑**：`shell.openExternal`（WorkBuddy 点登录调浏览器）在服务器上常失败。原因：Chrome 配置目录 `~/.config/google-chrome` 不存在时，会崩在 `FATAL:base/path_service.cc:264 Failed to get the path for 1001`——这里的 1001 是 Chrome 内部 path key 枚举值，不是 uid。解决：先 `mkdir -p ~/.config/google-chrome/{Default,"Crash Reports"}` 并 chown 给目标用户。首次启动还要点掉「服务条款」「欢迎页」「登录 Chrome」三个引导弹窗，才会显示目标登录页。

## 连接信息模板

恢复/搭建成功后，按此格式发用户：

```
Tailscale IP : 100.x.x.x
Tailscale 名 : cubebox.tailxxx.ts.net
VNC 地址     : 100.x.x.x:5900 (无密码)
分辨率       : 1280x800
```

用户用 Tailscale 客户端连入后，用 VNC Viewer 等连 `IP:5900`。

## 注意

- 桌面里**没有 WorkBuddy 客户端**，连进去不能切换当前对话的模型——这点要如实告知用户，避免误解。
- Tailscale 节点密钥不过期，但容器休眠/销毁会杀掉进程；恢复靠 `restore.sh`。
- backup 目录里的 `tailscaled.state` 含登录凭证，**不要提交到公开仓库**；若要把此 skill 发布，需在 .gitignore 排除 `backup/`。
