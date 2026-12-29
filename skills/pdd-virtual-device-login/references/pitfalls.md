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
23. **定时领水每天 3 次**：`mission_type=36155` 的 `max_count=3`，间隔由 `scan_second` 控制；用完即 `result=false`。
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
34. **同手机号 App 与 Python 未必互踢**：实测 MI 5s Plus App 登录 132****1607 对应 `pdduid=3895090112125`，而 Python 自造设备包同手机号登录 uid=`5943053116516`，两个 uid 并存且业务接口均 200；只有 `mission/list` 返回 `424/40001` 才需要重新发码恢复。
35. **mitmproxy 12 启动入口变了**：`python -m mitmproxy.tools.dump` 静默退出，需用 `python -c "from mitmproxy.tools.main import mitmdump; mitmdump()" --listen-host ... --listen-port 8888 -s pdd_recorder.py`；抓完务必删除手机 UID 10157 的两条 DNAT 规则，否则 App 会一直「网络不太顺畅」。
