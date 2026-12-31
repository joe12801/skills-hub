---
name: kuaishou-nebula-coins
description: "快手极速版（com.kuaishou.nebula，productName=NEBULA）纯 Python 任务中心与 H5 活动领金币：本地 Unicorn 离线执行 libkwsgmain.so（__NS_sig3）、libksxgs.so（__NS_xfalcon）、libw.so（kas）并用本地 Node 跑 nebula_main.js 原生 Jose VM 生成 H5 __NS_sig4，复用本人已有登录 token（kuaishou.api_st / kuaishou.h5_st + api_client_salt）完成签到、宝箱、看视频红包、推送签到（60279）、浏览商城（61542）、吃饭补贴 4 餐（dish）、睡觉/起床（relax）、连续打卡签到（huge-sign-in），以及直播多阶段（61199/61244）、同城/短剧/直播挂件（60546/252/60221）、Kepler 内层直报（快影 60587/萌宠PK 61504/拆盲盒 61525）与收藏评论纯回执（20040/20039 零社区留痕），自动核对 totalCoin 真实到账并按日期状态文件幂等防重。SO、最小化 APK 与 Jose VM 脚本均随包携带，运行时不依赖手机、App 进程、ADB 或 Frida（H5 任务需 node，无 node 自动跳过）。当用户说「快手极速版签到」「快手领金币」「宝箱领金币」「看视频领金币」「快手吃饭补贴」「快手睡觉打卡」「快手直播领金币」「快手快影任务」「快手拆盲盒」「快手 __NS_sig4」「快手 sigForJsonBody」「快手 task/reward 10023」「快手签名验证失败 result=50」「复用快手 token 做任务」时使用。不适用：需要发送短信验证码登录（任务客户端 ks_coins.py 不含任何登录/短信接口；独立的指纹绑定工具 ks_fingerprint.py 仅提供基于已有 quickloginToken 的免短信 quickLogin/refreshQuickLoginToken 绑定子号虚拟指纹，绝不包含任何短信接口）；快手主站 com.smile.gifmaker（前缀与签名常量体系不同，未验证）；伪造宝箱冷却计时（taskAppTimer）、伪造走路步数、投币瓜分/转盘抽奖/竞猜押注消耗本金、调用社区接口真实收藏评论留痕、第三方 App 下载回调或绕过滑块/人脸等强风控。"
display_name: 快手极速版签到/宝箱/视频红包/吃饭睡觉打卡/直播及日常任务领金币（纯Python离线签名）
description_zh: "自带 Unicorn SO 离线签名、最小 APK 与 H5 Jose VM（__NS_sig4），复用已有登录 token 纯 Python 完成快手极速版签到、宝箱、看视频红包、推送签到、商城、吃饭睡觉打卡、连续打卡、直播多阶段、同城/短剧浏览、快影/萌宠PK/盲盒直报与收藏评论纯回执（零社区留痕）领金币，按日期状态文件幂等防重；不投币、不押注、不发短信。"
description_en: "Self-contained offline Unicorn signers, minimal APK and H5 Jose VM (__NS_sig4) to run Kuaishou Nebula (Lite) sign-in, treasure box, video red-packet, push sign-in, mall, meal/sleep rewards, streak check-in, live stages, browse/Kepler tasks and receipt-only rewards in pure Python with an existing login token; date-scoped idempotency, no SMS, no staking/betting."
metadata:
  version: 1.5.1
  tags:
    - kuaishou
    - nebula
    - unicorn
    - offline-sign
    - coins
    - device-fingerprint
agent_created: true
---

# 快手极速版签到 / 宝箱 / 视频红包 / 日常活动领金币（纯 Python 离线签名）

一句话：**自带 SO、最小化 APK 与 H5 `Jose` VM，在本地离线算出全部快手签名（原生 `sig/sig3/xfalcon/kas`、JSON body 签名 `sigForJsonBody`、H5 `__NS_sig4`），复用本人已有的登录 token 调接口完成「签到 → 推送签到/商城浏览 → 吃饭补贴/睡觉起床 → 看视频上报 → 领视频红包 → 宝箱」，并用前后 `totalCoin` 差值核实金币真正到账。**

本技能全部能力均在快手极速版 **14.11.40.12202（arm64）** 真机签名样本（83 条 `sign_f` 逐字节对拍）与真实写接口上验证通过：
- 基础链路一轮完整实测：`totalCoin` **21 → 6509（签到 +6488）→ 6584（宝箱 +75）→ 6670（视频红包第 1 节点 +86）**；独立实测看视频计时上报返回 `grantInfo +55` 正常入账进度。
- v1.1 扩展任务实测：推送签到第 1 笔 **+5776**、浏览金币商城（61542）**+30**、吃饭补贴早饭 **+288**、起床打卡补贴 **+188**。PC 与 NAS（aarch64，系统自带 Node v18）双端实测重复执行为幂等跳过、`ok=True`、退出码 0。
- v1.2 连续打卡每日签到（`huge-sign-in`，`__NS_sig3` 签纯 JSON body）：第 1 天实测 **+88**（第 2/3 天 288/888），绝不自动选品、付费补签或抽转盘。
- **v1.3 原生新任务实测（同一账号当日 `totalCoin` `14395 → 24090`，净增 +9695 金币，逐笔核对无一分差）**：
  - 直播多阶段 `61199` 与 `61244`：各 4 阶段（`targetProgress` 900/1800/2700/3600）分别 +528/+528/+528/+708，**各 +2292（合计 +4584）**，完成后 `desc='今日已赚2292金币，明天继续！'`。
  - 收藏/评论**纯回执** `20040`/`20039`：仅调任务中心回执接口 `/rest/n/encourage/unionTask/report`（不调社区接口），各 **+2288（合计 +4576）**，**账号收藏夹与评论区零真实留痕**。
  - 快影 Kepler 内层直报 `60587` **+270**、萌宠 PK `61504` **+30**、拆盲盒 `61525` 分 2 次推进共 **+80**（全程未拉人、未调盲盒页面接口）。
  - 单次挂件 `taskCenter/task/report`：同城 10 秒 `60546` **+45**、短剧浏览 `252` **+70**、看直播 90 秒 `60221` **+40**。

## 何时使用

- 已有快手极速版已登录凭证（`kuaishou.api_st` 与 `kuaishou.api_client_salt`）和设备公共参数（`login_device_profile.json`），想在 PC 或 NAS 纯 Python 执行签到、开宝箱、看视频上报领金币
- 想自动领日常活动奖励：**推送签到每日档位**（`taskId=60279`）、**浏览金币商城**（`taskId=61542`）、**吃饭补贴 4 餐**（任务 `20008`，`dish/detail` + `dish/report`）、**睡觉/起床打卡奖励**（任务 `20025`，`relax/detail` + `unionTask/reward`）
- 已经抓包或已写好快手请求，但遇到 `result=10023`、`result=50 签名验证失败`、`result=40 服务器繁忙`，需要对照已验证的前缀与 `pt` / `__NS_sig4` 签名规则排障
- 需要不连手机、不开 App、不挂 Frida 的离线签名能力（`__NS_sig3` / `__NS_xfalcon` / `kas` / `__NStokensig` / H5 `__NS_sig4`）

