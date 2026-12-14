---
name: actions-remote-desktop
description: "用 GitHub Actions 免费额度在云上跑一台带 Chrome 的 Linux 图形桌面（XFCE + TigerVNC + noVNC + nginx Basic Auth + Cloudflare quick tunnel），并用 VNC 协议程序化截图、点击、打字，代替人工操作网页完成注册、填表、登录、验证等任务。适用场景：需要真实浏览器环境、需要境外出口 IP、需要长时间挂机保持网页会话、本机没有图形界面。触发词：搭远程桌面、GitHub Actions 开桌面、云上开个浏览器、跑个 VNC 桌面、用 Actions 挂机、帮我点网页、远程操作浏览器、need a cloud desktop。当用户要求「临时开一台能上网、能开浏览器的云桌面供我远程操作」时使用。"
description_zh: "用 GitHub Actions 免费额度起一台带 Chrome 的临时云桌面：TigerVNC + noVNC + nginx Basic Auth + Cloudflare 快速隧道，地址与密码自动回写仓库，再用 VNC 客户端程序化截图/点击/打字操作网页。"
description_en: "Spin up a disposable Chrome-enabled Linux desktop on GitHub Actions free minutes: TigerVNC + noVNC + nginx Basic Auth + Cloudflare quick tunnel, credentials published back to the repo, then drive it programmatically over VNC (screenshot / click / type)."
agent_created: true
---

# GitHub Actions 远程桌面

在 GitHub Actions runner 上跑一台真实图形桌面，用浏览器访问，再用 RFB 协议**程序化**控制它——截图、点击、打字，像一个真人在操作。

## 何时使用

- 需要真实 Chrome 环境完成网页操作（注册、填表、过验证、登录）
- 本机没有图形界面，或需要一个人家看不到的干净环境
- 需要**境外出口 IP**（runner 在 Azure/GCP 机房，自然是非大陆出口）
- 需要长时间挂机保持某个网页会话（最长 5.5 小时）
- 想验证「某个网页在全新环境里长什么样、点了会发生什么」

不适用：需要 GPU 重负载、需要持久化磁盘、需要固定域名（quick tunnel 每次地址都变）。也**不能**当作翻墙代理的替代品——它只提供桌面，不提供稳定代理。

### 与其它桌面类技能的分工

| 技能 | 桌面在哪 | 出口 IP | 生命周期 | 适合 |
|---|---|---|---|---|
| **本技能** | GitHub Actions runner | 机房（境外） | 单次 ≤5.5h，秒级重建 | 一次性任务、需要干净出境环境 |
| `cloud-desktop` | 沙箱容器 | 跟随宿主机 | 容器存活期 | 长期自己的操作台 |
| `workbuddy-linux-headless` | 目标 Linux 服务器 | 服务器本身 | 永久（开机自启） | 给服务器装 WorkBuddy 并长期运维 |

选择依据：任务是一次性的、要境外 IP → 用本技能；要长期稳定的操作台 → 用 `cloud-desktop`；是给某台服务器装东西 → 用 `workbuddy-linux-headless`。

## 核心架构

```
Xtigervnc :1  (SecurityTypes None, 只监听 127.0.0.1:5901)
  └── websockify :6080        noVNC 静态页 + WebSocket→RFB 桥
        └── nginx :6081       Basic Auth 反向代理（含 WebSocket upgrade）
              └── cloudflared quick tunnel → https://xxx.trycloudflare.com
```

四条设计决策，改动前务必理解：

