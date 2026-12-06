---
name: sandbox-tailscale-ssh
description: 在无 systemd、无 /dev/net/tun 的云沙箱/Linux 容器中，用 Tailscale + sshd 搭建远程 SSH 访问通道，让用户从自己电脑连接并交互。当用户要求「远程连接这台云电脑」「配置 SSH」「Tailscale 组网」「内网穿透 SSH」「从本地连沙箱」「恢复掉线的 SSH」时使用。含用户态网络模式、端口转发、休眠唤醒后恢复、故障排查。
allowed-tools: Read, Write, Bash
---

# Sandbox Tailscale SSH

在云沙箱容器里搭建一条**从用户本地电脑 SSH 进来**的私有加密通道。基于 Tailscale（WireGuard mesh VPN）+ openssh-server，走用户态网络模式，不依赖 systemd 和 TUN 设备。

## 何时使用

- 用户想从自己的电脑/手机远程连接当前云沙箱
- 用户要求配置 Tailscale、SSH、远程访问、内网穿透
- 沙箱休眠唤醒后，SSH 掉线需要恢复

## 关键背景（务必先理解，否则会踩坑）

云沙箱容器与常规 Linux 主机有三点不同，决定了整套方案的形态：

| 约束 | 影响 | 应对 |
|------|------|------|
| **无 `/dev/net/tun`** | Tailscale 默认 TUN 模式无法启动 | 必须用 `--tun=userspace-networking` |
| **无 systemd（PID 1 非 systemd）** | 不能用 `systemctl` 管理服务 | 用 `&` 后台运行 + `nohup`/托管后台任务 |
| **休眠唤醒后进程全停** | tailscaled、sshd 都会消失 | 需要时可设定时保活任务自动重启 |

另外，容器里的 `nproc`/`free -h` 显示的是**宿主机视图**（如 32 核/123G），真实配额要看 cgroup（`/sys/fs/cgroup/cpu.max`、`memory.max`）。这与本 skill 无关，但如果向用户描述配置，务必用 cgroup 数值，别报错数字。

## 标准流程

### 前置：确认环境约束

```bash
ls -l /dev/net/tun 2>&1              # 通常不存在
ps -p 1 -o comm=                     # 通常不是 systemd
```

### 方式 A：一键脚本（推荐）

运行 bundled 脚本，它完成安装 sshd、创建用户、装 Tailscale、启动 tailscaled（用户态模式）、输出授权链接：

```bash
bash <skill-directory>/scripts/setup_tailscale_ssh.sh \
  --ssh-user worker --ssh-pass '你的密码' --hostname cloud-sandbox
```

脚本会打印一个 `https://login.tailscale.com/a/...` 授权链接。**把它原样发给用户，让用户在浏览器登录并点 Connect**（支持 Google/Microsoft/GitHub/Apple 账号）。

### 方式 B：手动分步（需要精细控制时）

1. **安装 sshd**
   ```bash
   apt-get update -qq && apt-get install -y -qq openssh-server
   mkdir -p /run/sshd
   ```

2. **创建非 root 用户**（Tailscale 默认策略禁止 root 登录）
   ```bash
   useradd -m -s /bin/bash worker
   echo 'worker:密码' | chpasswd
   ```

3. **安装 Tailscale**（官方静态二进制，版本按需更新）
   ```bash
   cd /tmp && curl -sL -o ts.tgz \
     https://pkgs.tailscale.com/stable/tailscale_<版本>_amd64.tgz
   tar xzf ts.tgz
   cp tailscale_<版本>_amd64/{tailscale,tailscaled} /usr/local/bin/
   ```

4. **启动 tailscaled（关键：用户态网络）**
   ```bash
   mkdir -p /var/lib/tailscale /run/tailscale
   tailscaled --tun=userspace-networking \
     --statedir=/var/lib/tailscale \
     --socket=/run/tailscale/tailscaled.sock >/tmp/tailscaled.log 2>&1 &
   ```
   > 守护进程容易在会话结束时被回收。若要长期在线，用「托管后台任务」方式启动（如 Agent 的 `run_in_background`），而非普通 `&`。

5. **发起授权**
   ```bash
   tailscale --socket=/run/tailscale/tailscaled.sock up --hostname=cloud-sandbox --timeout=10s
   ```
   输出授权链接发给用户。授权后用 `tailscale --socket=... status` 确认：`cloud-sandbox` 出现在列表中即为成功。

6. **启动 sshd**（监听非标准端口，避免冲突）
   ```bash
   /usr/sbin/sshd -D -p 2202 -o PasswordAuthentication=yes >/tmp/sshd.log 2>&1 &
   ```

