# 指令协议、控制通道与构建烧录

固件 `firmware/src/main.cpp` 对外提供四条控制通道，**指令集完全相同**（每条指令一行、`\n` 结尾，固件回 `OK` / `ERR <原因>` 或 `OK k=v ...`；日志行以 `#` 开头）：

| 通道 | 地址/方式 | 适用场景 |
|---|---|---|
| 串口 | 115200 8N1，行协议 | 首次调试、看启动日志、无 Wi-Fi 环境 |
| HTTP `/raw` | `GET/POST http://<板子IP>/raw?cmd=...`（POST 用 `cmd=` 表单） | 兜底、临时 curl 测试 |
| **TCP 81 长连接（推荐）** | 连 `<板子IP>:81`，保持连接，每行一条指令，读到 `\n` 立即执行并回一行 | 自动化、低延迟（`hidctl.py` 默认走它） |
| 网页 | `http://<板子IP>/` 或 `http://esp32hid.local/` | 手工点按/输入自然语言任务 |

其他 HTTP 接口：

| 接口 | 方法 | 返回 |
|---|---|---|
| `/status` | GET | `{"wifi":true,"ssid":"...","ip":"...","rssi":-55,"ble":true,"ready":true,"touch":true,"model":"..."}` |
| `/ask?q=<任务>` | GET / POST | 固件调大模型并执行，返回 `{"ok":true,"n":2,"log":"...","err":""}` |
| `/raw?cmd=<指令>` | GET / POST | `{"reply":"OK"}` |

## 一、指令表

| 指令 | 参数 | 说明 |
|---|---|---|
| `PING` | — | 回 `PONG` |
| `STATUS` | — | 回 `OK connected=.. ready=.. touch=.. kb=.. mouse=.. cons=.. wifi=.. mtu=.. itv=.. lat=.. rssi=..` |
| `TOUCH` | `<x> <y> [holdMs]` | 绝对坐标点击；像素坐标按 `TOUCH_W×TOUCH_H` 映射到 0..32767；默认按住 35ms，`hold≥500` 即长按；hold 上限 30000 |
| `HOLD` | `<x> <y> [ms]` | 长按，默认 700ms（等价 `TOUCH` 带 hold） |
| `DRAG` | `<x1> <y1> <x2> <y2> [ms] [steps]` | 按下 → 线性插值滑到终点 → 抬起；默认 240ms / 12 步；ms 20..15000，steps 2..120 |
| `TEXT` | `<ascii>` | 逐字输入 ASCII（字母/数字/半角符号/空格）；非 ASCII 回 `ERR unsupported_char_at_<i>` |
| `KEY` | `<键名>` 或 `<修饰>+<键>` | 按键/组合键，如 `KEY enter`、`KEY ctrl+a`、`KEY gui+tab` |
| `MEDIA` | `<媒体名>` | 媒体/系统键，如 `MEDIA volup`、`MEDIA ac_home`、`MEDIA ac_back` |
| `MOVE` | `<dx> <dy> [step gap]` | 鼠标相对移动；不带 step 为快速模式（127px/8ms，只适合归零）；带 step gap 为分步限速移动（整段一次请求完成） |
| `TAP` | `<dx> <dy> [step gap] [button]` | 分步移动并单击（一次请求） |
| `CLICK` | `<left\|right\|middle> [n]` | 点击，n 默认 1（上限 20） |
| `DOWN` / `UP` | `<left\|right\|middle>` | 按下/松开鼠标键 |
| `SWIPE` | `<dx> <dy> [ms]` | 按住左键拖动（列表滑动），默认 400ms |
| `SCROLL` | `<n>` | 滚轮，正上负下，范围 -100..100 |
| `SEQ` | `<cmd1>;<cmd2>;...` | 顺序执行多条指令，遇 `ERR` 即停；不可嵌套 `SEQ` |
| `WAIT` | `<ms>` | 等待（上限 60000） |
| `CLEAR` | — | 松开所有键盘键、鼠标键，并抬起进行中的触摸 |
| `SCRIPT` | — | 执行固件 `runScript()` 预设脚本（BOOT 键 GPIO0 也会触发） |
| `WIFI` | 无 / `<ssid> <pass>` / `clear` | 查看 / 保存并连接 / 清除 Wi-Fi（存 NVS） |
| `MODEL` | 无 / `<模型名>` | 查看 / 切换大模型（存 NVS） |
| `NET` | — | 网络与模型配置概览（不显示 Key） |
| `ASK` | `<自然语言>` | 固件调大模型生成指令数组并执行（白名单校验） |

