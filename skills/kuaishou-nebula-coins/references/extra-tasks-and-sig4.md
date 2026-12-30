# 扩展任务与 H5 `__NS_sig4` / `sigForJsonBody` 参考（v1.1）

本文记录 `kuaishou-nebula-coins` v1.1 新增的扩展任务状态机、原生 JSON body 签名（`sigForJsonBody`）与 H5 `__NS_sig4` 完整离线签名管线。所有结论均在快手极速版 `14.11.40.12202` 前端 bundle（`nebula_main.js`、`encrypt-1c222e82.js`）源码核对与真实接口实测到账验证。

## 1. 三套 H5 / 原生签名体系不要混淆

| 签名 | 出现位置 | 计算来源 | 输出形态 | 本技能实现 |
|---|---|---|---|---|
| 原生 `sig` / `sig3` / `__NS_xfalcon` / `kas` | App 原生 `/rest/n/...`、`/rest/nebula/...` | Unicorn 离线执行 `libkwsgmain.so` / `libksxgs.so` / `libw.so` | hex 摘要 / token | `ks_coins.py`（`kwsg_offline.py` 等） |
| `sigForJsonBody`（POST JSON 进 `pt`） | `/rest/n/ug/encourage/task/report` 及 KRN `krnReportUrl` 上报 | 原生 `sig` 算法 + `pt` 末尾拼紧凑 JSON body，`atlas_sign` 算 `sig3`、`xfalcon` 算 `__NS_xfalcon` | 拼入 URL query：`sig`、`__NS_sig3`、`__NS_xfalcon` 等 | `ks_coins.py` 的 `api(..., json_body=..., sign_json_body=True, extra_headers={'KdsNsr': 'true'})` |
| H5 `__NS_sig3` | 部分早期 H5 接口 | `encrypt-1c222e82.js` 内的 `Jose` VM | **50 位 hex** | 本技能未用于领奖主链路 |
| H5 `__NS_sig4` | `encourage.kuaishou.com` 的 `/rest/wd/...`、`/rest/ug-regular/...` | **`nebula_main.js` 内嵌的 `Jose` VM**（`getSig4` 调用的 `const en = Jose`） | **`HUDR_...$HE_...`（约 299 字符）** | `jose_sig4_real.cjs` + `jose_worker.cjs` + `h5_sig4_client.py` |

### 1.1 `Jose` VM 提取与离线运行要点

- 正确来源：`nebula_main.js` 中从 `Jose = function(e){...}([...])` 到 `,recordLoadEndTime=` 之间的 IIFE（`const en = Jose` 供 `getSig4` 调用）。`jose_sig4_real.cjs` 已完整提取并随 Skill 携带，无需再去下载 bundle。
- Node 纯离线运行前提：
  1. 必须设置 `global.window = global`（VM 内部 `u.prototype.call` 会写 `window.SECS` 反调试堆栈字段）。
  2. 必须提供最小 DOM mock：`window` 为对象时 `u` 构造函数会实例化 `KsGuard`（模块 `n(14)`），调用 `window.document.addEventListener`；`jose_sig4_real.cjs` 顶部已 mock `document.addEventListener/removeEventListener/createElement/getElementsByTagName/getElementById/body`、`navigator` 与 `localStorage`。
  3. 调用方式：`Jose.call('$encode', [signInput, {suc: ..., err: ...}])`，同步返回 `HUDR_...$HE_...` 字符串。
  4. 常驻 worker：`jose_worker.cjs` 第一参数 `process.argv[2]` 为 `jose_sig4_real.cjs` 路径（`argv[1]` 是 worker 自身，写错会 `require` 自身导致导出 `{}`）。父进程通过 stdin 逐行写 `JSON.stringify(text)`，stdout 逐行读 `{"ok": "<sig4>"}` 或 `{"err": "..."}`。

## 2. `__NS_sig4` 请求管线（精确复刻 `nebula_main.js`）

前端全局 `fetch` 被包装两层：内层先加 `ut()` 风控 header（`kww`），外层 `patchFetchForSig4` 对所有未带 `__NS_sig4` 的请求追加 `__NS_sig4=<signResult>&sigCatVer=1`（**直接字符串拼接，不 URL encode `signResult`**）。

### 2.1 序列化（`G$3` 默认配置 + `De$1`）