7. **配置 tailnet 端口转发**（把 tailnet 的 2222 转到本机 sshd 的 2202）
   ```bash
   tailscale --socket=/run/tailscale/tailscaled.sock serve --bg \
     --tcp=2222 tcp://localhost:2202
   ```
   这条命令幂等，可重复执行。

### 用户侧连接

用户电脑装 Tailscale 客户端、用**同一账号**登录后：

```bash
ssh worker@<云电脑tailnet-ip> -p 2222     # 密码认证
```

tailnet IP 从 `tailscale status` 获取（形如 `100.x.y.z`）。也可用主机名 `cloud-sandbox`（MagicDNS 默认开启）。

传文件：
```bash
scp -P 2222 本地文件 worker@<ip>:/workspace/
```

## 两种 SSH 认证方案的选择

实践中发现用户可能不喜欢 Tailscale SSH 的「网页二次验证」。两套方案对比，按需选：

| 方案 | 连接命令 | 认证方式 | 优点 | 缺点 |
|------|---------|---------|------|------|
| **Tailscale SSH** | `ssh worker@cloud-sandbox`（端口 22） | tailnet 身份，可能弹网页验证 | 免密码、密钥托管 | 有浏览器验证步骤 |
| **密码 + serve 转发**（本 skill 默认） | `ssh worker@ip -p 2222` | 用户名+密码 | 无网页验证，简单直接 | 需管理密码 |

切换到密码方案：
```bash
tailscale --socket=... set --ssh=false                      # 关闭 Tailscale SSH
tailscale --socket=... serve --bg --tcp=2222 tcp://localhost:2202
```

## 休眠唤醒后的恢复（高频）

沙箱休眠唤醒后，磁盘数据（含 Tailscale 授权状态 `/var/lib/tailscale`）都在，但**进程全停**，SSH 连不上。恢复只需三步：

```bash
# 1. 重启 tailscaled
tailscaled --tun=userspace-networking --statedir=/var/lib/tailscale \
  --socket=/run/tailscale/tailscaled.sock >/tmp/tailscaled.log 2>&1 &
# 2. 重启 sshd
mkdir -p /run/sshd && /usr/sbin/sshd -D -p 2202 -o PasswordAuthentication=yes >/tmp/sshd.log 2>&1 &
# 3. 恢复端口转发（幂等）
tailscale --socket=/run/tailscale/tailscaled.sock serve --bg --tcp=2222 tcp://localhost:2202
```

**重要**：tailnet IP 在唤醒后通常不变，连接命令无需改。若要自动恢复，可用平台的「定时自动化任务」每 30 分钟检查并重启这几个进程（跑在免费模型上成本极低）。注意：新建任务=新沙箱，配置不保留，需重新跑一遍本流程。

## 故障排查

| 现象 | 原因 | 解决 |
|------|------|------|
| `tailscaled` 起不来 | 缺 TUN 设备却用了默认模式 | 确认加了 `--tun=userspace-networking` |
| `tailscale status` 报 connection refused | 守护进程掉了 | 重启 tailscaled（见上） |
| 授权链接过期 | `up` 超时 | 重跑 `tailscale up --hostname=...` |
| SSH 连不上（2222） | sshd 没起或转发没配 | 检查 `ss -tlnp | grep 2202` 和 `tailscale serve status` |
| 网页验证太麻烦 | 开了 Tailscale SSH | 用密码方案：`set --ssh=false` + serve 转发 |
| 休眠后全断 | 进程被回收 | 执行「休眠唤醒后的恢复」三步 |
| 连接命令里 IP 变了 | 极少见 | `tailscale status` 查新 IP |

诊断命令：
```bash
tailscale --socket=/run/tailscale/tailscaled.sock status
ss -tlnp | grep -E '2202|2222'
pgrep -a tailscaled; pgrep -a sshd
cat /tmp/tailscaled.log | tail -20
```

## 安全与成本提示

- 密码/API Key 不要硬编码进本 skill 或脚本参数历史；脚本支持运行时传入，用户自行保管
- Tailscale 客户端开源、流量端到端加密；其控制面为境外实体，敏感场景可考虑自建 Headscale/WireGuard 替代（本 skill 不覆盖）
- 容器 root 权限仅在容器内有效，隔离于宿主机；仍不要把重要密钥/数据长期放沙箱
- 用 Tailscale 组网 + SSH 属正常使用，不触发平台风控；但勿用于挖矿、攻击、代理滥用

## 参考

- `references/tailscale-concepts.md`：Tailscale 与内网穿透的区别、账户/设备模型、计费、信任模型等背景知识，用户问起时用。
