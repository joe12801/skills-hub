# 延迟优化与实测数据

目标：让「PC/脚本 → ESP32 → 手机」的单次触摸/按键尽量接近本机操作。整条链路分为四段，优化分别落在每一段上：

```
脚本 hidctl.py ──(1) Wi-Fi / TCP 81──> ESP32-S3 ──(2) BLE notify──> Android 蓝牙栈 ──(3) 输入分发──> App
                    控制通道开销            连接间隔/MTU              触摸/指针处理
```

## 一、BLE 参数

| 项 | 设置 | 说明 |
|---|---|---|
| ATT MTU | `BLE.setMTU(517)`（**连接前**调用） | 单包吞吐拉满；连接建立后设置无效，必须在 `BLE.begin()` 之后、广播之前 |
| 发射功率 | `BLE.setPower(9)` | +9dBm 最大功率，弱信号环境更稳 |
| 连接参数 | 连接后在 `loop()` 里 `g_server.updateConnParams(handle, {6,12,0,200})` | minInterval=6（7.5ms）、maxInterval=12（15ms）、latency=0、timeout=200（2s）；**不要在 BLE 回调里直接调用** |
| 广播 | `adv.setAppearance(BLE_APPEARANCE_HID_GENERIC)`、`adv.setMinPreferred(0x06)` / `setMaxPreferred(0x20)` | HID 外观；广播间隔偏好 3.75~20ms，重连快 |
| 配对 | Just Works + bonding + LE Secure Connections | 绑定后自动回连，不需要每次确认 |

> `STATUS` 里的 `mtu` / `itv` / `lat` 就是协商结果（实测 `mtu=517 itv=12 lat=6`）。

## 二、控制通道：TCP 81 长连接

固件 `startTcpServer()` / `tcpLoop()`：

- 端口 `WEB_PORT + 1 = 81`，最多 4 条连接（满了踢最老的一条）；
- `g_tcp.setNoDelay(true)`，每条连接也 `setNoDelay(true)`；
- 按 `\n` 切行，**读到行尾立即 `execLine()` 执行并回一行**（没有 HTTP 每次建连/解析/关连接的开销）；
- 主循环 `loop()` 末尾 `delay(1)`，保证 socket 与串口能及时轮询。

客户端 `hidctl.py`：

- 模块级持久 socket + `TCP_NODELAY`，每条指令发一行读一行；
- 失败自动重连 1 次，仍失败则 60 秒内直接回退 HTTP `/raw`（避免每条指令都等 TCP 超时）；
- `STATUS` 指令同时可探测链路：TCP 稳态往返约 **10ms**。

## 三、Wi-Fi 与主循环

- `WiFi.setSleep(false)`：关闭 modem sleep，避免 Wi-Fi 休眠引入几十~上百 ms 抖动；
- `WiFi.setTxPower(WIFI_POWER_19_5dBm)`：最大发射功率，弱信号下降低丢包；
- `loop()` 末尾 `delay(1)`（原为更长延时），串口/TCP 指令响应更及时；
- ESP32-S3 只支持 **2.4GHz** Wi-Fi；板子与路由器/手机距离越近越好（实测 RSSI -66~-70 时 `TOUCH` 往返偶发 300ms）。

## 四、实测数据（PC → ESP32，Wi-Fi）

| 指标 | 数值 |
|---|---|
| TCP 81 `STATUS` 往返（稳态） | ~10 ms |
| TCP 81 `TOUCH x y` 往返 | min **44.8** / avg **122.9** / max **307.9** ms（RSSI -66~-70，含 BLE 6~12ms 连接间隔与手机处理） |
| 旧方案单次点击 | HTTP 建连 ~300ms + 鼠标分步移动 2~9s |
| 截图（观察用）`screencap` 落盘 + `adb pull` | **1.32 s** |
| 截图 `adb exec-out screencap -p` | 17~20 s（固定极慢，不要用） |
| 前台 Activity 查询 `dumpsys window` | ~0.23 s |

> 触摸事件与坐标在手机端用 `getevent` 逐像素核对过（`TOUCH 300 300` → `ABS_MT_POSITION_X 00002396 / Y 0000300c`，`BTN_TOUCH DOWN/UP` 正常）。

## 五、绝对触摸 vs 旧鼠标模式

**优先用绝对触摸（Report ID 4）**：`TOUCH x y` 直接落到像素坐标，无指针加速、无漂移、无需归零。

旧鼠标模式（Report ID 2）在 Android 12 上有 `CursorInputMapper` 的 `VelocityControl`：

- 连续两个鼠标报告间隔 **≥ 40ms**：单样本算不出速度 → 严格 1:1；
- 间隔 < 40ms：按最近 100ms 样本拟合速度，超过 500px/s 后 1~3 倍加速；
- BLE 连接间隔会把 notify 时刻量化，`gap` 太小（≤90ms）时偶发两个报告被挤到 <40ms，那一段被 3 倍加速（多走 2×step 像素）。

标定结果（1080×2400）：

| step / gap | 名义速度 | 实测 |
|---|---|---|
| 110 / 60~90ms | 1200~1800 px/s | 多次出现 +220px 挤包误差 |
| 110 / 150~250ms | 440~730 px/s | 12 组×13 报告全部 1:1（另加 200 个报告零失误） |

最终旧鼠标模式取 `step=110、gap=150ms`（约 733px/s）；`hidctl.py` 用 `.cursor.json` 记录光标位置只走增量，`click X Y` 走固件 `TAP` 一次请求完成「分步移动 + 点击」。

## 六、排查延迟高的顺序

1. `STATUS` 看 `rssi`（弱于 -75 先挪近路由器/手机）、`mtu`（应 517）、`itv`（应 ≤12）；
2. 确认客户端走的是 TCP 81 而不是回退到了 HTTP（看 `hidctl.py` 是否每次都在等超时）；
3. 确认没有在 `ASK`（大模型同步阻塞 1~5 秒，期间其他指令排队）；
4. 确认手机没有省电限制后台蓝牙（部分 ROM 锁屏后会降频 BLE）；
5. 旧鼠标模式检查 `step/gap` 是否满足 `gap≥150ms`。
