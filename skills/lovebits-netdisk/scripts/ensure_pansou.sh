#!/usr/bin/env bash
# 自愈启动 pansou 聚合搜索服务。
# 沙箱休眠会清掉 docker 容器和镜像，此脚本一键恢复：检测 -> 拉镜像(南大代理) -> 建容器 -> 等待就绪。
# 幂等：已在线时直接退出，不重复操作。

set -u

ENDPOINT="http://127.0.0.1:8888"
IMG_ORIG="ghcr.io/fish2018/pansou:latest"
IMG_MIRROR="ghcr.nju.edu.cn/fish2018/pansou:latest"
PLUGINS="labi,susu,wanou,zhizhen,duoduo,huban,muou,ouge,shandian,hunhepan,pansearch"

health() {
  curl -s --max-time 3 "${ENDPOINT}/api/health" 2>/dev/null | grep -q .
}

if health; then
  echo "pansou 已在线"
  exit 0
fi

echo "pansou 未响应，开始自愈..."

# 容器存在但停止 -> 先尝试启动
if docker ps -a --format '{{.Names}}' 2>/dev/null | grep -qx pansou; then
  echo "发现已停止的容器，尝试启动..."
  docker start pansou >/dev/null 2>&1
  if health; then echo "pansou 已恢复"; exit 0; fi
  echo "容器启动后仍不健康，重建..."
  docker rm -f pansou >/dev/null 2>&1
fi

# 确保镜像存在：先试官方 ghcr，失败再试南大代理；两个都失败才报错。
# （实测两者会交替故障：官方偶发 TLS 超时、南大代理偶发 502，互为兜底）
if ! docker image inspect "$IMG_ORIG" >/dev/null 2>&1; then
  echo "镜像不存在，先试官方 ghcr 源..."
  if timeout 180 docker pull "$IMG_ORIG"; then
    echo "官方源拉取成功"
  else
    echo "官方源失败，回退南大代理..."
    if timeout 240 docker pull "$IMG_MIRROR"; then
      docker tag "$IMG_MIRROR" "$IMG_ORIG"
      echo "南大代理拉取成功"
    else
      echo "镜像拉取失败（官方源与南大代理都不可用）"; exit 1
    fi
  fi
fi

echo "创建 pansou 容器..."
docker run -d --name pansou --restart=always -p 8888:8888 \
  -e ENABLED_PLUGINS="$PLUGINS" "$IMG_ORIG" >/dev/null 2>&1

echo "等待就绪..."
for i in $(seq 1 20); do
  if health; then echo "pansou 已就绪（第 ${i} 次检测）"; exit 0; fi
  sleep 2
done

echo "pansou 启动超时，请手动检查 docker 日志：docker logs pansou"
exit 1
