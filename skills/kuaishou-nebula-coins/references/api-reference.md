# 快手极速版任务中心接口参考（已实测）

适用版本：快手极速版 `14.11.40.12202`（`com.kuaishou.nebula`，`productName=NEBULA`，`kpn=NEBULA`）。
实测环境：纯 PC Python `requests` + 本地 `login_tokens.json`，手机端 App 未登录、未运行，所有请求未发短信、未操作手机 UI。

## 1. 两套路径前缀必须分清

| 前缀 | 适用范围 | 依据 |
|---|---|---|
| `/rest/nebula` | KRN（React Native）任务中心页面 `GrowthUGEPage` 的接口：`homepage/basicInfo`、`homepage/tasks`、`homepage/task/reward` | KRN bundle `GrowthUGEPage_resource.tex` 模块 `39743`：`H = hc ? "/rest/n" : "/rest/nebula"`，`hc` 与 `productName === "NEBULA"` 判断有关，极速版实测为 `/rest/nebula`；真机抓包任务中心 URL 也全是 `/rest/nebula/encourage/...` |
| `/rest/n/encourage/unionTask` | 原生 `unionTask` 接口：`startup`、`signIn/report`、`treasureBox/info`、`treasureBox/report`、`widget/reportWatchCompleteEvent` | 实测全部返回 `result=1` 且金币/进度到账；真机抓包同样出现 |

**严禁混用**：`/rest/nebula` 和 `/rest/n` 在 `unionTask` 部分接口上看似都能通（如 `treasureBox/info`），但 `homepage/basicInfo` 和 `homepage/task/reward` 在 `/rest/n` 下必返回 `result=10023, error_msg=""`。

### KRN 通用 Query 与 Header（`homepage/tasks` 和 `homepage/task/reward` 必带）

Query（参与 `pt` 签名）：

```text
kdsBundleId=GrowthUGEPage
kdsBundleVersionCode=3591
kdsComponentName=main
```

来源：原生 `KrnNetworkService` 在 `isAddCommonParameters=1` 且 `rootTag != 0` 时自动把这 3 个键放进 URL query（`getQueryParams()` 追加在后）。

Header：

```text
Referer: https://rn.kuaishou.com/
Content-Type: application/json        # POST JSON 时
```

`source` 参数：极速版底部「去赚钱」Tab 打开任务中心的真实值是 `bottom_guide_second`（真机抓包核实），本技能统一默认使用它。

## 2. 接口明细

### 2.1 查余额 `GET /rest/nebula/encourage/homepage/basicInfo`

- Query：`source=bottom_guide_second`（外加客户端自动拼的公共 query）
- 响应：`result == 1` 时读 `data.accountInfo`：
  - `totalCoin`：当前金币余额（字符串，如 `"6670"`）
  - `allCash`：已兑换现金余额（如 `"2.3"`）
  - `exchangeTips`：如 `"每日0点自动兑换成现金"`
  - `coinExchangeLevels`：各兑换档位配置，`exchangeCount` 会随 `totalCoin` 同步更新
- 注意：`data.exchangeInfo` 可能为 `null`；余额不在顶层 `data.totalCoin`。

### 2.2 查任务 `GET /rest/nebula/encourage/homepage/tasks`

- Query：`source` + 3 个 `kds*` 参数
- 响应 `data`（可能是 dict，也可能是 JSON 字符串，需兼容 `json.loads`）主要结构：
  - `dailyTaskView.unionMatrixDailyTasks` 等列表：含签到任务（常见 `taskId=20022`，标题类似 `签到7天...`，`taskStatus == "TASK_COMPLETED"` 表示今日已签）以及每项任务的 `eventTrackingLogInfo`（dict 或 JSON 字符串）
  - `cardTaskView.cardTasks`：大卡列表。每个元素结构为：
    ```json
    {
      "taskCardId": 1007,
      "taskCardShowDetail": {
        "taskId": 197,
        "rewardMode": 2,
        "historyRedPacketCount": 1,
        "progressArea": {
          "canReward": false,
          "buttonText": "去看视频",
          "buttonLinkUrl": "/rest/n/nebula/task/reward",
          "buttonLinkType": 3,
          "buttonJumpType": "native",
          "text": "已攒#27/173金币#，继续看视频可开启"
        },
        "redPacketNodes": [
          {"index": 1, "status": 3, "totalAmount": 86},
          {"index": 2, "status": 4, "progress": 0.15, "totalAmount": 173}
        ]
      }
    }
    ```
  - **大坑提醒**：`cardTasks[i]` 顶层**没有 `taskId`**，只有 `taskCardId`（`1007` = 常量 `WATCH_VIDEO`）；前端组件 props 传入的 `taskId` 实际是从 `taskCardShowDetail.taskId` 派生的（例如 `197`）。领奖 JSON body 里的 `taskId` 一定要传 `taskCardShowDetail.taskId`，不要传 `taskCardId`（`1007`）。
  - `buttonLinkUrl` 显示为 `/rest/n/nebula/task/reward` 并不代表领奖 POST 要发到那里；按钮点击时若 `canReward && taskId` 为真，前端直接调 `llrewdTaskById` 发 `POST /rest/nebula/encourage/homepage/task/reward`。

