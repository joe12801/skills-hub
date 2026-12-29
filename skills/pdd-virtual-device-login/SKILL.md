---
name: pdd-virtual-device-login
description: "纯 Python 自造拼多多 App 完整设备指纹（etag/pdd_id_v1/lat/api_uid/mobile_id + Unicorn 离线执行 libpdd_secure.so DeviceNative.info4 现算 anti-token），走 /api/sigerus/mobile/code/request 发码与 /api/sigerus/login_mobile 短信登录，拿到独立 access_token 后不连 ADB、不借 App 签名、不依赖抓包文件即可调用订单、物流、多多果园领水滴/浇水/助力任务；浇水复现 App 真实参数可真实涨果树进度，浏览任务也能纯 Python 多轮 mission/complete(scan_mission) + water/gain 自动完成并领水，含新号 App 激活树苗 SOP 与 tree-check 激活判定。当用户说「用新指纹登录拼多多」「自己生成设备 ID 登录」「纯 Python 模拟拼多多登录」「不用手机做多多果园任务」「领水滴浇水」「纯 Python 做浏览任务」「自造设备包查订单」「激活新号/激活树苗」或需要脱离手机维持拼多多 App 登录态时使用。不适用：只查 H5 订单物流与取件码（优先用 pdd-logistics 技能，无需 SO）；需要过滑块/人脸识别等强实名风控时。"
display_name: 拼多多自造设备指纹模拟登录与果园任务
description_zh: 纯 Python 自造完整设备包 + Unicorn 离线算 anti-token，短信登录拼多多后直接跑订单、物流、多多果园浇水与纯 Python 浏览任务领水，并提供新号 App 激活树苗 SOP。
description_en: Mint a full virtual Pinduoduo Android device fingerprint in pure Python, generate anti-token offline with Unicorn over libpdd_secure.so, log in via SMS, then run orders, logistics and Duoduo Orchard tasks including pure-Python browse missions and watering; includes a one-time App tree-activation SOP.
metadata:
  version: 1.3.2
  tags:
    - pinduoduo
    - device-fingerprint
    - sms-login
    - unicorn
    - anti-token
    - orchard
agent_created: true
---

# 拼多多自造设备指纹模拟登录与果园任务

一句话：**自己造一套 Android 设备身份，纯 Python 离线算出 `anti-token`，短信登录拿独立 `access_token`，之后订单、物流、多多果园全部脱离手机直接跑。**

与 `pdd-logistics` 的区别：那个技能走手机 H5 的 `PDDAccessToken` Cookie（查单号/取件码，无需 SO）；本技能走 **App 协议栈 + 自造设备包**，能登录、能查订单物流、能跑果园任务，日常不依赖手机。**唯一例外是新号首次激活树苗**：每个新号需要先在 App 登录并进一次多多果园初始化果树，之后才能纯 Python 跑；且同号双端仍可能互踢（见第 2 节）。

## 何时使用

- 用户要求「生成新设备 ID / 自造指纹 / 不借手机签名登录拼多多」
- 需要纯 Python 完成拼多多短信验证码登录（发码 → 提交验证码 → 落盘会话）
- 需要脱离手机、不连 ADB 地执行多多果园：刷新水量、领定时水滴、纯 Python 完成浏览任务领水、浇水、查助力档位
- 需要沿同一会话直拉 App 订单列表 `order_list_v4` 与物流 `/order/<sn>/shipping`

不适用：

- 只要查快递单号、物流轨迹、取件码 → 用 `pdd-logistics`，不用准备 SO，速度更快
- 服务端强制滑块/实名核验且 `54001` 带 `verify_auth_token` 时，本技能只能拿到 token 并提示用户先在 App 侧完成验证，不提供打码/绕过人脸

## 五条铁律

