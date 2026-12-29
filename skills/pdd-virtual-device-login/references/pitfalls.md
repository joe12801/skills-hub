# 实测踩坑清单

## Unicorn / SO

1. **不要运行 `.init_array`**：`PDD_RUN_INIT` 会破坏 `.data` 静态种子，导致 `anti-token` 错误。
2. **Unicorn 2.1.4 的 `UC_HOOK_CODE` 回调是 4 个参数**（`mu, user_data, addr, size`），不是旧版签名。
3. **不要 hook GOT 槽當函数**：应 hook 导入符号对应的桩地址，`_stub_addr` 统一分配 `RET` 桩。
4. **桩页必须写入 `RET`（`\xc0\x03\x5f\xd6`）**，否则 Unicorn 取指失败。
5. **`memcpy/memset` 长度要钳制**：SO 偶尔传入异常长度，不钳制会打爆内存；`bytearray` 与 `bytes` 混用也要小心。
6. **`Mint` 必须单例**：重复 `build()` 会让第二次 `anti-token=None`。
7. **`JNI_OnLoad` 不能直接离线重放**，会 `abort`；`RegisterNatives` 入口才是关键。
8. **Frida 17 无 Java bridge**：需依赖 `java_agent_runner.py` 或现场取 `JavaVM*`；非 root / jailed 环境无法直调。
9. **`Luc2.*` 不是包名**：`Luc2/q0;` 是 Dalvik 描述符，对应 Java 类 `uc2.q0`。

## 请求头与签名

10. **UA 与 SO 指纹必须一致**：只换 `etag/lat` 不够，UA 不匹配会 `54011/54001`。
11. **`x-p1` 移除即可**：当前登录与果园接口不要求；保留反而可能引入不一致。
12. **响应可能是 gzip**（magic `\x1f\x8b`）：带 `accept-encoding: gzip` 时必须解压，否则 `json.loads` 报 `Expecting value`。
13. **DNS 偶发抖动**：`request()` 固定 3 次重试，不要去掉。

## 登录与风控

14. **发码不必然需要 App 侧滑块**：纯 Python 新指纹直接 `sms-send` 可成功（`need_call=false`）；触发 `54001` 才与手机号/链路/UA 状态相关，换新 `etag` 或换号重试。
15. **`VerifyAuthToken` 绑定 etag**：缓存的 token 跨设备无效；未通过滑块时不能放行。
16. **`skip_risk_verify_check` 不可用**：返回 `403/110000`；真正滑块链是 `phantom/user_verify result:true` + `sigerus/mobile/code/request`。
17. **验证码 6 位短时效**：`40006` 通常是过期而非格式错误；必须让用户现读现给，不要转述猜测。
18. **借签模式会互踢 App**：早期复用 App 的 `anti-token/accesstoken/cookie/lat` 导致一边登录另一边掉线；自造设备包登录后与 App 登录态独立。
19. **同号双端仍可能被顶**：若服务端按手机号限制单会话，用户在 App 端重登同号可能使 Python `access_token` 失效；`refresh` 返回 401/403/40003 即需重新登录。

## 果园与订单

20. **领水成功但 `result=null`**：`/api/manor/mission/complete/gain` 的奖励在 `gain_amount`/`reward_list`，原版只看 `result` 会误报"未领取"。
21. **`/api/manor/common/water/gain` type=33 返回 `920002`**：「新版浇水 pk-领奖时无相关活动信息」，说明该号无此活动，非签名问题。
22. **连续浇水必须沿 `tubetoken` 轮换链**：每次响应返回新 token，不更新下一次会失败；按 uid 落盘隔离。
23. **定时领水按服务端 `max_count` 限量**：`mission_type=36155` 的 `max_count` 实测 2~3 轮不等，轮间有短 CD（`u_st=250`）；且它属于扫描型任务，领奖要走 `water/gain`（`complete/gain` 返回 `result=false`），跑完所有轮次后当天 `u_st=400` 或次日 `next_available_time` 刷新。
24. **多多买菜订单（`PO-` 开头）物流 403**：服务端拦截，网页/App 均无法直读提货码，别硬试。
25. **订单要带 `type=all&pdduid=<uid>`**：用 `api-shb1.pinduoduo.com`，`api.pinduoduo.com/api/order/v4/list` 会 403/40003。

## 抓包环境（仅逆向阶段）

26. **Git Bash 路径转换**：`adb` 命令前加 `MSYS_NO_PATHCONV=1`。
27. **手机息屏无业务流量**：抓包前保持屏幕常亮。
28. **系统证书**：需把 mitmproxy CA 以系统证书（`c8750f0d.0`）安装，App 才信任 HTTPS。
29. **透明代理来源 IP**：DNAT 后注意 NAT 来源地址，别误判为另一台设备。

## 新号激活与多号策略

