---
name: pdd-logistics
description: 查拼多多（手机 H5：mobile.pinduoduo.com / mobile.yangkeduo.com）订单的快递单号、物流轨迹与取件码。做法是全程两步——先在虚拟桌面/真实有头 Chrome 里用手机号+短信验证码登录一次（拼多多 H5 没有扫码登录），经 CDP 导出 Cookie 存到本地，之后纯 HTTP（requests）请求服务端渲染页面并解析 window.rawData，约 1–2 秒拿完订单列表与每单物流页；取件码在物流页 rawData 的 store.cabinetData.code。入口 scripts/pdd_check.py 一条命令完成「重导 Cookie → 体检 → 过期时在虚拟窗口弹出手机登录页等用户登录 → 自动提取」。支持 Windows 虚拟桌面（start_cdp_chrome.bat）与 Linux VNC/Xvfb 服务器（start_cdp_chrome.sh）。当用户说「查拼多多物流」「拼多多取件码」「快递单号是多少」「包裹到哪了」「拼多多订单物流」「帮我看看拼多多到哪了」「登录拼多多」或需要访问 mobile.pinduoduo.com / mobile.yangkeduo.com 的订单页时使用。不适用：多多买菜（PO- 开头订单 / type=2 聚合单）的详情与提货码——H5 详情页被服务端拦截（活动太火爆），只能让用户在拼多多 App 里看。
display_name: 拼多多订单物流与取件码
description_zh: 虚拟桌面真实 Chrome 短信登录一次 → 导出 Cookie → 纯 HTTP 秒查订单的快递单号、物流轨迹与取件码（多多买菜除外）。
description_en: Log in once to Pinduoduo mobile H5 in a real Chrome window, export cookies over CDP, then pull orders, tracking numbers, logistics traces and pickup codes over plain HTTP in about 2 seconds.
metadata:
  version: 1.1.1
  tags:
    - pinduoduo
    - logistics
    - pickup-code
    - cookie
    - http
---

# 拼多多订单物流与取件码（Cookie + 纯 HTTP）

一句话：**浏览器只负责登录和导出 Cookie，查数据永远走纯 HTTP。** 实测全流程 1.7 秒（订单页约 0.5 秒，每个物流页约 0.45 秒），比走浏览器点击「查看物流」快 10 倍以上。

## 何时使用

- 用户要查拼多多订单的**快递公司、快递单号、物流轨迹、取件码**（含快递柜 / 代收点）
- 用户贴了 `mobile.pinduoduo.com` 或 `mobile.yangkeduo.com` 的链接，或说「拼多多登录」「查一下我的拼多多包裹」
- 需要定期复查物流状态（低频）

不适用：

- **多多买菜**（`PO-` 订单、`type=2` 的聚合单）的详情 / 提货码：H5 被服务端直接拦（页面「活动太火爆」），纯 HTTP 也一样，别硬试；直接告诉用户去拼多多 App 该订单页看，或到自提点报手机号取货。
- 商家后台、拼多多 App 专属接口（需要 App 签名 `anti_content`，本技能不覆盖）。

## 四条铁律

1. **登录只在真实有头 Chrome 里做。** H5 登录页只有「打开 APP」和「手机号 + 短信验证码」，没有扫码入口；用户必须自己在窗口里填手机号、验证码、勾选协议。
2. **不要用 bash 直接起 headed Playwright Chrome。** 会 1 秒内退出；也不要在用户自己的桌面弹窗打扰他。用 WorkBuddy 电脑操控的独立桌面（`child_session`）经 `open_app` 拉起 `scripts/start_cdp_chrome.bat`，窗口出现在虚拟桌面里。
3. **Cookie 就是登录态。** `~/.pdd-logistics/cookies_export.json` 里有 `PDDAccessToken`，是敏感凭据：不要贴进对话、不要提交进任何仓库。`profile_xdesk/` 同理。
4. **别高频轮询。** 一次查询 = 订单页 1 个请求 + 每个有单号的订单 1 个物流页请求。几分钟级的手动/定期查询没问题；分钟级以内的循环轮询容易触发风控（返回「活动太火爆」）。遇到风控就停，别重试轰炸。

