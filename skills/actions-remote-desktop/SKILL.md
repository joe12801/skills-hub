---
name: actions-remote-desktop
description: 用 GitHub Actions 免费额度搭一台带 Chrome 的 Linux 远程桌面（XFCE + TigerVNC + noVNC + nginx Basic Auth + Cloudflare 隧道），并通过 VNC 协议程序化截图、点击、输入，代替人工操作网页完成注册、填表、登录等任务。适用于需要真实浏览器环境、需要异地出口 IP、或需要长时间挂机的场景。
description_zh: "用 GitHub Actions 免费额度起一台带 Chrome 的临时云桌面：TigerVNC + noVNC + nginx Basic Auth + Cloudflare 快速隧道，凭据可指定或随机，地址与密码自动回写仓库，再用 VNC 客户端程序化截图/点击/打字操作网页。"
description_en: "Spin up a disposable Chrome-enabled Linux desktop on GitHub Actions free minutes: TigerVNC + noVNC + nginx Basic Auth + Cloudflare quick tunnel, credentials published back to the repo, then drive it programmatically over VNC (screenshot / click / type)."
agent_created: true
---

# GitHub Actions 远程桌面

在 GitHub Actions runner 上跑一台图形桌面，用浏览器访问，再用 RFB 协议程序化控制它。

## 何时使用

- 需要真实 Chrome 环境完成网页操作（注册、填表、验证、登录）
- 本机环境/网络受限，需要一个干净的异地出口
- 需要长时间挂机保持某个网页会话
- 想在无 GUI 的服务器上「看到」并操作一个桌面

不适用：需要 GPU 重负载、需要持久化存储、需要长期稳定域名（quick tunnel 每次地址都会变）。

## 核心架构

```
Xtigervnc :1 (SecurityTypes None, 只监听 127.0.0.1:5901)
  └── websockify :6080 (noVNC 静态页 + WebSocket→RFB 桥)
        └── nginx :6081 (Basic Auth 反向代理, 带 WebSocket upgrade)
              └── cloudflared quick tunnel → https://xxx.trycloudflare.com
```

关键设计决策，改动前务必理解：

1. **VNC 不设密码**。TigerVNC 1.15（Ubuntu 24.04+）已移除 `vncpasswd`/`tigervncpasswd`，无法生成密码文件。因此用 `-SecurityTypes None` 且 `-localhost yes` 只绑回环，对外访问控制交给 nginx Basic Auth。这是安全且可行的唯一路径。
2. **Basic Auth 放在 nginx**，不放 VNC。需要 `proxy_set_header Upgrade/Connection` 才能让 WebSocket 穿过去，否则 noVNC 能打开但连不上画面（表现为一直转圈）。
3. **状态写回仓库 `latest.json`**。隧道地址和密码在 job 运行中就能读到，不用等 job 结束（job 可能挂着几小时）。这是整个方案能自动化的关键。
4. **密码随机生成，或按需指定固定值。** 默认每次 run 随机；需要反复登录同一台桌面时，可用 `vnc_user` / `vnc_password` 输入指定固定凭据。但**绝不能**把固定密码写死在仓库里当作默认值——quick tunnel 域名是公开可猜的。凭据只允许 `A-Za-z0-9._-`，含其他字符拼进 URL 会解析错乱。
5. **认证失败必须硬失败，不许回退。** 早期版本在 Basic Auth 自检不过时会「回退直连 6080 无密码」，这是严重漏洞：隧道是公网域名，裸奔等于把桌面交出去。正确做法是 `exit 1` 让 job 失败。同理，若额外开了 Chrome CDP 端口，也必须套同一层 Basic Auth——CDP 等于浏览器完全控制权。

## 操作流程

### 第一步：准备仓库

需要 GitHub PAT，scope 至少包含 `repo` + `workflow`。验证：

```bash
curl -s -H "Authorization: Bearer $GH_TOKEN" https://api.github.com/user
curl -s -I -H "Authorization: Bearer $GH_TOKEN" https://api.github.com/user | grep -i x-oauth-scopes
```