不适用：

- 需要**短信验证码登录 / 收验证码拿首个 token** → 本技能绝不包含任何短信发送/校验接口；子号若已有官方登录产出的 `quickloginToken`，可用 v1.5.0 独立指纹模块 `scripts/ks_fingerprint.py`（管理入口 `runner.py bind-fingerprint`）免短信绑定到新生成的独立虚拟设备指纹（详见 `references/device-fingerprint.md`）
- 快手主站（`com.smile.gifmaker`）或极速版以外的 `kpn` 体系 → 接口前缀（`H`）与任务 ID 可能不同，未做兼容承诺
- 想跳过真实等待直接刷观看时长，或伪造宝箱 `taskAppTimer` 冷却上报 → 不提供伪造计时，遇到 `200032` 退避应停止
- 想**投币瓜分（`dividePrizePool/register`）、转盘抽奖（`drawChanceCount=0` 时扣币）、竞猜押注（`coinGuess/bet`）、查征信借款额度、绑卡、伪造走路步数（`walking/detail`）、直接调用社区接口真实收藏/评论作品留痕（`photo/collect/add` 等）** → 涉及本金损失、征信隐私或账号社区副作用，本技能明确不做（`20040`/`20039` 仅提供可选的纯回执上报，可用 `KS_DISABLE_RECEIPT_TASKS=1` 关闭）

## 七条铁律（每条都对应一次真实踩坑）

1. **极速版 KRN 任务中心前缀是 `/rest/nebula`，不是 `/rest/n`。** 极速版 `productName="NEBULA"`，前端 `hc=false`，模块 `39743` 的 `H = hc ? "/rest/n" : "/rest/nebula"` 实际取 `/rest/nebula`；而原生 `unionTask` 接口（签到、宝箱、挂件 startup/上报）实测走 `/rest/n/encourage/unionTask/...` 成功。
   - **真实踩坑**：把 `homepage/task/reward` 打到 `/rest/n/encourage/homepage/task/reward` 时，无论改 `taskId` 字符串/整数、`source`、`ONE_CLICK`/`NODE_SPECIFIED`、补 `kdsBundle*` query 或 `Referer` 头，全部返回 `{"result":10023,"error_msg":""}`，连 `/rest/n/.../basicInfo` 都是 `10023`。改成 `/rest/nebula/encourage/homepage/task/reward` 后**一次请求就 `result=1`**，稍后 `totalCoin` 精确 `+86`。排障一整天最后发现只是前缀错。

2. **GET 和 POST-JSON 必须把 `common_form`（除 `passport_account_image`）放进 URL query 并参与 `pt`，JSON body 绝不进 `pt`；POST form 的 `common_form` 留在 form body。** 并确保 `cs`、`client_key` 存在（它们在 `common_form` 里，不在 `query_raw` 里）。
   - **真实踩坑**：早期 `task_client` 只在 GET 时把 `common_form` 加进 query，POST JSON 既没放 query 也没放 body，导致请求连 `cs`/`client_key` 都缺，直接返回 `result=40`（`服务器繁忙，请稍后再试。`）。修复后离线核对 83 条真机 `sign_f`：所有 POST JSON 记录均满足 `pt == sorted(URL query 解码键值)`，且 `MD5(pt + "772867c19925") == sig`。

3. **空值参数键一个都不能丢：query 里的 `uQaTag=`、`videoModelCrowdTag=`，Cookie 里的 `__NSWJ=` 都必须保留。** 解析 query 必须手写按 `&`、`=` 拆分后 `urllib.parse.unquote`，**禁用 `parse_qsl` / `unquote_plus`**（会丢空值或把 `+` 变成空格）。
   - **真实踩坑**：写独立客户端时顺手写了 `if raw_ck.get('__NSWJ'):`，把空字符串 `__NSWJ` 过滤掉了，导致 Cookie 头比原客户端少了 `;__NSWJ=`（正好 8 字节），服务端立刻返回 `result=50 error_msg='签名验证失败'`（HTTP 200）。更迷惑的是当时两个实例在同一进程里同时出错，离线 diff URL 显示 `u1 == u2`，掩盖了差异。

4. **看视频领金币是「先计时上报攒进度池、再领红包入账」的两阶段，必须真实等待并轮换 `reportId`。** 主循环定时上报 `extraParams` 传**空字符串 `''`**，不要塞复杂的 `watchedFeedList`。
   - **真实踩坑**：① 上报返回顶层 `grantInfo={"amount":56,"text":"+56"}` 时去查 `totalCoin` 发现一分没涨，以为没发币——其实它进了任务 `taskId=197`（WATCH_VIDEO 大卡，`taskCardId=1007`）的红包节点池，把节点 1 从待解锁推成 `status=2 (WAIT_AWARD)`，再调 `task/reward` 领取后才进 `totalCoin`。② 按前端另一条 V2 分支给 `extraParams` 塞 `watchedFeedList` 等复杂字段时，接口返回 `result=200032` 退避响应；改回主状态机的 `extraParams=''` 并等满 `processDuration`（10s，建议 +2s）后稳定 `result=1`。③ 每次响应里 `widget.watchTimer.metadata.reportEvent.reportId` 会轮换，下一轮必须用新 `reportId`。

5. **金币余额读 `data.accountInfo.totalCoin`；白天 `allCash`（现金）不涨是正常的。** 账户配置 `exchangeTips = "每日0点自动兑换成现金"`，金币先累计在 `totalCoin`，0 点自动兑换成现金。
   - **真实踩坑**：最初读 `data.totalCoin` 得到 `None`，误判「签到/看视频都没到账」；看 `accountInfo` 才找到真实字段是字符串型 `totalCoin`。同理领 86 金币弹窗提示「到账可能存在延迟」后立刻查余额还是旧值，隔几秒重查就是新值（封装里已带最多约 8 秒的短轮询确认）。