30. **未激活树苗时浇水白扣水**：新号未在 App 进过多多果园，`/api/manor/water/cost` 仍 HTTP 200 并扣减 `water_amount`，但 `product.level_own_amount=0`、进度 `0/2000` 不记入树。用 `tree-check 10` 判定；确认已激活（Lv>0 或进度>0）后再上 cron。
31. **激活是一次性的，但会话不是**：每个号各自完成「独立设备包 + 短信登录 → App 登录进果园领树苗 → 原 etag 重新发码恢复 Python 会话 → 同步远端」，不能复用别的号会话。App 登录会顶掉 Python token（`mission/list` 424/40001）；此外果园侧存在「一台设备一天只能登录一个账号」的限制，多号激活要分设备或隔日。
32. **浇水参数不对会只扣水不涨进度（已解决）**：早期 Python 用 `atw=true`、`last_stay_time=12`、`cost_water_from=33`、`cost_water_competition_in_scene_icon=true`，HTTP 200 且扣水但 `incrProgress='0'`。App 真实参数必须是 `atw=false`、`last_stay_time=60~130`、`merge_cost=true`、`no_activity_popup=true`、`cost_water_competition_in_scene_icon=false`，且去掉 `cost_water_from`；实测 `incrProgress='0.8'`，进度随浇水真实增长。注意 `incrProgress='0'` 本身不代表没涨，要看 `product.level_own_amount`/`nutrient`/`saved_water` 的变化。
33. **不同账号果园模板不同**：`product.type` 有 `1`、`7`、`10110` 等；`type=1` 的号（如 uid 3946294907）`level_own_amount` 固定 1900/2000、`incrProgress=0`，但 `product.limited_time_harvesting_period_vo.current_weight` 会随 `water/cost` 增长（50g≈+0.03斤，0.52→0.55→0.58）。`type=7` 的号（如 uid 5943053116516）走 `level_own_amount` 增长。看进度前先分清模板，别把 `type=1` 误判成“不涨进度”。
34. **App 登录顶掉 Python 令牌后的快速恢复**：同号 App 登录会让 Python 会话失效（`mission/list` 返回 `40001`）。若明文抓到了 `/api/sigerus/login_mobile` 响应，直接把其中的 `access_token`、`acid` 写回 `~/.pdd-virtual-device/sessions/pdd_full_session_<uid>.json` 即可恢复纯 Python 调用（无需重新发短信；`uin`、`mobile_id` 与账号绑定，不变）。此前先备份会话文件。
35. **同手机号 App 与 Python 未必互踢**：实测 MI 5s Plus App 登录 132****1607 对应 `pdduid=3895090112125`，而 Python 自造设备包同手机号登录 uid=`5943053116516`，两个 uid 并存且业务接口均 200；只有 `mission/list` 返回 `424/40001` 才需要重新发码恢复。
36. **mitmproxy 12 启动入口变了**：`python -m mitmproxy.tools.dump` 静默退出，需用 `python -c "from mitmproxy.tools.main import mitmdump; mitmdump()" --listen-host ... --listen-port 8888 -s pdd_recorder.py`；抓完务必删除手机上拼多多 UID 的 DNAT/REJECT 规则（`iptables` nat/filter OUTPUT 与 `ip6tables` filter OUTPUT 都要查）并把 `http_proxy` 设为 `:0`，否则 App 会一直「网络不太顺畅」。注意不同设备/卸载重装后 PDD UID 会变（如 10157、10205），按 `dumpsys package com.xunmeng.pinduoduo | grep userId` 实时查询。
37. **抓包清理别在 Git Bash 双引号里嵌套 `$()`**：`adb shell "..."` 双引号内的 `$(settings get ...)` 会被本地 Git Bash 先展开导致命令没发到手机。复杂清理写成 LF 换行的 `.sh` 脚本用 `adb shell "su -c 'sh -s'" < clean.sh` 执行，删规则把 `iptables -S` 输出的 `-A` 换成 `-D` 整条回传最稳。
38. **`load_session` 别用子串匹配文件名**：`str(uid) in basename` 会把 `pdd_full_session_<uid>.bak.json` 也匹配进来并按 mtime 排序可能误读备份。必须精确匹配 `pdd_full_session_<uid>.json`，且默认列表只收 uid 部分全为数字的文件。

## 浏览任务纯 Python 闭环（v1.3.0）

