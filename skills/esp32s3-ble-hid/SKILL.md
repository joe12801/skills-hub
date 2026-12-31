---
name: esp32s3-ble-hid
description: "把 ESP32-S3 做成 BLE HID 复合设备（蓝牙键盘 + 鼠标 + 媒体/系统键 + 绝对坐标触摸屏），让 Android 手机不装 App、不 root 就被当成真实键鼠与触屏：arduino-esp32 4.x 新 BLE 库（BLEServer/BLEHIDDevice）复合 Report Map（ID1 键盘 8 字节 / ID2 鼠标 4 字节 / ID3 Consumer 2 字节 / ID4 触摸屏 6 字节）、Just Works 绑定配对、MTU 517 与 6~12ms 连接参数、串口 / 网页 / HTTP /raw / TCP 81 长连接指令（TOUCH/HOLD/DRAG/KEY/TEXT/MEDIA/MOVE/CLICK/SCROLL）、adb 只读验证 dumpsys input 与 getevent。当用户说「ESP32 模拟蓝牙键盘」「ESP32 做蓝牙鼠标」「ESP32-S3 BLE HID」「ESP32 当触屏 / 数位板控制手机」「ESP32 控手机不装 App」「BLE HID 复合设备 Report Map」「Android 不识别 ESP32 触摸」「INPUT_PROP_DIRECT / Touch Screen 描述符」「ESP32 蓝牙控制手机延迟高」「ESP32 蓝牙键鼠怎么配对」时使用。不适用：经典蓝牙 SPP/A2DP（ESP32-S3 仅支持 BLE）、用 root/ADB 注入输入、iOS 触屏模拟（未验证）、朋友圈/微信等具体业务自动化。"
description_zh: "ESP32-S3 模拟 BLE HID 键盘/鼠标/媒体键/绝对触摸屏的完整流程：复合 Report Map、Android 内核识别为真触屏的描述符要点、Just Works 配对、串口/HTTP/TCP 81 指令通道、延迟优化与 adb 只读验证。"
description_en: "Build an ESP32-S3 BLE HID composite device (keyboard, mouse, media keys, absolute touchscreen) for Android: report map, Android hid-multitouch descriptor requirements, Just Works pairing, serial/HTTP/TCP command channels, latency tuning and adb-only verification."
license: MIT
agent_created: true
metadata:
  version: 1.0.0
  display_name: ESP32-S3 蓝牙 HID 键盘/鼠标/触摸屏
  display_name_en: ESP32-S3 BLE HID Keyboard/Mouse/Touchscreen
  author: joe12801
  tags:
    - esp32-s3
    - ble
    - hid
    - touchscreen
    - android
    - platformio
    - arduino
---

# ESP32-S3 BLE HID 复合设备（键盘 / 鼠标 / 媒体键 / 绝对触摸屏）

一句话：**一块 ESP32-S3 同时模拟蓝牙键盘、蓝牙鼠标、媒体遥控器和绝对坐标触摸屏，Android 系统蓝牙配对后即插即用（不需要 root、不需要手机端 App）；PC/板子通过串口、网页、HTTP 或 TCP 81 长连接发一行指令即可按键、输入 ASCII、移动点击、绝对坐标触摸与滑动。**

本技能里的固件与脚本均在真机验证过：Android 12（OPPO PEAM00，内核 4.14.186，1080×2400）把 `ESP32S3-HID` 识别为 `TOUCH | TOUCH_MT | EXTERNAL`、`Touch Input Mapper (mode - DIRECT)`、`DeviceType: TOUCH_SCREEN`；`getevent` 验证 `TOUCH x y` 与 `BTN_TOUCH DOWN/UP` 坐标逐像素吻合（300→9110、900→12292、1500→20487）。

## 何时使用