### 键名表

`enter return esc escape backspace bksp tab space capslock f1..f12 printscreen scrolllock pause insert home pageup delete del end pagedown right left down up numlock menu power`，或 `0xNN` 十六进制 usage。

修饰键：`ctrl lctrl shift lshift alt lalt gui meta win super rctrl rshift ralt rgui`（可叠加，如 `ctrl+shift+a`）。

媒体名：`play_pause playpause next prev stop mute volup volume_up voldown volume_down ac_home home_ac ac_back ac_search search brightness_up brightness_down`。

### STATUS 字段

```
OK connected=1 ready=1 touch=1 kb=1 mouse=1 cons=1 wifi=1 mtu=517 itv=12 lat=6 rssi=-66
```

- `connected`：BLE 已连接；`ready`：键盘/鼠标/Consumer 三个报告都已被订阅
- `touch`：触摸报告（Report ID 4）已被订阅 —— `TOUCH/HOLD/DRAG` 要求 `touch=1`，否则 `ERR touch_not_ready`
- `mtu`：协商后的 ATT MTU（`BLE.setMTU(517)` 生效时 517）；`itv`/`lat`：当前连接间隔（ms 单位 1.25ms 的倍数）/ latency；`rssi`：BLE 信号强度

### 常见错误码

| 回复 | 含义 |
|---|---|
| `ERR not_connected` | 手机没连上 |
| `ERR touch_not_ready` | 触摸报告未被订阅（重新配对/等 `phone ready`） |
| `ERR not_ready` | 键盘/鼠标/Consumer 未订阅完 |
| `ERR args` | 参数不足或格式错 |
| `ERR unknown_key` / `ERR unknown_media` | 键名/媒体名不在表中 |
| `ERR move_too_long` | `MOVE/TAP` 分步总时长超过 9 秒，减小距离或步数 |
| `ERR nested_seq` | `SEQ` 里嵌套 `SEQ` |
| `ERR llm_bad_cmd` / `llm_bad_plan` / `llm_no_plan` | 大模型返回的指令不在白名单 / 不是 JSON 数组 / 空计划 |

## 二、`scripts/hidctl.py` 用法

```bash
export ESP32_HOST=192.168.1.50      # 或 esp32hid.local（默认）；也可每条命令前加 ESP32_HOST=...
export ESP32_PORT=81                # 默认 81

python hidctl.py status
python hidctl.py touch 540 1200             # 点击
python hidctl.py hold 540 1200 800          # 长按 800ms
python hidctl.py drag 540 800 540 1980 200 12   # 上滑（列表滚动）
python hidctl.py text "hello 123"
python hidctl.py key enter
python hidctl.py key ctrl+a
python hidctl.py media ac_home
python hidctl.py ping
python hidctl.py raw "TOUCH 540 1200"       # 任意固件指令

# 旧鼠标接口（保留兼容；自动化优先用绝对触摸）
python hidctl.py home | where | move 400 600 | click 400 600 | swipe 0 -400 400
```

- **快速通道**：默认走 TCP 81 长连接（`TCP_NODELAY`），失败后 60 秒内直接回退 HTTP `/raw`，避免每条指令都等 TCP 超时。
- **环境变量**：`ESP32_HOST`（默认 `esp32hid.local`）、`ESP32_PORT`（默认 `81`）。
- 旧鼠标接口在脚本目录 `.cursor.json` 记录光标位置（只走增量）；`home` 会发 `MOVE 5000 5000` 归零。`W, H = 1080, 2400` 只影响旧接口的坐标钳制，换分辨率可改。

## 三、编译与烧录

环境：PlatformIO Core 6.x + `espressif32` 平台 + arduino-esp32 4.x（新统一 BLE 库，`#include <BLE.h>`）+ `bblanchon/ArduinoJson`（`platformio.ini` 已声明）。

