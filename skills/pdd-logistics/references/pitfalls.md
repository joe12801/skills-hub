# 拼多多 H5 订单物流 — 接口速查与踩坑清单

## 1. 页面与字段速查（2026-12 实测）

### 1.1 订单列表 `GET https://mobile.yangkeduo.com/orders.html`

- 服务端渲染，`window.rawData.ordersStore.orders[]`；`ordersStore.uid` 是登录账号 id。
- 单条订单常用字段：

| 字段 | 含义 |
|---|---|
| `orderSn` | 订单号（如 `261202-341500301653021`） |
| `mall.mallName` | 店铺名 |
| `orderGoods[0].{goodsName, spec, goodsNumber, goodsId, thumbUrl}` | 商品名 / 规格 / 数量 / 商品 id / 缩略图（拼物流 URL 要用） |
| `orderStatusPrompt` | 状态文案（待发货 / 待评价 / 退款成功 / 交易已取消…） |
| `orderAmountCent` 或 `orderAmount` | 金额（`orderAmountCent` 单位为分） |
| `trackingNumber` | 快递单号（没有则为空） |
| `shippingId` | 快递公司 id（拼物流 URL 要用） |
| `status` | 数字状态：4=交易成功/待评价，6=退款，7=已取消 等 |
| `orders` | 仅多多买菜聚合单（`type=2`）会有：内含子订单列表 |
| `orderLinkUrl` | 订单详情页相对链接（多多买菜的 `ywgnpxpt.html?...` 在此） |

- `type == 2` 或多买菜聚合单的 `orderSn` 以 `PO-` 开头。

### 1.2 物流详情 `GET https://mobile.yangkeduo.com/goods_express.html`

参数（都从订单记录里拿，缺了会少了信息或跳登录）：

```
tracking_number=<trackingNumber>&shipping_id=<shippingId>&order_sn=<orderSn>&goods_id=<goodsId>&needs_login=1
```

- 服务端渲染，`window.rawData.store`：

| 字段路径 | 含义 |
|---|---|
| `store.traceData.shipping.shippingName` | 快递公司名（申通快递 / 韵达快递…） |
| `store.traceData.shipping.trackingNumber` | 快递单号 |
| `store.traceData.shipping.shippingStatus` | 数字状态 |
| `store.cabinetData.code` | **取件码**（快递柜 / 代收点才有） |
| `store.cabinetData.companyName` / `.address` | 取件点名称 / 地址 |
| `store.cabinetData.pickupCodeTip` | 取件码前的提示词（如「取件码」） |
| `store.traceData.shipping.pickCode` | 部分订单取件码也在这里 |
| `store.traceData.shipping.traces[]` | 轨迹数组：`status`（SIGN/IN_CABINET/ARRIVAL/DEPARTURE/GOT…）、`displayTime` / `time`、`info`（描述）、`pc`（该条轨迹里的取件码）、`postmanName`、`postmanContact` |
| `store.traceData.shipping.postmanInfo` / `postmanContact` | 派件员信息（字符串） |

- `traces[0]` 是最新一条（已签收订单是 SIGN）；`IN_CABINET` 那条的 `info` 里通常写着取件地址与客服电话。
- 没有 `cabinetData` 的订单（送到家/公司签收）`pickupCode` 为空，属正常。

### 1.3 Cookie 导出（CDP）

```python
b = await p.chromium.connect_over_cdp("http://127.0.0.1:9444")
res = await (await b.new_browser_cdp_session()).send("Storage.getCookies")
# 浏览器级 session 没有 Network.getAllCookies —— 那是 page 级 session 的方法
# 备选：page_session = await ctx.new_cdp_session(page); await page_session.send("Network.getAllCookies")
```

- 只需保留域名含 `yangkeduo` 或 `pinduoduo` 的 Cookie；核心是 `PDDAccessToken`（另有 `pdd_user_id`、`pdd_user_uin`、`api_uid`、`_nano_fp` 等）。
- `browser.close()` 对 `connect_over_cdp` 只是断开连接，不会关掉那个 Chrome——导完 Cookie 后原窗口还在。

### 1.4 请求头

- 用 iPhone Safari 移动 UA 即可（`Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) ... Version/17.5 Mobile/15E148 Safari/604.1`）。
- 不需要 `anti_content` 等签名：这两个页面是 SSR，请求不带签名也能拿到完整 rawData。

## 2. 实测耗时（同一账号，同时刻）