6. **凭据绝不进仓库、绝不打印完整 token，严禁任何短信接口调用。** 数据目录里的 `login_tokens.json`、`login_cookies.json`、`login_device_profile.json` 只留本地，仓库只放 `assets/login_device_profile.example.json` 脱敏模板。独立的指纹绑定模块 `ks_fingerprint.py` 同样硬编码请求白名单（仅 `/rest/n/user/login/quickLogin` 与 `/rest/n/user/login/refreshQuickLoginToken`），遇到 `400023`/`error_url`/滑块/人脸验证立即停手绝不重试。
   - **真实踩坑**：Cookie 或异常堆栈直接打印会带出 `kuaishou.api_st`（约 318 字符）和 `kaw`。本脚本只在内存维护 Cookie 且**不写回磁盘**，所有输出 JSON 与异常信息经 `_redact()` 自动把 `api_st` / `api_client_salt` / `kaw` 替换为 `***`；写文档和日志同样遵守。

7. **低频、按真实节奏调用，先只读判断状态再发写请求，遇风控码立即停止。** 签到已 `TASK_COMPLETED`、宝箱 `remainSeconds > 0`、视频红包无 `status==2` 节点时一律不发写请求。
   - **真实踩坑**：调试阶段连续变换参数重试 `task/reward` 十几次，非但没领到反而难以区分「参数错误」与「状态已变」。封装成客户端后每次操作先拉 `tasks`/`info` 只读判断，成功领取多个节点之间也强制间隔 1.5s。

### 扩展任务补充铁律（v1.1 新增，每条均经真实踩坑验证）

8. **算 H5 `__NS_sig4` 的 `Jose` VM 在 `nebula_main.js` 里，不在 `encrypt-1c222e82.js` 里。** 前者输出 `HUDR_...$HE_...`（约 299 字符），后者是算 H5 `__NS_sig3` 的另一套 `Jose`（输出 50 位 hex），混用必报 `result=50`。
   - **运行细节**：在 Node 离线跑 `jose_sig4_real.cjs` 需设 `global.window = global` 并提供最小 `document.addEventListener` 等 DOM mock（否则 `KsGuard` 初始化抛 `TypeError`）；`Jose.call('$encode', [text, {suc, err}])` 同步返回字符串。用常驻 `jose_worker.cjs` 按行 JSON 通信，避免每次起进程的开销；`require` 路径参数是 `process.argv[2]`（`argv[1]` 是 worker 脚本自身，require 自己会拿到空 `{}`）。
9. **H5 `__NS_sig4` 待签串里的 Cookie 白名单值绝不能带原始空格（如 `mod` 机型名），否则服务端重算不一致报 `result=50`。** 本模块只把值匹配 `^[A-Za-z0-9._~-]+$` 的白名单 Cookie 放进 `wl_cookies`，并保证 HTTP `Cookie` 头中这些键的值与 `signInput` 逐字一致。
   - **真实踩坑**：`mod=Xiaomi(MI 9 Transparent Edition)` 含空格，放进 `signInput` 后，服务端 RFC 6265 Cookie 解析器会丢弃或截断该项，服务端 `signInput` 少了 `mod=...`，即使换了正确的 `Jose` 依然 `result=50`；过滤非干净值后 `dish/report` 与 `unionTask/reward` 立刻 `result=1` 到账。
   - **URL 里绝不能带原生 `sig`**：`makeString` 只过滤 `__NS` 前缀，`sig` 会混进 `__NS_sig4` 待签串导致不一致。`__NS_sig4` 拼在 URL 末尾且不 encode：`__NS_sig4=<值>&sigCatVer=1`。
10. **POST JSON 的 body 是否进 `pt` 取决于接口签名类型，不可一刀切。** 默认 `sign_json_body=False`（`pt` 只含排序后的 URL query，兼容 `homepage/task/reward` 等全部现有接口）；只有明确使用 `sigForJsonBody` 的接口（如 `/rest/n/ug/encourage/task/report`）才传 `sign_json_body=True`，令 `pt = 排序后query串 + 紧凑JSON字符串原文`，并带请求头 `KdsNsr: true`（`biz_q` 为空时不拼 `kds_query`）。
11. **本金与账号留痕红线高于一切收益。** 先只读查状态，仅在明确可领状态时写：
    - 吃饭补贴：只领 `status==1(REACHED)` 且 `not awarded` 且服务端时间在 `[startTime, endTime]` 内的餐次，POST `dish/report` body `{}`。
    - 睡觉/起床：只在 `relax/detail` 的 `status in (1, 4)` 时调 `unionTask/reward`（`status==1` 对应 `stageIndex=1` 睡觉，`status==4` 对应 `stageIndex=2` 起床）；**绝不调用 `relax/behavior`**（那是行为上报不是纯领奖）。
    - 推送签到：只领 `extParams.stagePrize` 中 `status==2` 的档位（`3`=已领、`4`=明天可领、`5`=未开启）。
    - 商城浏览：`taskStatus == 'TASK_COMPLETED'` 时跳过；否则动态读 `extParams.ztReportParams`（`krnReportUrl`、`taskId`、`subBizId`、`reportCount`）上报，不硬编码一次性 token。
    - 业务不可领码（`10001/10003/103511/130004/102001/102000/100422/100424`）视为非致命跳过，只有签名/链路错误（如 `result=50` 或模块异常）才令 `ok=False`。
12. **连续打卡活动（`huge-sign-in`，外层 `60324`/`20243`）的 Kepler 任务上报用 `__NS_sig3` 签纯 JSON body，不走 `__NS_sig4`。** 已选品账号每日免费签到前 3 天分别得 **88 / 288 / 888** 金币（第 1 天实测 `totalCoin` `14307 → 14395` 精确 +88）。
   - **流程**：`GET home`（带 `keplerVersion: 1` 等 `variables`）确认 `needSelectProduct=false` 且 `stage.todaySigned=false` → `POST task/list`（body 必带 `home.serverTimestamp`，否则 `150002`）取 `groupId` 与 `jumpType=="report"` 的签到任务 → `POST /rest/wd/ug/encourage/task/report?__NS_sig3=<$encode(body_str)>`（`body_str = {"reportCount":1,"groupId":8788,"taskId":519799}` 紧凑 JSON 原文，不拼 cookie 串、不拼 `__NS_sig4`，`Content-type: application/json`）。若服务端下发 `autoSignIn=true`，按前端逻辑改调 `POST autoSignIn` body `{}`。
   - **红线**：绝不调 `selectProduct`（未选品直接跳过，不擅自绑新一轮奖品）、`reward`（30 天终极大奖）、`resume` / `pay` / `fastChannel/*`（付费补签/快速通道）、`immediateReward`、`turntable/*`（抽奖）。`task/list` 中也只认 `taskId==519799` 或标题含「签到/打卡」的 `jumpType=="report"` 项，每次运行最多 1 次写请求。

### 原生新任务补充铁律（v1.3.0 新增，每条均经真实踩坑验证）