- 想让 ESP32-S3 变成手机/电脑的**蓝牙键盘、鼠标、媒体遥控器或触摸屏**（尤其 Android 手机）
- 已有 BLE HID 固件，但 Android 只把它当**鼠标指针/手写笔**（`Classes: CURSOR | EXTERNAL_STYLUS`，没有 `ABS_X/Y`），**点不动屏幕**
- 需要 `dumpsys input` / `getevent` 的**只读验证**与「真触屏」判定标准
- 想降低 ESP32 控制手机的延迟（BLE 参数、TCP 长连接、Wi-Fi 省电、loop 延时）
- 想了解复合 Report Map（键盘/鼠标/Consumer/触摸屏）的完整描述符写法与 6 字节触摸报告格式
- 需要从零编译烧录、配对、发指令的完整步骤

## 不适用

- **经典蓝牙**（SPP / A2DP / HID over BR-EDR）：ESP32-S3 只支持 BLE，做不了经典蓝牙串口或音频
- **用 adb / root 注入输入**：本技能所有点击/按键都由 ESP32 经 BLE HID 发出；adb 只用于只读观察（`dumpsys input`、`getevent`、`screencap`）
- **iOS 触摸屏模拟**：键盘/鼠标可用（鼠标需开「辅助触控」），触摸屏描述符在 iOS 上未验证
- **中文输入**：BLE HID 键盘只能发按键码（ASCII），中文需要输入法/剪贴板配合
- 具体业务自动化（微信/朋友圈等）：本技能只负责「把 ESP32 做成 HID 设备并可靠控制」

## 铁律（每条都对应一次真实踩坑）

1. **触摸屏必须用「Touch Screen」顶层集合，不能用 Pen。** 描述符三要素缺一不可：
   - 顶层集合 `Usage Page Digitizer (0x05 0x0D)` + `Usage Touch Screen (0x09 0x04)` + `Collection (Application)`；
   - 集合内要有**非恒定的 `Contact Identifier (0x09 0x51)`**（`Input (Data,Var,Abs)`，不能是 Const）；
   - X/Y 必须切回 **Generic Desktop 页**（`0x05 0x01` + `0x09 0x30` / `0x09 0x31`），16 位、逻辑量程 `0..32767`。
   - **真实踩坑**：最早用 `Pen (0x02)` 顶层集合 + Digitizer 页的 `X/Y`（0x0D:0x30/0x31），手机把它识别成 `CURSOR | JOYSTICK | EXTERNAL_STYLUS | EXTERNAL`，只有 `ABS_PRESSURE/ABS_VOLUME/ABS_MISC`，**没有 ABS_X/Y，完全点不动**。原因见 `references/report-descriptor.md`（Android 内核 4.14 源码逻辑）。
2. **改完 Report Map 必须在手机蓝牙设置里「取消配对」再重新配对。** Android 会缓存已配对设备的 report descriptor，只重连不重配仍按旧描述符（指针类）处理。实测第二次重新配对后才出现 `INPUT_PROP_DIRECT` 与 `TOUCH_SCREEN`。
3. **触摸报告固定 6 字节**：`[tip:1 + 7bit 填充][contactId=1][X:16 LE][Y:16 LE]`。按下 `tip=1`、抬起 `tip=0`；固件按 `TOUCH_W × TOUCH_H`（默认 1080×2400）把像素坐标线性映射到 0..32767，换手机分辨率改这两个宏即可。
4. **`BLE.setMTU(517)` 必须在连接建立前调用**；连接后的快连接参数（`minInterval=6`、`maxInterval=12`、`latency=0`、`timeout=200`）要在 `loop()` 里发 `updateConnParams`，**不要直接在 BLE 回调里调用**（回调上下文里发会失败或卡住）。
5. **控制通道优先 TCP 81 长连接**（4 槽、`setNoDelay`、按行 `\n` 触发），HTTP `/raw` 只做兜底；`loop()` 末尾 `delay(1)` 让串口/TCP 及时响应。实测 TCP `STATUS` 往返约 10ms，`TOUCH` 往返 45~308ms（均值约 123ms）。
6. **要点击就用绝对坐标触摸，不要用鼠标相对移动。** Android 12 的 `CursorInputMapper` 有 `VelocityControl` 加速：鼠标报告间隔 < 40ms 时会按 1~3 倍加速，落点漂移；旧鼠标模式必须 `step=110 / gap=150ms` 才 1:1。
7. **adb 只做观察，不做输入注入。** 验证用 `dumpsys input` / `getevent -pl` / `screencap`；点击、按键、文字一律经 ESP32 BLE HID。
8. **发布/公开固件前用 `secrets.example.h` 占位模板重新编译**，并 grep 二进制确认不含真实 Wi-Fi 密码与 API Key（固件会把 `secrets.h` 编进 bin）。真实 `secrets.h` 永远在 `.gitignore` 里。

