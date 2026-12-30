---
name: kuaishou-nebula-coins
description: "快手极速版（com.kuaishou.nebula，productName=NEBULA）纯 Python 任务中心与 H5 活动领金币：本地 Unicorn 离线执行 libkwsgmain.so（__NS_sig3）、libksxgs.so（__NS_xfalcon）、libw.so（kas），并用本地 Node 跑 nebula_main.js 原生 Jose VM 生成 H5 __NS_sig4，复用本人已有登录 token（kuaishou.api_st / kuaishou.h5_st + api_client_salt）完成签到、宝箱、看视频计时上报与视频红包领取、推送签到（60279）分档领奖、浏览金币商城（61542）上报领奖、吃饭补贴 4 餐（dish，任务 20008）与睡觉/起床打卡奖励（relax，任务 20025），自动核对 totalCoin 真实到账且先只读预判防重刷。SO、最小化 APK 与 Jose VM 脚本均随包携带，运行时不依赖手机、App 进程、ADB 或 Frida（H5 任务需本机有 node，无 node 自动跳过）。当用户说「快手极速版签到」「快手领金币」「宝箱领金币」「看视频领金币」「快手吃饭补贴」「快手睡觉打卡」「快手推送签到」「快手金币商城」「快手 __NS_sig4」「快手 sigForJsonBody」「快手 task/reward 10023」「快手签名验证失败 result=50」「复用快手 token 做任务」时使用。不适用：需要发送短信验证码或重新登录账号（本技能不含任何短信/登录接口）；快手主站 com.smile.gifmaker（前缀与签名常量体系不同，未验证）；伪造宝箱冷却计时（taskAppTimer）、伪造走路步数、投币瓜分/转盘抽奖消耗本金、自动收藏作品留痕或绕过滑块/人脸等强风控。"
display_name: 快手极速版签到/宝箱/视频红包/吃饭睡觉打卡领金币（纯Python离线签名）
description_zh: "自带 Unicorn SO 离线签名、最小 APK 与 H5 Jose VM（__NS_sig4），复用已有登录 token 纯 Python 完成快手极速版签到、宝箱、看视频红包、推送签到、浏览商城、吃饭补贴 4 餐与睡觉/起床打卡领金币，实测金币逐笔到账；不投币、不抽扣币转盘、不发短信。"
description_en: "Self-contained offline Unicorn signers, minimal APK and H5 Jose VM (__NS_sig4) to run Kuaishou Nebula (Lite) sign-in, treasure box, video red-packet, push sign-in, mall browse, meal subsidy and sleep/wake coin rewards in pure Python with an existing login token; no SMS, no coin-staking or paid draws."
metadata:
  version: 1.2.0
  tags:
    - kuaishou
    - nebula
    - unicorn
    - offline-sign
    - coins
agent_created: true
---

# 快手极速版签到 / 宝箱 / 视频红包 / 日常活动领金币（纯 Python 离线签名）

一句话：**自带 SO、最小化 APK 与 H5 `Jose` VM，在本地离线算出全部快手签名（原生 `sig/sig3/xfalcon/kas`、JSON body 签名 `sigForJsonBody`、H5 `__NS_sig4`），复用本人已有的登录 token 调接口完成「签到 → 推送签到/商城浏览 → 吃饭补贴/睡觉起床 → 看视频上报 → 领视频红包 → 宝箱」，并用前后 `totalCoin` 差值核实金币真正到账。**

本技能全部能力均在快手极速版 **14.11.40.12202（arm64）** 真机签名样本（83 条 `sign_f` 逐字节对拍）与真实写接口上验证通过：
- 基础链路一轮完整实测：`totalCoin` **21 → 6509（签到 +6488）→ 6584（宝箱 +75）→ 6670（视频红包第 1 节点 +86）**；独立实测看视频计时上报返回 `grantInfo +55` 正常入账进度。
- v1.1 扩展任务实测：推送签到第 1 笔 **+5776**、浏览金币商城（61542）**+30**（完成后 `taskStatus` 变为 `TASK_COMPLETED` 自动防重刷）、吃饭补贴早饭 **+288**（`totalCoin` `13060 → 13348`）、起床打卡补贴 **+188**（`13348 → 13536`）。PC 与 NAS（aarch64，系统自带 Node v18）双端实测重复执行为幂等跳过、`ok=True`、退出码 0。