13. **挂件参数 `widgetParams` 藏在 `jumpLink` 的 query 里，任务完成后会被服务端清空；不同上报接口的 token 字段完全不同，绝不能混用。**
   - 未完成任务的 `jumpLink` query 里带 `widgetParams=<base64 JSON>`（用 `base64.urlsafe_b64decode(s + '='*(-len(s)%4))` 兼容两种字母表，JSON 解析前切勿用会丢 `-`/`_` 的裸 `b64decode`）。**任务一旦 `TASK_COMPLETED`，`jumpLink` 变成空串、`widgetParams` 消失**（`60587`/`61525` 内层 `taskId` 也从 `jumpLink` query `taskId` 提取），所以必须先判外层状态再解 `widgetParams`。另两类位置：`60221` 在 `extParams.bridgeParams.widgetParam`（base64 JSON）；纯回执在 `widgetParams` 内。
   - `POST /rest/n/taskCenter/task/report`（无 `reportKey` 分支）的 `taskToken` 取 **`widgetParams.taskToken`**（不是 URL query 外层 `taskToken`，两者不同！），`eventId` 取 `widgetParams.typeId`，`eventValue` 取 `checkValue`（官方单次目标值）。
   - `POST /rest/n/encourage/unionTask/report`（`bizId=90000000` 纯回执）的 `taskToken` 必须取 **`widgetParams.taskIdentityToken`**（不是 `taskToken`！），`eventId` 取 `widgetParams.eventId`（`20040`=`collection_photo`、`20039`=`comment_photo`），另带 `eventValue=reportCheckValue`、`reportId=<毫秒时间戳>`、`extraParam=''`。只对白名单 `(20040, collection_photo)`、`(20039, comment_photo)` 放行 `eventId`，**绝不调用任何社区评论/收藏接口**，因此账号零社区留痕。
14. **外层 `taskStatus` 不是可靠的幂等判据：单次类任务必须用「当日状态文件 + 外层状态」双重去重，失败绝不换参重试。**
   - **真实踩坑**：`60221`（看直播 90 秒）`taskCenter/task/report` 已返回 `{"result":1,"taskCompleted":true,"prizeInfos":[{"count":40}]}` 且余额 +40，但外层列表 `taskStatus` 仍是 `COMPLETING_TASK`、`displayText` 仍是「去完成」；`60546` 也曾出现 `taskStatus=TASK_COMPLETED` 而 `displayText=去领取`。
   - **封装方案**：`taskcenter_once_report`（60546/252/60221）与 `union_receipt_report`（20040/20039）除检查外层 `TASK_COMPLETED` 外，强制读写 `<data_dir>/../logs/daily_extra_state.json`（可用 `KS_EXTRA_STATE_FILE` 覆盖，权限 600，按北京时间 `YYYY-MM-DD` 切日），每个任务**每天最多 1 次写请求，失败也记次数不重试**。状态文件只存次数/`result`/金币差，**绝不存 `taskToken`/`reportKey`/`taskIdentityToken`**。
   - **Kepler 单次直报**（`kepler_inner_report`：`60587`/`61504`/`61525`）：`POST /rest/n/ug/encourage/task/report`，body 紧凑 JSON `{"taskId": <动态内层 taskId>, "reportCount": 1}`，`sign_json_body=True` + header `KdsNsr: true`，body 里**不带 `subBizId`**（实测带错 `subBizId=3180` 会报 `result=600025 上报任务非开普勒任务`）。频控：`60587`/`61504` 每天最多 1 次；`61525` 盲盒每次运行最多 1 次、每天最多 2 次（不连发，靠每天多趟 cron 自然从 `(0/2)` 推到 `(2/2)`；注意第 1 次返回 `completedTimesChanged=false` 是正常的，外层标题已变 `(1/2)`，不要误判失败换参重试）。
15. **直播多阶段（`61199`/`61244`）走带 `reportKey` 的 `widget/report`：`eventValue` 传累计 `targetProgress`（不是差值），每轮实时重拉任务参数，不前进立即停。**
   - 请求：`POST <wp.uri 默认 /rest/n/ug/encourage/task/widget/report>`（form：`reportKey`、`taskToken`、`eventValue=int(wp.targetProgress)`），路径必须是 `/rest/` 开头相对路径。
   - 响应 `taskCompleted:false` **不代表本阶段失败**（它只表示整个 4 阶段大任务未完成），阶段达成时会下发 `nextStageWidgetParam`，且重拉 `get_tasks_data()` 后外层 `jumpLink` 里的 `widgetParams` 已自动更新为新 `reportKey` 和累计 `targetProgress`（900→1800→2700→3600）。
   - 封装 `live_stage_report` 每次运行最多 5 轮：每轮发 1 次后等 4.5s 重查余额与任务，**只有 `result==1` 且（新 `reportKey`≠旧 / 新 `targetProgress`>旧 / 外层 `TASK_COMPLETED`）才继续下一阶段**，否则立即 break；外层 `TASK_COMPLETED` 直接跳过。单次调用、单步上报，绝不写长挂机计时模拟器。

## 0. 前置准备（只需一次）

安装 Python 依赖（不需要 `cryptography`：指纹绑定里的 RSA-2048 密钥生成、`SHA256withRSA` 签名与 X.509 公钥编码全部用纯标准库实现，且不发短信）：

```bash
python -m pip install requests unicorn pyelftools
```

签名所需的 SO 与最小化 APK **已全部随 Skill 自带**（`scripts/sos/` 下共约 3.3MB，来自极速版 `14.11.40.12202` arm64），**无需准备 112MB 的 `nebula_base.apk`，也无需从手机提取 SO**。如需覆盖路径可设 `KS_SO_DIR` / `KS_APK_PATH`。

**H5 扩展任务（`h5-extra` / `extra` 中的 H5 部分）额外要求**：本机需有 `node` 可执行文件（纯 JS 运行，不需要 `npm install` 任何包；x86_64 与 aarch64 均可，已在 NAS aarch64 的 Node v18.20.4 实测通过）。查找顺序：显式参数 → 环境变量 `KS_NODE_BIN` → `PATH` 中的 `node` → `/usr/bin/node`、`/usr/local/bin/node`。**没有 `node` 时不会报错中断**：`h5-extra` 自动返回 `{"ok": true, "skipped": true, "reason": "node_not_found"}`，`native-extra` 不受影响。H5 认证优先使用 `kuaishou.h5_st`（若 `login_tokens.json` 或同目录 `login_cookies.json` 中有则自动带上，否则用现有 Cookie）。

### 准备登录凭证与设备公共参数（二选一）

**方式 A（最推荐，零复制敏感文件）**：如果你本机已有跑通过的快手登录项目（其中 `work/` 下已有 `login_device_profile.json` 和 `login_tokens.json`），直接把 `KS_DATA_DIR` 指到那个 `work` 目录即可，绝不改动原文件（Cookie 只读内存不落盘）：