- 默认配置：`method: "GET"`、`headers: {"content-type": "application/json"}`、`requestType` 在 `getRequestInfo` 中**不返回**，因此 `getRequestString` 里 `requestType` **恒为 `"json"`**。
- `application/json`：
  - `POST`：body = `JSON.stringify(variables)`（紧凑分隔符 `(',', ':')`）。
  - `GET`：**直接丢弃 `variables`**（不拼 URL、无 body）。所以 GET 接口若要带业务参数（如 `taskId`、`stageIndex`、`source`），必须传 `content_type="application/x-www-form-urlencoded"`。
- `application/x-www-form-urlencoded`：
  - 用 `oe$2` 编码：`k=encodeURIComponent(ne$2(v))` 以 `&` 连接（数组值展开为多个同名 `k=v`；`ne$2` 对 bool 转 `'true'/'false'`、null/非原始类型转 `''`）。
  - `GET`：编码串拼入 URL query，无 body；`POST`：编码串作为 body 字符串，header `Content-Type: application/x-www-form-urlencoded;charset=UTF-8`。
- **非 GET 待签串** = `makeString(i) + body原始字符串`（即使 `content-type` 是 form，也是直接拼接 body 字符串，**不是**把 form 字段并入 `i` 的 map）。GET 待签串 = `makeString(i)`。

### 2.2 待签 map `i` 的构造与 `makeString`

```
i = { sigCatVer: 1, ...getCookie(), ...getUrlSearchParams(url) }
```

1. **`getCookie()`**：解析 `document.cookie`（**不做 URL decode**），只保留 `cookieWhiteList` 中且值非空的键：
   `kpn, kpf, userId, did, c, appver, language, mod, did_tag, egid, oDid, androidApiLevel, newOc, browseType, socName, ftt, abi, userRecoBit, device_abi, grant_browse_type, iuid, rdid`。
   - 服务端同样从 HTTP `Cookie` 头解析并过滤同一白名单重算 `i`。
   - **空格坑（核心排障）**：`mod` 常见值如 `Xiaomi(MI 9 Transparent Edition)` 含原始空格。放进 HTTP `Cookie` 头后，服务端 Cookie 解析器会丢弃或截断它，而本地 `getCookie` mock 若保留了完整值，两边 `makeString` 输入就不一致 → `result=50`。
   - **本模块对策**：`wl_cookies` 只收录值匹配 `^[A-Za-z0-9._~-]+$` 的白名单键值；构造 `Cookie` 头时先放认证 Cookie（`kuaishou.api_st`、`kuaishou.h5_st` 等），再用 `wl_cookies` 覆盖同名键，确保 `signInput` 与 HTTP `Cookie` 头中白名单项逐字一致。
2. **`getUrlSearchParams(url)`（`SearchParams`）**：取 URL `?` 后的 query **原始子串（未 decode）**，按 `&`、第一个 `=` 切分，对 key 与 value 分别执行 `encodeURIComponent(raw).replace(/%20/g, "+")` 后放入 `i`（会覆盖同名的 cookie 键）。
3. **`makeString(map)`**：
   - **过滤掉所有以 `__NS` 开头的 key**（所以 `__NS_sig4` 本身不会进 `signInput`）。
   - **不会过滤 `sig`**！因此拼 URL 时绝不能把原生 `sig` 放进 query，否则 `sig=...` 会被算进 `__NS_sig4` 的 `signInput`，而服务端 H5 验签逻辑若不认原生 `sig` 即报 `result=50`。
   - 按 key 字典序排序，拼 `k=v`（值不额外 encode）后 `join("")`（无分隔符）。
4. **特例 `rewardUrlsNeedNormalize`**：`/rest/wd/encourage/unionTask/reward` 在该集合中。计算 `signInput` 前，对 `i` 中**非 Cookie 白名单、非 `sigCatVer`** 的 query 值执行两次 `decodeURIComponent`（`urllib.parse.unquote(urllib.parse.unquote(v))`）归一化。注意：URL 上实际发送的 query 仍是原始编码值，只有 `signInput` 用归一化后的值。`h5_sig4_client.py` 已内置该逻辑。

## 3. 原生 `sigForJsonBody`（POST JSON body 进 `pt`）

普通原生 POST JSON 接口（如 `/rest/nebula/encourage/homepage/task/reward`）的 `pt` 只由排序后的 URL query 组成，JSON body 不进 `pt`。而 `/rest/n/ug/encourage/task/report` 与 KRN 动态下发 `krnReportUrl` 使用 `sigForJsonBody`：

