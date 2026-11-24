#!/usr/bin/env bash
# 在 Linux 主机上安装 GitHub Actions self-hosted runner（systemd 常驻）
#
# 用法:
#   sudo ./install-runner.sh --repo owner/repo --token <reg-token> \
#        --labels ARM64,nas --user joe1280 --dir /vol1/runner
#
# 说明:
#   - 需要 root（svc.sh install 要写 systemd unit）
#   - token 是 registration-token，1 小时有效，用完即失效
#   - 下载失败会自动回退到 gh-proxy.com；坏包直接重下，不做续传
set -euo pipefail

REPO=""
TOKEN=""
LABELS="self-hosted"
RUN_USER="$(id -un)"
RUN_DIR="/opt/actions-runner"
VERSION="${RUNNER_VERSION:-2.338.2}"
NAME=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --repo)    REPO="$2"; shift 2 ;;
    --token)   TOKEN="$2"; shift 2 ;;
    --labels)  LABELS="$2"; shift 2 ;;
    --user)    RUN_USER="$2"; shift 2 ;;
    --dir)     RUN_DIR="$2"; shift 2 ;;
    --version) VERSION="$2"; shift 2 ;;
    --name)    NAME="$2"; shift 2 ;;
    -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
    *) echo "未知参数: $1" >&2; exit 1 ;;
  esac
done

[[ -n "$REPO" && -n "$TOKEN" ]] || { echo "必须提供 --repo 和 --token" >&2; exit 1; }
[[ "$(id -u)" -eq 0 ]] || { echo "请用 root 运行（svc.sh 要写 systemd）" >&2; exit 1; }

case "$(uname -m)" in
  x86_64|amd64) ARCH="x64" ;;
  aarch64|arm64) ARCH="arm64" ;;
  *) echo "不支持的架构: $(uname -m)" >&2; exit 1 ;;
esac

[[ -n "$NAME" ]] || NAME="$(hostname -s)-$(echo "$LABELS" | tr ',' '-')"

mkdir -p "$RUN_DIR"
cd "$RUN_DIR"

TARBALL="actions-runner-linux-${ARCH}-${VERSION}.tar.gz"
DIRECT="https://github.com/actions/runner/releases/download/v${VERSION}/${TARBALL}"
MIRROR="https://gh-proxy.com/${DIRECT}"

check_tar() {
  [[ -f "$TARBALL" ]] && tar tzf "$TARBALL" >/dev/null 2>&1
}

if check_tar; then
  echo "[跳过] 已有可用安装包 $TARBALL"
else
  rm -f "$TARBALL"   # 坏包先删，避免续传混段
  echo "[下载] $DIRECT"
  if ! curl -fL --connect-timeout 15 --max-time 600 -o "$TARBALL" "$DIRECT"; then
    echo "[回退] 直连失败，改用镜像"
    rm -f "$TARBALL"
    curl -fL --connect-timeout 15 --max-time 600 -o "$TARBALL" "$MIRROR"
  fi
  if ! check_tar; then
    echo "[失败] 安装包损坏，请删除后重试：$RUN_DIR/$TARBALL" >&2
    exit 2
  fi
fi

echo "[解压]"
tar xzf "$TARBALL"

if [[ -f ".runner" ]]; then
  echo "[提示] 检测到已配置，先移除旧配置（保留 _work 目录）"
  ./config.sh remove --token "$TOKEN" || true
fi

echo "[配置] repo=$REPO labels=$LABELS name=$NAME user=$RUN_USER"
./config.sh --unattended --replace \
  --url "https://github.com/${REPO}" \
  --token "$TOKEN" \
  --name "$NAME" \
  --labels "$LABELS" \
  --work "_work"

echo "[安装服务]"
./svc.sh install "$RUN_USER"
./svc.sh start
sleep 3
./svc.sh status || true

# docker 组检查：最常见的"装好了但部署失败"根因
if command -v docker >/dev/null 2>&1; then
  if ! id -nG "$RUN_USER" | tr ' ' '\n' | grep -qx docker; then
    echo "[警告] 用户 $RUN_USER 不在 docker 组，部署时会 permission denied" >&2
    echo "       执行: usermod -aG docker $RUN_USER && ./svc.sh stop && ./svc.sh start" >&2
  fi
fi

SERVICE=$(systemctl list-units --type=service --all --no-legend | grep -o 'actions\.runner\.[^ ]*' | head -1)
echo
echo "完成。"
echo "  服务名: ${SERVICE:-actions.runner.<...>.service}"
echo "  日志  : journalctl -u '${SERVICE}' -f"
echo "  验证  : gh api repos/${REPO}/actions/runners --jq '.runners[] | \"\\(.name) \\(.status)\"'"