```bash
# Windows Git Bash 示例（把路径换成你自己项目的位置）
export KS_DATA_DIR="<你的原项目目录>/work"
# PowerShell：$env:KS_DATA_DIR = "<你的原项目目录>/work"
```

**方式 B（独立数据目录）**：把本人已有的 `login_device_profile.json` 和 `login_tokens.json` 放到默认目录 `~/.kuaishou-nebula/`（或用 `--data-dir` 指定任意目录），文件要求：

- `login_device_profile.json`：含 `host`、`query_raw`、`common_form`、`kaw`、`base_headers`。仓库提供了 `assets/login_device_profile.example.json` 展示字段结构（注意：里面的 `did`/`egid`/`kaw` 等是占位符，不能直接拿占位值当有效会话，`kaw` 与设备/会话状态绑定，必须与登录时的设备包配套）。
- `login_tokens.json`：至少含 `kuaishou.api_st`（值）和 `kuaishou.api_client_salt`（值）。也可用环境变量 `KS_API_ST` / `KS_API_SALT` 直接注入，用 `KS_TOKENS_PATH` / `KS_PROFILE_PATH` 指定单独文件路径。

## 1. 使用步骤（先自检与只读，再做写操作）

约定 `S="{baseDir}/scripts/ks_coins.py"`（执行时把 `{baseDir}` 换成技能实际安装目录的绝对路径）。所有子命令 stdout **只输出纯 JSON**（签名器的 C 层 Unicorn 日志已在 fd 层静默），可直接 `json.loads`。

```bash
# 1) 纯本地自检（零网络请求）：检查 Python 依赖、SO/mini APK、离线签名链是否工作，以及凭证是否就位
python "{baseDir}/scripts/ks_coins.py" doctor
# 返回 ok=true 且 credentialsReady=true 即可开始联网操作

# 2) 只读状态总览（默认命令，无副作用）：查 totalCoin / allCash / 今日是否已签 / 宝箱剩余秒数 / 视频红包可领节点
python "{baseDir}/scripts/ks_coins.py" status --data-dir "<你的数据目录>"

# 3) 签到领金币（今日已签自动跳过写请求）
python "{baseDir}/scripts/ks_coins.py" signin --data-dir "<你的数据目录>"

# 4) 宝箱领金币（remainSeconds>0 冷却中自动只读跳过并返回剩余秒数）
python "{baseDir}/scripts/ks_coins.py" box --data-dir "<你的数据目录>"

# 5) 看视频计时上报并自动领取已达可领状态的视频红包（每轮真实 sleep processDuration+extra_wait，默认 12 秒）
python "{baseDir}/scripts/ks_coins.py" watch --rounds 3 --data-dir "<你的数据目录>"
# 只上报时长不自动领奖加 --no-claim

# 6) 只领取当前已达可领状态的视频红包节点（不上报观看时长）
python "{baseDir}/scripts/ks_coins.py" claim-video --data-dir "<你的数据目录>"

# 7) 扩展原生任务（纯 Python 无需 Node）：推送签到 + 商城浏览 + 直播多阶段 + 单次浏览 + Kepler 直报 + 收藏评论纯回执（全部当日幂等）
python "{baseDir}/scripts/ks_coins.py" native-extra --data-dir "<你的数据目录>"

# 8) 扩展 H5 任务（需 node 生成 __NS_sig4）：吃饭补贴当前时段未领餐次 + 睡觉/起床到点领奖（无 node 自动跳过）
python "{baseDir}/scripts/ks_coins.py" h5-extra --data-dir "<你的数据目录>"

# 9) 一次跑完全部扩展任务（先 native-extra 再 h5-extra，不跑视频轮次）
python "{baseDir}/scripts/ks_coins.py" extra --data-dir "<你的数据目录>"
```

在 Python 代码中调用：

```python
import sys
sys.path.insert(0, "{baseDir}/scripts")  # 替换为实际 scripts 目录
from ks_coins import KuaishouEncourageClient

c = KuaishouEncourageClient(data_dir="<你的数据目录>")
print(c.status())                      # 只读
print(c.sign_in())                     # 签到
print(c.treasure_box_reward())         # 宝箱
print(c.watch_video_rounds(rounds=3))  # 上报 3 轮 + 自动领可领视频红包

# v1.1 扩展任务
print(c.push_signin_report())          # 推送签到：仅 stagePrize 有 status==2 时领取
print(c.mall_browse_report())          # 浏览商城：taskStatus 非 TASK_COMPLETED 时按 ztReportParams 上报
print(c.extra_native_tasks())          # 原生扩展任务合集（含直播阶段、单次浏览、Kepler、纯回执，含前后 totalCoin 差值）
# 单项也可独立调用（均自带白名单与幂等保护）：
print(c.live_stage_report(61199))      # 直播多阶段（外层已完成跳过，最多推进到 4 阶段）
print(c.taskcenter_once_report(60546)) # 单次 taskCenter 上报（当日状态文件去重）
print(c.kepler_inner_report(61525))    # 盲盒单次内层 Kepler 上报（每次最多 1 次、每天最多 2 次）
print(c.union_receipt_report(20040))   # 收藏纯回执（零社区接口调用；KS_DISABLE_RECEIPT_TASKS=1 可关）

import h5_extra_tasks
print(h5_extra_tasks.run_h5_extra(c))  # 吃饭补贴 4 餐 + 睡觉/起床领奖合集（自动管理 node 子进程生命周期）
```

若要在定时脚本里编排完整日常流程，推荐顺序：`signin` → `extra`（或 `native-extra` + `h5-extra`）→ `watch --rounds 5` → `box` → `claim-video`，步骤之间 `sleep 2~3` 秒。吃饭补贴每天 4 个时段（北京时间）：**早饭 05:00–09:00（288 金币）、午饭 11:00–14:00（188 金币）、晚饭 17:00–20:00（188 金币）、夜宵 21:00–24:00（288 金币）**，免费合计 **952 金币/天**；睡眠/起床窗口以 `relax/detail` 返回的 `status` 为准（前端文案提示“早上 05:00 后可起床打卡、晚 20:00 后可睡觉打卡”）。

## 2. 已验证接口速查