1. URL query = `query_raw`（URL decode 后）+ `common_form`（除 `passport_account_image`）+ `biz query`（通常为空，为空时不拼 `kds_query`）。空值键保留。
2. `body_str = json.dumps(json_body, ensure_ascii=False, separators=(',', ':'))`（**发送的 body 字节与参与签名的字符串必须是同一份 `body_str`**）。
3. `pt = ''.join(f'{k}={clean[k]}' for k in sorted(clean)) + body_str`（`clean` 过滤 `__NS` 前缀、`sig`、`sig2`）。
4. `sig = MD5(pt + "772867c19925")`；`sig3 = atlas_sign(path + sig)`；`xfalcon = xfalcon_sign(path + pt)`，与 `sig`、`__NS_sig3`、`__NS_xfalcon` 等一起放进 URL query（具体参数名沿用 `ks_coins.py` 原生签名输出）。
5. 请求头：`Content-Type: application/json`、`KdsNsr: true`。
6. `ks_coins.py` 中通过 `sign_json_body=False` 默认关闭，不影响存量接口。

## 4. 各扩展任务状态机与实测参数

### 4.1 吃饭补贴 `dish`（外层任务 `20008`）

- Host：`https://encourage.kuaishou.com`，认证 Cookie `kuaishou.h5_st` / `kuaishou.api_st` + 白名单 Cookie。
- 详情：`GET /rest/wd/encourage/unionTask/dish/detail`，form GET，`variables={"source": "dish"}`，`__NS_sig4`。
- 每天 4 餐（北京时间，由 `data.items[].startTime/endTime` 毫秒时间戳确认，运行时务必用 `startTime/endTime` 与 `data.time` 比较而非写死小时）：
  | `stageIndex` | 餐次 | 时段（北京时间） | 免费金额 |
  |---|---|---|---|
  | 0 | 早饭 | 05:00–09:00 | 288 金币 |
  | 1 | 午饭 | 11:00–14:00 | 188 金币 |
  | 2 | 晚饭 | 17:00–20:00 | 188 金币 |
  | 3 | 夜宵 | 21:00–00:00 | 288 金币 |
  合计 **952 金币/天**（纯免费领取，无本金消耗）。
- 可领判定：`item.status == 1`（REACHED）且 `not item.awarded` 且 `startTime <= data.time <= endTime`。
- 领取：`POST /rest/wd/encourage/unionTask/dish/report`，`application/json` body `{}`（`__NS_sig4` 待签串 = `makeString(i) + "{}"`）。
- 实测响应：`result=1`，`data={"amount": 288, "title": "恭喜获得早饭补贴", ...}`，`totalCoin` 精确 `+288`。多个可领餐次之间强制 `sleep(2.5)`。

### 4.2 睡觉 / 起床赚金币 `relax`（任务 `20025`，`taskId` 动态取）

- `relax/detail`：`GET /rest/wd/encourage/unionTask/relax/detail`，form GET，`variables={}`，`__NS_sig4`。
- 返回 `data.taskId`（当前 `20025`）、`data.status`、`data.title`、`data.subTitles`。
- `status` 枚举（前端 `Ut`）：
  - `1 = SLEEP_TIME`（可睡觉打卡领奖，对应 `jt.SLEEP = 1`）
  - `2 = SLEEPING`（睡眠中，不可重复领）
  - `3 = SLEEP`（已睡）
  - `4 = WAKE_TIME`（可起床打卡领奖，对应 `jt.WAKE = 2`）
  - `5 = WAKING`（起床领奖后过渡态）
  - `6 = WAKE`（已完成）
- 时段文案：前端按钮提示「早上 05:00后可起床打卡」「晚20:00后可睡觉打卡」（另一段「晚22:00睡觉，早09:00起床」为兜底展示文案，不作判断依据）。**以服务端下发的 `status` 是否等于 `1` 或 `4` 为准**，最稳妥。
- 领奖（前端 `changeStatus -> atRewardStage`）：`GET /rest/wd/encourage/unionTask/reward`，form GET，`variables={"taskId": data["taskId"], "stageIndex": 1 if status == 1 else 2}`，`__NS_sig4`（自动走 `rewardUrlsNeedNormalize` 归一化）。
- 实测：`status=4` 时领 `stageIndex=2` 返回 `result=1`、`data={"1": 188, ...}`，`totalCoin` `+188`（`13348 → 13536`），随后状态变为 `status=5 (WAKING)`，再次执行自动跳过。
- **严禁调用 `relax/behavior`**：`{type: 1}` 属于行为事件上报，不是纯领奖接口。

### 4.3 推送签到 `60279`（`pushSignIn`）