## 0. 启动带调试端口的有头 Chrome（只需一次，之后常驻）

**Windows（虚拟桌面）**：用电脑操控在独立桌面执行批处理（窗口开在虚拟桌面，不占用用户本机）：

```js
await open_app({ app: "<技能目录>/scripts/start_cdp_chrome.bat", session_id: "child_session" })
```

**Linux（VNC / Xvfb 云服务器）**：先确认桌面在跑（如 `Xvfb :99` + `x11vnc :5900` / noVNC `:6080`），再执行：

```bash
DISPLAY=:99 bash {baseDir}/scripts/start_cdp_chrome.sh
```

- 脚本自动找 `google-chrome / chromium / chromium-browser` 或 Playwright 缓存的 Chromium（`~/.cache/ms-playwright/chromium-*/chrome-linux*/chrome`），也可用 `PDD_CHROME_BIN` 指定；`setsid` 启动，SSH 断开后窗口仍留在桌面
- 窗口出现在 `DISPLAY`（默认 `PDD_DISPLAY` 或 `:99`），尺寸 480×900，用户通过 VNC 接管
- 两边统一用 `~/.pdd-logistics/profile_xdesk` 持久化 profile，监听 `--remote-debugging-port=9444`
- 确认在线：`curl -s http://127.0.0.1:9444/json/version`（返回 JSON 即正常）
- 其它系统 / 手动：`chrome --remote-debugging-port=9444 --user-data-dir=~/.pdd-logistics/profile_xdesk --no-first-run about:blank`
- 端口被占用时（用户自己常开的 Chrome 会占 9222 等）：换 `PDD_CDP_PORT=9445` 并同步环境变量
- 这个 Chrome 可以一直开着：登录态在 profile 里，下次查询不用再登录

## 1. 一键查询：`pdd_check.py`

```bash
python {baseDir}/scripts/pdd_check.py
```

默认等价于 `--refresh --wait 900`，流程：

1. **重导 Cookie**：经 CDP `Storage.getCookies` 从虚拟桌面 Chrome 导出 `yangkeduo/pinduoduo` 域 Cookie → 写 `~/.pdd-logistics/cookies_export.json`
2. **体检**：用这批 Cookie 纯 HTTP GET `https://mobile.yangkeduo.com/orders.html`，看响应里 `window.rawData.ordersStore.uid` 是否存在（约 0.5 秒）
3. **自愈**：
   - 无效但 Chrome 在线 → 重导一次再体检
   - 仍无效（登录过期）→ 在虚拟窗口打开 `login.html`（经 `personal.html` 重定向），自动准备好表单：`Browser.setPermission` 拒掉 `local-network-access` 弹窗 → **真实鼠标点击**「手机登录」展开 `.phone-bind-ui` → 若 IP 在海外导致默认地区不是中国，自动切到「中国大陆 +86」→ 聚焦手机号框，截图到 `~/.pdd-logistics/diag/check_login_ready.png`，然后**等用户在窗口里完成登录**（输入手机号 → 发送验证码 → 填验证码 → 勾选「同意」→ 点「同意协议并登录」；新设备/异地可能追加「安全验证」：按页面提示选择自己用过的收货人姓名 / 收货地址并确认）。检测到新的 `PDDAccessToken` 值即通过，最长等 `--wait` 秒（默认 900）
   - Chrome 不在线 → 只提示，不会往用户桌面弹窗；重新执行第 0 步即可
4. **提取**：调 `pdd_fast.py` 输出最新结果

参数：

| 参数 | 作用 |
|---|---|
| `--check-only` | 只体检和修复登录态，不提取；有效 exit 0，无效 exit 1 |
| `--refresh` / `--no-refresh` | 是否先强制从 Chrome 重导 Cookie（默认开） |
| `--no-wait` | 需要重登时只提示不等待（适合非交互调用） |
| `--wait N` | 等待登录的秒数（默认 900） |