## 何时使用

- 已有快手极速版已登录凭证（`kuaishou.api_st` 与 `kuaishou.api_client_salt`）和设备公共参数（`login_device_profile.json`），想在 PC 或 NAS 纯 Python 执行签到、开宝箱、看视频上报领金币
- 想自动领日常活动奖励：**推送签到每日档位**（`taskId=60279`）、**浏览金币商城**（`taskId=61542`）、**吃饭补贴 4 餐**（任务 `20008`，`dish/detail` + `dish/report`）、**睡觉/起床打卡奖励**（任务 `20025`，`relax/detail` + `unionTask/reward`）
- 已经抓包或已写好快手请求，但遇到 `result=10023`、`result=50 签名验证失败`、`result=40 服务器繁忙`，需要对照已验证的前缀与 `pt` / `__NS_sig4` 签名规则排障
- 需要不连手机、不开 App、不挂 Frida 的离线签名能力（`__NS_sig3` / `__NS_xfalcon` / `kas` / `__NStokensig` / H5 `__NS_sig4`）

不适用：

- 需要**短信验证码登录 / 重新登录拿 token** → 本技能刻意不包含 `login_client.py` 与任何 `send`/`verify` 接口，请先用已授权方式在本人设备/环境中取得 token 后再来复用
- 快手主站（`com.smile.gifmaker`）或极速版以外的 `kpn` 体系 → 接口前缀（`H`）与任务 ID 可能不同，未做兼容承诺
- 想跳过真实等待直接刷观看时长，或伪造宝箱 `taskAppTimer` 冷却上报 → 不提供伪造计时，遇到 `200032` 退避应停止
- 想**投币瓜分（`dividePrizePool/register`）、转盘抽奖（`drawChanceCount=0` 时扣币）、伪造走路步数（`walking/detail`）、自动收藏作品留痕（`photo/collect/add`）** → 涉及本金损失或账号副作用，本技能明确不做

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

6. **凭据绝不进仓库、绝不打印完整 token，严禁任何短信接口调用。** 数据目录里的 `login_tokens.json`、`login_cookies.json`、`login_device_profile.json` 只留本地，仓库只放 `assets/login_device_profile.example.json` 脱敏模板。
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

## 0. 前置准备（只需一次）

安装 Python 依赖（不需要 `cryptography`，因为没有 RSA 短信登录逻辑）：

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

# 7) 扩展原生任务（纯 Python 无需 Node）：推送签到分档领奖 + 浏览金币商城上报（已完成/无可领档自动跳过）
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
print(c.extra_native_tasks())          # 上面两项原生扩展任务合集（含前后 totalCoin 差值）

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
| 吃饭补贴查状态（`20008`） | `GET https://encourage.kuaishou.com/rest/wd/encourage/unionTask/dish/detail`（form GET，`__NS_sig4`） | `variables={"source": "dish"}`；读 `data.time`（服务端毫秒时间）、`data.items[].{stageIndex,status,awarded,startTime,endTime,amount}` |
| 吃饭补贴领取 | `POST https://encourage.kuaishou.com/rest/wd/encourage/unionTask/dish/report`（POST JSON `{}`，`__NS_sig4`） | 仅领 `status==1` 且 `not awarded` 且在时段内的餐次；成功 `result=1`、`data.amount`（如 `288`）、`data.title`（如 `恭喜获得早饭补贴`） |
| 睡觉/起床查状态与领奖（`20025`） | `GET .../rest/wd/encourage/unionTask/relax/detail`；`GET .../rest/wd/encourage/unionTask/reward`（均 form GET + `__NS_sig4`） | `status` 枚举 `1=SLEEP_TIME, 2=SLEEPING, 3=SLEEP, 4=WAKE_TIME, 5=WAKING, 6=WAKE`；仅 `status in (1,4)` 领奖，`taskId` 动态取 `data.taskId`，`stageIndex` 为 `1`（睡觉）或 `2`（起床）；`/rest/wd/encourage/unionTask/reward` 属于 `rewardUrlsNeedNormalize` 集合（非白名单 query 值需两次 URL decode 后再算 `makeString`，模块已内置） |