| 方式 | 耗时 | 说明 |
|---|---|---|
| 浏览器点击流（打开订单页 → 进订单详情 → 点「查看物流」→ DOM 解析） | 约 20–25 秒 | 每页要等 4–5 秒渲染 |
| Cookie + requests | **1.7 秒** | 订单页约 0.5 秒，每个物流页约 0.45 秒；3 个请求左右 |

## 3. 踩坑清单

1. **拼多多 H5 没有扫码登录。** 登录页只有「打开 APP」和「手机登录（手机号 + 短信验证码）」；扫码登录只存在于商家后台或 App 内。所以首次登录必须让用户在真实浏览器窗口里手动填手机号、验证码并勾选协议。
2. **bash 直接起 `headless=False` 的 Chrome 会 1 秒内退出**（无交互桌面/会话）。有头窗口必须开在用户自己的桌面或电脑操控的虚拟桌面里：用 PowerShell `Start-Process`，或（WorkBuddy）`open_app` 在独立桌面 `child_session` 运行 bat。**不要**在用户正用的桌面弹窗，会打扰操作。
3. **Chrome 命令行 `--user-agent` 带空格会被拆成多个「网址」**：曾经因此多开 18 个无效标签页。要改 UA 用 CDP `Emulation.setUserAgentOverride`，别写进命令行。
4. **9222 端口常被用户自己的 Chrome 占用**：沿用 9222 时新窗口会绑到别的地址，Playwright 连不上或连到错的实例。用 9444（或 9333）这种冷门端口，并用 `/json/version` 确认。
5. **首次加载会弹「访问此设备上的其他应用和服务」（local-network-access）权限框**，挡住登录表单。解决：

   ```js
   await cdp.send("Browser.setPermission", {permission: {name: "local-network-access"}, setting: "denied", origin: "https://mobile.yangkeduo.com"})
   ```

   然后刷新页面；或直接点「屏蔽」。
6. **登录表单的展开时机**：先导航到 `https://mobile.yangkeduo.com/personal.html`（未登录会跳 `login.html`），等 DOM 完成后点 `.phone-login`（「手机登录」文本节点所在元素），再找 `input[placeholder*="手机"]` 聚焦。点太早（页面还在跳转）不会生效。
7. **多多买菜（`PO-` 订单 / `type=2` 聚合单）的详情页拿不到提货码。**
   - `ywgnpxpt.html?...parent_order_sn=PO-...`：Chrome 里打开一直「活动太火爆」；纯 HTTP 也一样被服务端拦。
   - 父单 `order.html?order_sn=PO-...`：200 但 `window.rawData` 为 `null`（数据全靠前端 JS 调 API）。
   - 子单 `order.html?order_sn=<子订单号>`：rawData 基本为空（`orderService: {}` 等），无提货码字段。
   - 换 App 内嵌 WebView UA 也无效（服务端风控）。**结论：多多买菜的提货码只能让用户在拼多多 App 的订单页查看，或到自提点报手机号后四位。** 别在脚本里反复重试，浪费请求还可能加剧风控。
8. **Cookie 会过期。** 失效表现：`orders.html` 返回 200 但 rawData 里没有 `ordersStore`（或被重定向到登录页）。处置：先从 Chrome 重导（`--refresh`）；还是不行就是登录过期，让 `pdd_check.py` 的等待登录流程在 Chrome 里重登一次。重登检测方法是 `PDDAccessToken` 的值变了（新值 ≠ 旧值）。
9. **频率控制。** 一次查询 = 订单页 1 个请求 + 每单物流 1 个请求；3 单以内 1.7 秒就跑完。不要做分钟级轮询；如果看到「活动太火爆」，立刻停手，等一阵再试。
10. **敏感数据**：`cookies_export.json`（`PDDAccessToken`）、`profile_xdesk/`、输出里的收货人姓名/电话/地址都不要提交到仓库或贴到对话里；技能本身只带脚本和文档。
11. **`window.rawData` 里可能有多处赋值**（如页面先 `window.rawData = null` 再由框架填充），用「`window.rawData =` 第一个 `{` + 花括号配对」解析时，遇到 `null` 要跳过或直接断言 `ordersStore` 存在，否则 `json.loads` 报 `Extra data`。
12. **`PDD_DATA_DIR` 默认是 `~/.pdd-logistics`**（不在技能目录里），装到只读目录或重装技能都不影响已有数据/登录态。