- 来源：`GET /rest/nebula/encourage/homepage/tasks` 返回的任务树中匹配 `taskId == 60279` 或 `extParams.taskMaterialType == "pushSignIn"` 的任务项（`_find_tasks_matching` 递归查找并按对象 id 去重）。
- `extParams` 可能是 JSON 字符串或 dict（`_parse_ext_params` 兼容）。`extParams.stagePrize`（list 或 JSON 字符串）每项含 `status`：
  - `2` = 当前可领取；`3` = 该档已领；`4` = 明天可领；`5` = 未开启。
- 仅当存在 `status == 2` 的项时，调用一次 `GET /rest/nebula/encourage/unionTask/pushSignIn/report`（原生 form GET 签名）。
- query 参数：`extParams` 中去掉 `stagePrize` 以及所有嵌套 dict/list 值后的扁平键值，默认保证 `pageRef=999`、`taskMaterialType=pushSignIn`（若 `extParams` 已带则以它为准），**不带 `taskId`**。
- 实测第 1 档到账 `+5776` 金币（金额由活动配置动态决定，不硬编码）。未领时 `stageStatuses` 形如 `[3, 4, 5, 5, 5, 5, 5]`，次日再跑自动领第 2 档。

### 4.4 浏览金币商城 `61542`（`mallBrowse`）

- 匹配条件：`taskId == 61542` 或（`title` 含 `金币商城` 且 `extParams.ztReportParams` 为 dict）。
- 外层状态字段是 `taskStatus`（字符串）：`"COMPLETING_TASK"` / `"TASK_COMPLETED"`。
- `taskStatus == "TASK_COMPLETED"` 时直接跳过（返回 `reason="task_already_completed"`），防重刷。
- 未完成时：从 `extParams.ztReportParams` 动态读取 `krnReportUrl`（取其纯 path 部分，去掉 host/query）、`taskId`（内层任务 id，如 `549503`）、`subBizId`、`reportCount`（默认 1）。
- 请求：`POST <krnReportUrl_path>`（若 `krnReportUrl` 为空兜底 `/rest/n/ug/encourage/task/report`），`json_body = {"taskId": zp["taskId"], "subBizId": zp.get("subBizId", 0), "reportCount": zp.get("reportCount", 1) or 1}`，`sign_json_body=True`，header `KdsNsr: true`。上报前后各 `sleep(2.0)` 秒并对比 `totalCoin`。
- 实测完成后 `taskStatus` 变为 `TASK_COMPLETED`，金币 `+30`，再次执行幂等跳过。

## 5. 错误码与容错约定

- `_NON_FATAL_BIZ_RESULTS = {10001, 10003, 103511, 130004, 102001, 102000, 100422, 100424}`：活动未开放 / 已结束 / 区域未开放 / 当前不可领等业务码。遇到这些码视为正常跳过（`ok=True` 或单项不置失败），避免活动下线后定时任务天天报错。
- `result == 50`：`签名验证失败` / 参数校验链路异常，属于签名实现或 Cookie/query 不一致故障，令 `ok=False` 以便调用方发现，**不要连续重试**。
- `result == 10007`：登录态失效（`api_st` / `h5_st` 过期或被顶号），需在本人已登录环境重新获取并更新凭证文件，本技能绝不自动发短信重登。
- Node 子进程回收：`run_h5_extra` 在 `finally` 中调用 `h5.close()` 终止 `node` worker；`JoseRunner` 启动后 `sleep(0.15)` 检测子进程是否提前退出（若提前退出抛出带 stderr 的异常），防止管道死等。

### 4.5 连续打卡每日签到（`huge-sign-in`，外层 `60324`「前3天打卡得金币」/ `20243`「连续打卡 白拿好礼」）

由 `h5_extra_tasks.run_huge_sign_in(nc, h5)` 实现，已并入 `run_h5_extra()`，因此 `h5-extra`、`extra`、`daily` 均会自动执行（幂等，已签仅 1 次只读 `home` 即跳过）。

1. `GET /rest/ug-regular/hugeSignIn/home`（form GET，`__NS_sig4`），`variables` 必须含：
   `{"keplerVersion": 1, "source": "extragift", "sourceToken": "", "bizToken": "", "taskToken": "", "productId": "", "timeStamp": "", "deliverOrderId": "", "eventTrackingTaskId": ""}`（缺 `keplerVersion` 报 `150010`）。
2. 只读判断：
   - `data.needSelectProduct == True` → 直接跳过（`need_select_product_skip_auto_bind`），绝不自动选品/绑定新周期奖品。
   - `data.stage.todaySigned == True` → 直接跳过（`already_signed_today`）。
