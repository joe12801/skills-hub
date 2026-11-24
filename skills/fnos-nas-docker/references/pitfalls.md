# 飞牛 fnOS Docker 踩坑记录

## 1 daemon.json 被写成空文件

**症状**：改完加速器后 Docker 起不来，`systemctl status docker` 只给一句 `Job for docker.service failed`，不说原因。

**原因**：

```bash
echo "$PASS" | sudo -S tee /etc/docker/daemon.json <<EOF
{ "registry-mirrors": [...] }
EOF
```

`echo ... |` 这一段把标准输入占了，heredoc 的内容根本没送进 `tee`，`tee` 收到空输入，把文件截断成 0 字节。

**处置**：先写临时文件 → 校验 JSON → 再 install 到目标位置。`stat -c %s` 检查非空。

## 2 dockermgr.conf load failed

**症状**：`journalctl -u docker` 里有 `dockermgr.conf load failed`，`docker info` 报 daemon 连不上，`/var/lib/docker` 不存在。

**原因**：飞牛的 Docker 由 `dockermgr` 托管，`/var/lib/docker` 需要它初始化。手工改配置、或系统重装后残留配置，会让它加载失败，且**不会自动重建数据目录**。

**处置**：去飞牛 Web 管理 → 应用中心 → Docker → 启用/关闭再启用。让它自己把目录建好。手工补目录虽然能起，但后续升级容易再坏。

## 3 手改 daemon.json 后加速器不生效

**症状**：文件里明明写了 `registry-mirrors`，`docker info` 里却看不到。

**原因**：`dockermgr` 会在启动时用自己生成的配置覆盖 `daemon.json`。

**处置**：加速器在飞牛界面里开（走 `docker.fnnas.com`）。真的需要自定义，改 `dockermgr` 的配置源而不是最终文件。

## 4 断点续传把安装包搞坏

**症状**：`curl -C -` 续传完 133MB 的 tar.gz，解压报 `unexpected end of file`。反复续传还是坏。

**原因**：服务器返回的 Range 与本地已有片段的边界不一致，续传混段。

**处置**：**删掉重下整包**，别修。慢就换镜像（如 `gh-proxy.com`，实测 5MB/s vs 直连几乎不动）。下完先 `tar tzf` 验证。

## 5 大目录 chown -R 超时

**症状**：`chown -R user:group /vol1/docker/xxx` 跑 10 分钟没结束，SSH 会话被拖死。

**原因**：目录里有几十 GB 的音频/视频缓存，几十万个 inode。

**处置**：只 chown 必要子目录（配置文件、数据根），缓存目录保持原属主，或先清缓存。真需要全量改，放 `nohup` 后台跑并记录日志。

## 6 非交互环境 `su -` 卡住

**症状**：脚本里 `su - joe1280 -c 'docker ps'` 一直挂着。

**原因**：`su -` 会要求密码，非交互环境下就死等。

**处置**：验证权限别用 `su`，直接看进程的组：

```bash
grep Groups /proc/$(pgrep -f 'Runner.Listener' | head -1)/status
```

只要能读到 `docker`，说明该用户已有 docker 权限。

## 7 SFTP 上传 ENOENT

**症状**：`put` 到 `/vol1/docker/xxx/config.yml` 报 `No such file`，但目录明明存在。

**原因**：运维账号没有 home（`Could not chdir to home directory`），SFTP 的初始工作目录不存在；或目标目录刚被部署脚本清理掉。

**处置**：上传前先 `mkdir -p` 目标目录，且用**绝对路径**。

## 8 SSH 端口不是 22

**症状**：`Connection refused` on 2222。

**原因**：飞牛默认 22，用户改过才是别的端口；改动后服务不一定重启。

**处置**：22 和 2222 都试；`ss -tlnp | grep ssh` 看实际监听端口。

## 9 系统盘被镜像写满

**症状**：`docker pull` 报 `no space left on device`，但 `df -h /vol1` 还有空间。

**原因**：Docker 数据目录在系统盘（`/var/lib/docker`），镜像和构建缓存都写那里。

**处置**：`docker system df` 看占用，`docker image prune -a` / `docker builder prune` 清理；长期方案是把数据目录迁到 `/vol1`（通过飞牛界面配置，不要手改 daemon.json）。
