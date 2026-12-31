# Report Map 与 Android「真触屏」识别条件

固件 `firmware/src/main.cpp` 的 `kReportMap[]` 是一个**复合 HID 设备**描述符：一个 BLE HID 服务里放 4 个顶层集合（键盘 / 鼠标 / Consumer Control / Touch Screen），用 Report ID 1~4 区分。主机（Android）配对后会自动为每个 Input Report 建立独立的输入设备节点。

## 一、Report ID 与报告长度

| Report ID | 顶层集合 | 输入报告长度 | 说明 |
|---|---|---|---|
| 1 | Generic Desktop / Keyboard | 8 字节 | 修饰键 1B + 保留 1B + 6 个键码；另有 1 字节 LED Output Report |
| 2 | Generic Desktop / Mouse | 4 字节 | 按键 1B + X 1B + Y 1B + Wheel 1B（相对位移，-127..127） |
| 3 | Consumer / Consumer Control | 2 字节 | 16 位 usage（媒体键、系统键） |
| 4 | Digitizer / Touch Screen | 6 字节 | Tip Switch + Contact ID + X/Y 16 位绝对坐标 |

## 二、触摸屏描述符（重点）

```c
// ---------- Touch Screen (Report ID 4) ----------
// 单点绝对坐标触摸。必须同时满足两个条件 Android(kernel 4.14 hid-multitouch) 才会按真触屏处理：
//  1) 应用集合用 Usage (Touch Screen 0x04) → hid-multitouch 置 INPUT_MT_DIRECT → INPUT_PROP_DIRECT；
//  2) 带非恒定输入的 Contact Identifier (0x51) → hid-core 扫描把设备归入 HID_GROUP_MULTITOUCH，
//     从而绑定 hid-multitouch 驱动（hid-input 自身不会置 INPUT_PROP_DIRECT）。
// X/Y 必须切回 Generic Desktop 页 (0x01:0x30/0x31)，否则 0x0D 页的 0x30/0x31 是 Tip/Barrel Pressure。
// 报告 6 字节：[tip:1 + 7bit 填充][contactId:8][X:16 LE][Y:16 LE]
0x05, 0x0D,        // Usage Page (Digitizer)
0x09, 0x04,        // Usage (Touch Screen)
0xA1, 0x01,        // Collection (Application)
0x85, 0x04,        // Report ID (4)
0x09, 0x22,        //   Usage (Finger)
0xA1, 0x02,        //   Collection (Logical)
0x09, 0x42,        //     Usage (Tip Switch)
0x15, 0x00,        //     Logical Minimum (0)
0x25, 0x01,        //     Logical Maximum (1)
0x75, 0x01,        //     Report Size (1)
0x95, 0x01,        //     Report Count (1)
0x81, 0x02,        //     Input (Data,Var,Abs)       ← tip 位
0x75, 0x07,        //     Report Size (7)
0x95, 0x01,        //     Report Count (1)
0x81, 0x03,        //     Input (Const)              ← 7 位填充
0x09, 0x51,        //     Usage (Contact Identifier)
0x25, 0x7F,        //     Logical Maximum (127)
0x75, 0x08,        //     Report Size (8)
0x95, 0x01,        //     Report Count (1)
0x81, 0x02,        //     Input (Data,Var,Abs)       ← 非恒定 Contact ID（关键）
0x05, 0x01,        //     Usage Page (Generic Desktop) ← 必须切回 0x01 页
0x09, 0x30,        //     Usage (X)
0x09, 0x31,        //     Usage (Y)
0x15, 0x00,        //     Logical Minimum (0)
0x26, 0xFF, 0x7F,  //     Logical Maximum (32767)
0x75, 0x10,        //     Report Size (16)
0x95, 0x02,        //     Report Count (2)
0x81, 0x02,        //     Input (Data,Var,Abs)       ← X、Y 各 16 位小端
0xC0,              //   End Collection
0xC0,              // End Collection
```

### 为什么是这三个条件（Android 内核 4.14 源码逻辑）

1. **`hid_scan_input_usage()`（`drivers/hid/hid-core.c`）**：扫描报告描述符里的 Input 字段时，若看到 **非恒定** 的 `HID_DG_CONTACTID (0x0D:0x51)`，就把 `hdev->group = HID_GROUP_MULTITOUCH`。总线驱动据此优先绑定 `hid-multitouch`；如果只有 `hid-input`，它不会给设备置 `INPUT_PROP_DIRECT`。
2. **`mt_touch_input_mapping()`（`drivers/hid/hid-multitouch.c`）**：只有 `field->application == HID_DG_TOUCHSCREEN (0x0D:0x04)`（即应用集合的 Usage 是 Touch Screen），才设置 `INPUT_MT_DIRECT`，最终在 input 设备上得到 `INPUT_PROP_DIRECT`。
3. **X/Y 的 Usage Page**：`0x0D` 页里的 `0x30/0x31` 是 Tip Pressure / Barrel Pressure，不是坐标；绝对坐标必须在 **Generic Desktop（0x01）页** 的 `0x30 (X)` / `0x31 (Y)`。

### 反例：Pen 描述符为什么不行

最早版本用了：

```
0x05, 0x0D, 0x09, 0x02, 0xA1, 0x01,   // Digitizer / Pen（顶层集合）
...
0x05, 0x0D, 0x09, 0x30, 0x09, 0x31,   // Digitizer 页的 0x30/0x31（其实是 Tip/Barrel Pressure）
```

手机端结果（`dumpsys input`）：