## 快速开始（5 步）

约定 `SKILL="{baseDir}"`（实际执行时替换成技能目录的绝对路径），`SCRIPTS="$SKILL/scripts"`。

```bash
# 1) 复制固件工程（含完整 main.cpp / platformio.ini / secrets 模板）
cp -r "$SKILL/firmware" my-esp32-hid && cd my-esp32-hid
cp include/secrets.example.h include/secrets.h
#    只用 HID 不调大模型时占位值即可；要 Wi-Fi 通道（TCP/HTTP/网页）就填 2.4GHz Wi-Fi

# 2) 编译并烧录（单串口自动探测；多串口加 --upload-port）
pio run -t upload
#    或：pio run -t upload --upload-port COM5

# 3) 手机蓝牙里找 ESP32S3-HID → 配对（Just Works，无 PIN）

# 4) 看状态（串口 115200 或 TCP）
python "$SCRIPTS/hidctl.py" status
#    期望：OK connected=1 ready=1 touch=1 kb=1 mouse=1 cons=1 wifi=1 mtu=517 ...

# 5) 发一条触摸 + adb 只读校验
ESP32_HOST=<板子IP> python "$SCRIPTS/hidctl.py" touch 540 1200
python "$SCRIPTS/verify_hid.py" --serial <adb序列号>
```

> `hidctl.py` 默认连 `esp32hid.local`（固件 mDNS 名），可用环境变量 `ESP32_HOST=<板子IP>`、`ESP32_PORT=81` 覆盖。
> 固件启动日志（串口 115200）会打印 `# ble connected`、`# phone ready (subscribed)`、`# fast tcp channel on port 81`、`# web ui: http://<ip>/`。

## 系统结构

```
 串口 115200 / 网页 http://<ip>/ / HTTP /raw / TCP 81 长连接
        │  行协议：TOUCH / HOLD / DRAG / KEY / TEXT / MEDIA / MOVE / CLICK / ...
        ▼
 ESP32-S3 固件（arduino-esp32 4.x 新 BLE 库）
   ├─ BLE HID GATT：Report Map + 4 个 Input Report + 1 个 Output Report
   │    ID1 键盘(8B)  ID2 鼠标(4B)  ID3 Consumer(2B)  ID4 Touch Screen(6B)
   ├─ BLE 参数：MTU 517、+9dBm、连接后请求 6~12ms 连接间隔
   └─ Wi-Fi：TCP 81 快速通道、Web 配置页、板端大模型（可选）
        │  BLE 通知（notify）
        ▼
 Android 手机（系统蓝牙直接识别，无需 App / root）
   └─ hid-multitouch 驱动 → INPUT_PROP_DIRECT → Touch Input Mapper (DIRECT)
        ▲
        └─ adb 只读观察：dumpsys input / getevent -pl / screencap（不注入）
```

## Report Map 一览（4 个 Report ID）

| Report ID | 用途 | 字节数 | 报告内容 |
|---|---|---|---|
| 1 | 键盘 | 8 | `[修饰键][保留][k0..k5]`（HID Keyboard usage，最多 6 键同时按） |
| 2 | 鼠标 | 4 | `[按键 bit0 左/bit1 右/bit2 中][X 相对 -127..127][Y][滚轮]` |
| 3 | Consumer Control | 2 | 16 位 usage（媒体键/系统键，如 `0xCD` 播放暂停、`0xE9` 音量+） |
| 4 | Touch Screen | 6 | `[tip:1+7bit 填充][contactId=1][X:16 LE][Y:16 LE]`（0..32767） |