```bash
cd firmware
cp include/secrets.example.h include/secrets.h     # 填 Wi-Fi / 大模型（只用 HID 可留占位）
pio run                                             # 编译
pio run -t upload                                   # 烧录（自动探测串口）
pio run -t upload --upload-port COM5                # 多串口时指定
pio device monitor                                  # 115200 看日志（会复位板子）
```

`platformio.ini` 关键项：`board = esp32-s3-devkitc-1`、`board_upload.flash_size = 16MB`、`board_build.partitions = huge_app.csv`、`-DARDUINO_USB_CDC_ON_BOOT=0`（USB 口当串口用 CH343 等外置 USB-UART）。

### 生成合并镜像 / esptool 烧录

PlatformIO 构建产物在 `.pio/build/esp32s3/`。合并镜像（bootloader + 分区表 + otadata + app）：

```bash
esptool --chip esp32s3 merge-bin -o esp32-hid-full.bin \
  --flash-mode keep --flash-size keep \
  0x0     .pio/build/esp32s3/bootloader.bin \
  0x8000  .pio/build/esp32s3/partitions.bin \
  0xe000  <framework>/tools/partitions/boot_app0.bin \
  0x10000 .pio/build/esp32s3/firmware.bin
```

烧录（esptool v5 用连字符 `write-flash`，v4 用下划线 `write_flash`）：

```bash
esptool --chip esp32s3 --port COM5 --baud 921600 write-flash 0x0 esp32-hid-full.bin
# 或只升级应用（保留 NVS）
esptool --chip esp32s3 --port COM5 --baud 921600 write-flash 0x10000 .pio/build/esp32s3/firmware.bin
```

### 发布固件前必做：占位编译防密钥泄漏

`secrets.h` 会被编译进固件二进制（字符串常量）。要公开/分发固件时：

```bash
cp include/secrets.h /tmp/secrets.real.h          # 备份真实配置
cp include/secrets.example.h include/secrets.h    # 换占位模板
pio run                                            # 用占位配置重新编译
cp /tmp/secrets.real.h include/secrets.h          # 立刻还原
grep -a -c -E "你的WiFi密码|sk-真实key前缀" .pio/build/esp32s3/firmware.bin   # 应为 0
```

刷了占位固件后，用串口 `WIFI <ssid> <密码>`、`MODEL <模型名>` 写入 NVS（掉电不丢，优先于 `secrets.h`）。

## 四、固件可调宏（`src/main.cpp` 顶部）

| 宏 | 默认 | 说明 |
|---|---|---|
| `DEVICE_NAME` | `"ESP32S3-HID"` | BLE 广播名（手机蓝牙里显示的名字；改后 `verify_hid.py --name` 同步） |
| `TOUCH_W` / `TOUCH_H` | `1080` / `2400` | 手机分辨率；`TOUCH x y` 的像素坐标按它映射到 0..32767 |
| `TOUCH_TCP_PORT` | `81`（`WEB_PORT+1`） | TCP 长连接端口 |
| `WEB_PORT` | `80` | 网页与 HTTP `/raw` 端口 |
| `MDNS_NAME` | `"esp32hid"` | mDNS 名，`http://esp32hid.local/` |
| `AUTO_RUN_SCRIPT_ON_CONNECT` | `0` | 1 = 手机订阅就绪后自动执行 `runScript()`（默认关，避免重连乱打字） |
| `BUTTON_PIN` | `0` | 板载 BOOT 键（GPIO0），按下执行 `runScript()` |

## 五、配对与回连

- 安全参数：`NoInputNoOutput` + `bonding=true, mitm=false, sc=true`（Just Works + LE Secure Connections + 绑定）。
- 首次：手机蓝牙扫描 `ESP32S3-HID` → 点击配对（无 PIN 弹窗）。
- 配对后手机自动订阅 4 个输入报告，串口打印 `# phone ready (subscribed)`。
- 之后板子在线、手机蓝牙开着会自动回连；断线后固件自动重新广播（`# advertising again`）。
- **升级固件改了 Report Map 必须取消配对重配**（见 `report-descriptor.md` 第五节）。
