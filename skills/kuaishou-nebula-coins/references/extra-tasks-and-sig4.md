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