3. 若 `data.autoSignIn == True` 且 `!autoSignInDone`：`POST /rest/ug-regular/hugeSignIn/autoSignIn`（`__NS_sig4`，JSON body `{}`）。
4. 常规分支：
   - `POST /rest/ug-regular/hugeSignIn/task/list`（`__NS_sig4`，JSON body `{"source":"extragift","serverTimestamp":<home的serverTimestamp>,"imei":"","oaid":"","idfa":"","selfReportParam":"{}"}`；漏 `serverTimestamp` 报 `150002 时间校验失败`）。
   - 从返回 `data.groupId`（整数，当前 `8788`）与 `data.tasks` 中筛出未完成、`jumpType=="report"` 且（`taskId==519799` 或标题含「签到/打卡」）的唯一任务。
   - 组包（键序固定，紧凑分隔符）：`{"reportCount":1,"groupId":<groupId>,"taskId":<taskId>}`，`body_str = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))`。
   - 签名与请求（完全对齐官方 `HomePage` `Gt.REPORT` 执行器与 `taskModel` `pt().reportTask`）：
     - `sig3 = h5.runner.sign(body_str)`（直接对 body 字符串调 Jose `$encode`，不拼 Cookie/query，不拼 `__NS_sig4`）。
     - URL：`https://encourage.kuaishou.com/rest/wd/ug/encourage/task/report?__NS_sig3=<sig3>`（原样拼接，不追加 `sigCatVer`/`__NS_sig4`）。
     - 头：`Content-type: application/json`（另带常规 `User-Agent`/`Origin`/`Referer`/`Cookie`）。
     - 发唯一 1 次 POST，非 `result==1` 立即停手不换参重试。
   - 实测返回 `{"result":1,"data":{"completedTimesChanged":true,"taskId":519799,...}}`，`totalCoin` `14307 → 14395`（+88），`home.stage.todaySigned` 变 `true`，`stageRewards["1"].amount` 变 `88`（第 2/3 天 `availableAmount` 分别为 `288`/`888`），外层 `60324`/`20243` 自动变为今日已完成。
   - 前端 `window.fetch` 拦截器只注入 `kww` 头（来自 `kwfv1`/`kwpsec`），不追加 `__NS_sig4`；axios 拦截器检测到 query 已含 `__NS_sig3` 时直接放行（`if (i["__NS_sig3"]) return e`），所以 `__NS_sig3` 单独存在即为完整签名。

**永久禁止调用**：`/rest/ug-regular/hugeSignIn/` 下的 `reward`、`selectProduct`、`resume`、`resume/assist`、`restore`、`abandon`、`pay/cancel`、`fastChannel/pay`、`fastChannel/cancelPay`、`immediateReward`、`bookProduct`、`turntable/draw`、`turntable/reward`。


## 6. v1.3.0 新增原生上报四大通道契约与实测记录（2026-12-30 全链路验证）

本节全部结论均在本人真实已登录账号（`14.11.40.12202`）上用独立客户端实测到账，并通过离线 Mock 状态机测试与本地实跑幂等验证。
当日实测累计：`totalCoin` **14395 → 24090（+9695 金币，与逐项金额之和分毫不差）**。

### 6.0 通用提取规则与踩坑

1. **挂件参数 `widgetParams` 的三个可能位置**（`_get_widget_params` 按序查找）：
   - `jumpLink` URL query 中的 `widgetParams`（base64 JSON；用 `base64.urlsafe_b64decode(s + '='*(-len(s)%4))` 解码以同时兼容标准与 urlsafe 字母表）。
   - `extParams.widgetParams`（可能是 dict、JSON 字符串或 base64 JSON 字符串；`extParams` 本身也可能是 JSON 字符串，用 `_parse_ext_params` 解析）。
   - `extParams.bridgeParams.widgetParam`（base64 JSON，`60221` 看直播 90 秒就在此处，外层 `jumpLink="live.liveWatchTask"`、`jumpType="jsbridge"`）。
2. **完成即清空**：任务一旦外层 `taskStatus == "TASK_COMPLETED"`，服务端在后续 `homepage/tasks` 里会把该项的 `jumpLink` 置为空串、不返回 `widgetParams`。因此**必须先判断外层 `taskStatus` 再解参数**，解不到参数不能当成「需要重试」的理由。
3. **内层 Kepler `taskId`**（`_get_inner_kepler_task_id`）：优先取 `jumpLink` query 的 `taskId`（例如盲盒 `61525` 外层 taskId 是 61525，`jumpLink` 里 `taskId=554435`），兜底取 `widgetParams.taskId`。**禁止硬编码死内层 ID**（服务端可能换任务配置），取不到就跳过并返回 `reason='inner_task_id_not_found'`。
4. **token 三分天下，绝不混用**：
   - `taskCenter/task/report` → `widgetParams.taskToken`（外层 URL query 另有一个 `taskToken`，实测两者不同，取错无效）。
   - `unionTask/report`（纯回执） → `widgetParams.taskIdentityToken`（与 `wp.taskToken` 不是同一个值，实测传错不发奖）。
   - `ug/encourage/task/widget/report`（带 `reportKey`） → `widgetParams.taskToken` + `widgetParams.reportKey`。