```
Device 6: ESP32S3-HID
  Classes: CURSOR | JOYSTICK | EXTERNAL_STYLUS | EXTERNAL
  Sources: ...
  (只有 ABS_PRESSURE / ABS_VOLUME / ABS_MISC，没有 ABS_X / ABS_Y)
```

- 被当成 **External Stylus 指针类**，不是 `TOUCH` 类，没有 `ABS_MT_POSITION_X/Y`；
- 发 `notify` 后屏幕无任何反应（点不动）；
- 改成 Touch Screen 描述符后还需**重新配对**才生效（见第五节）。

## 三、6 字节触摸报告与坐标换算

```c
// 绝对坐标触摸报告：tip=1 按下 / tip=0 抬起；6 字节 [tip+pad][contactId=1][X:16][Y:16]
static void touchSend(bool tip, int x, int y) {
  if (!g_connected) return;
  uint16_t rx = touchRawX(x), ry = touchRawY(y);
  uint8_t r[6] = {(uint8_t)(tip ? 0x01 : 0x00), 0x01,
                  (uint8_t)(rx & 0xFF), (uint8_t)(rx >> 8),
                  (uint8_t)(ry & 0xFF), (uint8_t)(ry >> 8)};
  g_touch.setValue(r, sizeof(r));
  g_touch.notify();
  g_touchDown = tip;
}
```

- 像素 → 逻辑量程：`raw = x * 32767 / (TOUCH_W - 1)`，`TOUCH_W=1080`、`TOUCH_H=2400`（固件顶部宏，按手机分辨率改）。
- 点击 = `touchSend(true, x, y)` → `delay(holdMs)`（默认 35ms）→ `touchSend(false, x, y)`。
- 拖动 = 按下 → 按 `ms/steps` 线性插值发 `touchSend(true, xi, yi)` → 终点抬起。
- `contactId` 固定填 1 即可（单点）；Android 会映射成 Slot 0。
- 不要发「只改坐标不抬起」的悬空状态：流程结束务必 `tip=0`；固件 `CLEAR` 指令会补发抬起。

## 四、手机端验证输出（Android 12 实测）

`dumpsys input` 里期望看到（设备名 `ESP32S3-HID`，event 节点编号因机而异）：

```
Device 7: ESP32S3-HID
  IsExternal: true
  Classes: TOUCH | TOUCH_MT | EXTERNAL
  ...
  Touch Input Mapper:
    GestureMode: MULTI_TOUCH
    DeviceType: TOUCH_SCREEN
    ...
    (mode - DIRECT / Mode: DIRECT，且 input props 含 INPUT_PROP_DIRECT)
```

`getevent -pl` 里期望看到：

```
add device 7: /dev/input/event7
  name:     "ESP32S3-HID"
  events:
    ABS (0003): ABS_X ...
                ABS_MT_POSITION_X : value 0, min 0, max 32767
                ABS_MT_POSITION_Y : value 0, min 0, max 32767
    KEY (0001): BTN_TOUCH
  input props:
    INPUT_PROP_DIRECT
```

`getevent` 实测（发送 `TOUCH 300 300`、`TOUCH 900 900`、`TOUCH 1500 1500` 后的原始事件）：

```
ABS_MT_POSITION_X 00002396   (300 → 9110 ≈ 300*32767/1079)
ABS_MT_POSITION_Y 0000300c
BTN_TOUCH DOWN
...
BTN_TOUCH UP
```

像素映射校验：`300→9110`、`900→12292`、`1500→20487`（`x*32767/1079` 四舍五入），与 `TOUCH x y` 参数一致，说明坐标链路无偏移。

## 五、改描述符后的重新配对

Android 在配对时缓存 HID report descriptor；只断开重连不会重新读取。流程：

1. 烧录新固件，串口确认 `# READY (BLE advertising as ESP32S3-HID)`；
2. 手机：设置 → 蓝牙 → `ESP32S3-HID` → **取消配对**（忘记设备）；
3. 重新扫描并配对（Just Works，无 PIN）；
4. 串口出现 `# ble connected` 与 `# phone ready (subscribed)`；
5. `STATUS` 应返回 `connected=1 ready=1 touch=1 kb=1 mouse=1 cons=1`；
6. 再用 `python scripts/verify_hid.py` 确认 `TOUCH_SCREEN / DIRECT`。

## 六、键盘 / 鼠标 / Consumer 描述符要点

- **键盘（ID 1）**：标准 Boot Keyboard 布局——修饰键 8 位（bit0 左 Ctrl … bit7 右 GUI）+ 1 字节保留 + 6 字节键码；`Output Report` 1 字节用于接收手机键盘 LED 状态。`TEXT` 指令把 ASCII 映射成「Shift + usage」逐字发送，每个字符后回空报告。
- **鼠标（ID 2）**：3 个按键位 + 5 位填充 + X/Y/Wheel 三个**相对** 8 位有符号数（-127..127）。移动超过 127 要分多次报告；Android 有指针加速，见 `latency.md`。
- **Consumer（ID 3）**：16 位 usage 数组（Logical Min 0 / Max 1023），`MEDIA` 指令按下后回 0。常用：`0xCD` 播放暂停、`0xB5` 下一曲、`0xE9` 音量+、`0xEA` 音量-、`0x223` 主屏（AC Home）、`0x224` 返回（AC Back）。
- 顶层集合的 Usage Page 必须是 Generic Desktop（键盘 `0x06`、鼠标 `0x02`），否则 Android 的 `hid-input` 不会映射成键盘/鼠标输入设备。
- 广播时 `adv.setAppearance(BLE_APPEARANCE_HID_GENERIC)`，并确保 HID 服务 UUID 在广播包里（`BLEHIDDevice` 自动加入）。