1. **VNC 不设密码。** TigerVNC 1.15（Ubuntu 24.04+）已移除 `vncpasswd`/`tigervncpasswd`，装完根本没有生成密码文件的工具。只能 `-SecurityTypes None` + `-localhost yes` 绑回环，访问控制交给上层 nginx Basic Auth。
2. **Basic Auth 放在 nginx，不放 VNC。** 必须带 `proxy_set_header Upgrade/Connection` + `proxy_http_version 1.1`，否则 noVNC 页面能打开但画面一直转圈。
3. **状态回写仓库 `latest.json`。** 隧道地址和密码在 job **运行中**就能读到，不用等 job 结束（job 要挂几小时）。这是整个方案能自动化的关键。
4. **密码每次 run 重新生成。** quick tunnel 域名是公开可猜的，写死等于公开桌面。

## 操作流程

### 第一步：准备仓库

需要 PAT，scope 至少 `repo` + `workflow`。先验证，别拿到过期 token 白忙：

```bash
curl -s -H "Authorization: Bearer $GH_TOKEN" https://api.github.com/user \
  | python3 -c "import sys,json;print(json.load(sys.stdin)['login'])"
curl -s -I -H "Authorization: Bearer $GH_TOKEN" https://api.github.com/user \
  | grep -i x-oauth-scopes
```

建仓库后按此结构放置（模板见 `scripts/templates/`）：

```
.github/workflows/vnc.yml   ← templates/vnc.yml
scripts/start.sh            ← templates/start.sh
scripts/publish_status.py   ← templates/publish_status.py
README.md
```

workflow 必须有 `permissions: contents: write`，否则 `publish_status.py` 提交不了 `latest.json`。

### 第二步：触发并等待就绪

```bash
curl -s -X POST -H "Authorization: Bearer $GH_TOKEN" \
  -H "Accept: application/vnd.github+json" \
  -H "X-GitHub-Api-Version: 2022-11-28" \
  https://api.github.com/repos/$OWNER/$REPO/actions/workflows/vnc.yml/dispatches \
  -d '{"ref":"main","inputs":{"duration_minutes":"120","resolution":"1600x900x24","start_url":"about:blank"}}'
```

轮询 `latest.json` 直到 `state == "online"`。冷启动 2–4 分钟（apt 安装占大头）：

```bash
curl -s -H "Authorization: Bearer $GH_TOKEN" \
  https://api.github.com/repos/$OWNER/$REPO/contents/latest.json \
| python3 -c "
import sys,json,base64
d=json.load(sys.stdin); j=json.loads(base64.b64decode(d['content']).decode())
print(j['state'], j.get('url',''), j.get('basic_auth_user',''), j.get('basic_auth_password',''))
"
```

拿到 `url` 直接发给用户（凭据已内嵌在查询串里），或自己用客户端操作。

### 第三步：程序化操作桌面

```bash
CTL="python3 scripts/vnc_ctl.py --host HOST:443 --user USER --pass PASS"

$CTL shot /tmp/s.png                          # 全屏截图
$CTL shotat /tmp/c.png 590 605 430 70         # 截局部，省带宽也更快
$CTL click 794 745                            # 点击（坐标基于实际分辨率）
$CTL type "hello@example.com"                 # 输入文本
$CTL clearandtype "new@example.com"           # 清空后重输（重填推荐）
$CTL key Tab                                  # 按键
$CTL keyctrl r                                # Ctrl+R 刷新
```

**每次点击前先截图确认位置**，不要凭上一张图猜——页面会重排。

### 第四步：结束

```bash
curl -s -X POST -H "Authorization: Bearer $GH_TOKEN" \
  https://api.github.com/repos/$OWNER/$REPO/actions/runs/$RUN_ID/cancel
```

确认 `latest.json` 变 `offline`，且原隧道域名返回 **530**（Cloudflare 找不到隧道），才算真下线。

## 坐标定位（最高频的失败点）

ViewImage 描述图片时给的坐标，是基于**它看到的图像尺寸**，不一定等于真实分辨率。必须换算：

```
真实坐标 = 图上坐标 × (实际宽度 / 图中宽度)
```

例如图显示 1080 宽而实际 1600 宽，图上 (537, 504) → 实际 (795, 747)。

