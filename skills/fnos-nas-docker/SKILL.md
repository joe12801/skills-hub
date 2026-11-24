---
name: fnos-nas-docker
description: 在飞牛 fnOS（FNOS）上把 Docker 跑起来并可靠拉镜像——dockermgr 接管 daemon.json 导致的启动失败、/var/lib/docker 未初始化、Docker Hub 直连不通的加速与回退、大目录放系统盘被写满，以及写配置时容易把文件写成空的真实坑。当用户说「飞牛上 docker 起不来」「fnOS 装不了容器」「pull 超时/拉不动镜像」「NAS 上装个服务」时使用。
agent_created: true
---

# 飞牛 fnOS 上的 Docker

## 何时使用
- 飞牛 NAS 上 Docker 服务起不来、`docker ps` 报 daemon 连不上
- 能连但 `docker pull` 一律超时
- 要在飞牛上部署一个长期运行的容器服务（音乐、下载、网盘等）

不适用：普通 Linux/Debian 的 Docker（那是标准流程）；群晖/威联通（包管理不同）。

## 四条铁律

1. **不要手改 `/etc/docker/daemon.json`。** 飞牛的 Docker 由 `dockermgr` 接管，配置由它生成/覆盖。手改会与 `dockermgr.conf` 冲突，典型后果是 Docker 起不来、加速器不生效。
2. **`dockermgr.conf load failed` + `/var/lib/docker` 不存在 = 从未初始化。** 不是配置写错，是 Docker 从来没被正确启用过。**去飞牛管理界面「应用中心 → Docker」点一下启用**，让它自己初始化，比手工补目录快得多也干净。
3. **Docker Hub 在这个环境基本不可用。** 国内直连 `registry-1.docker.io` 常年超时。方案按优先级：飞牛自带加速 → 阿里云 ACR → GHCR → 离线 `save/load`。
4. **数据别放系统盘。** 飞牛的数据盘通常是 `/vol1`（可能还有 `/vol2`），系统盘空间很小。容器数据、镜像、缓存全部指到 `/vol1/...`。

## 1 诊断三板斧

```bash
# 1) 服务层
systemctl status docker --no-pager | head -20
journalctl -u docker -n 50 --no-pager

# 2) 飞牛管理层（关键，普通 Debian 没有）
ls -l /usr/trim/bin/dockermgr 2>/dev/null
/usr/trim/bin/dockermgr status 2>/dev/null || true
cat /etc/docker/daemon.json 2>/dev/null

# 3) 数据目录
ls -ld /var/lib/docker 2>/dev/null || echo "MISSING /var/lib/docker"
df -h / /vol1
```

判据：

| 现象 | 结论 | 处置 |
|---|---|---|
| `dockermgr.conf load failed` | Docker 未初始化 | 去界面启用（见第 2 节） |
| `/var/lib/docker` MISSING | 同上 | 同上 |
| `Cannot connect to the Docker daemon` 但进程在 | socket 权限 / 用户不在 docker 组 | `usermod -aG docker <user>` + 重启会话 |
| `daemon.json` 内容为空 | 写配置时被 heredoc/sudo 吞了 | 重写（见第 4 节） |
| 能起但 `pull` 全超时 | 网络出口问题 | 第 3 节换源 |

一条命令跑完：`sudo ./scripts/fnos-docker-doctor.sh`

## 2 启用 Docker（走界面，不要手工补目录）

1. 飞牛 Web 管理 → 应用中心 → 找到 Docker → 安装/启用
2. 等它把 `/var/lib/docker` 初始化完（`docker info` 能出结果即完成）
3. 确认：`docker run --rm hello-world`

只有界面走不通时才手工兜底，且要**先备份**再动 `dockermgr` 的配置目录。

## 3 拉镜像：四级回退

### 3.1 飞牛自带加速
飞牛提供 `docker.fnnas.com` 镜像加速。它由 dockermgr 管理，在界面里开，**不要**手写进 daemon.json。

