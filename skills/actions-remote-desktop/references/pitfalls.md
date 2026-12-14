# 踩坑记录与根因分析

本文件是 `SKILL.md` 那张表的展开版。每条对应一次真实故障，现象描述来自实际运行日志。

这套方案从「能跑起来」到「真能用」花了 **6 轮完整 workflow 运行**，下面按遇到顺序排列。如果你正在排障，从第 1 条开始对号入座。

---

## 1. `vncpasswd: command not found`

**现象**

```
$HOME/.vnc/passwd: line 12: vncpasswd: command not found
Error: Process completed with exit code 1.
```

job 在启动桌面那步直接失败，VNC 进程都没起来。

**排查过程**

先怀疑是包没装全，补了 `tigervnc-tools` 和 `tigervnc-common`。仍然找不到。然后枚举实际装上的命令：

```bash
dpkg -L tigervnc-standalone-server | grep bin
# 只有 Xtigervnc、Xvnc、vncserver 等，没有任何 *passwd
dpkg -L tigervnc-common | grep bin
# 同样没有
```

**根因**

TigerVNC 1.15（随 Ubuntu 24.04 起）在 Debian/Ubuntu 打包中**不再提供任何密码工具**。上游源码里有 `vncpasswd`，但发行版把它拆到了不安装的包里，或者干脆没打。所以"探测 `vncpasswd` 再用 `tigervncpasswd` 兜底"这条路走不通——两个都没有。

**处置**

放弃在 VNC 层做认证，改为：

```bash
Xtigervnc :1 -geometry "$RES" -depth 24 -rfbport 5901 \
  -SecurityTypes None -AlwaysShared -localhost yes
```

`-localhost yes` 保证只绑 127.0.0.1，外部无法直连 RFB；访问控制交给 nginx Basic Auth（见第 4 条）。

**这是唯一可行路径**，不要去尝试 `vncserver -passwd` 或从源码编译——前者依赖同一个缺失的工具，后者在 CI 里编译代价过高。

---

## 2. `Unable to locate package garcon`

**现象**

```
E: Unable to locate package garcon
Error: Process completed with exit code 100.
```

整个 apt install 一次装二十多个包，因为一个包不存在，**全部**都不装。

**根因**

GitHub 把 `ubuntu-latest` 滚动到了 **26.04**，这个版本移除了部分 XFCE 相关的过渡包（`garcon` 在早期版本是独立包，后来被合并进 `xfce4-panel`/`libxfce4ui`）。写死包名的清单必然随 runner 升级而失效。

**处置**

把清单拆成两段，**必需**段失败即中断，**可选**段失败不致命：

```bash
# 必需：缺任何一个桌面都起不来
sudo apt-get install -y -qq --no-install-recommends \
  tigervnc-standalone-server tigervnc-common \
  xfce4-session xfce4-settings xfwm4 xfce4-panel \
  dbus-x11 x11-xserver-utils xauth xz-utils x11-utils \
  novnc websockify nginx openssl iproute2 net-tools wmctrl \
  imagemagick openssh-client \
  fonts-noto-cjk fonts-noto-color-emoji fonts-liberation \
  ca-certificates curl jq python3

# 可选：锦上添花，缺了不影响核心功能
sudo apt-get install -y -qq --no-install-recommends \
  xfce4-terminal thunar xfconf xfce4-notifyd xfce4-power-manager \
  dbus-user-session xdotool 2>/dev/null || echo "some optional packages unavailable (ok)"
```

注意 `garcon`、`exo-utils`、`libxfce4ui-utils` 都已从清单里删掉——它们不是必需的，`xfce4-panel` 会把真正需要的依赖带进来。

**通用原则**：CI 里装包，永远不要相信 `ubuntu-latest` 会一直是同一个版本。必需/可选分离，让升级不至于把整条流水线打死。

---

## 3. 连上是纯灰屏，没有任何桌面

**现象**

VNC 连上了，noVNC 页面也正常，但画面是一片纯色（实测是 `#f4f5f6`）。截图能拿到，颜色数极低。鼠标能移动，但没有任何窗口、面板、图标。

**排查过程**

一开始误判成"抓帧解析错了"。逐条跟踪 RFB 消息后发现 FramebufferUpdate 里确实有 20+ 个矩形更新，不是纯色——但那些矩形都是面板边缘的抗锯齿，桌面主体是空的。

然后用 `wmctrl -l` 查窗口列表，返回空。这才确认：**X server 活着，但 XFCE 会话根本没起来**。

