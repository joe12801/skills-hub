# SSPanel-UIM + V免签 接口参考

实测站点：`panel.994938.xyz`（面板，HTTPS）+ `pay.994938.xyz`（V免签收款网关，HTTP）。
面板前端为 Vue + jQuery + Material Design，支付为 VmqPay 面对面收款。

## 1. 登录

```
POST {panel}/auth/login
Content-Type: application/json

{"email":"<邮箱>","passwd":"<密码>","code":"","remember_me":false}
```

成功：

```json
{"ret":1,"msg":"登录成功"}
```

失败时 `ret=0`，`msg` 为中文原因。响应 `Set-Cookie` 写入 5 个 cookie：

| cookie | 含义 |
|---|---|
| `uid` | 用户 id |
| `email` | URL 编码的邮箱 |
| `key` | 会话密钥（续期用） |
| `ip` | 登录 IP 的哈希 |
| `expire_in` | 过期时间戳 |

后续请求只需带 `uid` + `key` + `email` 即可维持登录。会话探测：`GET {panel}/user`，未登录会 302 到 `/auth/login`。

邮箱不存在时返回 `{"ret":0,"msg":"邮箱不存在"}` —— 这是自动注册的触发条件（其它失败原因如密码错误不会带这三个字）。

## 1.1 注册

```
POST {panel}/auth/register
Content-Type: application/x-www-form-urlencoded

code=0&name=<昵称>&email=<邮箱>&passwd=<密码>&repasswd=<密码>
```

成功：

```json
{"ret":1,"msg":"注册成功"}
```

要点：

- 表单字段与前端一致（`code` 为邀请码，留 `0` 即可）。
- **无邮箱验证、无图形验证码**，提交即建号并直接写入登录 cookie（等价于注册后自动登录）。
- 因此注册后**不要再 POST `/auth/login`**：带着登录态请求会 302 到 `/user`，返回 HTML 而非 JSON，看起来像失败。
- `name` 留空时用邮箱 `@` 前缀，重名会被站点接受（昵称不唯一）。
- 新账号默认有效期 7 天（`account_expire` = 注册日 +7），等级「普通用户」。

## 2. 账户信息

```
GET {panel}/user
```

关键结构（HTML，需正则抽取）：

```html
<div class="nodename">余额</div> ... <div class="nodetype"> 20.00 CNY </div>
<div class="nodename">在线设备数</div> ... <div class="nodetype"><dd>0 / 2</dd></div>
```

- 等级：`帐号等级` 卡片值形如 `VIP 2`
- 等级到期：`等级到期时间 2026-12-24 22:43:42`
- 账户到期：`账户有效时间：2026-12-24`（到期自动删号）

## 3. 商店套餐

```
GET {panel}/user/shop
```

每个商品是一个 `<div class="shop-gridarea">` 区块，内含：

```html
<div class="shop-name"><span>包月20</span></div>
<div class="card-tag tag-gold">VIP 2</div>
<div class="card-tag tag-orange">¥ 20.00</div>
<div class="card-tag tag-cyan">9999 G</div>
<div class="card-tag tag-blue">30 天</div>
<a ... onClick="buy('1',0)">购买</a>     <!-- 第一个参数即 shop id -->
```

## 4. 充值下单（V免签）

```
GET {panel}/user/payment/purchase/vmqpay?price=20&type=1
```

- `type`：`1`=微信，`2`=支付宝
- `price`：元，最多两位小数

面板 302 到网关：

```
Location: http://pay.994938.xyz/createOrder?payId=<面板单号>&type=1&price=20&sign=<签名>&param=<uid>&isHtml=1&notifyUrl=...&returnUrl=...
```

该地址返回 JS 跳转（不是 302，curl 的 `-L` 不会跟随）：

```html
<script>window.location.href = 'payPage/pay.html?orderId=202611242211188785'</script>
```

**`orderId` 从这段 HTML 里正则取**，这是后续查单的唯一凭据。

### 取订单详情

```
POST {gateway}/getOrder      (form: orderId=<orderId>)
```

```json
{"code":1,"msg":"成功","data":{
  "payId":"1795531193","orderId":"202611242211188785","payType":1,
  "price":20,"reallyPrice":20.02,
  "payUrl":"wxp://f2f0...",
  "isAuto":1,"state":0,"timeOut":"5","date":1795531278
}}
```

- `payUrl`：`wxp://` 开头的微信面对面收款码链接
- `reallyPrice`：**用户实际应付金额**，可能比 `price` 多 0.01~0.02 的对账尾数
- `timeOut`：有效分钟数（此处 5 分钟）；`date` 为创建时间戳
- `state`：`-1` 已过期，`0` 待支付

### 出二维码

```
GET {gateway}/enQrcode?url=<urlencode(payUrl)>
```

返回 200×200 PNG，可直接落盘发给用户。

### 查支付状态

```
POST {gateway}/checkOrder     (form: orderId=<orderId>)
```

- 已支付：`{"code":1,"data":"<returnUrl>"}`
- 未支付：`{"code":-1,"msg":"订单未支付"}`
- 已过期：`{"code":-1,"msg":"订单已过期"}`

⚠️ 实测该接口可能滞后（面板余额已到账仍返回未支付），**以 `GET /user` 的余额为最终依据**。

## 5. 购买套餐

```
POST {panel}/user/buy
Content-Type: application/x-www-form-urlencoded
X-Requested-With: XMLHttpRequest

coupon=&shop=1&autorenew=0&disableothers=1
```

- `shop`：套餐 id
- `autorenew`：`1` 开启自动续费，`0` 关闭
- `disableothers`：`1` 关闭其他套餐的自动续费（UI 默认勾选），`0` 保留
- `coupon`：优惠码，可空

返回 `{"ret":1,"msg":"购买成功"}`；`ret=0` 时 `msg` 为业务原因，常见：

| msg | 含义 |
|---|---|
| 余额不足 | 先充值 |
| 您购买的含有自动重置系统的套餐还未过期，无法购买新套餐 | 已有生效套餐，需等过期或走续费 |
| 优惠码无效 | coupon 错误 |

## 6. 浏览器兜底的交互链路

商店页 `购买` 是 `javascript:void(0)`，走三层弹窗：

1. 点 `购买` → 弹「您有优惠码吗？」→ 空着点「确定」
2. 弹「订单确认」：商品名 / 优惠额度 / 总金额 / 开关「关闭旧套餐自动续费」（默认开）→ 点「确定」
3. 弹「购买成功」→ 点「知道了」→ 1.2 秒后自动回到 `/user/shop`

登录态注入浏览器：

```bash
python3 panel.py cookies --browser-cmd
# 输出形如：agent-browser cookies set "uid" "819" --domain panel.994938.xyz --path /
```

登出按钮的 UI 点击实测无效（点击后仍在 `/user`），要退出请直接 `agent-browser cookies clear`。

## 7. 常见异常

| 现象 | 说明 |
|---|---|
| `chrome-error://chromewebdata/` | 浏览器打开 http 网关被拦截；改用 curl/脚本 |
| `请传入商户订单号` | 访问 `payPage/pay.html` 时用了 `/createOrder/payPage/...` 路径，正确路径是 `{gateway}/payPage/pay.html?orderId=` |
| `云端订单编号不存在` | `getOrder` 传了面板单号（payId）而非 `orderId` |
| TLS 握手超时 | 站点网络抖动，重试即可 |