**登录过期时怎么对用户说**：登录页已经开在 Chrome 窗口里（表单已展开、地区已是 +86）。请在窗口里依次输入手机号 → 点「发送验证码」→ 填入短信验证码 → 勾选「同意 服务协议与隐私政策」→ 点红色「同意协议并登录」；若出现「安全验证」页，按提示选择自己用过的收货人姓名/收货地址并点「确认」。完成后脚本会自动继续，不需要再点别的。

**全新 profile 的权限弹窗**：首次在新机器打开拼多多，Chrome 顶部可能弹出原生权限框「访问此设备上的其他应用和服务 / Access other apps and services on this device」。脚本已预先 `Browser.setPermission` 拒绝 `local-network-access`，但该弹窗是浏览器 UI、未必立即消失——在窗口里点一次「屏蔽 / Block」（或直接无视，不影响页面）即可；不是页面故障。

## 2. 数据从哪来（服务端渲染，所以 HTTP 就能拿）

| 页面 | URL | 关键字段 |
|---|---|---|
| 订单列表 | `https://mobile.yangkeduo.com/orders.html` | `window.rawData.ordersStore.orders[]`：`orderSn`、`mall.mallName`、`orderGoods[0].{goodsName,spec,goodsNumber,goodsId,thumbUrl}`、`orderStatusPrompt`、`orderAmountCent`、`trackingNumber`、`shippingId`、`orders`（多多买菜聚合子单） |
| 物流详情 | `https://mobile.yangkeduo.com/goods_express.html?tracking_number=<单号>&shipping_id=<shippingId>&order_sn=<orderSn>&goods_id=<goodsId>&needs_login=1` | `store.traceData.shipping.{shippingName,trackingNumber,traces[]}`；取件码 `store.cabinetData.{code,companyName,address}`，`traces[].pc` 里也有 |

物流页 rawData 里每条轨迹取 `status` / `displayTime` / `info` / `pc` / `postmanName` / `postmanContact`。

输出文件（默认目录 `~/.pdd-logistics/`，可用环境变量 `PDD_DATA_DIR` 改）：

- `pdd_fast.md`：人看的报告（表 + 每单轨迹全文）
- `pdd_fast.json`：结构化全量数据；每条订单额外带 `shortName`（物品简称：去掉开头营销词/括号后取前 8 个字，含英文按空格取整词，如「谷歌 Chromecast」「OPPO VOOC闪充充电器」），报告表格与控制台 `>>>` 摘要行都用它
- `cookies_export.json`：登录 Cookie（敏感）
- `diag/check_login_ready.png`：等登录时的虚拟窗口截图

可直接跑 `python {baseDir}/scripts/pdd_fast.py` 跳过体检直接抓（Cookie 有效时）。

## 3. 向用户汇报

- 有取件码的单：物品（用 `shortName`，一眼知道是什么，别贴整条标题）/ 店铺 / 实付 / 快递公司 / 单号 / **取件码** / 取件点（`cabinetCompany` + `cabinetAddress`）/ 状态与签收时间
- 无单号的单：按 `statusPrompt` 说明（待发货 / 退款成功 / 交易已取消）
- 多多买菜单：明确说「提货码网页读不到，需在拼多多 App 查看」，可以提醒「到自提点报手机号后四位取货」

## 4. 脚本与参考

| 文件 | 说明 |
|---|---|
| `scripts/pdd_check.py` | 入口：重导 Cookie → 体检 → 虚拟窗口等登录 → 调提取 |
| `scripts/pdd_fast.py` | 纯 HTTP 提取核心：orders.html + goods_express.html → rawData → md/json |
| `scripts/start_cdp_chrome.bat` | 在虚拟桌面拉起带 CDP 9444 的有头 Chrome（Windows） |
| `scripts/start_cdp_chrome.sh` | 在 VNC/Xvfb 桌面拉起带 CDP 9444 的有头 Chrome/Chromium（Linux，自动探测浏览器） |
| `references/pitfalls.md` | 接口字段速查、踩坑清单（端口、UA、权限弹窗、海外地区选择、安全验证、多多买菜拦截等） |