关键线索在 `/tmp/xfce.log` 里：

```
xfsettingsd: command not found
Failed to load session "xfce"
```

**根因**

`xfce4-session` 在启动时会拉起一系列辅助守护进程（`xfsettingsd`、`xfconfd`、`xfce4-panel` 等）。这些不在 `xfce4-session` 包里，而在 `xfce4-settings`、`xfconf` 里。缺了它们，session 启动到一半就退出，但 X server 仍然在跑——于是你看到的是一张"活着的空桌面"。

**这个坑最难排查的原因**：所有服务看起来都正常。VNC 在监听、noVNC 返回 200、X server 响应 xdpyinfo、截图能生成。只有真去看画面才发现是空的。

**处置**

1. 补齐依赖：`xfce4-settings`、`xfconf`、`dbus-x11`（`dbus-launch` 在这里）
2. **不要用固定 sleep 判断就绪**，改为轮询窗口数：

```bash
WINDOWS=0
for i in $(seq 1 20); do
  WINDOWS=$(DISPLAY=:1 wmctrl -l 2>/dev/null | wc -l)
  [ "$WINDOWS" -gt 0 ] && break
  sleep 2
done
```

3. 加一层回退：会话起不来就手动拉起窗口管理器和面板

```bash
if [ "$WINDOWS" -eq 0 ]; then
  DISPLAY=:1 xfwm4 > /tmp/xfwm4.log 2>&1 &
  sleep 2
  DISPLAY=:1 xfce4-panel > /tmp/panel.log 2>&1 &
  sleep 5
fi
```

4. **验收看颜色数，不看服务状态**：

```bash
import -display :1 -window root /tmp/desktop-initial.png
convert /tmp/desktop-initial.png -format %k info:   # 颜色数，<10 基本就是空桌面
```

正常桌面截图颜色数在几十以上；纯灰屏是 1–3。

---

## 4. noVNC 页面能打开，但画面一直转圈

**现象**

`https://xxx.trycloudflare.com/vnc.html` 能返回 200，页面也渲染出来了，输入密码后一直显示 "Connecting..."，永远连不上。

**根因**

noVNC 不是普通 HTTP 应用，它建立连接靠的是把 RFB 协议包在 **WebSocket** 里。nginx 默认不转发 WebSocket 升级请求，所以握手就卡住了。

**处置**

nginx 配置里三件事缺一不可：

```nginx
map $http_upgrade $connection_upgrade { default upgrade; '' close; }

location / {
    proxy_pass http://127.0.0.1:6080;
    proxy_http_version 1.1;                              # 必须 1.1，1.0 不支持 upgrade
    proxy_set_header Upgrade $http_upgrade;              # 透传客户端 Upgrade
    proxy_set_header Connection $connection_upgrade;     # 收敛成 upgrade / close
    proxy_read_timeout 3600s;                            # 长连接，别用默认 60s
    proxy_send_timeout 3600s;
    proxy_buffering off;                                 # 画面要实时，不能缓冲
}
```

`proxy_read_timeout` 用默认 60 秒的话，桌面闲置一分钟后连接会被掐断，表现为"过一会儿就断线，刷新又能连"。

---

## 5. 输入 `@` 变成 `2`

**现象**

往输入框打 `user@example.com`，实际输进去的是 `user2example.com`。

**根因**

最初的实现里有一张手写映射表，把 `@` 写成「按 Shift + 2」（美式键盘的物理布局）。这是**物理键盘思维**，但在 X11 的 keysym 体系里是错的。

X11 的 keysym 是**符号语义**，不是物理按键。可打印 ASCII 字符的 keysym 值就是它的码点：

```python
XStringToKeysym(b"at")        # -> 0x40，正好等于 ord('@')
XStringToKeysym(b"exclam")    # -> 0x21，正好等于 ord('!')
```

所以 `@` 直接发 `0x40` 就行，**不需要**配 Shift。加 Shift 反而变成 `2`。

**处置**

```python
def keysym_for(ch):
    o = ord(ch)
    if 0x20 <= o <= 0x7E:
        return o          # 可打印 ASCII 直接返回码点
    return SPECIAL.get(ch)  # 只有功能键才查表
```

只有大写字母和需要 Shift 的**字母**才配 Shift（因为大写 `A` 的 keysym 是 `0x41`，但 X 服务端期望你按 Shift+a 产生它）。数字、符号一律直接发码点。