创建私有仓库，把 `assets/workflow.yml`、`assets/start.sh`、`assets/publish_status.py` 按以下结构推送：

```
.github/workflows/vnc.yml   ← assets/workflow.yml
scripts/start.sh            ← assets/start.sh
scripts/publish_status.py   ← assets/publish_status.py
README.md
```

注意：workflow 里 job 需要 `permissions: contents: write`，否则 `publish_status.py` 无法提交 `latest.json`。

### 第二步：触发并等待就绪

```bash
curl -s -X POST -H "Authorization: Bearer $GH_TOKEN" \
  -H "Accept: application/vnd.github+json" \
  -H "X-GitHub-Api-Version: 2022-11-28" \
  https://api.github.com/repos/$OWNER/$REPO/actions/workflows/vnc.yml/dispatches \
  -d '{"ref":"main","inputs":{"duration_minutes":"120","resolution":"1600x900x24","start_url":"https://example.com/"}}'
```

轮询 `latest.json` 直到 `state == "online"`。冷启动约 2–4 分钟（apt 安装占大头）。读取方式：

```bash
curl -s -H "Authorization: Bearer $GH_TOKEN" \
  https://api.github.com/repos/$OWNER/$REPO/contents/latest.json \
| python3 -c "
import sys,json,base64
d=json.load(sys.stdin); j=json.loads(base64.b64decode(d['content']).decode())
print(j['state'], j['tunnel'], j['basic_auth_user'], j['basic_auth_password'])
"
```

拿到 `url` 后直接打开即可（凭据已内嵌在查询串里）。

### 第三步：程序化操作桌面

用 `scripts/vnc_ctl.py`。它自带完整的 WebSocket 分帧 + RFB 客户端，能截图和发输入事件。

```bash
# 截图（全屏）
python3 scripts/vnc_ctl.py --host HOST:443 --user USER --pass PASS shot /tmp/s.png
# 只截某块区域，省带宽也更快
python3 scripts/vnc_ctl.py --host HOST:443 --user USER --pass PASS shotat /tmp/c.png 590 605 430 70
# 点击（坐标基于实际分辨率）
python3 scripts/vnc_ctl.py --host HOST:443 --user USER --pass PASS click 794 745
# 输入文本
python3 scripts/vnc_ctl.py --host HOST:443 --user USER --pass PASS type "hello@example.com"
# 清空输入框再输入（推荐用于重填）
python3 scripts/vnc_ctl.py --host HOST:443 --user USER --pass PASS clearandtype "new@example.com"
# 按键
python3 scripts/vnc_ctl.py --host HOST:443 --user USER --pass PASS key Tab
python3 scripts/vnc_ctl.py --host HOST:443 --user USER --pass PASS keyctrl r
```

### 第四步：结束

```bash
curl -s -X POST -H "Authorization: Bearer $GH_TOKEN" \
  https://api.github.com/repos/$OWNER/$REPO/actions/runs/$RUN_ID/cancel
```

确认 `latest.json` 变 `offline`，且隧道域名返回 530（Cloudflare 找不到隧道）即彻底下线。

## 坐标定位方法

先从截图里量出坐标，再做点击。ViewImage 对图片的描述里给的坐标通常是**它看到的图像尺寸**，不一定等于真实分辨率，必须换算：

```
真实坐标 = 图上坐标 × (实际宽度 / 图中宽度)
```

例如图片显示为 1080 宽而实际是 1600 宽，图上 (537, 504) → 实际 (795, 747)。**算错坐标是最高频的失败原因**，点歪了会静默无反应，很难察觉。

技巧：先用 `shotat` 截目标区域，确认元素精确位置后再点。按钮附近的坐标宁可截小图核对，不要凭整图估。

## 踩坑清单

按出现频率排序，全部是实测踩过的：

