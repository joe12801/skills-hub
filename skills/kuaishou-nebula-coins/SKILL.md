---
name: kuaishou-nebula-coins
description: "快手极速版（com.kuaishou.nebula，productName=NEBULA）纯 Python 任务中心领金币：本地 Unicorn 离线执行 libkwsgmain.so（__NS_sig3）、libksxgs.so（__NS_xfalcon）、libw.so（kas），复用本人已有登录 token（kuaishou.api_st + api_client_salt）完成签到领金币、宝箱领金币、看视频计时上报（WATCH_PHOTO reportWatchCompleteEvent）与领取看视频红包金币（homepage/task/reward），并自动核对 totalCoin 真实到账。SO 与最小化 APK 已随包携带，运行时不依赖手机、App 进程、ADB 或 Frida。当用户说「快手极速版签到」「快手领金币」「宝箱领金币」「看视频领金币」「纯 Python 快手极速版任务」「快手 task/reward 10023」「快手签名验证失败」「复用快手 token 做任务」时使用。不适用：需要发送短信验证码或重新登录账号（本技能不含任何短信/登录接口）；快手主站 com.smile.gifmaker（前缀与签名常量体系不同，未验证）；伪造宝箱冷却计时（taskAppTimer）或绕过滑块/人脸等强风控。"
display_name: 快手极速版签到/宝箱/看视频领金币（纯Python离线签名）
description_zh: "自带 Unicorn SO 离线签名与最小 APK，复用已有登录 token 纯 Python 完成快手极速版签到、宝箱、看视频计时上报与视频红包领取，实测金币逐笔到账；不含任何短信登录接口。"
description_en: "Self-contained offline Unicorn signers and minimal APK to run Kuaishou Nebula (Lite) sign-in, treasure box, watch-time reporting and video red-packet coin claims in pure Python with an existing login token; no SMS or login APIs."
metadata:
  version: 1.0.0
  tags:
    - kuaishou
    - nebula
    - unicorn
    - offline-sign
    - coins
agent_created: true
---

# 快手极速版签到 / 宝箱 / 看视频领金币（纯 Python 离线签名）

一句话：**自带 SO 与最小化 APK，在 PC 本地离线算出全部快手签名，复用本人已有的登录 token 调任务中心接口完成「签到 → 宝箱 → 看视频上报 → 领视频红包」，并用前后 `totalCoin` 差值核实金币真正到账。**

本技能全部能力均在快手极速版 **14.11.40.12202（arm64）** 真机签名样本（83 条 `sign_f` 逐字节对拍）与真实写接口上验证通过。一轮完整实测金币流水：`totalCoin` **21 → 6509（签到 +6488）→ 6584（宝箱 +75）→ 6670（视频红包第 1 节点 +86）**。后续又独立实测看视频计时上报返回 `grantInfo +55` 正常入账进度。

## 何时使用

- 已有快手极速版已登录凭证（`kuaishou.api_st` 与 `kuaishou.api_client_salt`）和设备公共参数（`login_device_profile.json`），想在 PC 纯 Python 执行签到、开宝箱、看视频上报领金币
- 已经抓包或已写好快手请求，但遇到 `result=10023`、`result=50 签名验证失败`、`result=40 服务器繁忙`，需要对照已验证的前缀与 `pt` 签名规则排障
- 需要不连手机、不开 App、不挂 Frida 的离线签名能力（`__NS_sig3` / `__NS_xfalcon` / `kas` / `__NStokensig`）

不适用：

- 需要**短信验证码登录 / 重新登录拿 token** → 本技能刻意不包含 `login_client.py` 与任何 `send`/`verify` 接口，请先用已授权方式在本人设备/环境中取得 token 后再来复用
- 快手主站（`com.smile.gifmaker`）或极速版以外的 `kpn` 体系 → 接口前缀（`H`）与任务 ID 可能不同，未做兼容承诺
- 想跳过真实等待直接刷观看时长，或伪造宝箱 `taskAppTimer` 冷却上报 → 不提供伪造计时，遇到 `200032` 退避应停止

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

## 0. 前置准备（只需一次）

安装 Python 依赖（不需要 `cryptography`，因为没有 RSA 短信登录逻辑）：

```bash
python -m pip install requests unicorn pyelftools
```

签名所需的 SO 与最小化 APK **已全部随 Skill 自带**（`scripts/sos/` 下共约 3.3MB，来自极速版 `14.11.40.12202` arm64），**无需准备 112MB 的 `nebula_base.apk`，也无需从手机提取 SO**。如需覆盖路径可设 `KS_SO_DIR` / `KS_APK_PATH`。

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
```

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

完整响应字段结构、卡片/节点状态常量与错误码表见 `references/api-reference.md`；签名公式、`pt` 三种请求差异、Unicorn SO 细节与最小化 APK 原理见 `references/signing-and-pitfalls.md`。

## 3. 已知边界与排障

- **宝箱第 2 个起不会纯靠离线等待解锁**：实测第 1 个宝箱领完后，下一个宝箱 `remainSeconds=360` 放置半小时以上仍不减少，`info` 中 `enableAppTimerReport=true` 表明冷却由客户端 `/rest/n/encourage/unionTask/taskAppTimer/report` 计时上报推进。本技能如实返回 `remainSeconds` 并跳过，**不伪造计时上报**。
- **视频红包节点金额随进度推进**：节点 1（如 86 金币）领完后 `historyRedPacketCount` 增加，后续节点需继续观看攒进度到 `status == 2 (WAIT_AWARD)` 才能领；`claim_video_red_packets()` 每次领取前都重新拉取 `tasks` 计算 `rewardNodeIndex`，避免下标过期。
- **token 失效**：`basicInfo` 若返回 `result=10007`（或未登录提示），说明 `api_st` 过期或被他端顶掉，需要在本人设备侧重新登录后更新 `login_tokens.json`；本技能不执行登录或短信重登。
- **手动调试签名器时不要 `2>/dev/null` 一把梭**：会连 Python traceback 一起吞掉（遇到 Exit 1 空输出）。本脚本已通过 `_silence_native()` 只对签名计算区间做 fd 级静默，其余异常都会以脱敏 JSON 正常输出到 stdout。