### 2.3 签到 `POST /rest/n/encourage/unionTask/signIn/report`（form）

Form 字段：

- `eventTrackingLogInfo`：签到任务的 `eventTrackingLogInfo` 序列化成紧凑 JSON 字符串（若为字符串原样传）。公共 form 参数由客户端追加。

响应：`result=1` 表示成功。奖励金额汇总在 `data.reportRewardResult.eventTrackingAwardInfo.awardInfo[*].amount`，同时实测 `totalCoin` 立即可查涨（单次实测 `21 → 6509`，+6488）。

### 2.4 宝箱 `treasureBox/info` 与 `treasureBox/report`

- 查信息：`GET /rest/n/encourage/unionTask/treasureBox/info`，query `source=bottom_guide_second`
  - `data.remainSeconds`：剩余冷却秒数（`0` 表示可开）
  - `data.rewardCount` / `data.title.rewardCount`：本轮宝箱可领金币数
  - `data.eventTrackingLogInfo`：开启上报要带的追踪参数
  - `data.enableAppTimerReport`：`true` 表示冷却依赖 App 计时上报（见 SKILL.md 边界说明）
- 领取：`POST /rest/n/encourage/unionTask/treasureBox/report`（form）
  - form：`layoutPage=NAVBAR_BUBBLE`、`eventTrackingLogInfo=<紧凑 JSON 字符串>`
  - 响应：`result=1`；领取到的金币数读 `data.title.rewardCount`（实测第 1 次 +75，`totalCoin` 6509 → 6584），下一轮开启参数（`appTimerReportInfo.reportInterval`、`stageCompleteAmount`、`reportToken`）也在 `data` 内返回。

### 2.5 看视频阶段 A：挂件启动与计时上报

1. 启动/拉取挂件状态：`POST /rest/n/encourage/unionTask/startup`（form）
   - `requestType=1`
   - `encourageStartupSource=widgetPrefetch`
   - `extraParams={"ignoreReclock":true,"startNewContext":true}`（紧凑 JSON）
   - 解析 `data`（注意可能是 JSON 字符串）→ `widgetInfo.widgetList` → 找 `widgetType == "WATCH_PHOTO"` 的元素：
     - `bizType`：`ENCOURAGE_UNION_WIDGET`
     - `watchTimer.metadata.processDuration`：单轮计时时长（实测 `10` 秒）
     - `watchTimer.metadata.status`：计时器状态（主循环在 `REPORTING` 状态周期触发 `onlyUpdateWatchTimerMetadata` 上报）
     - `watchTimer.metadata.reportEvent`：`{url, reportId, eventType}`（`url` 一般为 `/rest/n/encourage/unionTask/widget/reportWatchCompleteEvent`，`eventType` 一般为 `WATCH_PHOTO_REPORT`）

2. 等待真实时间 `processDuration + extra_wait`（建议 `extra_wait=2.0`，共约 12 秒）后，POST `reportEvent.url`（form-urlencoded）：
   - `widgetType=WATCH_PHOTO`
   - `bizType=ENCOURAGE_UNION_WIDGET`
   - `reportEventType=<reportEvent.eventType，默认 WATCH_PHOTO_REPORT>`
   - `reportId=<当前 reportEvent.reportId>`
   - `extraParams=`（**空字符串**！主计时循环 `requestUnionWidgetReport` 传的 `extraParams` 是 `null` 被序列化成 `""`）
   - `repeatRequest=false`

3. 响应解析（注意：**直接 OkHttp/HTTP 请求时顶层就有 `grantInfo` 和 `widget`，`data` 为 `null`**；只有在 KRN `TKNetwork` 封装层内部才把整段响应当字符串放进 `data`）：
   - `result == 1`
   - `grantInfo`：如 `{"amount":55,"type":1,"text":"+55","animationOffsetY":0}`（本轮实测也出过 `+56`）——它是本轮计时产出的发币/进度凭证，进入 WATCH_VIDEO 大卡红包池，**不会立刻增加 `totalCoin`**
   - `widget.watchTimer.metadata.reportEvent`：**轮换后的新 `reportEvent`**（下一轮上报必须改用这里的 `reportId`）
   - `widget.toast.metadata`：例如 `{"title":"可领86金币","subTitle":"快去任务中心领取吧","styleKey":"NORMAL"}`，提示可以去领红包了