1. **凭据绝不进仓库。** `device.json`、`sessions/*.json`、`tubetokens.json`、`verify_auth_token.json` 都保存在 `~/.pdd-virtual-device/`（或 `PDD_DATA_DIR`），包含 `access_token` / `acid` / `etag`，不得贴进对话或提交到 Git。仓库只放 `assets/config.example.json`。
2. **验证码由用户提供。** 脚本只负责 `sms-send` 与 `sms-verify`，短信验证码短时效，必须让用户本人从手机读取后传入，不要在自动化里转述猜测。
3. **UA 与 SO 内嵌设备指纹必须一致。** `pdd_secure_emu.py` 的 `PROPS`（Samsung SM-G9750 / Android 9）与 `pdd_client.py` 的 `USER_AGENT`（MI 5s Plus / phh_android_*）、`X_PDD_QUERIES` 是一套配套值；改动任一处都会触发 `54011` / `54001`。
4. **`Mint` 必须是进程内单例。** `build()` 依赖一次性初始化，重复构建会让第二次 `anti-token` 变成 `None`；`pdd_secure_emu.py` 已用 `__new__` 单例保证。
5. **低频调用，别轮询轰炸。** 领水/浇水一次几笔即可；订单列表一次一个请求，物流按 0.12s 间隔串行。遇风控先停，不要重试硬撞。

## 0. 前置准备（只需一次）

```bash
python -m pip install unicorn pyelftools
```

从拼多多 App **8.35.0 arm64** 的 APK 中提取 `lib/arm64-v8a/libpdd_secure.so`，放到：

```bash
mkdir -p ~/.pdd-virtual-device
cp <提取路径>/libpdd_secure.so ~/.pdd-virtual-device/libpdd_secure.so
```

也可设置 `PDD_SECURE_SO=/path/to/libpdd_secure.so` 指向任意位置。若出口 IP 与 App 侧不一致，可选设置 `PDD_CLIENT_IP=<出口公网 IP>` 补 `vip` 请求头。

数据目录默认 `~/.pdd-virtual-device/`，可用 `PDD_DATA_DIR` 覆盖（多账号隔离就给不同目录）。

## 1. 生成新设备指纹并登录

```bash
S="{baseDir}/scripts/pdd_client.py"

# 1) 生成全新设备包（每次 --force 得到新 etag / pdd_id_v1 / lat / api_uid / mobile_id）
python "$S" gen --force

# 2) 请求短信验证码（纯 Python，不需要 App 发码；若触发 54001 见排障）
python "$S" sms-send --mobile 13800138000

# 3) 用户给出验证码后提交，成功则写入 sessions/pdd_full_session_<uid>.json
python "$S" sms-verify 123456 --mobile 13800138000
```

`pdd_id_v1 = Base64(RC4(etag, b"bANoelxRIifGL8dUr5zc2ncyYkebkUkd"))`；`anti-token` 每次请求由 Unicorn 离线执行 `DeviceNative.info4`（偏移 `0x23BB8`）现算，不落地复用。

登录后即可一直复用会话：不需要重复登录，除非同手机号在 App 端重新登录把 token 顶掉，或服务端长时间不活跃使其失效。判断方式：`python "$S" refresh` 返回 HTTP 200 即在线；出现 401/403/40003 就重新走 `sms-send` + `sms-verify`。

## 2. 新号首次激活 SOP（每个号只做一次）

**结论**：每个新号都需要在拼多多 App 里登录并进一次多多果园领树苗，服务端才会初始化该号的果树状态；未激活时纯 Python `water/cost` 虽返回 HTTP 200 且照常扣水，但果树进度为 `0/2000`、不记入树。激活是一次性的，之后领水、浇水、浏览任务领水、查单、cron 都可纯 Python 自动跑（浏览任务闭环见 3.2 节，浇水参数见 3.1 节）。

标准五步（按顺序，别跳步）：

```bash
S="{baseDir}/scripts/pdd_client.py"

# 1) 纯 Python 为该号生成设备包并短信登录（每个号独立设备包与会话，不能复用）
python "$S" gen --force
python "$S" sms-send --mobile 13800138000
python "$S" sms-verify 123456 --mobile 13800138000

# 2) 在一台空闲的手机上，用拼多多 App 登录同一个手机号，进入「多多果园」领树苗
#    （ADB 操作时注意：同一台设备一天通常只能登录一个账号做果园任务）
#    此步会顶掉第 1 步的 Python access_token，属正常现象

# 3) 用原设备指纹重新发码登录，恢复 Python 会话（需要用户再提供一次验证码）
python "$S" sms-send --mobile 13800138000
python "$S" sms-verify 654321 --mobile 13800138000

# 4) 判定是否激活成功（刷新 mission/list + 最小量 10g 浇水探测 product 字段）
python "$S" tree-check 10
#    输出「>>> 已激活：树苗已初始化」即可进入第 5 步
#    若输出「>>> 未激活」，回到第 2 步在 App 里确认已领到树苗

# 5) 多机部署时，把 sessions/、device.json、tubetokens.json 同步到执行 cron 的机器，
#    touch 该号 session 使其成为默认账号，再验证 refresh 返回 200
```