验证方法：输入后立刻 `shotat` 截输入框那一条，逐字符核对。不要只看"填进去了"就继续。

---

## 6. 截图只有一小块，或像素解析错位

**现象**

期望 1600×900 的截图，实际得到 16×23 的一小块。或者图像内容错位、花屏。

**根因（两层）**

**第一层：FramebufferUpdate 会跨多个 WebSocket 帧。**

一条 RFB 消息（比如一条 FramebufferUpdate）在传输层可能被拆成多个 WebSocket 帧发送，也可能多条消息合并进一个帧。如果按"一个 WS 帧 = 一条 RFB 消息"来解析，必然错位。

必须做**字节级缓冲**：维护一个 buffer，按 RFB 消息头的长度字段判断"够不够一整条"，够才消费。

**第二层：一次 FramebufferUpdate 里的矩形是**增量**的。**

`nrects` 可能是 20 多个，每个矩形只覆盖画面一小块（面板边缘、图标、文字抗锯齿）。如果只取最后一个矩形存成图，就得到 16×23 那种碎片。

必须把**所有**矩形按各自的 `(x, y)` 贴到一张完整画布上。

**处置**

```python
buf = bytearray()
def read_exact(n):
    while len(buf) < n:
        buf.extend(ws.recv_raw())
    out = bytes(buf[:n]); del buf[:n]
    return out

# 按消息类型逐个读，长度由协议决定，不依赖帧边界
mtype = read_exact(1)[0]
if mtype == 0:                      # FramebufferUpdate
    read_exact(1)                   # padding
    nrects = struct.unpack("!H", read_exact(2))[0]
    for _ in range(nrects):
        x, y, w, h, enc = struct.unpack("!HHHHi", read_exact(12))
        px = read_exact(w * h * 4)  # Raw 编码
        paste(canvas, px, x, y)     # 贴到画布，不是覆盖整张图
```

`scripts/vnc_ctl.py` 已实现完整版本，直接复用，别自己重写。

---

## 7. desktop name 读成空字符串

**现象**

RFB 握手后读 ServerInit，画面尺寸对了，但桌面名是空的。曾据此误判"XFCE 没起来"。

**根因**

ServerInit 的结构是：

```
width(2) height(2) pixel-format(16) name-length(4) name(name-length)
                ↑ 这里                     ↑ 这里
```

`name-length` 是 **4 字节**（UINT32），不是 2 字节。按 2 字节读会读到 `0x0000`，然后后面的所有字段全部偏移 2 字节。

RFB 3.8 规范里明确写了是 UINT32。容易读错是因为 `width`/`height` 紧挨着都是 UINT16，凭直觉以为后面也是。

**处置**

```python
w, h = struct.unpack("!HH", read_exact(4))
pf = read_exact(16)
name_len = struct.unpack("!I", read_exact(4))[0]   # 4 字节
name = read_exact(name_len)
```

---

## 8. `Your login session expired. Refresh the page to try again.`

**现象**

填完邮箱点 Continue，页面弹出这句话，表单无法提交。

**根因**

不是代码问题，是**时间问题**。页面加载后，服务端签发的临时会话有时效（观察下来是几分钟到十几分钟）。如果在页面上停留太久（比如反复截图核对、等待用户回消息），会话就失效了。

自动化流程特别容易踩：截图 → 发给用户看 → 等用户回复 → 再操作，中间可能过了十几分钟。

**处置**

- 每一步操作**紧凑执行**，不要在每个动作之间插入截图确认
- 需要人参与时（等待验证码），先把页面停在最终状态，拿到输入后立刻连续提交
- 真过期了就 `Ctrl+R` 刷新，重新走一遍——刷新会建新会话

```bash
vnc_ctl.py --host H:443 --user U --pass P keyctrl r
sleep 7
```

注意 `key F5` 在部分页面（尤其是前端路由的 SPA）**无效**，必须用 `Ctrl+R`。

---

## 9. 验证码报 `That code is incorrect or has expired`

**现象**

用户从邮箱读到 6 位验证码发过来，填入 6 个格子后提交，报错。

**根因**

验证码有效期通常只有几分钟。失败链路是：

```
服务器发码 → 邮件投递(几十秒) → 用户看到(几分钟后) → 用户回复(几分钟)
→ agent 收到 → agent 填入 → 提交
```

这条链只要超过有效期，码就作废。而且**重发会让旧码立即作废**——如果中途点过 Resend，之前那个码就永远不可能成功。