### 2.6 看视频阶段 B：领取视频红包金币

`POST /rest/nebula/encourage/homepage/task/reward`

- Query（进 URL、进 `pt`）：`kdsBundleId=GrowthUGEPage&kdsBundleVersionCode=3591&kdsComponentName=main`
- Header：`Content-Type: application/json`、`Referer: https://rn.kuaishou.com/`
- JSON Body（前端 `llrewdTaskById` 组装规则 `{taskId, source, rewardSource:'redPacketCard', rewardClaimType, ...}`）：

一键领取（当 `progressArea.canReward == true`）：

```json
{"taskId": 197, "source": "bottom_guide_second", "rewardSource": "redPacketCard", "rewardClaimType": 1}
```

指定节点领取（当某个节点 `status == 2` 时）：

```json
{"taskId": 197, "source": "bottom_guide_second", "rewardSource": "redPacketCard", "rewardClaimType": 3, "rewardNodeIndex": 0}
```

`rewardNodeIndex` 计算（前端公式 `itemIndex - (historyRedPacketCount ?? 0) - 1`）：
`node_index = int(node['index']) - int(historyRedPacketCount) - 1`。

- 成功响应：`result=1`，奖励金额在 `data.popup.extParams.awardAmount`（或 `data.popup.popupDto.extParams.awardAmount`），例如 `"86"`（字符串），`awardUnit="金币"`；弹窗文案可能提示到账存在延迟，短轮询 `basicInfo` 的 `totalCoin` 可在数秒内确认精确 `+86` 入账，同时对应节点 `status` 变为 `3 (AWARDED)`。

## 3. 常量速查

来自 KRN 模块 `57819`、`84556` 与实测响应：

- 卡片类型：`WATCH_VIDEO = 1007`（对应大卡 `taskCardId`）
- 节点状态 `NODE_STATUS`：`NOT_AWARD=1`、`WAIT_AWARD=2`（可领取）、`AWARDED=3`（已领取）、`UNLOCKING=4`（解锁/攒进度中）
- 宝箱类型：`RED_BOX=1`、`GOLD_BOX=2`、`SURPRISE_BOX=3`、`NEW_GOLD_BOX=4`、`WATCH_VIDEO_BOX=5`
- 领取方式 `rewardClaimType`：`ONE_CLICK=1`、`NODE_SPECIFIED=3`
- 挂件类型：`WATCH_PHOTO`（字符串）；上报 `widgetType` 字段也传字符串 `WATCH_PHOTO`（注意：KRN widget 上报接口 form 里的 `widgetType` 是字符串枚举名，而另一个 `requestUnionWidgetReport` JS 封装层形参注释里出现的 `2` 是数值 widgetType 的旧封装，实测 `WATCH_PHOTO` 字符串在 `reportWatchCompleteEvent` 返回 `result=1`）

## 4. 错误码对照（本次实测遇到过）

| HTTP | `result` | `error_msg` / 现象 | 真实原因与处理 |
|---|---|---|---|
| 200 | `1` | 正常 | 成功，按响应字段路径解析 |
| 200 | `11` | `请检查下网络连接是否正常` | 请求格式/参数名不对（例如 `taskByIds` 的 method 或参数名未对齐前端实际调用），不是网络断了 |
| 200 | `40` | `服务器繁忙，请稍后再试。` | POST JSON 漏放 `common_form` 到 URL query（缺 `cs`/`client_key`）等公共参数问题；补齐后 `40` 消失 |
| 200 | `50` | `签名验证失败` | `sig`/`__NS_sig3`/`__NStokensig` 不匹配或缺失。已确认诱因：① Cookie 丢了空值键 `__NSWJ=`；② `pt` 拼错（用了 `parse_qsl` 丢空值、`unquote_plus` 把 `+` 变空格、把 JSON body 也算进 `pt`）；③ 签名器内部初始化失败导致 `__NS_sig3` 变成字符串 `None` |
| 200 | `10007` | 未登录相关提示，`taskToken`/`jumpLink` 为 `null` | 未携带有效 `kuaishou.api_st` 或 token 已过期 |
| 200 | `10023` | `""`（空字符串） | 极速版 KRN `homepage` 系列接口误用了 `/rest/n` 前缀（应使用 `/rest/nebula`）；与 `source`、`taskId` 类型、`kdsBundle*` query 无关 |
| 200 | `200032` | 退避响应（非业务成功） | 观看上报携带了非主循环的复杂 `extraParams`（如 `watchedFeedList`），或上报节奏/状态机不符；改回 `extraParams=''` 并真实等待 `processDuration` 后恢复 |