关键坑：

- **会话互斥**：App 登录同号会使 Python `access_token` 失效（`mission/list` 返回 `424 / 40001`）。所以「App 激活完 → 必须重新发码恢复 → 再上 cron」，且以后每次回 App 点任务都要重复恢复这一步。
- **激活判定依据**：看 `water/cost` 响应中的 `product.level` 与 `product.level_own_amount`（旧版为 `nutrient`）；两者均为 0 视为未激活。不要看 `nutrient / saved_water`，激活后常见的是 `level_own_amount`（如 `Lv5 1900/2000`）。
- **按号隔离**：`tubetoken` 按 uid 落盘轮换，切换账号时用 `--uid` 指定，避免串号。
- **多号策略**：一个号跑通脚本链路后，其余每个号仍须各自完成「独立登录 + App 激活一次 + 恢复 Python 会话」，不可直接复用已激活号的会话。

## 3. 多多果园任务

```bash
# 只读体检：刷新 tubetoken、看水量与可领任务档位
python "$S" refresh

# 领取今日定时水滴（mission_type=36155，优先 water/gain，每日轮数以服务端 max_count 为准）
python "$S" claim

# 纯 Python 浏览任务：自动发现并领取已就绪奖励 + 多轮完成开放扫描任务并领水
python "$S" browse
python "$S" browse --browse-rounds 12 --browse-interval 0.8

# 领取活动水滴（type=33 对应新版浇水 PK；若该号无活动会返回 920002）
python "$S" water-gain 33

# 浇水（默认每次 50g，tubetoken 沿轮换链自动接力；已用 App 真实参数，会真实涨进度）
python "$S" water 50 --times 3

# 全链路复现 App 点水壶（前置活动申请 + water/cost + 后置活动 + manor/report 埋点）
python "$S" app-water 30

# 领取推荐隐藏水滴档位（如 37203，+20g/次，有冷却）
python "$S" boost

# 一键：refresh → claim → browse → 按 --min-water 判断 → water（cron 推荐）
python "$S" run 20 --min-water 20

# 检查果树是否成熟（status=2）：成熟则自动摘取（product/gain -> status=3），并只读预检下单页信息
python "$S" harvest

# run 模式跳过浏览任务，只领水+浇水
python "$S" run 20 --min-water 20 --no-browse

# 多账号并存时指定 uid（--uid 精确匹配 pdd_full_session_<uid>.json）
python "$S" run 20 --min-water 20 --uid 3946294907

# 查助力任务档位与可邀请好友
python "$S" status
```

**领水判定坑**：`mission/complete/gain` 成功时 `result` 可能为 `null`，真实奖励在 `gain_amount` / `reward_list` 中；而 `water/gain` 成功时 `gain_amount`/`reward_list` 有值。脚本已同时检查这几个字段，不要只看 `result`。
**定时水滴限量**：`mission_type=36155` 是 `scan_second=60` 的扫描型任务，每日轮数以服务端 `max_count` 为准（实测 2~3 轮，轮间有短 CD `u_st=250`），且**必须走 `water/gain` 领奖**（`complete/gain` 对它返回 `result:false`）。用完后别靠高频 cron 空转浇水；配合 `--min-water` 与 `boost` 维持水量。

### 3.1 浇水为什么必须复现 App 真实参数（2026-12-30 实测突破）

早期版本用 `atw=true`、`last_stay_time=12`、`cost_water_from=33`、`merge_cost` 缺失、`cost_water_competition_in_scene_icon=true`，HTTP 200 且扣水，但 `merge_cost_water_result_vo.incrProgress` 恒为 `'0'`，果树进度不动。抓 App 真实点击后确认必须带：

```json
{"atw": false, "last_stay_time": 60~130, "merge_cost": true,
 "no_activity_popup": true, "cost_water_competition_in_scene_icon": false}
```
且**不要带 `cost_water_from`**。实测同一账号（uid `5943053116516`）改用这套参数后：`incrProgress='0.8'`、`level_own_amount` 151→159→167→183→199，纯 Python 浇水真实涨进度，cron 每 2 小时升级生效。