**这是本类任务最本质的失败点，不是技术 bug。**

**处置**

正确做法（按优先级）：

1. **让用户自己在桌面里填。** 把 `vnc.html?autoconnect=true&...&password=...` 完整链接给用户，他直接在桌面里输入。中间不经过任何转述，链路最短。
2. 必须代填时：确认页面处于「刚发送」状态 → 拿到码 → **立刻** `type` + 提交，中间不做任何截图。
3. 提交后再截图确认结果。

**诊断技巧**：如果用户反复说"收不到验证码"，先确认页面是否真的处于已发送状态（截图看有没有 6 个格子），再确认是不是 Resend 限流导致静默失败（点了没反应）。

---

## 10. cloudflared 起不来，日志里 429

**现象**

```
failed to request quick Tunnel: Post "https://api.trycloudflare.com/tunnel":
code: 1015, message: rate limited
```

拿不到隧道地址，桌面起来但外面连不进。

**根因**

quick tunnel 是免费公共资源，有速率限制。短时间内多次启动（调试期间反复重跑 workflow）很容易触发。

**处置**

脚本里内置重试，4 次尝试、每次间隔 40 秒：

```bash
start_tunnel() {
  local attempt=0
  while [ "$attempt" -lt 4 ]; do
    attempt=$((attempt + 1))
    cloudflared tunnel --no-autoupdate --url "http://127.0.0.1:${GPORT}" > /tmp/cloudflared.log 2>&1 &
    CF_PID=$!
    for i in $(seq 1 40); do
      TUNNEL=$(grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' /tmp/cloudflared.log | grep -v api | head -n1 || true)
      [ -n "$TUNNEL" ] && return 0
      grep -qE 'quick tunnel provisioning failed' /tmp/cloudflared.log && break
      sleep 2
    done
    kill "$CF_PID" 2>/dev/null; wait "$CF_PID" 2>/dev/null; CF_PID=""
    sleep 40
  done
  return 1
}
```

注意 `grep -v api`——cloudflared 日志里的 API 端点也含 `trycloudflare.com`，不过滤会把 API 地址当隧道地址。

**调试期建议**：一次触发就跑满时长，别反复 cancel/重跑，429 会越攒越多。

兜底方案（已实现但通常用不上）：`localhost.run` 和 `serveo.net` 的 SSH 反向隧道，不需要注册，但稳定性和带宽都不如 cloudflared。

---

## 11. 桌面显示正常，但程序化输入没反应

**现象**

`click` 命令返回成功，截图看位置也对，但页面上什么都没发生。

**可能原因（按概率排序）**

1. **坐标换算错了。** 最常见。见 `SKILL.md` 的坐标定位章节。验证方法：点一个明显有视觉反馈的按钮（比如复选框），立即截图看变没变。
2. **焦点不在目标窗口。** Chrome 窗口没激活时，点击只会激活窗口，不会传给页面内容。先点一下窗口标题栏再点内容区。
3. **页面还在加载。** 点击落在了骨架屏上。加 `sleep` 或用截图确认加载完成。
4. **元素在 iframe 里。** VNC 层面无法区分，只能靠坐标硬点，但要注意 iframe 可能有自己的滚动位置。

**诊断顺序**：先验证坐标（用复选框做实验），再验证焦点，最后才怀疑客户端实现。

---

## 12. 验收：怎么确认桌面真的能用

不要只看 workflow 绿了就交付。按这个顺序验收：

```bash
# 1. 隧道起来了
curl -s -o /dev/null -w "%{http_code}\n" "$TUNNEL/vnc.html"        # 401 = 网关在工作
# 2. Basic Auth 生效
curl -s -o /dev/null -w "%{http_code}\n" -u "user:pass" "$TUNNEL/vnc.html"   # 200
# 3. RFB 协议能通（最关键，网页 200 不代表 VNC 能连）
#    用 vnc_ctl.py shot 抓一帧，看文件大小 > 10KB
# 4. 画面不是纯色
python3 -c "
from PIL import Image
im = Image.open('/tmp/s.png').convert('RGB')
print('colors:', len(im.getcolors(maxcolors=100000) or []))
"
```

第 3 步是分水岭：**HTML 返回 200 只证明 nginx 活着，证明不了 VNC 链路通**。必须实际走一次 RFB 握手 + 抓帧。

第 4 步对应第 3 条坑——画面尺寸对、文件也不小，但可能是纯色空桌面。

---

