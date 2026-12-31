# 排错手册

## 一、触摸无效排查树（按顺序做）

```
手机点屏幕没反应 / dumpsys input 里没有 ABS_X/Y
│
├─ 1) adb 只读看手机怎么识别它
│      python scripts/verify_hid.py --serial <序列号> --dump
│      # 或手动：
│      adb shell dumpsys input | grep -A 40 "ESP32S3-HID"
│      adb shell getevent -pl | grep -A 20 "ESP32S3-HID"
│
├─ 2) 看 Classes 和模式
│   ├─ Classes: CURSOR | JOYSTICK | EXTERNAL_STYLUS | EXTERNAL
│   │    → 描述符不是 Touch Screen（多半是 Pen 0x02 + Digitizer 页 X/Y）
│   │      改成：Usage Page Digitizer + Usage Touch Screen (0x0D:0x04)
│   │              + 非恒定 Contact ID (0x0D:0x51)
│   │              + Generic Desktop 页 X/Y (0x01:0x30/0x31) 16 位
│   ├─ Classes 有 TOUCH 但没有 TOUCH_MT
│   │    → 缺非恒定 Contact ID（0x51 必须是 Input Data,Var,Abs，不能 Const）
│   ├─ 有 TOUCH / TOUCH_MT 但模式不是 DIRECT
│   │    → 顶层集合 Usage 不是 Touch Screen (0x04)，或 X/Y 还在 0x0D 页
│   └─ 以上都正常 → 进入 3)
│
├─ 3) 刚改过描述符？
│      手机蓝牙里「取消配对」→ 重新配对（Android 缓存旧 report descriptor，
│      只重连不重配仍按旧设备处理）
│
├─ 4) 看固件是否就绪
│      串口 115200 应出现：
│        # ble connected (handle=.. mtu=517 itv=..)
│        # phone ready (subscribed)
│      STATUS 应为 connected=1 ready=1 touch=1 kb=1 mouse=1 cons=1
│      若 touch=0：手机没订阅 Report ID 4 → 重新配对；确认描述符里有 Report ID 4
│
├─ 5) 发一条最小指令验证
│      python scripts/hidctl.py touch 540 1200
│      # 返回 OK 但没反应 → 看第 6 步
│      # 返回 ERR touch_not_ready → 回第 4 步
│
└─ 6) 落点不对（能点但位置偏）
       固件顶部 TOUCH_W / TOUCH_H 是否等于手机分辨率（默认 1080×2400）
       getevent 看 ABS_MT_POSITION_X/Y 是否在 0..32767 且随 TOUCH 变化
```

## 二、症状 → 原因 → 处理

| 症状 | 原因 | 处理 |
|---|---|---|
| 手机识别成 `EXTERNAL_STYLUS` / 只有 `ABS_PRESSURE` | 用了 Pen (0x02) 顶层集合 + Digitizer 页 X/Y | 改用 Touch Screen (0x0D:0x04) + Contact ID (0x51) + Generic Desktop X/Y；见 `report-descriptor.md` |
| `dumpsys input` 里根本没有 `ESP32S3-HID` | 没连上/没配对；或广播名不对 | 串口看 `# ble connected`；`STATUS` 看 `connected=1`；确认 `DEVICE_NAME` |
| 描述符改了但行为没变 | Android 缓存旧 descriptor | 取消配对 → 重新配对 |
| `ERR touch_not_ready` | 触摸报告未订阅 | 重新配对；`STATUS` 确认 `touch=1` |
| `ERR not_ready` | 键盘/鼠标/Consumer 未订阅完 | 等 `# phone ready (subscribed)`，或重配 |
| `TOUCH` 落点整体偏移/缩放 | `TOUCH_W/H` 与手机分辨率不一致 | 改固件宏重烧（默认 1080×2400） |
| `TOUCH` 偶尔没点到（点空） | 手机正在动画/列表滚动；或 hold 太短 | 加 `WAIT`/重试；`TOUCH x y 80` 提高按住时间 |
| 鼠标点击漂移（旧鼠标模式） | Android `VelocityControl` 加速（报告间隔 <40ms） | 用绝对触摸；旧模式 `step=110 gap=150ms` |
| 延迟高 / 偶发 300ms | BLE 信号弱（RSSI < -75）、没请求快连接参数、Wi-Fi 省电 | 挪近路由器/手机；确认 `mtu=517 itv≤12`；`WiFi.setSleep(false)` |
| 连接几秒就断 | 供电不足 / 手机省电限制 / 距离太远 | 换 USB 口/线；关闭手机对蓝牙的后台限制 |
| 手机搜不到 `ESP32S3-HID` | 板子没广播（已连别的设备/复位中） | 串口看 `# advertising again`；关开手机蓝牙；删旧配对重配 |
| 编译报 `secrets.h` 首行错误 | 模板首行 `#` 注释被当预处理指令 | 首行改 `//` 注释（本技能模板已修） |
| `pio run -t upload` 找不到串口 | 驱动/线/端口 | 装 CH343 驱动；`pio device list`；`--upload-port COMx` |
| 上传失败 `Failed to connect` | 没进下载模式或串口被占用 | 关掉串口监视器；按住 BOOT 再点 RST；降 `--baud 115200` |
| 打开串口后板子重启、手机要重连 | monitor 的 DTR/RTS 触发复位（正常现象） | 等 1~3 秒自动回连；`STATUS` 确认 |
| `TEXT` 返回 `ERR unsupported_char_at_N` | 输入了非 ASCII（中文/全角） | HID 键盘只能 ASCII；中文用输入法/剪贴板 |
| `ASK` 卡住几秒 | 板端大模型同步调用（1~5 秒，超时 90 秒） | 正常；期间其他指令排队，可改 `MODEL` 或改用直接指令 |
| Wi-Fi 连不上 | ESP32-S3 只支持 2.4GHz；密码错；AP 隔离 | 用 2.4G SSID；串口 `WIFI <ssid> <pass>` 重设；关路由器 AP 隔离 |
| 网页/TCP 81 打不开 | 板子没连 Wi-Fi / IP 变了 | 串口看 `# web ui: http://<ip>/`；用 `WIFI` 查 IP；`http://esp32hid.local/` |
| 刷了发布固件后没 Wi-Fi/模型 | 发布固件用占位 `secrets.h` 编译 | 串口 `WIFI <ssid> <pass>`、`MODEL <名>` 写入 NVS |