判据以 `merge_cost_water_result_vo.incrProgress` 和 `product.level_own_amount` / `nutrient` / `saved_water` 为准；不同账号果园模板 `product.type` 不同。实测 **收获期模板 `type=1`**（如 uid `3946294907`）的 `product.level_own_amount` 固定 1900/2000、`incrProgress=0`，但收获斤数写在 `product.limited_time_harvesting_period_vo.current_weight`（App 点水壶 50g 水：`0.52→0.55→0.58` 斤，每次 +0.03 斤，`target_weight=3.0`）；`pdd_client.py` 的 `water`/`tree-check` 会自动识别 `lth` 限时收获模板并按最优参数浇水（见 3.3 节）。生长期模板 `type=7`（如 uid `5943053116516`）才看 `level_own_amount` 增长。遇到 `incrProgress=0` 先看 `current_weight` 是否变化，再决定是否换号，不要盲目加频。

App 点水壶完整链（见 `app-water`）：前置 `common/apply/activity(201632)` → `manor/water/cost` → 后置 `apply/activity(201811/201082)` → `manor/report`（`scene=26 actionName=watering_success` 等）。

### 3.2 浏览任务纯 Python 闭环（v1.3.0 突破，无需真机等计时）

直接调 `mission/complete/gain` 报 `10016 前端不允许完成的任务`，根因不是缺计时，而是**浏览任务必须先发 `mission/complete` 完成上报（带 `scan_mission`），再按需领奖**。纯 Python 流程如下（`cmd_browse` 已封装）：

1. **发现任务**：并发/串行调 `POST /api/manor/mission/list`（`source` 取 `MAIN`、`WATER_LIST_ICON` 及 `MISSION_LIST_BODY`）。任务不只在顶层 `mission_list`，还嵌套在 `activity_vo_map[*].mission_list` / `task_list[*].mission_list` 里，必须递归收集并记录所属 `activity_id`（`m2a`）。
2. **过滤开放候选**：只处理 `unified_status == 200`（`COMPLETABLE`）且 **`is_open == True`** 且 `extra_info.scan_second` 非空、`reward_info` 含 `reward_type == 1`（水滴）的任务。未过滤 `is_open` 会把一堆未开放任务算进来空转。`u_st=250/350` 是 CD 冷却、`u_st=400` 已完成，直接跳过不等待。
3. **完成上报**：
   - URL：`POST /api/manor/mission/complete?ts=<毫秒时间戳>&pdduid=<uid>`
   - body：
     ```json
     {"mission_type": 38625, "biz_ext_map": {}, "app_name": "",
      "activity_id": 0, "scan_mission": true, "screen_token": "<anti-token>"}
     ```
   - **`screen_token` 里装的其实是 anti-token**（`Mint().info4(host="api.pinduoduo.com")` 现算，来自前端 `getAntiContentAsync`），请求头的 `anti-token` 由 `build_headers` 自动另算一份即可，body 的 `tubetoken` 交给 `post()` 自动轮换（**不要传 `post(token=...)`，那个参数是 `tubetoken` 不是 anti-token**）。
   - 漏 `scan_mission:true` 或 body `screen_token` 会返回 `result:false`（即使返回 `result:true` 也不一定入账）。
4. **领奖（Phase 2 内按状态触发）**：
   - 很多任务 `complete` 返回 `result:true` 时**直接入账水滴**（如 `38625` 每轮 +88g、`38631` 一次 +60g、`38594` +20g），响应里 `water_amount` 已增加、`fin/dr` 同步增加。
   - 若完成后 `us == 300` 或 `fin > dr`（典型为 `36155`），调 `POST /api/manor/water/gain`，body `{"gain_time": 1, "mission_type": t, "store_to_water_bag": false, "screen_token": "<anti-token>"}`。`water/gain` 失败再回退 `complete/gain`。
5. **多轮与上限**：`u_st == 200` 且 `fin < max_count` 时继续下一轮（轮间默认间隔 `0.8s`）；连续两轮 `(fin, dr, us)` 无变化立即停止防止空转。默认每个任务最多 `--browse-rounds 12` 轮（或尊重服务端 `max_count` 先到先停）。

实测结果（纯 Python，未连手机）：`3946294907` 水量从 56g 一路涨到 **1181g**（`38625` 十轮每轮 +88g 直至 `u_st=400`，另有 `38631` +60g、`38594` +20g 等）；`3788200909` 与 `5943053116516` 的 `36155` 也能稳定每轮 +10g。少数非扫描型奖励任务（如 `38185`，`reward_type:4132` 广告权益）`u_st=300` 但两种领奖接口都不发水，脚本会安全跳过，不影响其它任务。