| 功能 | 方法与路径 | 关键参数与取值路径 |
|---|---|---|
| 查余额 | `GET /rest/nebula/encourage/homepage/basicInfo` | query `source=bottom_guide_second`；余额 `data.accountInfo.totalCoin`（字符串）、现金 `data.accountInfo.allCash` |
| 查任务状态 | `GET /rest/nebula/encourage/homepage/tasks` | query `source=bottom_guide_second` + `kdsBundleId=GrowthUGEPage` / `kdsBundleVersionCode=3591` / `kdsComponentName=main`；header `Referer: https://rn.kuaishou.com/` |
| 签到领金币 | `POST /rest/n/encourage/unionTask/signIn/report`（form） | form `eventTrackingLogInfo`（JSON 字符串）；今日已签标志：签到任务（常见 `taskId=20022`）`taskStatus == "TASK_COMPLETED"` |
| 宝箱信息 / 领取 | `GET /rest/n/encourage/unionTask/treasureBox/info`；`POST /rest/n/encourage/unionTask/treasureBox/report`（form） | form `layoutPage=NAVBAR_BUBBLE` + `eventTrackingLogInfo`；`data.remainSeconds == 0` 才可开，奖励金额在 `data.title.rewardCount` |
| 看视频① 初始化 | `POST /rest/n/encourage/unionTask/startup`（form） | form `requestType=1`、`encourageStartupSource=widgetPrefetch`、`extraParams={"ignoreReclock":true,"startNewContext":true}`；取 `data.widgetInfo.widgetList` 中 `widgetType == "WATCH_PHOTO"` 的 `watchTimer.metadata`（注意 `data` 若是 JSON 字符串需二次解析） |
| 看视频② 计时上报 | `POST <reportEvent.url>`（默认 `/rest/n/encourage/unionTask/widget/reportWatchCompleteEvent`，form） | 等 `processDuration + extra_wait` 秒后 form：`widgetType=WATCH_PHOTO`、`bizType=ENCOURAGE_UNION_WIDGET`、`reportEventType=WATCH_PHOTO_REPORT`、`reportId=<当前值>`、`extraParams=''`、`repeatRequest=false`；响应**顶层**有 `grantInfo` 和 `widget.watchTimer.metadata.reportEvent`（轮换后的新 `reportId`） |
| 看视频③ 领红包 | `POST /rest/nebula/encourage/homepage/task/reward`（POST JSON） | query 带 3 个 `kdsBundle*` 参数（进 `pt`）；header `Content-Type: application/json` 与 `Referer: https://rn.kuaishou.com/`；JSON body：`{"taskId": 197（动态取卡片 taskCardShowDetail.taskId，整数）, "source": "bottom_guide_second", "rewardSource": "redPacketCard", "rewardClaimType": 1}`；单节点领取用 `rewardClaimType: 3` + `rewardNodeIndex`（`node.index - historyRedPacketCount - 1`） |
| 推送签到领奖（`60279`） | `GET /rest/nebula/encourage/unionTask/pushSignIn/report`（form GET，原生签名） | 先查 `homepage/tasks`，`extParams.stagePrize` 中存在 `status==2` 才调；query 取 `extParams` 去掉 `stagePrize` 及嵌套对象（默认补 `pageRef=999`、`taskMaterialType=pushSignIn`，不带 `taskId`） |
| 浏览金币商城（`61542`） | `POST <ztReportParams.krnReportUrl>`（纯 path，POST JSON，`sign_json_body=True`） | 外层 `taskStatus != "TASK_COMPLETED"` 时，body 取 `ztReportParams` 的 `taskId`（内层如 `549503`）/`subBizId`/`reportCount`，header 加 `KdsNsr: true` |
| 直播多阶段（`61199`/`61244`） | `POST <wp.uri>`（默认 `/rest/n/ug/encourage/task/widget/report`，form） | form `reportKey`+`taskToken`+`eventValue=int(targetProgress累计值)`；每轮重拉任务取最新 wp，推进才继续，外层完成跳过 |
| 单次挂件浏览（`60546`/`252`/`60221`） | `POST /rest/n/taskCenter/task/report`（form） | form `bizId`+`taskToken=wp.taskToken`+`eventId=wp.typeId`+`eventValue=int(checkValue)`+`reportId=ms`；60221 的 wp 在 `extParams.bridgeParams.widgetParam`；每天最多 1 次（状态文件去重） |
| Kepler 内层直报（`60587`/`61504`/`61525`） | `POST /rest/n/ug/encourage/task/report`（POST JSON，`sign_json_body=True`） | body `{"taskId": <jumpLink query 内层 taskId>, "reportCount": 1}`，header `KdsNsr: true`，不带 `subBizId`；快影/萌宠 1 次/天，盲盒 1 次/轮且 2 次/天 |
| 收藏/评论纯回执（`20040`/`20039`） | `POST /rest/n/encourage/unionTask/report`（form） | form `bizId`+`taskToken=wp.taskIdentityToken`+`eventId`（白名单 `collection_photo`/`comment_photo`）+`eventValue`+`reportId`+`extraParam=''`；零社区接口调用；`KS_DISABLE_RECEIPT_TASKS=1` 可关 |
| 吃饭补贴查状态（`20008`） | `GET https://encourage.kuaishou.com/rest/wd/encourage/unionTask/dish/detail`（form GET，`__NS_sig4`） | `variables={"source": "dish"}`；读 `data.time`（服务端毫秒时间）、`data.items[].{stageIndex,status,awarded,startTime,endTime,amount}` |
| 吃饭补贴领取 | `POST https://encourage.kuaishou.com/rest/wd/encourage/unionTask/dish/report`（POST JSON `{}`，`__NS_sig4`） | 仅领 `status==1` 且 `not awarded` 且在时段内的餐次；成功 `result=1`、`data.amount`（如 `288`）、`data.title`（如 `恭喜获得早饭补贴`） |
| 睡觉/起床查状态与领奖（`20025`） | `GET .../rest/wd/encourage/unionTask/relax/detail`；`GET .../rest/wd/encourage/unionTask/reward`（均 form GET + `__NS_sig4`） | `status` 枚举 `1=SLEEP_TIME, 2=SLEEPING, 3=SLEEP, 4=WAKE_TIME, 5=WAKING, 6=WAKE`；仅 `status in (1,4)` 领奖，`taskId` 动态取 `data.taskId`，`stageIndex` 为 `1`（睡觉）或 `2`（起床）；`/rest/wd/encourage/unionTask/reward` 属于 `rewardUrlsNeedNormalize` 集合（非白名单 query 值需两次 URL decode 后再算 `makeString`，模块已内置） |

完整响应字段结构、卡片/节点状态常量与错误码表见 `references/api-reference.md`；签名公式、`pt` 三种请求差异、Unicorn SO 细节与最小化 APK 原理见 `references/signing-and-pitfalls.md`；扩展任务状态机、H5 `__NS_sig4` 完整管线（`De$1`/`SearchParams`/`Jose` VM）与 `sigForJsonBody` 细节见 `references/extra-tasks-and-sig4.md`。

## 3. 已知边界与排障

