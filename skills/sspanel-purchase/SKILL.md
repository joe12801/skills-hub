---
name: sspanel-purchase
description: 在 SSPanel-UIM 机场/游戏加速器面板上完成登录、查余额、充值下单（微信/支付宝扫码出二维码）、等待到账、扣余额购买套餐的完整流程。当用户给出类似 panel.xxxx.xyz 的面板地址并要求"注册/登录看看""充 20 块""生成收款码给我扫""买个 20 元套餐""续费"时使用。内置纯 HTTP 脚本，可绕过前端卡死与二维码过期问题。
---

# SSPanel 面板充值 / 套餐购买

把一条真实跑通过的付费链路固化成脚本：**登录 → 查价 → 充值下单 → 出二维码 → 等支付 → 买套餐 → 复核**。

## 何时用 / 何时别用

**用**：用户给出 SSPanel 系面板地址，让你代登录、查余额套餐、充值出二维码、付款后买/续套餐。
**别用**：用户没明确授权金额或套餐时——不要自行下单；二维码必须由用户本人扫码付款，不要尝试代付。

## 铁律（务必遵守）

1. **金额与套餐必须先和用户确认**，下单前把「金额 / 支付方式 / 应付尾数」讲清楚。
2. **全程走 HTTP 接口**，不要用浏览器点按钮：该面板前端（Vue + jQuery）会间歇性卡死、点了不跳转，但接口一直正常。
3. **二维码只有 5 分钟有效期**（`timeOut=5`），过期立即重新下单，不要复用旧码。
4. **到账以面板余额为准**，不要只信网关的 `checkOrder`（实测会滞后，返回"未支付"但余额已到账）。
5. 密码只从用户消息读取、通过命令行参数传入，**不要写进回复、日志或状态文件**；会话 cookie 存 `~/.cache/sspanel-purchase/session.json`（权限 600）。
6. 买完必须回读用户中心，用**等级 + 到期时间 + 余额**三项交叉验证，再汇报。
7. **买完必须把订阅地址一并返回**，并优先给 Trojan：`sub --protocol trojan`。用户要的就是能直接导入客户端的链接。
8. **用户给的邮箱如果不存在，直接注册**，默认密码 `12345678`（用户 2026-11-25 明确约定）；`login` 已内置该行为，看到 `auto_registered: True` 就说明是新账号，汇报时要点明「已自动注册，密码 12345678」。站点无邮箱验证、无图形验证码，注册即生效。

## 脚本

```bash
cd ~/.codebuddy/skills/sspanel-purchase/scripts
python3 panel.py <command>   # 全部命令支持 --json；--base/--gateway 可换站点
```

| 命令 | 作用 | 关键输出 |
|---|---|---|
| `login --email E [--password P]` | 登录并持久化会话；**邮箱不存在时自动注册**（默认密码 12345678） | `login: OK`、余额、等级、到期、`auto_registered` |
| `register --email E [--password P]` | 直接注册新账号并登录 | `register: OK`、余额、等级、到期 |
| `info` | 查当前账户 | `balance` / `level` / `level_expire` / `account_expire` |
| `plans` | 列商店套餐 | `id` / 名称 / 价格 / 流量 / 周期 / 等级 |
| `recharge --amount 20 --type weixin --qr qr.png` | 创建充值订单 + 下载二维码 | `order_id`、`really_price`（实际应付）、`pay_url`、`qr_file` |
| `status --order ID` | 查订单是否支付 | `paid`、`balance` |
| `wait --order ID --timeout 300` | 轮询直到支付成功（退出码 2 = 超时） | `paid`、`balance` |
| `buy --shop 1` | 扣余额买套餐 | `success`、`msg`、买后等级与到期 |
| `sub --protocol trojan` | 取订阅地址（可指定协议） | `url`、`protocols`、`nodes`、`active`、`all_urls` |
| `cookies --browser-cmd` | 导出 cookie / 生成注入命令 | `uid=..` / `agent-browser cookies set ..` |

## 标准执行流程

**第 0 步 接续会话**
```bash
python3 panel.py info    # 有输出即已登录，可直接跳到第 2 步
python3 panel.py login --email <用户给的> --password <用户给的>

# 用户只给邮箱、或该邮箱从未注册过：省略 --password 即可，
# 脚本先尝试登录，接口返回「邮箱不存在」就自动注册（密码 12345678）再登录。
python3 panel.py login --email joe12801@163.com
```