### 3.3 按模板自适应浇水、成熟自动摘取与登录态有效期（v1.3.1）

**果树状态机**（`manor/tree/get` 只读接口，`product.status`）：`1=planting`（生长中）→ `2=mature`（成熟待摘）→ 调 `POST /api/manor/product/gain`（body `{}`，对应前端 `clickGainFruit` / `L7`）摘取 → `3=gained`（已摘取）→ `api/manor-query/order/page/new`（只读预检下单页）→ `api/manor/order/create/new`（下单）。未摘取直接查 `order/page/new` 会返回 `10019`「果子还没摘取，不能下单」。`run` 结尾已自动执行「status=2 自动摘取」，但**不自动创建订单**（避免收货地址或小额支付误操作）；`tree-check` 也已改为只读优先（已激活时 0 扣水）。

**`lth` 限时收获模板浇水规则（`type=1` / `type=10110`）**：这类号 `lth.single_water_cost=10`，`cc`（`current_cost_water_count`）按 **每消耗 10g 水计 1 次**推进（实测 `merge_cost=True, 20g` 也会 `cc+2`；`merge_cost=False, 10g` 则 `cc+1`）。脚本统一按 **`merge_cost=False` + `cost_water_amount=single_water_cost(10g)`** 单次精准浇水，避免余额留下不足 10g 的碎水无法形成有效 `cc`。`cc` 灌满 `target_cost_water_count` 次后本段管完成，`tree/get` 里 `finish_progress_bar_count`（共 4 段管）+1、`cc` 归零重计，并结算一次挂果斤数 `current_weight`（前端进度文案为「满 X 斤包邮到家，浇水加速收获」，`target_weight` 即 1 斤或 3 斤目标）。普通成长树（如 `type=7`，无 `lth`）继续用 `merge_cost=True`（`incrProgress≈0.6`、`level_own_amount` 每 20g +12）。

**果树成熟阶段与收获条件**：
- `level` 枚举：`1 sprout` → `2 sapling` → `3 growing` → `4 blooming` → `5 fruiting(挂果)` → `6 mature`（另有 7/8 大果阶段）。`progress_text` 是前端 `progressLeftText`（当前 `level_own_amount` 距离本级 `level_amount` 的剩余百分比）。
- 进入 Lv5 后果实子阶段看 `fruit_stage_add_sub_level_vo.level`：`0 青果` → `1 微甜` → `2 甜果` → `3 转色` → `4 RIPENED 熟透`。`lth` 号即使子阶段已到 `4`（熟透），仍需继续浇水攒 `current_weight` 达到 `target_weight` 并由服务端将 `product.status` 置为 `2`。
- **`cmd_water` 连浇自动早停（v1.3.2）**：连浇前先只读 `tree/get` 拿余额，余额小于单次水量直接跳过（0 空请求）；每次浇水后若实际耗水 `canCostWaterAmount==0`、或 `cc` 未增加、或剩余余额不足下一次单次水量，立即结束连浇。因此 `--times 30` 可以放心用于「有多少水就集中浇多少水」场景。
- **`lth` 号推荐 cron（不保底集中浇水）**：`* */2 * * * ... boost --uid <UID> && ... run 10 --min-water 0 --times 30 --interval 1.5 --uid <UID>`。原因：`lth` 号进度靠水滴转化，设 `--min-water 20` 会让余额常年卡在 20g 以下空转；取消保底并允许多次连浇，能把当天领到的浏览水/定时水全部即时转成 `cc` 进度。多个号 cron 错开 5 分钟避免并发写 `tubetokens.json`。

**登录态与 Cookie 有效期速查**：

| 凭据 | 名义有效期 | 实际失效主因与处理 |
|---|---|---|
| App `access_token` / `acid`（`sessions/*.json`） | 通常 7~30 天级（长会话） | **同号 App 重登/换设备互踢**（立刻 `424 / 40001`）、风控失效（`40003`）；cron 每 2 小时请求本身有保活作用，掉了走 `sms-send`/`sms-verify` 恢复 |
| 果园 `tubetoken` | 随每次响应轮换（短时链式） | 不可拿旧值复用；脚本自动按 uid 落盘接力到 `tubetokens.json` |
| `anti-token` / body `screen_token` | 秒级~极短时效 | 绑定时间戳与 host，必须每次用 `Mint().info4` 现算，禁止缓存复用 |
| H5 网页 Cookie `PDDAccessToken`（`pdd-logistics`） | 几天到约 1~2 周 | 浏览器登出/清 Cookie、异地登录或风控；失效后需重新从手机 H5 提取 |