### 6.1 通道 A：直播多阶段挂件上报 `live_stage_report`（`61199` / `61244`）

- 接口：`POST <wp.uri>`（默认 `/rest/n/ug/encourage/task/widget/report`，强制校验路径以 `/rest/` 开头，防 SSRF）。
- form（`application/x-www-form-urlencoded`，原生签名）：
  `reportKey=wp.reportKey`、`taskToken=wp.taskToken`、`eventValue=int(wp.targetProgress)`。
- 逆向依据：`Llb1/b;->d(Z)`（`lb1_b.txt`）：`instance-of Lkb1/a`（`BrowseBehindPageTask`）且 `mReportKey` 非空时走 `Lbb1/c;->c(uri, reportKey, taskToken, eventValue)`（Retrofit `@FormUrlEncoded`，3 个 `@Field`）。`enableReportNewApi=true` 时客户端才走 `/rest/n/zt/task/widget/report`（以服务端下发的 `wp.uri` 为准）。
- **核心语义（大坑）**：
  - `eventValue` 传当前阶段的**累计目标秒数 `targetProgress`**（`900 → 1800 → 2700 → 3600`），**不是差值**。
  - 阶段 1/2/3 达成时响应为 `{"result":1, "errorCode":1, "taskCompleted":false, "nextStageWidgetParam":{...}}` —— **`taskCompleted` 是整个大任务是否全部完成，不是本阶段是否完成！** 本阶段奖励直接进 `totalCoin`（实测每阶段先涨 528），同时重拉 `get_tasks_data()` 会发现外层 `jumpLink` 内的 `widgetParams` 已自动更新为**下一阶段的 `reportKey` 和 `targetProgress`**。
  - 最后一阶段（第 4 阶段，目标 3600）返回 `taskCompleted:true`、无 `nextStageWidgetParam`，外层 `taskStatus` 变 `TASK_COMPLETED`，`description` 变为 `今日已赚2292金币，明天继续！`（另一任务 `description` 不变，以 `taskStatus` 为准）。
- 客户端循环安全约束（`live_stage_report(outer_task_id, max_stages=5)`）：
  1. 每轮先实时 `get_tasks_data()` 查该外层任务；找不到或 `TASK_COMPLETED` 则 break（首轮即完成则返回 `skipped=True, reason='task_already_completed'`）。
  2. `prev_rk == rk and prev_target == target` 立即 break（防同参重复）。
  3. 发 1 次 POST 后 `sleep(4.5)` 再查余额和任务；`stage_delta` 累加核算。
  4. 只有 `result==1` **且**（`wp_after.reportKey != rk` 或 `wp_after.targetProgress > target` 或 `t_after.taskStatus == 'TASK_COMPLETED'`）才进入下一轮；否则立即 break（`stopped_reason='stage_not_advanced_stop'` 或 `'report_result_not_1'`），绝不换参重试。
- 实测明细（两任务一致，合计 4584 金币）：
  - 第 1 阶段（900）：+528；第 2 阶段（1800）：+528；第 3 阶段（2700）：+528；第 4 阶段（3600）：+708。单任务合计 **2292 金币**。

### 6.2 通道 B：单次挂件 form 上报 `taskcenter_once_report`（`60546` / `252` / `60221`）

- 接口：`POST /rest/n/taskCenter/task/report`（form）。
- form 字段：
  - `bizId`：`str(wp.get('bizId', 200000000))`（实测 `"200000000"`）。
  - `taskToken`：`wp['taskToken']`（注意不是 `taskIdentityToken`，也不是 URL 外层 token）。
  - `eventId`：`wp['typeId']`（`60546`=`watch_photo_duration`，`252`=`browse_page`，`60221`=`watch_live_duration`）。
  - `eventValue`：`int(wp.get('checkValue') or wp.get('targetProgress') or 默认值)`（`60546`=10，`252`=300，`60221`=90；`252` 的 `typeIdKey="watch_native_new"`，官方前端单次浏览页 tick 值就是 `checkValue=300`）。
  - `reportId`：`str(int(time.time() * 1000))`（毫秒时间戳）。