描述符逐字节注释、Android 内核识别条件、反例与坐标换算见 **`references/report-descriptor.md`**。

## 常用指令（串口 / HTTP `/raw` / TCP 81 通用）

| 指令 | 说明 | 示例 |
|---|---|---|
| `PING` | 探活，回 `PONG` | `PING` |
| `STATUS` | 连接/订阅/触摸/Wi-Fi/MTU/连接参数 | `STATUS` |
| `TOUCH <x> <y> [holdMs]` | 绝对坐标点击（默认按住 35ms；hold≥500 即长按） | `TOUCH 540 1200` |
| `HOLD <x> <y> [ms]` | 长按（默认 700ms） | `HOLD 540 1200 800` |
| `DRAG <x1> <y1> <x2> <y2> [ms] [steps]` | 按下 → 线性滑到终点 → 抬起（默认 240ms/12 步） | `DRAG 540 800 540 1980 200 12` |
| `TEXT <ascii>` | 输入 ASCII 文本 | `TEXT hello 123!` |
| `KEY <键名>` / `KEY <修饰>+<键>` | 按键/组合键 | `KEY enter`、`KEY ctrl+a`、`KEY gui+tab` |
| `MEDIA <名>` | 媒体/系统键 | `MEDIA volup`、`MEDIA ac_home`、`MEDIA play_pause` |
| `MOVE <dx> <dy> [step gap]` | 鼠标相对移动（带 step gap 时分步限速） | `MOVE -600 -1200 110 150` |
| `TAP <dx> <dy> [step gap] [button]` | 分步移动并单击 | `TAP -181 -2111 110 150 left` |
| `CLICK <left\|right\|middle> [n]` | 鼠标点击 | `CLICK left 2` |
| `DOWN/UP <button>` | 按下/松开鼠标键 | `DOWN left` |
| `SWIPE <dx> <dy> [ms]` | 按住左键拖动 | `SWIPE 0 -400 400` |
| `SCROLL <n>` | 滚轮（正上负下） | `SCROLL -3` |
| `SEQ <cmd;cmd;...>` | 一次请求顺序执行多条，遇 ERR 即停 | `SEQ TOUCH 540 1200;WAIT 300;TOUCH 540 1800` |
| `WAIT <ms>` / `CLEAR` | 等待 / 松开所有键与触摸 | `WAIT 500`、`CLEAR` |
| `WIFI [ssid pass \| clear]` / `MODEL [名]` / `NET` | 查看/设置 Wi-Fi 与大模型（存 NVS） | `WIFI mywifi 12345678` |
| `ASK <自然语言>` | 固件调大模型并执行（需配好模型） | `ASK 把音量加两格` |

完整指令表、STATUS 字段、网页接口、`hidctl.py` 子命令见 **`references/protocol.md`**。

## 延迟优化（实测）

| 优化 | 做法 | 实测 |
|---|---|---|
| BLE 吞吐 | `BLE.setMTU(517)`（连接前）+ `BLE.setPower(9)` | 单包吞吐拉满 |
| 连接间隔 | 连接后 `updateConnParams{6,12,0,200}`（7.5~15ms） | 取代默认 30~50ms |
| 控制通道 | TCP 81 长连接 + `setNoDelay`，按行触发 | `STATUS` 稳态 ~10ms |
| 触摸指令往返 | TCP 81 → BLE notify → 手机 | min 44.8 / avg 122.9 / max 307.9ms |
| Wi-Fi | `WiFi.setSleep(false)` + `setTxPower(WIFI_POWER_19_5dBm)` | 降低丢包/抖动 |
| 主循环 | `loop()` 末尾 `delay(1)` | 串口/TCP 及时响应 |
| 截图（观察） | 手机端 `screencap` 落盘 + `adb pull` | 1.32s（`exec-out` 17~20s） |

详细数据与旧鼠标模式加速说明见 **`references/latency.md`**。

## 排错速查