| 现象 | 原因 | 处理 |
|---|---|---|
| `vncpasswd: command not found` | TigerVNC 1.15 移除密码工具 | 改用 `-SecurityTypes None` + nginx Basic Auth |
| apt 报 `Unable to locate package garcon` | Ubuntu 26.04 移除了部分 xfce 包 | 必装包与可选包**分两段** apt install，可选段加 `\|\| true` |
| 连上是纯灰屏，无桌面 | XFCE 缺 `xfce4-settings`/`xfconf`/`dbus-x11`，会话启动即崩 | 补齐依赖；并用 `wmctrl -l` 判断是否真有窗口 |
| noVNC 页面能开但一直转圈 | nginx 没转发 WebSocket upgrade | 加 `Upgrade`/`Connection` 头 + `proxy_http_version 1.1` |
| 输入 `@` 变成 `2` | keysym 映射错误 | X11 里可打印字符的 keysym 就是码点，直接发 `0x40`，**不要**再配 Shift |
| 截图只有一小块 / 解析错位 | FramebufferUpdate 会跨多个 WebSocket 帧 | 必须做字节级缓冲后再按 RFB 结构解析 |
| desktop name 读成空 | RFB 协议里 name 长度是 **4 字节**不是 2 字节 | 按 4 字节读 |
| 提交后报 `Your login session expired` | 页面停留过久，服务端会话失效 | `Ctrl+R` 刷新重建会话，再重填 |
| 验证码报 `incorrect or has expired` | 验证码有效期短，中间转手消耗了时间 | 见下方「验证码策略」 |
| 链接里带了账密，浏览器仍弹认证框 | `?username=&password=` 是 **noVNC 的 VNC 层**参数，对 nginx Basic Auth 无效 | 凭据写进 URL 的 userinfo 段：`https://user:pass@host/` |
| 账密对却提示认证失败 | 密码含 `@ : / ? # & %` 等字符，拼进 URL 后被解析错乱 | 凭据限 `A-Za-z0-9._-`，启动时校验或过滤 |
| 隧道域名一泄漏就被陌生人控制 | Basic Auth 自检失败时静默回退到无密码端口 | **自检失败直接失败退出**，绝不裸奔；CDP 端口同样必须加认证 |

### 验证码策略（重要）

网页注册类任务最大的失败点是验证码时效。邮件从发送到人读到、再转述给 agent，常常已经过期。

有效做法：

- **优先让用户自己在远程桌面里填**。把入口链接给用户，比在中间转述验证码可靠得多。
- 若必须代填：先确保页面处于「刚发送」状态，拿到码后**立刻**输入并提交，不要夹带其他截图确认动作。
- 提交前不要先截图核对内容——那一步的几秒钟可能就是成败差别。改为先输入提交，再截图看结果。
- 会话过期与验证码过期是两件事，报错文案不同，别混淆：前者刷新即可，后者必须重发。

## 资源文件

| 文件 | 用途 |
|---|---|
| `assets/workflow.yml` | GitHub Actions workflow，含 APT 清单、超时、并发控制 |
| `assets/start.sh` | 桌面启动脚本：VNC→XFCE→Chrome→noVNC→nginx→隧道→保活 |
| `assets/publish_status.py` | 把隧道地址与凭据写回仓库 `latest.json` |
| `scripts/vnc_ctl.py` | 带截屏与输入能力的 RFB 客户端（WebSocket 分帧已处理好） |

## 额度与限制

- 单次 job 上限 6 小时，脚本默认按 `duration_minutes` 参数保活（封顶 330 分钟）
- 私有仓库消耗 Actions 分钟数；公有仓库免费但不适合放这类用途
- quick tunnel 每次 run 域名都变，`latest.json` 会跟着更新；cloudflared 挂掉会自动重启并刷新地址
- runner 为临时环境，**不持久化**：Chrome 配置、下载的文件、登录态在 job 结束后全部消失。需要保留的内容必须在运行期间取出（截图、下载到本地、或提交回仓库）