- **宝箱第 2 个起不会纯靠离线等待解锁**：实测第 1 个宝箱领完后，下一个宝箱 `remainSeconds=360` 放置半小时以上仍不减少，`info` 中 `enableAppTimerReport=true` 表明冷却由客户端 `/rest/n/encourage/unionTask/taskAppTimer/report` 计时上报推进。本技能如实返回 `remainSeconds` 并跳过，**不伪造计时上报**。
- **视频红包节点金额随进度推进**：节点 1（如 86 金币）领完后 `historyRedPacketCount` 增加，后续节点需继续观看攒进度到 `status == 2 (WAIT_AWARD)` 才能领；`claim_video_red_packets()` 每次领取前都重新拉取 `tasks` 计算 `rewardNodeIndex`，避免下标过期。
- **token 失效**：`basicInfo` 若返回 `result=10007`（或未登录提示），说明 `api_st` 过期或被他端顶掉。若该子号 `login_tokens.json` 里仍有有效 `quickloginToken`（v1.5.0 绑定后服务端通常也会下发轮换后的 `quickloginToken`），可在 NAS 上执行 `./run.sh rebind-token NAME` **保持该子号 `did`/`profile` 不变、免短信刷新 token**；否则需在本人设备侧重新登录后更新凭证。脚本绝不执行短信重登。
- **手动调试签名器时不要 `2>/dev/null` 一把梭**：会连 Python traceback 一起吞掉（遇到 Exit 1 空输出）。本脚本已通过 `_silence_native()` 只对签名计算区间做 fd 级静默，其余异常都会以脱敏 JSON 正常输出到 stdout。
- **吃饭补贴 / 睡觉起床的 `taskId` 与时段以服务端返回为准**：`dish` 按 `stageIndex` + `startTime/endTime` 动态判断（不要把某天的毫秒时间戳硬编码死），`relax` 的 `taskId` 从 `relax/detail` 动态读取（当前为 `20025`）。前端展示文案里的兜底时间（如“晚 22:00 睡觉，早 09:00 起床”）不一定等于服务端实际开关时间，一律以 `status` 为准。
- **明确不纳入自动化的任务及原因**：
  - **瓜分奖池 `dividePrizePool`**：当前 `stepRewardPanelView` 里程碑全部要求“投币 X 期”（`registerCoinAmount`），没有免费里程碑，整个跳过，绝不调 `register` 投币。
  - **转盘抽奖**：`drawChanceCount=0` 时抽奖会扣金币本金，严禁调用。
  - **走路赚钱 `walking`**：`walking/detail` 会携带 `reportCount/authorized/stepDataStatus/updateStepInfo` 上报步数，PC/NAS 无计步器，上报 0 步无收益且可能覆盖步数状态，故不纳入。
  - **真实社区操作留痕**：本技能绝不调用 `photo/collect/add` 收藏作品或评论发布接口（`20040`/`20039` 仅通过挂件纯回执上报完成，已在真实账号验证奖励到账且社区留痕为 0；用户如仍希望关闭，设 `KS_DISABLE_RECEIPT_TASKS=1` 即可）。
  - **广告加密 `encData` 商业体系**（`17`/`20505`/`61549`/`60006`/`60151`/`34`/`148`/`173`）：依赖真实广告播放生成的加密 `encData`，伪造易触商业反作弊，不做。
  - **第三方 App 唤端/下载回调**（`210` 淘宝、`211` 菜鸟、`212` 美团、`60307` 百度网盘、`250` 喜番、`61055` 移动 App）：已实测按 `subBizId=3180` 走 Kepler 上报返回 `result=600025 上报任务非开普勒任务`；其 `extParams` 含 `enableCallBack:true` 与「合作方回调发奖」，必须第三方 App 服务端回调，纯协议不可伪造。
  - **竞猜押注/金融征信/本金红线**（`61604` 猜题赢金币 `/bet` 押注、`20020` 送币、`20047` 投币瓜分、`20215` 转盘抽奖、`61548` 绑卡、`61006`/`268` 查借款额度、`60107`/`61606` 团购消费）：涉及本金或征信，坚决不做。
  - **真实游戏进度/对局**（`61117` 小游戏、`61539` 消消乐已实测纯回执不涨、`61536` 斗地主/`61290` 掼蛋涉游戏豆输赢、`20206` 游戏大厅）：不做。
  - **裂变拉人/骚扰/隐私/发作品**（`178` 互关、`60141`/`3`/`4`/`60028` 邀好友、`20508` 拉人拆红包、`60184` 通讯录、`61569` 发作品、`20037` 分享）：不做。
  - **搜索任务（外层 `176`）与长计时视频流挂件（`60717`/`60246`）**：搜索任务用户已明确要求停碰；长计时流挂件参数链深、依赖真实 feed 长观看，未打通。其余如步数 `20048`、桌面小组件 `61049`、提现 `137`、养鸭 `223`/`257` 均因硬件/隐私/页面依赖或原则边界不纳入。

### 多账号补充铁律（v1.4.0 新增）

16. **多号必须「一号一套自洽且经服务端绑定确认的 profile + tokens + cookies」，绝不只手改 `did` 拼旧 `api_st`，绝不共用个体 `did`/`egid`/`kaw`，绝不并发齐刷。**
   - `profile.query_raw` 里的 `did`/`oDid`/`rdid`/`egid`/`mod` 与 `kaw` 深度参与 `sig`/`sig3`/`kas`/`__NStokensig` 及 H5 `signInput`，只改 `did` 配旧 `api_st` 必报 `result=50` 或触发环境风控；任务运行期只读不回写这些文件。
   - **子号获取独立指纹的两条合规路线（二选一）**：
     - 路线 A（真机/云手机导出）：不同真机、云手机实例或确认 `ANDROID_ID`/`did` 已隔离的模拟器独立实例分别由本人手动在官方 App 登录后导出三件套，走 `./run.sh init-account` 导入。普通「应用分身/双开」很多未隔离底层 `ANDROID_ID`，会撞车。
     - 路线 B（v1.5.0 离线生成虚拟设备 + 免短信 `quickLogin` 绑定，推荐没有多余真机时）：用 `./run.sh bind-fingerprint NAME --from-dir <子号已有login_tokens所在目录> --model auto` 离线生成全新自洽设备 profile（新 `did`/`oDid`/`rdid`/`egid`/`mod`、`build_props`/`sys_props` 同步注入 Unicorn 签名器；官方默认 `kaw`、初始 `passport_account_image='R_I_N_I'`、移除 `pUid` 避免泄漏旧手机 preUserId 和旧机 `VIMG_` 加密指纹），再凭该**非主号子账号**已有的 `quickloginToken` 请求 `quickLogin` 让服务端在新指纹上签发绑定的 `api_st`/`salt`/`h5_st`。**绝不拿主号做绑定试验（代码已硬拦截），绝不发短信，遇 `400023`/滑块立即停手。** 成功后默认 `enabled=false`，用 `./run.sh set-enabled NAME on` 显式启用；日后 token 过期用 `./run.sh rebind-token NAME` 保持原 `did` 刷新。详细原理与实测边界见 `references/device-fingerprint.md`。
   - 每个号必须有独立的数据目录、当日状态文件（`KS_EXTRA_STATE_FILE`）、写锁、日志与（有条件时）独立出口代理（`KS_PROXY`），定时执行必须**串行 + 号间随机错峰**。技术上完全隔离指纹也不等于免疫平台关联（公网 IP、实名提现账户、行为相似度同样关键），详见 `references/multi-account.md`。