- 响应与外层状态不一致现象（实测）：
  - 成功返回 `{"result":1, "taskCompleted":true, "prizeInfos":[{"name":"...","count":45}]}`，余额立即增加。
  - 但外层任务列表里：`60546` 显示 `taskStatus=TASK_COMPLETED` 而 `displayText` 可能残留「去领取」；`60221` 则 `taskStatus` 仍为 `COMPLETING_TASK`、`displayText` 仍为「去完成」。
  - **因此幂等必须双保险**：外层 `taskStatus == 'TASK_COMPLETED'` 跳过 **且** 当日状态文件 `daily_extra_state.json` 中 `taskcenter_<tid>.attempts >= 1` 也跳过（每个任务每天最多 1 次，失败同样记 `attempts=1` 不换参重试）。
- 实测金额：`60546` +45，`252` +70，`60221` +40（均为单次调用 `result=1` 一次到账）。
- 逆向背景（原生分支选择）：`Llb1/b;->d(Z)` 中 `Lkb1/a` 若 `mReportKey` 为空且 `enableReportNewApi=false`，走 `Lbb1/c;->b`（`POST /rest/n/taskCenter/task/report`，`@Field` 含 `bizId, taskToken, eventId, eventValue, reportId`）。客户端 `BrowseBehindPageTask` 每 `checkValue` 秒累计 `mCurrentProgress += checkValue` 后触发一次上报。

### 6.3 通道 C：Kepler 内层单次直报 `kepler_inner_report`（`60587` / `61504` / `61525`）

- 接口：`POST /rest/n/ug/encourage/task/report`（纯 path），`json_body={'taskId': int(inner_tid), 'reportCount': 1}`，`sign_json_body=True`，`extra_headers={'KdsNsr': 'true'}`。
- **关键细节**：body 里**不要带 `subBizId`**（快影、萌宠 PK、盲盒实测不带 `subBizId` 全部 `result=1`）。
  - 反例（已实测踩坑）：`210` 淘宝 / `211` 菜鸟 / `212` 美团按 `extParams` 里的 `subBizId=3180` 上报，全部返回 `result=600025 上报任务非开普勒任务` —— 那些是第三方合作方回调任务，不是 Kepler 任务。
- 频控与盲盒两阶段特点：
  - `60587` 快影（内层实测 `517305`）：单次上报 `result=1, completedTimesChanged=true`，**+270** 金币，外层 `TASK_COMPLETED`。每天最多 1 次。
  - `61504` 萌宠 PK（内层实测 `552094`）：单次上报 `result=1, completedTimesChanged=true`，**+30** 金币，外层 `TASK_COMPLETED`。每天最多 1 次。
  - `61525` 拆盲盒（内层实测 `554435`）：需要推进 2 次（标题 `拆盲盒必得金币(0/2)` → `(1/2)` → `(2/2)`）：
    - 第 1 次上报返回 `result=1` 但 **`completedTimesChanged=false`**、`deltaCoin=0`，外层标题却已从 `(0/2)` 变成 `(1/2)`！所以判断依据必须结合**外层标题 `(x/2)` 或 taskStatus**，不能只看 `completedTimesChanged`。
    - 第 2 次上报返回 `completedTimesChanged=true`，**+80** 金币，标题变 `(2/2)`、`taskStatus=TASK_COMPLETED`。
    - 封装频控：**每次运行最多发 1 次**（不在单次调用里 for 循环连发），每天最多 `attempts=2`（靠 NAS 每天 4 趟 cron 自然推进第 2 次）。全程**不调用 `demeter.kuaishou.com` 盲盒页面接口、不拉好友**，零裂变行为。
  - 状态文件键名 `kepler_<tid>`，同时记录 `attempts`、`result`、`deltaCoin` 与标题进度核对。

### 6.4 通道 D：纯回执上报 `union_receipt_report`（`20040` 收藏回执 / `20039` 评论回执）

- 接口：`POST /rest/n/encourage/unionTask/report`（form）。
- form 字段：
  - `bizId`：`str(wp.get('bizId', 90000000))`（实测 `"90000000"`）。
  - `taskToken`：`wp['taskIdentityToken']`。
  - `eventId`：`wp['eventId']`，且必须与 `RECEIPT_TASK_WHITELIST` 严格相等：`20040 -> "collection_photo"`，`20039 -> "comment_photo"`。若服务端下发 `eventId` 不在白名单内，返回 `skipped=True, reason='unexpected_event_id_not_whitelisted'`，**不发请求**。
  - `eventValue`：`int(wp.get('reportCheckValue') or 1)`。
  - `reportId`：`str(int(time.time() * 1000))`。
  - `extraParam`：`''`。
