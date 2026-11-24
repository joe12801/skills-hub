#!/usr/bin/env bash
# 飞牛 fnOS Docker 体检：一次输出判断根因所需的全部信息
#
# 用法: sudo ./fnos-docker-doctor.sh
set -uo pipefail

hr() { printf '%.0s-' {1..60}; echo; }
say() { printf '\n[%s] %s\n' "$1" "$2"; hr; }

say 1 "系统与版本"
[ -f /etc/os-release ] && grep -E '^(PRETTY_NAME|VERSION)=' /etc/os-release
uname -a
echo "是否飞牛: $([ -d /usr/trim ] && echo YES || echo NO)"

say 2 "docker 服务"
systemctl is-active docker 2>/dev/null || echo "docker 未运行"
systemctl status docker --no-pager 2>/dev/null | sed -n '1,12p'

say 3 "dockermgr（飞牛管理层）"
if [ -x /usr/trim/bin/dockermgr ]; then
  echo "dockermgr 存在"
  /usr/trim/bin/dockermgr status 2>&1 | head -20 || true
else
  echo "未找到 /usr/trim/bin/dockermgr（可能不是飞牛，或路径不同）"
fi
ls -l /etc/docker/ 2>/dev/null

say 4 "daemon.json"
if [ -f /etc/docker/daemon.json ]; then
  SIZE=$(stat -c %s /etc/docker/daemon.json)
  echo "大小: ${SIZE} 字节"
  if [ "$SIZE" -eq 0 ]; then
    echo "[问题] 文件为空！这是 heredoc 被 sudo 吞掉的典型症状"
  else
    python3 -c 'import json;json.load(open("/etc/docker/daemon.json"));print("JSON 合法")' 2>&1
    cat /etc/docker/daemon.json
  fi
else
  echo "不存在（飞牛由 dockermgr 生成，缺失时正常）"
fi

say 5 "数据目录"
if [ -d /var/lib/docker ]; then
  echo "已初始化"
  du -sh /var/lib/docker 2>/dev/null
else
  echo "[问题] /var/lib/docker 不存在 → Docker 从未初始化，去管理界面启用 Docker"
fi

say 6 "磁盘"
df -h / /vol1 2>/dev/null

say 7 "镜像仓库连通性"
printf 'Hub  : '
if timeout 8 curl -sI https://registry-1.docker.io/v2/ >/dev/null 2>&1; then echo "可达"; else echo "不可达（正常，走 ACR/GHCR）"; fi
printf 'GHCR : '
if timeout 8 curl -sI https://ghcr.io/v2/ >/dev/null 2>&1; then echo "可达"; else echo "不可达"; fi
printf 'ACR  : '
if timeout 8 curl -sI https://crpi-wv2uaegt8g2y0g3c.cn-guangzhou.personal.cr.aliyuncs.com/v2/ >/dev/null 2>&1; then echo "可达"; else echo "不可达"; fi

say 8 "容器与资源"
docker ps --format 'table {{.Names}}\t{{.Image}}\t{{.Status}}' 2>/dev/null || echo "无法访问 docker（无权限或未运行）"
docker images --format '{{.Repository}}:{{.Tag}} {{.Size}}' 2>/dev/null | head -10

say 9 "当前用户与组"
echo "whoami: $(whoami)"
id
getent group docker >/dev/null 2>&1 && echo "docker 组存在" || echo "docker 组不存在"

say 10 "结论提示"
echo "对照 SKILL.md 第 1 节判据表："
echo "  - dockermgr.conf load failed 或 /var/lib/docker 缺失 → 去界面启用 Docker"
echo "  - daemon.json 为空 → 按第 4 节用临时文件重写"
echo "  - pull 全超时 → 按第 3 节四级回退"