## 13. 链接里带了账号密码，浏览器仍然弹认证框

**现象**

把 `https://host/vnc.html?autoconnect=true&username=vncuser&password=xxx` 发给用户，用户打开后浏览器**还是**弹出 "VNC Desktop 需要用户名和密码" 的原生对话框。

**根因**

两类认证被混为一谈：

| 位置 | 认什么 | 谁校验 |
|---|---|---|
| URL 查询参数 `?username=&password=` | **VNC 层**（RFB 的 VNC Authentication） | Xtigervnc |
| `https://user:pass@host/` 的 userinfo 段 | **HTTP 层** Basic Auth | nginx |

本方案的 VNC 是 `-SecurityTypes None`（因为 TigerVNC 1.15 没有密码工具，见第 1 条），所以 noVNC 收到 `username/password` 参数后**无事可做**。真正拦在前面的是 nginx Basic Auth，它只认 HTTP 头。

**处置**

免弹框的唯一做法是把凭据放进 URL 的 userinfo 段：

```
https://vncuser:VncDesk2026@xxxx.trycloudflare.com/vnc.html?autoconnect=true&resize=scale
```

浏览器会把它转成 `Authorization: Basic ...` 头。同时把 `basic_auth_user` / `basic_auth_password` 单独写在 `latest.json` 里，作为浏览器拦截带凭据链接时的兜底。

**注意**：Chrome 出于防钓鱼考虑，**已经不允许**页面内导航到带 userinfo 的 URL，但用户在地址栏直接粘贴仍然有效。所以文档里要同时给出「带凭据链接」和「手动输入凭据」两条路。

---

## 14. 账号密码都对，却提示认证失败

**现象**

用户确认用户名密码没打错，但一直是 401。

**根因**

密码里含 URL 保留字符。凭据被拼进 userinfo 段后，浏览器按 URL 规则解析，第一个 `@` 或 `:` 就被当成分隔符：

```
https://user:pa@ss@host/     ← 浏览器认为密码是 "pa"，主机是 "ss@host"
https://user:pa:ss@host/     ← 密码被截成 "pa"
https://user:pa#ss@host/     ← # 之后被当 URL fragment，直接丢弃
```

`@ : / ? # & %` 空格 都会出问题。

**处置**

启动时强校验，只允许 `A-Za-z0-9._-`，不合规就过滤或回退：

```bash
if ! printf '%s' "$BASIC_PASS" | grep -qE '^[A-Za-z0-9._-]+$'; then
  SAFE_PASS=$(printf '%s' "$BASIC_PASS" | tr -cd 'A-Za-z0-9._-')
  [ "${#SAFE_PASS}" -lt 6 ] && SAFE_PASS=<随机生成>
  BASIC_PASS="$SAFE_PASS"
fi
```

宁可牺牲密码复杂度，也不要留下「密码对但连不上」这种极难排查的故障。

---

## 15. 隧道域名一泄漏就被陌生人控制桌面

**现象**

早期实现里，如果 Basic Auth 自检不通过（比如 nginx 起失败、htpasswd 路径写错），脚本会「回退到 6080 直连」并清空用户名密码。结果隧道照常建立，任何拿到域名的人都能无密码进入桌面。

**根因**

把「保证可用性」排在了「保证安全」前面。这是 CI 里很容易犯的错——为了让 job 绿，加了个 fallback，忘了这个 fallback 是在公网上裸奔。

**处置**

自检失败就 `exit 1`，让 job 显式失败：

```bash
CODE=$(curl -s -o /dev/null -w '%{http_code}' -u "$U:$P" http://127.0.0.1:6081/vnc.html)
NOAUTH=$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:6081/vnc.html)
if [ "$CODE" = "200" ] && [ "$NOAUTH" = "401" ]; then
  :   # 认证生效：有凭据 200，无凭据 401
else
  exit 1
fi
```

**关键是那个 `NOAUTH=401` 的双向校验**：只验「有凭据能进」是不够的——如果 `auth_basic` 配置压根没生效，有凭据也是 200，测试照样通过，但实际上是全开放。必须同时确认「无凭据被拒」。

同样的道理适用于 Chrome CDP：`--remote-debugging-port=9222` 没有任何认证，暴露到公网等于交出浏览器控制权（可读全部 Cookie 与已登录会话）。若确实需要远程驱动浏览器，要用 nginx 加同一层 Basic Auth 后再开隧道，并且**先验证无凭据返回 401，才允许开隧道**。