- 逆向依据：`Lia1/o;->q(TaskParamsV2)` 返回 `getMTaskIdentify()`（即 `taskIdentityToken`），`Lia1/o;->k` 返回 `getMEventId()`；调用方 `Lc71/c;->d` 调 `Ly51/d;->k`（Retrofit `POST /rest/n/encourage/unionTask/report`）。前端 TK 挂件 `GrowthUgePendant.js` / `GrowthUgeUnionWidget.js` 的 `reportTaskReport` 默认参数即 `{bizId, taskToken, eventId, eventValue, extraParam:"", reportId, eventCountType:2, newFloatType:2}`。
- **账号安全性原理与边界**：
  - 本方法**只调用任务中心的回执接口**，从不调用快手社区作品接口（不调用 `photo/collect/add`，不调用评论发布接口）。
  - 服务端信任挂件回执直接发奖：实测 `20040` 返回 `rewardResult:[{amount:2288,prizeType:1}], bizType:"NEBULA_COLLECT_PHOTO_AWARD", taskCompleted:true, finished:true`，余额 `19394 → 21682`（**+2288**）；`20039` 返回 `rewardResult:[{amount:2288}], bizType:"NEBULA_COMMENT_PHOTO_AWARD"`，余额 `21682 → 23970`（**+2288**），两者外层均变 `TASK_COMPLETED`。
  - 因此用户账号的收藏夹与评论区**没有任何真实产生的收藏或评论记录**（零社区留痕）。
  - 尽管如此，脚本仍提供开关：设环境变量 `KS_DISABLE_RECEIPT_TASKS=1`（或 `true`/`yes`）即可让两项全部跳过（`reason='disabled_by_env'`），满足不想跑回执类任务的用户偏好。
  - 幂等：外层 `TASK_COMPLETED` 或当日状态文件 `receipt_<tid>.attempts >= 1` 任一满足即跳过（每天最多 1 次）。

### 6.5 当日状态文件与编排约定

- `extra_native_tasks()` 调用顺序（相邻任务间 `sleep(2.0)`，方法内部另有低频等待）：
  `pushSignIn` → `mallBrowse` → `liveStage61199` → `liveStage61244` → `taskCenter60546` → `taskCenter252` → `taskCenter60221` → `keplerInner60587` → `keplerInner61504` → `keplerInner61525` → `unionReceipt20040` → `unionReceipt20039`。
- 返回值统一带 `ok`（全部子项 `ok` 为真）、`beforeCoin`/`afterCoin`/`deltaCoin`、`tasks`（每项带 `name`、`outerTaskId`（新任务）、`skipped`、`reason` 或 `result`、`deltaCoin`）。**所有返回值绝不包含 `taskToken`/`reportKey`/`taskIdentityToken`/`jumpLink`**，`main()` 输出前还会再过一次 `_redact`。
- 状态文件路径：
  - 环境变量 `KS_EXTRA_STATE_FILE` 指定时优先；
  - 默认 `<os.path.dirname(abspath(data_dir))>/logs/daily_extra_state.json`（NAS 上即 `<BASE_DIR>/logs/daily_extra_state.json`）。
- 状态结构：`{"date": "YYYY-MM-DD（北京时间 UTC+8）", "tasks": {"<key>": {"attempts": n, "ts": epoch_sec, "result": ..., "deltaCoin": ...}}}`。日期不等于北京时间今日时自动重置。写入用「同目录临时文件 + `os.replace`」原子替换并设 `0600` 权限；写失败静默降级到内存态（单次进程内仍不会重复）。
- 与 NAS 编排器 `runner.py` 的关系：`daily_main` 步骤 4 执行 `['native-extra']`，`extra_light_main` 执行 `['extra']`（内部先跑 `native_extra`），因此只要更新 `ks_coins.py` 的 `extra_native_tasks()`，NAS 定时任务（`daily` 与 `extra-light`）即可自动覆盖全部新增任务。
- v1.4.0 多账号约定：编排器对每个子账号显式注入独立 `KS_EXTRA_STATE_FILE`（`<账号根目录>/logs/daily_extra_state.json`）、独立 `KS_DATA_DIR` 与按号 `KS_PROXY`，并在子进程环境中清除继承的全局 `KS_API_ST`/`KS_API_SALT`/`KS_PROFILE_PATH`/`KS_PROXY` 等覆盖变量；默认主号路径保持 `<BASE_DIR>/logs/daily_extra_state.json` 不变。完整说明见 `references/multi-account.md` 与 `deploy/nas/README.md`。