## 4. 订单与物流

```bash
python "$S" orders                       # 订单列表 order_list_v4
python "$S" orders --out orders.json     # 同时落盘
python "$S" shipping --all               # 拉全部订单的物流轨迹
python "$S" shipping 261207-192518623661124 --raw
```

多多买菜（`PO-` 开头订单）详情/提货码 App 侧也会拦，属业务限制，不要硬试。

## 5. 任意 App 接口

```bash
python "$S" call "https://api.pinduoduo.com/api/manor/mission/list?pdduid=<uid>" '{"fun_pl":8}'
```

自动带 `accesstoken` + 现算 `anti-token` + 当前 uid 的 `tubetoken`。

## 6. 排障速查

| 现象 | 原因与处置 |
|---|---|
| `FileNotFoundError: libpdd_secure.so` | 按第 0 节提取 SO 或设 `PDD_SECURE_SO`；版本须匹配 8.35.0 |
| `anti-token` 生成结果为 `None` | 重复构建 `Mint` 导致；保持单例，进程内只 `build()` 一次 |
| `54001` 发码被拦 | 换新 `etag`（`gen --force`）或换手机号/出口 IP；若响应带 `verify_auth_token`，脚本会缓存并按 etag 匹配附带，仍需用户在 App 侧完成对应滑块验证 |
| `40006` 验证码错误/失效 | 验证码过期，重新 `sms-send` 并让用户提供最新码 |
| `403 / 40003` 或 `424 / 40001` | 会话 `access_token` 被同号 App 登录顶掉或失效，按第 2 步重新 `sms-send` + `sms-verify` |
| `920002` water/gain | 该账号没有「新版浇水 PK」活动，非签名问题，跳过即可 |
| `10016` 或 `mission/complete` 返回 `result:false` | 浏览任务不能直接 `complete/gain`；`mission/complete` 必须带 `?ts=`、`scan_mission:true`、body `screen_token`（anti-token）与 `activity_id`，且任务满足 `u_st=200` + `is_open=true` |
| `36155` 用 `complete/gain` 返回 `result:false` | `36155` 要走 `water/gain` 领奖（`claim`/`browse` 已自动处理）；若仍处于 `u_st=250` 短 CD 则等下轮 |
| 抓包后 App 一直提示「网络不太顺畅」 | 手机上残留 `http_proxy` 或 UID 的 iptables DNAT/REJECT 规则；抓完必须恢复 `settings put global http_proxy :0` 并删除对应 `iptables`/`ip6tables` OUTPUT 规则（UID 以实际 PDD 进程为准，不固定为某个值） |
| `54011` | UA / `x-pdd-queries` 与 SO 内嵌指纹不一致，恢复默认配套值 |
| 响应乱码 `\x1f\x8b` | gzip 压缩，脚本已自动解压 |
| `tree-check` 显示未激活 | 该号未在 App 进过多多果园领树苗，先按第 2 步激活再恢复 Python 会话 |

更详细的逆向地址、SO 符号、风控链路见 `references/protocol.md`；历史踩坑见 `references/pitfalls.md`。

## 7. 脚本与参考

| 文件 | 说明 |
|---|---|
| `scripts/pdd_client.py` | 唯一命令行入口：`gen` / `sms-send` / `sms-verify` / `refresh` / `claim` / `browse` / `harvest` / `boost` / `water-gain` / `water` / `run` / `app-water` / `tree-check` / `status` / `orders` / `shipping` / `call` |
| `scripts/pdd_secure_emu.py` | Unicorn ARM64 加载器 + libc/JNIEnv 桩 + `Mint.info4/info3` |
| `references/protocol.md` | SO 逆向符号与地址、RC4 指纹算法、接口清单、风控链路 |
| `references/pitfalls.md` | 实测踩坑清单与错误码对照 |
| `assets/config.example.json` | 配置模板（只放示例，真实凭据写 `~/.pdd-virtual-device/`） |