## 三、常见坑详解

### 1. Pen 描述符为什么被识别成 External Stylus

Android 内核 4.14 的 `hid-multitouch` 只在 `field->application == HID_DG_TOUCHSCREEN` 时设置 `INPUT_MT_DIRECT`；而 `hid-core` 只在看到非恒定 `Contact ID` 时才把设备归入 `HID_GROUP_MULTITOUCH` 去绑定 `hid-multitouch`。`Pen (0x02)` 顶层集合走的是 `hid-input` 的通用指针/手写笔路径，Digitizer 页的 `0x30/0x31` 是压力不是坐标。所以必须同时改三处（顶层集合 Usage、Contact ID、X/Y 的 Usage Page），少一处都不行。

### 2. 为什么必须重新配对

Android 的 `BluetoothHidDevice` / `hidraw` 在配对（bonding）时读取并缓存 report descriptor，重连时直接复用缓存。改描述符后只断开重连，`dumpsys input` 里还是旧的 `Classes`。必须「取消配对 → 重新配对」，让系统重新解析描述符。

### 3. `BLE.setMTU(517)` 的时机

arduino-esp32 4.x 的 `BLE.setMTU()` 必须在连接建立前调用（广播之前）。连接后再调用不会触发 MTU 交换。`STATUS` 里 `mtu` 字段可以确认是否 517；若只有 23/247，检查调用位置。

### 4. `updateConnParams` 不要在 BLE 回调里调用

`onConnect` 回调运行在 BLE 协议栈上下文，直接调 `updateConnParams` 可能失败或卡死。固件做法：回调里只置 `g_fastConnPending = true`，回到 `loop()` 再发请求（`BLEConnParams{6,12,0,200}`）。

### 5. `secrets.example.h` 首行不能是 `#`

C/C++ 预处理里 `#` 开头的行会被当成预处理指令；模板首行如果写 `# 复制为 secrets.h`，编译会报 `invalid preprocessing directive`。首行用 `//` 注释。

### 6. 串口监视器导致复位

打开串口（PlatformIO `device monitor`）时 DTR/RTS 电平变化会让 ESP32 复位一次，重启后 1~3 秒重新广播，已绑定手机一般会自动回连。若没回连，等 5 秒或重开手机蓝牙。

### 7. 网页与 TCP 81 没有鉴权

`/raw`、`/ask`、TCP 81 任何局域网设备都能连。只在自己可信的局域网使用，不要在路由器上把 80/81 端口映射到公网。

### 8. iOS 的边界

BLE HID 键盘/鼠标在 iOS 上可用（鼠标需在「辅助功能 → 触控 → 辅助触控」开启），但触摸屏（Report ID 4）在 iOS 上未验证；iOS 也不会像 Android 那样把 Digitizer 描述符映射成系统触屏。需要控制 iOS 时用键盘/鼠标指令。

### 9. 中文输入

HID 键盘只能发 usage 码（ASCII），无法直接输入中文。可行做法：手机输入法拼音、系统搜索入口（`MEDIA ac_search`）、剪贴板（需要手机端配合）。`TEXT` 遇到非 ASCII 会返回 `ERR unsupported_char_at_<位置>`。