## 4. NAS / Linux 定时部署与多账号编排（`deploy/nas/`，v1.4.0 多号支持，v1.5.0 独立指纹绑定）

Skill 包内 `deploy/nas/` 目录提供生产环境验证过的编排器与入口脚本（同时支持 NAS `<BASE_DIR>` 布局与 Skill 包内原位运行）：

- `deploy/nas/run.sh`：统一入口，转交 `runner.py` 按**账号粒度**加写互斥锁（冲突时单号输出 `{"ok":true,"skipped":"already_running"}` 退出）。`status`/`doctor` 为只读不加写锁。
- `deploy/nas/runner.py`：实现 `daily`（签到 → native-extra → h5-extra → 看视频 N 轮 → 宝箱 → 领红包 → 结算）、`extra-light`（`extra` = `native-extra` + `h5-extra`），以及完整多账号能力：
  - **单号/默认主号兼容**：不带 `--account`/`--all` 时跑默认主号（`<BASE_DIR>/data`，`logs/daily_extra_state.json`，`.run.lock`），路径和输出格式与 v1.3.x 完全一致。
  - **多号调度**：`--account acc2`（或 `--account a --account b`）跑指定子号（accounts/<name>）；`--all` 跑主号 + 所有 `enabled=true` 子号，**严格串行**、号间默认随机错峰 `60~180s`（`--account-gap MIN,MAX` 可调）；`--account`/`--all` 放在子命令前后均可识别。
  - **四重隔离**：每个子号独立 `data/`、`logs/last_run.json`、独立 `daily_extra_state.json`、独立 `.run.lock`；子号子进程环境会先清除继承的 `KS_API_ST`/`KS_API_SALT`/`KS_PROFILE_PATH`/`KS_PROXY` 等全局变量再精确注入，杜绝串号、串 token、串状态、串代理。
  - **按号代理与开关**：`ks_coins.py` 原生支持 `KS_PROXY`（原生与 H5 共用一个 `requests.Session`，一处代理全链路生效，并 `trust_env=False` 防外部代理变量干扰；异常自动脱敏代理密码）；每个子号 `account.json` 可配 `proxy`、`disable_receipt_tasks`、`enabled`、`note`、`account_jitter`。
  - **10007 熔断**：任一账号返回 `result=10007`（登录失效）立即停止该号本轮后续写任务，多号模式继续跑下一号，绝不重登或重试轰炸。
  - **管理与体检子命令**（纯本地零网络）：
    - `./run.sh accounts [--pretty]`：查看所有号（昵称、did 短哈希、脱敏代理出口、回执开关、错误/告警数）。
    - `./run.sh accounts-doctor [--pretty] [--fix-permissions]`：检测跨号设备指纹撞车（`did`/`oDid`/`rdid`/`egid`/`kaw`）、同一快手号重复导入（`user_id`/`api_st`）、`__NSWJ`/`h5_st` 缺失、socks 代理缺 PySocks、文件权限过宽；所有敏感值只给 SHA-256 短哈希。
    - `./run.sh init-account NAME --from-dir DIR [--proxy URL] [--note 备注] [--disable-receipt-tasks] [--disabled] [--force]`：一键建目录、导入凭证、收紧权限（700/600）、离线 `doctor` 与撞车比对（`--force` 覆盖前先自动备份）。
    - **v1.5.0 独立指纹管理命令**（`scripts/ks_fingerprint.py` + `runner.py`）：
      - `./run.sh gen-fingerprint [--list-models] [--model fuxi|auto|...] [--out FILE]`：纯离线生成/查看虚拟设备模板 profile（零网络）。
      - `./run.sh bind-fingerprint NAME (--from-dir DIR | --tokens-file FILE) [--model auto] [--proxy URL] [--enabled] [--disable-receipt-tasks] [--force] [--no-refresh] [--no-verify]`：先用预检拦截主号 token、重复账号、目标已有凭证未加 `--force`、设备指纹撞车（全部零网络拦截）；预检通过后才发起免短信 `quickLogin`（最多 1 次刷新 + 1 次登录，风控即停不重试），成功才原子写入 `accounts/NAME/data/` 三件套并做离线 `doctor` + 只读 `status` 验证；任何验证失败自动 `enabled=false`，绑定失败零落盘。不加 `--enabled` 时绑定成功也不进 `--all` 定时。
      - `./run.sh rebind-token NAME [--from-dir DIR | --tokens-file FILE] [--proxy URL] [--no-refresh]`：保持子号原 `profile` 与 `did` 完全不变（文件字节不动，只更新 tokens/cookies 并备份），用其自身 `quickloginToken` 免短信刷新 token；失败绝不删旧凭证，在线验证失败自动禁用。
      - `./run.sh set-enabled NAME on|off`：纯本地开关子号 `enabled`（禁止操作 `default`）。
- `deploy/nas/README.md`、`references/multi-account.md` 与 `references/device-fingerprint.md`：完整目录布局、crontab 模板、新号接入 SOP、独立虚拟设备指纹原理与多号风控技术细节。

## 附：真机 XSpace（user 999）独立指纹 harness 与凭证恢复工具（tools/u999/）

随包附带 `tools/u999/`：面向需要在本机分身空间（XSpace `userId=999`）用**全新自洽真机独立指纹**登录本人账号并导出三件套的场景（与 `ks_fingerprint.py` 的虚拟指纹生成/quickLogin 路线互补）：
- `u999_probe_v4.py` + `adb_safe.py`：user 999 专用 Frida 最小 hook 指纹守护 harness（强制 `KS_ADB_SERIAL` 显式指定设备，防误连主号；`STOP_V4` 优雅停机并自动 `force-stop --user 999`）。
- `fp_login_capture.py`：带硬锁单次防重发与风控单次即停约束的短信登录抓包脚本（每次发码前须获本人当前明确授权）。
- `build_nas_bundle.py`：从恢复的 `account_login_data`、真实登录后请求 URL、`wcfg.xml` 的 `kaw`/`VIMG_` 与真机 `getprop` 自动组装三件套（同步真机 `build_props`/`sys_props` 保证离线 `sig3` 机型一致），强制阻断网络做 `build_request_any` 离线自检。
- 详细环境变量与安全红线见 `tools/u999/README.md`。导出的任何凭证文件只留本地受控目录，绝不入库或外发。