点击坐标算错会**静默无反应**——点了但什么都没发生，很容易误判成"页面卡住"而反复重试。所以：先用 `shotat` 截目标区域核对，再点。

## 踩坑清单

全部是实测踩过的，按出现频率排序：

| 现象 | 根因 | 处理 |
|---|---|---|
| `vncpasswd: command not found` | TigerVNC 1.15 移除密码工具 | `-SecurityTypes None` + nginx Basic Auth |
| apt 报 `Unable to locate package garcon` | Ubuntu 26.04 移除了部分 xfce 包 | 必装/可选**分两段** install，可选段 `\|\| true` |
| 连上是纯灰屏，没有桌面 | 缺 `xfce4-settings`/`xfconf`/`dbus-x11`，会话启动即崩 | 补齐依赖；用 `wmctrl -l` 判断是否真有窗口 |
| noVNC 能打开但一直转圈 | nginx 没转发 WebSocket upgrade | 加 `Upgrade`/`Connection` + `proxy_http_version 1.1` |
| 输入 `@` 变成 `2` | keysym 映射错 | 可打印字符的 keysym 就是码点，直接发 `0x40`，**不要**配 Shift |
| 截图只有一小块 / 解析错位 | FramebufferUpdate 跨多个 WebSocket 帧 | 字节级缓冲后再按 RFB 结构解析 |
| desktop name 读成空 | RFB 里 name 长度是 **4 字节**不是 2 字节 | 按 4 字节读 |
| 提交后报 `Your login session expired` | 页面停留过久，服务端会话失效 | `Ctrl+R` 刷新重建会话后重填 |
| 验证码报 `incorrect or has expired` | 有效期短，转手消耗了时间 | 见下方「验证码策略」 |
| cloudflared 起不来，日志 429 | quick tunnel 有限流 | 脚本内已内置 4 次重试 + 40s 间隔 |

细节与原始日志见 `references/pitfalls.md`。

## 验证码策略（重要）

网页注册类任务最大的失败点是验证码时效——不是技术问题，是**流程设计问题**。

- **默认让用户自己填。** 把桌面入口链接给用户，让他在桌面里直接输入。中间转述一次（邮件→人眼→聊天→agent 输入）就可能超过有效期。
- 必须代填时：先确保页面刚处于「已发送」状态，拿到码后**立刻**输入并提交，中间**不要**再插入截图确认动作。那几秒可能正是成败差别。
- **先提交，再截图看结果。** 不要为了"确认填对了"而先截图。
- 两种过期别混淆：`session expired` 刷新即可；`code is incorrect or has expired` 必须重新发送验证码。

## 资源文件

| 文件 | 用途 |
|---|---|
| `scripts/templates/vnc.yml` | Actions workflow：APT 清单、超时、并发控制、状态回写 |
| `scripts/templates/start.sh` | 启动链路：VNC→XFCE→Chrome→noVNC→nginx→隧道→保活→自检 |
| `scripts/templates/publish_status.py` | 把隧道地址与凭据写回仓库 `latest.json` |
| `scripts/vnc_ctl.py` | RFB 客户端：截图、点击、打字（WebSocket 分帧已处理） |
| `references/pitfalls.md` | 每一条踩坑的原始现象与根因分析 |

## 额度与限制

- 单次 job 上限 6 小时；`start.sh` 把 `duration_minutes` 封顶在 330 分钟
- **私有仓库消耗 Actions 分钟数**；公有仓库无限量但不适合放这类用途（日志公开）
- quick tunnel 每次 run 域名都变，`latest.json` 随之更新；cloudflared 挂了会自动重建并刷新地址
- runner 是**临时**环境：Chrome 配置、下载的文件、登录态在 job 结束后全部消失。要保留的东西必须在运行期间取出（截图、下载到本地、提交回仓库）
- 桌面里**不要登录重要账号**。runner 是共享基础设施，虽然每次都是新实例，但没有额外隔离保证