**第 1 步 报价确认**
先 `plans` 拉出套餐，挑出与用户预算匹配的（例如 20 元档），把「套餐名 / 价格 / 流量 / 周期」和当前余额一并说清楚，再下单。

**第 2 步 充值下单 + 发码**
```bash
python3 panel.py recharge --amount 20 --type weixin --qr /workspace/微信收款码-20元.png
```
→ 用 `present_files` 把二维码图发给用户，同时明确告知：
- 实际应付 `really_price`（可能比订单金额多 0.01~0.02 的**对账尾数**，必须原样支付）
- 有效期 5 分钟，过期就说一声重新出码
- 付完回一句「付好了」

**第 3 步 等支付**
用户确认后：
```bash
python3 panel.py status --order <order_id>
# 或轮询
python3 panel.py wait --order <order_id> --timeout 120
```
`paid=true` 才继续；若 `paid=false` 但 `info` 的余额已增加，**按余额为准**继续。

**第 4 步 买套餐**
```bash
python3 panel.py plans          # 确认 shop id 与价格 ≤ 余额
python3 panel.py buy --shop 1   # 默认关闭旧套餐自动续费；要续费加 --autorenew
```

**第 5 步 返回订阅地址（别漏）**
```bash
python3 panel.py sub --protocol trojan
```
- `url` 就是 Trojan 订阅链接，直接给用户粘进客户端。
- `all_urls` 里带齐其它协议：`sub=1` SSR、`sub=2` SS、`sub=3` V2Ray、`sub=4` Trojan、`clash=1` Clash、`list=shadowrocket`。
- `active: false` 或节点名出现「账户已过期」→ 订阅返回的是占位节点，先解决账号有效期，地址本身不用换。

**第 6 步 复核与汇报**
```bash
python3 panel.py info
```
汇报格式建议：充值到账金额 → 套餐名/价格/权益 → 买后等级与到期时间 → 余额变化 → **Trojan 订阅地址**。

## 站点特性与坑（panel.994938.xyz 实测）

| 现象 | 原因 | 对策 |
|---|---|---|
| 登录页点「确认登录」不跳转 | AJAX 已 POST 但前端未处理 | 用 `login` 走接口，再 `cookies --browser-cmd` 注入浏览器 |
| 浏览器打开支付页报 `chrome-error://` | 网关是 **http**，被强制升级/拦截 | 用脚本或 curl 取码，别用浏览器打开网关 |
| 二维码扫出来金额不对 | `reallyPrice` 带随机对账尾数 | 让用户按页面金额付，别报订单原价 |
| 充值后 `checkOrder` 仍显示未支付 | 网关回调/状态滞后 | 以面板余额为准 |
| 买套餐返回「含有自动重置系统的套餐还未过期」 | 已有未过期套餐 | 只能续费/等到期，向用户说明 |
| 请求随机 TLS 握手超时 | 站点网络抖动 | 脚本已内置 3 次重试（`SSPANEL_RETRIES`/`SSPANEL_TIMEOUT` 可调） |
| 订阅能打开但节点叫「账户已过期，请续费后使用」 | 账号到期时间早于当前时间（含后台手改导致日期回退） | `info` 看 `account_expire`，先修有效期，链接不变 |
| 到期时间与预期差一年 | 后台手改日期时年份字段错位 | 以 `info` 显示的 `account_expire` 为准，跟用户确认 |
| 注册后紧接着登录，接口返回 HTML | 注册接口成功即自动登录，再 POST `/auth/login` 会 302 到 `/user` | 脚本已处理：`/user` 能进就复用会话，不再重复登录 |
| 登录提示「邮箱不存在」 | 该邮箱未注册 | `login` 自动注册（密码 12345678），或用 `register` 显式注册；`--no-register` 可禁用 |

## 浏览器兜底（仅当接口不可用时）

```bash
python3 panel.py cookies --browser-cmd      # 输出注入命令
agent-browser open https://panel.994938.xyz/user
agent-browser snapshot -i                   # 先取 ref 再点，别猜选择器
```
UI 购买链路是三层弹窗：`购买` → 优惠码框「确定」→ `订单确认`（含「关闭旧套餐自动续费」开关）→「确定」→ 弹「购买成功」。

## 换站点

非该域名但同样是 SSPanel-UIM + V免签的面板：
```bash
python3 panel.py --base https://新面板 --gateway http://新支付网关 plans
```
或设环境变量 `SSPANEL_BASE` / `SSPANEL_GATEWAY`。接口路径见 `references/api.md`。