### 3.2 阿里云 ACR（最稳）
把镜像推到自己的 ACR 个人版仓库，NAS 上拉 ACR 地址：

```
crpi-xxxxxxxx.cn-guangzhou.personal.cr.aliyuncs.com/<namespace>/<image>:latest
```

登录一次即可：`docker login crpi-xxxxxxxx.cn-guangzhou.personal.cr.aliyuncs.com`

### 3.3 GHCR
`ghcr.io/<owner>/<image>:latest`。国内时快时慢，做 ACR 的兜底。

### 3.4 离线 save/load（完全没外网）
在能拉镜像的机器上：

```bash
docker pull ghcr.io/owner/img:latest
docker save ghcr.io/owner/img:latest | gzip -1 > img.tar.gz   # -1 省时间，压缩率够用
# 传到 NAS 后
gunzip -c img.tar.gz | docker load
```

### 验证与判断

```bash
time curl -sI https://registry-1.docker.io/v2/ | head -3      # Hub 通不通
timeout 10 docker pull hello-world && echo "Hub OK" || echo "Hub 不可用，走 ACR"
```

## 4 写配置别被 heredoc 吞掉（真实事故）

错误写法：

```bash
echo "$PASS" | sudo -S tee /etc/docker/daemon.json <<EOF     # ← heredoc 被 echo 吃掉
{ "registry-mirrors": ["https://docker.fnnas.com"] }
EOF
```

结果：`daemon.json` 被写成**空文件**，Docker 起不来，而且不报"文件为空"，只是启动失败。

正确写法（用临时文件 + install，可校验）：

```bash
cat > /tmp/daemon.json <<'EOF'
{ "registry-mirrors": ["https://docker.fnnas.com"] }
EOF
python3 -c 'import json,sys; json.load(open("/tmp/daemon.json"))' && echo JSON OK
sudo install -m 644 /tmp/daemon.json /etc/docker/daemon.json
```

**任何写配置的操作，写完先 `cat` 一遍确认非空**，这一条能省掉整轮排查。

## 5 部署一个服务（最小骨架）

```bash
mkdir -p /vol1/docker/<svc> /vol1/docker/<svc>/data
cd /vol1/docker/<svc>

cat > docker-compose.yml <<'EOF'
services:
  app:
    image: ${IMAGE}
    restart: unless-stopped
    ports: ["2233:2233"]
    volumes:
      - ./data:/app/data
    environment:
      TZ: Asia/Shanghai
EOF

cat > .env <<'EOF'
IMAGE=crpi-xxx.cn-guangzhou.personal.cr.aliyuncs.com/xxx/app:latest
EOF

docker compose pull && docker compose up -d
docker compose ps
```

要点：
- `restart: unless-stopped` —— NAS 重启后自动拉起
- 数据目录用相对路径 `./data`，整个目录可整体搬迁
- 镜像走 `.env` 变量，换源不用改 compose

## 6 SSH 与账号的几个坑

| 现象 | 原因 | 处置 |
|---|---|---|
| 2222 端口 refused | 飞牛默认 SSH 可能是 22，用户改过才用 2222 | 两个都试一遍 |
| 登录后 `Could not chdir to home directory` | 该账号没有 home（系统账号风格） | 用绝对路径，别依赖 `~`；SFTP 上传前先 `mkdir -p` |
| `su - <user>` 卡住 | 需要密码，非交互环境会一直等 | 改用 `/proc/<pid>/status` 看进程的 `Groups` 验证权限 |
| `chown -R` 超时 | 目录里有几十 GB 缓存 | 只 chown 必要子目录，别递归整个数据盘 |

## 参考
- `references/pitfalls.md` — dockermgr、空文件、续传坏包、权限等完整踩坑记录
- `scripts/fnos-docker-doctor.sh` — 一次输出诊断三板斧的全部结果