完整响应字段结构、卡片/节点状态常量与错误码表见 `references/api-reference.md`；签名公式、`pt` 三种请求差异、Unicorn SO 细节与最小化 APK 原理见 `references/signing-and-pitfalls.md`；扩展任务状态机、H5 `__NS_sig4` 完整管线（`De$1`/`SearchParams`/`Jose` VM）与 `sigForJsonBody` 细节见 `references/extra-tasks-and-sig4.md`。

## 3. 已知边界与排障

- **宝箱第 2 个起不会纯靠离线等待解锁**：实测第 1 个宝箱领完后，下一个宝箱 `remainSeconds=360` 放置半小时以上仍不减少，`info` 中 `enableAppTimerReport=true` 表明冷却由客户端 `/rest/n/encourage/unionTask/taskAppTimer/report` 计时上报推进。本技能如实返回 `remainSeconds` 并跳过，**不伪造计时上报**。
- **视频红包节点金额随进度推进**：节点 1（如 86 金币）领完后 `historyRedPacketCount` 增加，后续节点需继续观看攒进度到 `status == 2 (WAIT_AWARD)` 才能领；`claim_video_red_packets()` 每次领取前都重新拉取 `tasks` 计算 `rewardNodeIndex`，避免下标过期。
- **token 失效**：`basicInfo` 若返回 `result=10007`（或未登录提示），说明 `api_st` 过期或被他端顶掉，需要在本人设备侧重新登录后更新 `login_tokens.json`；本技能不执行登录或短信重登。
- **手动调试签名器时不要 `2>/dev/null` 一把梭**：会连 Python traceback 一起吞掉（遇到 Exit 1 空输出）。本脚本已通过 `_silence_native()` 只对签名计算区间做 fd 级静默，其余异常都会以脱敏 JSON 正常输出到 stdout。
- **吃饭补贴 / 睡觉起床的 `taskId` 与时段以服务端返回为准**：`dish` 按 `stageIndex` + `startTime/endTime` 动态判断（不要把某天的毫秒时间戳硬编码死），`relax` 的 `taskId` 从 `relax/detail` 动态读取（当前为 `20025`）。前端展示文案里的兜底时间（如“晚 22:00 睡觉，早 09:00 起床”）不一定等于服务端实际开关时间，一律以 `status` 为准。
- **明确不纳入自动化的任务及原因**：
  - **瓜分奖池 `dividePrizePool`**：当前 `stepRewardPanelView` 里程碑全部要求“投币 X 期”（`registerCoinAmount`），没有免费里程碑，整个跳过，绝不调 `register` 投币。
  - **转盘抽奖**：`drawChanceCount=0` 时抽奖会扣金币本金，严禁调用。
  - **走路赚钱 `walking`**：`walking/detail` 会携带 `reportCount/authorized/stepDataStatus/updateStepInfo` 上报步数，PC/NAS 无计步器，上报 0 步无收益且可能覆盖步数状态，故不纳入。
  - **收藏作品任务（如 `20040`）**：需要真实调用 `photo/collect/add` 收藏作品再上报，会在用户收藏夹留下痕迹，未获用户明确授权不执行。
  - **搜索任务（外层 `176` / 内层 `26521`）与广告任务（`17`、`20505` 等）**：未完成纯协议领奖闭环验证（广告依赖 `encData` 加密），默认不启用，避免盲发写请求触发风控。