| 现象 | 原因 | 处理 |
|---|---|---|
| `dumpsys input` 显示 `CURSOR \| EXTERNAL_STYLUS`，无 `ABS_X/Y` | 描述符用了 Pen + Digitizer 页 X/Y | 改 Touch Screen + Contact ID + Generic Desktop X/Y（见铁律 1） |
| 有 `TOUCH` 类但不是 `DIRECT` 模式 | 顶层集合不是 `Touch Screen` 或缺非恒定 Contact ID | 按 `references/report-descriptor.md` 逐项核对 |
| 改了描述符没生效 | Android 缓存旧 report descriptor | 手机蓝牙里取消配对 → 重新配对 |
| `ERR touch_not_ready` / `STATUS` 里 `touch=0` | 手机未订阅触摸报告 | 取消配对重配；确认 `ready=1` |
| `TOUCH` 落点偏移 | `TOUCH_W/TOUCH_H` 与手机分辨率不一致 | 改固件宏后重烧（默认 1080×2400） |
| 鼠标点击漂移 | Android `VelocityControl` 加速（<40ms 间隔） | 用绝对触摸；旧鼠标模式 `step=110 gap=150ms` |
| 连接后延迟大/偶尔断 | 没请求快连接参数 / Wi-Fi 省电 | loop 里 `updateConnParams`；`WiFi.setSleep(false)` |
| 打开串口后要重新连 | monitor 的 DTR/RTS 让 ESP32 复位 | 正常，等 1~3 秒自动回连，`STATUS` 确认 |
| 编译报 `secrets.h` 首行错误 | 示例模板首行用了 `#` 注释被当预处理指令 | 首行必须是 `//` 注释（模板已修） |
| 手机搜不到 `ESP32S3-HID` | 板子没在广播 / 距离太远 / 之前配过被缓存 | 串口看 `# advertising again`；关开手机蓝牙；删旧配对重配 |

更完整的排查树见 **`references/troubleshooting.md`**。

## 文件清单

| 路径 | 说明 |
|---|---|
| `firmware/src/main.cpp` | 完整固件：BLE HID 复合设备（4 个 Report ID）+ 串口/网页/HTTP/TCP 81 指令 + 可选板端大模型 |
| `firmware/platformio.ini` | PlatformIO 配置：esp32-s3-devkitc-1、arduino、16MB Flash、`huge_app.csv`、ArduinoJson |
| `firmware/include/secrets.example.h` | Wi-Fi / 大模型配置模板（复制为 `secrets.h` 使用，`secrets.h` 不入库） |
| `scripts/hidctl.py` | PC 端控制客户端：TCP 81 长连接 + HTTP 回退；`touch/hold/drag/key/text/media/status/...` |
| `scripts/verify_hid.py` | adb 只读验证：解析 `dumpsys input` 与 `getevent -pl`，判断是否 `TOUCH_SCREEN / DIRECT` |
| `references/report-descriptor.md` | 四段 Report Map 逐字节解析、Android 内核识别条件、6 字节触摸报告、验证输出样本 |
| `references/protocol.md` | 指令表、STATUS 字段、HTTP/网页接口、hidctl 用法、编译烧录与固件发布注意事项 |
| `references/latency.md` | 延迟实测数据与 BLE/TCP/Wi-Fi/loop 优化；旧鼠标模式的 Android 加速与标定 |
| `references/troubleshooting.md` | 触摸无效排查树、症状-原因-处理表、常见坑详解 |

## 边界与限制

- **中文输入**：HID 键盘只能发 ASCII 按键码；中文需要手机输入法或剪贴板配合
- **没有视觉反馈**：HID 只负责输出，看不到屏幕；闭环需要额外截图/OCR/UI 树（adb 只读）
- **ESP32-S3 仅 BLE**：不支持经典蓝牙 SPP/A2DP
- **iOS**：键盘/鼠标可用（鼠标需开辅助触控），触摸屏未验证
- **网页与 TCP 81 无鉴权**：只在可信局域网使用；不要把 81/80 端口映射到公网
- **板端大模型同步阻塞**：`ASK` 在 loop 里调模型（约 1~5 秒，超时 90 秒），期间其他指令排队
- **只操作本人或明确授权的设备**；不要把该固件用于未授权的他人手机