39. **`screen_token` 字段装的其实是 anti-token**：果园 H5 bundle 模块 8824 的 `Qo`（`getAntiContentAsync`）证实，前端提交给 `mission/complete`、`water/gain` 的 body `screen_token` 就是 anti-content。用 `Mint().info4(ts=..., host="api.pinduoduo.com")` 现算填入即可，同时请求头 `anti-token` 也要新鲜。
40. **`post(token=...)` 的 `token` 参数是 `tubetoken` 不是 anti-token**：`pdd_client.post` 会把 `token` 写进 `body["tubetoken"]` 并覆盖自动轮换链。传 body 字段直接放 dict 里（如 `"screen_token": anti_token()`），`token` 参数留空让 `post` 自己维护 `tubetokens.json`。
41. **`mission/complete` 必须带 `scan_mission:true` 与 body `screen_token`**：只发 `{"mission_type": t}` 或只走 `mission/complete/gain` 会报 `10016` 或 `result:false`。实测成功形状为 URL 带 `?ts=<ms>&pdduid=<uid>`，body 带 `mission_type, biz_ext_map:{}, app_name:"", activity_id, scan_mission:true, screen_token`，不依赖 `page_sn` 也不需要真的等满 `scan_second`。
42. **任务发现不能只读顶层 `mission_list` 也不能不看 `is_open`**：大量浏览任务嵌套在 `activity_vo_map[*].mission_list` / `task_list[*].mission_list`，需递归收集并记录父级 `activity_id`（`m2a`）；同时 `source` 多试 `MAIN`、`WATER_LIST_ICON`、`MISSION_LIST_BODY`。但过滤候选时必须 `u_st==200` 且 `is_open is True` 且 `scan_second` 非空且有 `reward_type==1` 水滴奖励，否则会把几十个未开放任务（`is_open:false`）当候选白跑。
43. **`water/gain` 与 `complete/gain` 适用场景不同**：前端 `missionWaterToGain` 和 `ddgy_view_twice.completeCallBack` 调的都是 `api/manor/water/gain`（body `gain_time:1, mission_type, screen_token`）。`36155` 等任务完成后为 `u_st=300 / fin>dr`，`complete/gain` 对它返回 `result:false`，换 `water/gain` 立即 `+10g`；反过来部分老档位只认 `complete/gain`，所以策略是「先 `water/gain`，失败回退 `complete/gain`」。判成功看 `error_code in (None,0)` 且 `gain_amount`/`reward_list`/`result` 非空。
44. **多轮任务、CD 与完成快照陷阱**：
    - 多轮任务看 `max_count`（如 `38625` `max_count=10`，每轮 +88g，跑满 10 轮后 `u_st=400`）；`u_st=250/350` 是冷却期（如 `36155` 轮间 CD 几十秒），不要 sleep 空等，留给下一轮 cron。
    - `complete` 响应里的 `mission_list[t]` 是**领奖前**的状态快照（会显示 `us=300, fin>dr`），打印最终状态要用 `water/gain` 响应里的 `mission_list` 或重新查 `mission/list`，否则会误以为还有奖没领而重复调接口。
    - 少数 `u_st=300` 任务（如 `38185`，`reward_type:4132`）属于广告/权益类而非水滴任务，接口返回成功但 `+0g` 是正常现象，跳过即可，别重试轰炸。
    - 浏览任务返回的 `water_amount` 偶发为 `null`（如冷却中 `claim`），汇总水量要以收尾一次 `mission/list` 的 `water_amount` 为准。

45. **`lth` 限时收获模板的 `cc` 按 10g 一个有效单位计**：`type=1`/`type=10110` 等带 `product.limited_time_harvesting_period_vo` 的号，`single_water_cost=10`。实测 `merge_cost=False, cost_water_amount=10` 每次扣 10g、`cc+1`；`merge_cost=True, cost_water_amount=20` 扣 20g 也是 `cc+2`（早期误以为只 +1 是错的，当时看到的是响应快照/跨段重置）。推荐仍用 `merge_cost=False, 10g` 定步长浇水，避免零头不足 10g 无法计入。满 `target_cost_water_count` 次后 `cc` 会归零重计并结算一次 `current_weight`；`finish_progress_bar_count` 不是单调累加计数（观测到会 1→0 变化，前端仅用于 `Math.min(bar||1,4)` 取 1~4 管动画编号），不要把它当成「已完成管数」打印或推算总进度，跟踪 `cc` 与 `current_weight` 即可。跨段后单次浇水只加 `cc`，斤数 `current_weight` 和 `level_own_amount` 不会每次都跳。
46. **领水果是两段式：先成熟摘取，再下单**：`product.status` 1 生长中、2 成熟待摘、3 已摘取（gained）。没摘取就调 `api/manor-query/order/page/new` 返回 HTTP 400 `error_code=10019`「果子还没摘取，不能下单」。摘取接口是 `POST /api/manor/product/gain`（body `{}`），对应前端 `clickGainFruit` 调用的 `L7`。`run` 已集成成熟自动摘取，但 `order/create/new` 涉及地址与可能的支付/实名，不要无确认自动调。
47. **只读果树进度用 `POST /api/manor/tree/get`**：body `{"fun_id":"app_home"}`，0 扣水返回完整 `product`（含 `level_own_amount`、`progress_text`、`status`）、`water_amount`、`lth` 等。注意 `progress_text` 对带 `lth` 的号常显示当前阶段剩余百分比口径，成熟进度以 `status` 与 `lth` 为准；`tree/part/get` 是拉 UI 模块碎片的，不要用它查 `product`（缺 `part_id_list` 会 HTTP 500）。
48. **`lth` 号 cron 不要设高 `--min-water` 保底**：`lth` 号浇水以 10g 为最小有效单位，若 cron 用 `run 20 --min-water 20`（默认 `--times 1`），余额低于 20g 就永不浇水、且每 2 小时最多浇一口，水滴躺在账上变不成进度。推荐 `run 10 --min-water 0 --times 30 --interval 1.5`（`cmd_water` v1.3.2 起带余额/次数不足自动早停，不会空转 30 次接口）。
