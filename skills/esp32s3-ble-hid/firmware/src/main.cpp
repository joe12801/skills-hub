/*
 * ESP32-S3 BLE HID 复合设备：蓝牙键盘 + 蓝牙鼠标 + 媒体/系统遥控器
 * 用于控制 Android 手机（手机无需装 App，系统蓝牙里配对即可）。
 *
 * 触发方式：
 *   1. 串口 ASK <任务>  -> 固件自己连 Wi-Fi 调大模型，生成 HID 指令并执行
 *   2. 浏览器打开 http://<板子IP>/ -> 输入任务或直接发 HID 指令（固件内置网页）
 *   3. 串口直接发 HID 指令（TEXT/KEY/MEDIA/...），PC 端 tools/agent.py 或手工发送
 *   4. 按板载 BOOT 键(GPIO0) -> 执行预设脚本 runScript()
 *
 * 串口指令见 README.md；每条指令以 \n 结尾，固件回 OK / ERR <原因>。
 */

#include <Arduino.h>
#include <BLE.h>      // arduino-esp32 4.0 新版统一 BLE 库（含 BLEHIDDevice / BLESecurity / BLEAdvertising）
#include <WiFi.h>
#include <HTTPClient.h>
#include <WebServer.h>
#include <ESPmDNS.h>
#include <Preferences.h>
#include <ArduinoJson.h>
#include <vector>
#include "secrets.h"  // 本地密钥：Wi-Fi / 大模型地址与 Key（勿公开）

// ============================ 配置 ============================
#define DEVICE_NAME                 "ESP32S3-HID"
#define DEVICE_MANUFACTURER         "Espressif"
#define AUTO_RUN_SCRIPT_ON_CONNECT  0        // 手机就绪后自动跑预设脚本(1=开；默认关，避免每次重连都在手机上乱打字)
#define BUTTON_PIN                  0        // 板载 BOOT 键 = GPIO0，低电平有效

// Wi-Fi / 大模型 / 网页
#define WEB_PORT                    80
#define MDNS_NAME                   "esp32hid"   // http://esp32hid.local/
#define WIFI_CONNECT_TIMEOUT_MS     15000
#define LLM_HTTP_TIMEOUT_MS         90000

// HID Report ID
enum {
  REPORT_ID_KEYBOARD = 1,
  REPORT_ID_MOUSE    = 2,
  REPORT_ID_CONSUMER = 3,
  REPORT_ID_TOUCH    = 4,   // Digitizer Pen 单点绝对触摸（Android 识别为真触屏）
};

// 触摸数位板逻辑量程（与手机分辨率无关，固件内部按 1080x2400 像素线性映射）
#define TOUCH_W 1080
#define TOUCH_H 2400
#define TOUCH_RAW_MAX 32767
#define TOUCH_TCP_PORT 81   // 快速命令通道：长连接、按行分包、零等待触发

// 鼠标按键位
#define MOUSE_LEFT   0x01
#define MOUSE_RIGHT  0x02
#define MOUSE_MIDDLE 0x04

// 键盘修饰键位
#define MOD_LCTRL   0x01
#define MOD_LSHIFT  0x02
#define MOD_LALT    0x04
#define MOD_LGUI    0x08
#define MOD_RCTRL   0x10
#define MOD_RSHIFT  0x20
#define MOD_RALT    0x40
#define MOD_RGUI    0x80

// ======================= HID Report Map =======================
// 一个复合设备里放 3 个顶层集合：键盘(ID1, 8字节) / 鼠标(ID2, 4字节) / 媒体键(ID3, 2字节)
static const uint8_t kReportMap[] = {
    // ---------- Keyboard (Report ID 1) ----------
    0x05, 0x01,        // Usage Page (Generic Desktop)
    0x09, 0x06,        // Usage (Keyboard)
    0xA1, 0x01,        // Collection (Application)
    0x85, REPORT_ID_KEYBOARD, // Report ID (1)
    0x05, 0x07,        //   Usage Page (Key Codes)
    0x19, 0xE0,        //   Usage Minimum (224)
    0x29, 0xE7,        //   Usage Maximum (231)
    0x15, 0x00,        //   Logical Minimum (0)
    0x25, 0x01,        //   Logical Maximum (1)
    0x75, 0x01,        //   Report Size (1)
    0x95, 0x08,        //   Report Count (8)
    0x81, 0x02,        //   Input (Data,Var,Abs)  -> 修饰键字节
    0x95, 0x01,        //   Report Count (1)
    0x75, 0x08,        //   Report Size (8)
    0x81, 0x01,        //   Input (Const)         -> 保留字节
    0x95, 0x05,        //   Report Count (5)
    0x75, 0x01,        //   Report Size (1)
    0x05, 0x08,        //   Usage Page (LEDs)
    0x19, 0x01,        //   Usage Minimum (1)
    0x29, 0x05,        //   Usage Maximum (5)
    0x91, 0x02,        //   Output (Data,Var,Abs) -> 键盘 LED
    0x95, 0x01,        //   Report Count (1)
    0x75, 0x03,        //   Report Size (3)
    0x91, 0x01,        //   Output (Const)        -> LED 填充
    0x95, 0x06,        //   Report Count (6)
    0x75, 0x08,        //   Report Size (8)
    0x15, 0x00,        //   Logical Minimum (0)
    0x25, 0x65,        //   Logical Maximum (101)
    0x05, 0x07,        //   Usage Page (Key Codes)
    0x19, 0x00,        //   Usage Minimum (0)
    0x29, 0x65,        //   Usage Maximum (101)
    0x81, 0x00,        //   Input (Data,Array)    -> 6 个按键码
    0xC0,              // End Collection

    // ---------- Mouse (Report ID 2) ----------
    0x05, 0x01,        // Usage Page (Generic Desktop)
    0x09, 0x02,        // Usage (Mouse)
    0xA1, 0x01,        // Collection (Application)
    0x85, REPORT_ID_MOUSE, // Report ID (2)
    0x09, 0x01,        //   Usage (Pointer)
    0xA1, 0x00,        //   Collection (Physical)
    0x05, 0x09,        //     Usage Page (Buttons)
    0x19, 0x01,        //     Usage Minimum (1)
    0x29, 0x03,        //     Usage Maximum (3)
    0x15, 0x00,        //     Logical Minimum (0)
    0x25, 0x01,        //     Logical Maximum (1)
    0x95, 0x03,        //     Report Count (3)
    0x75, 0x01,        //     Report Size (1)
    0x81, 0x02,        //     Input (Data,Var,Abs) -> 左/右/中键
    0x95, 0x01,        //     Report Count (1)
    0x75, 0x05,        //     Report Size (5)
    0x81, 0x01,        //     Input (Const)        -> 填充
    0x05, 0x01,        //     Usage Page (Generic Desktop)
    0x09, 0x30,        //     Usage (X)
    0x09, 0x31,        //     Usage (Y)
    0x09, 0x38,        //     Usage (Wheel)
    0x15, 0x81,        //     Logical Minimum (-127)
    0x25, 0x7F,        //     Logical Maximum (127)
    0x75, 0x08,        //     Report Size (8)
    0x95, 0x03,        //     Report Count (3)
    0x81, 0x06,        //     Input (Data,Var,Rel) -> X, Y, Wheel
    0xC0,              //   End Collection
    0xC0,              // End Collection

    // ---------- Consumer Control (Report ID 3) ----------
    0x05, 0x0C,        // Usage Page (Consumer)
    0x09, 0x01,        // Usage (Consumer Control)
    0xA1, 0x01,        // Collection (Application)
    0x85, REPORT_ID_CONSUMER, // Report ID (3)
    0x15, 0x00,        //   Logical Minimum (0)
    0x26, 0xFF, 0x03,  //   Logical Maximum (1023)
    0x19, 0x00,        //   Usage Minimum (0)
    0x2A, 0xFF, 0x03,  //   Usage Maximum (1023)
    0x75, 0x10,        //   Report Size (16)
    0x95, 0x01,        //   Report Count (1)
    0x81, 0x00,        //   Input (Data,Array)
    0xC0,              // End Collection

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
    0x85, REPORT_ID_TOUCH, // Report ID (4)
    0x09, 0x22,        //   Usage (Finger)
    0xA1, 0x02,        //   Collection (Logical)
    0x09, 0x42,        //     Usage (Tip Switch)
    0x15, 0x00,        //     Logical Minimum (0)
    0x25, 0x01,        //     Logical Maximum (1)
    0x75, 0x01,        //     Report Size (1)
    0x95, 0x01,        //     Report Count (1)
    0x81, 0x02,        //     Input (Data,Var,Abs)
    0x75, 0x07,        //     Report Size (7)
    0x95, 0x01,        //     Report Count (1)
    0x81, 0x03,        //     Input (Const)
    0x09, 0x51,        //     Usage (Contact Identifier)
    0x25, 0x7F,        //     Logical Maximum (127)
    0x75, 0x08,        //     Report Size (8)
    0x95, 0x01,        //     Report Count (1)
    0x81, 0x02,        //     Input (Data,Var,Abs)
    0x05, 0x01,        //     Usage Page (Generic Desktop)
    0x09, 0x30,        //     Usage (X)
    0x09, 0x31,        //     Usage (Y)
    0x15, 0x00,        //     Logical Minimum (0)
    0x26, 0xFF, 0x7F,  //     Logical Maximum (32767)
    0x75, 0x10,        //     Report Size (16)
    0x95, 0x02,        //     Report Count (2)
    0x81, 0x02,        //     Input (Data,Var,Abs)
    0xC0,              //   End Collection
    0xC0,              // End Collection
};

// ============================ 全局状态 ============================
static BLEServer         g_server;
static BLEHIDDevice*     g_hid    = nullptr;
static BLECharacteristic g_kb;
static BLECharacteristic g_mouse;
static BLECharacteristic g_cons;
static BLECharacteristic g_touch;

static volatile bool g_connected = false;
static volatile bool g_needAdv   = false;
static volatile bool g_autoRan   = false;
static uint8_t       g_mouseButtons = 0;
static uint16_t      g_connHandle = 0xFFFF;
static volatile bool g_fastConnPending = false;
static bool          g_touchDown = false;

// ---------- Wi-Fi / 大模型 / 网页 状态 ----------
static Preferences g_prefs;
static String      g_wifiSsid;
static String      g_wifiPass;
static String      g_llmModel;
static String      g_llmUrl;
static String      g_llmKey;
static bool        g_wifiStarted = false;   // 是否已调用 WiFi.begin
static bool        g_wifiUp      = false;   // 当前是否已连上（用于检测状态变化）
static bool        g_mdnsStarted = false;
static uint32_t    g_wifiRetryAt = 0;
static WebServer   g_web(WEB_PORT);
static bool        g_webStarted  = false;

// ============================ 名称表 ============================
struct NamedCode { const char* name; uint16_t code; };

static const NamedCode kKeyNames[] = {
    {"enter", 0x28}, {"return", 0x28}, {"esc", 0x29}, {"escape", 0x29},
    {"backspace", 0x2A}, {"bksp", 0x2A}, {"tab", 0x2B}, {"space", 0x2C},
    {"capslock", 0x39}, {"f1", 0x3A}, {"f2", 0x3B}, {"f3", 0x3C}, {"f4", 0x3D},
    {"f5", 0x3E}, {"f6", 0x3F}, {"f7", 0x40}, {"f8", 0x41}, {"f9", 0x42},
    {"f10", 0x43}, {"f11", 0x44}, {"f12", 0x45}, {"printscreen", 0x46},
    {"scrolllock", 0x47}, {"pause", 0x48}, {"insert", 0x49}, {"home", 0x4A},
    {"pageup", 0x4B}, {"delete", 0x4C}, {"del", 0x4C}, {"end", 0x4D},
    {"pagedown", 0x4E}, {"right", 0x4F}, {"left", 0x50}, {"down", 0x51},
    {"up", 0x52}, {"numlock", 0x53}, {"menu", 0x65}, {"power", 0x66},
};

static const NamedCode kModifierNames[] = {
    {"ctrl", MOD_LCTRL}, {"lctrl", MOD_LCTRL}, {"shift", MOD_LSHIFT}, {"lshift", MOD_LSHIFT},
    {"alt", MOD_LALT}, {"lalt", MOD_LALT}, {"gui", MOD_LGUI}, {"meta", MOD_LGUI},
    {"win", MOD_LGUI}, {"super", MOD_LGUI}, {"rctrl", MOD_RCTRL}, {"rshift", MOD_RSHIFT},
    {"ralt", MOD_RALT}, {"rgui", MOD_RGUI},
};

static const NamedCode kConsumerNames[] = {
    {"play_pause", 0xCD}, {"playpause", 0xCD}, {"next", 0xB5}, {"prev", 0xB6},
    {"stop", 0xB7}, {"mute", 0xE2}, {"volup", 0xE9}, {"volume_up", 0xE9},
    {"voldown", 0xEA}, {"volume_down", 0xEA}, {"ac_home", 0x223}, {"home_ac", 0x223},
    {"ac_back", 0x224}, {"ac_search", 0x221}, {"search", 0x221},
    {"brightness_up", 0x6F}, {"brightness_down", 0x70},
};

// ============================ 底层发送 ============================
static bool subscribed(const BLECharacteristic& c) {
  return (bool)c && c.getSubscribedCount() > 0;
}

static bool hidReady() {
  return g_connected && subscribed(g_kb) && subscribed(g_mouse) && subscribed(g_cons);
}

static void sendKeyReport(uint8_t mods, uint8_t k0, uint8_t k1 = 0, uint8_t k2 = 0,
                          uint8_t k3 = 0, uint8_t k4 = 0, uint8_t k5 = 0) {
  if (!g_connected) return;
  uint8_t r[8] = {mods, 0, k0, k1, k2, k3, k4, k5};
  g_kb.setValue(r, sizeof(r));
  g_kb.notify();
}

static void releaseAllKeys() {
  sendKeyReport(0, 0, 0, 0, 0, 0, 0);
}

static void keyTap(uint8_t mods, uint8_t usage) {
  sendKeyReport(mods, usage);
  delay(8);
  releaseAllKeys();
  delay(8);
}

static void consumerTap(uint16_t usage) {
  if (!g_connected) return;
  uint8_t r[2] = {(uint8_t)(usage & 0xFF), (uint8_t)(usage >> 8)};
  g_cons.setValue(r, sizeof(r));
  g_cons.notify();
  delay(15);
  uint8_t z[2] = {0, 0};
  g_cons.setValue(z, sizeof(z));
  g_cons.notify();
  delay(15);
}

static bool touchReady() {
  return g_connected && subscribed(g_touch);
}

// 像素坐标 → 数位板逻辑坐标 (0..32767)
static uint16_t touchRawX(int x) {
  if (x < 0) x = 0;
  if (x > TOUCH_W - 1) x = TOUCH_W - 1;
  return (uint16_t)((uint32_t)x * TOUCH_RAW_MAX / (TOUCH_W - 1));
}
static uint16_t touchRawY(int y) {
  if (y < 0) y = 0;
  if (y > TOUCH_H - 1) y = TOUCH_H - 1;
  return (uint16_t)((uint32_t)y * TOUCH_RAW_MAX / (TOUCH_H - 1));
}

// 绝对坐标触摸报告：tip=1 按下 / tip=0 抬起；6 字节 [tip+pad][contactId=1][X:16][Y:16]
static void touchSend(bool tip, int x, int y) {
  if (!g_connected) return;
  uint16_t rx = touchRawX(x), ry = touchRawY(y);
  uint8_t r[6] = {(uint8_t)(tip ? 0x01 : 0x00), 0x01, (uint8_t)(rx & 0xFF), (uint8_t)(rx >> 8),
                  (uint8_t)(ry & 0xFF), (uint8_t)(ry >> 8)};
  g_touch.setValue(r, sizeof(r));
  g_touch.notify();
  g_touchDown = tip;
}

// 点击：按下 → holdMs → 抬起
static void touchTap(int x, int y, int holdMs) {
  touchSend(true, x, y);
  if (holdMs < 1) holdMs = 1;
  delay(holdMs);
  touchSend(false, x, y);
}

// 拖动：按下 p1 → 按 ms 线性插值到 p2 → 抬起（steps 为中间步数，至少 2）
static void touchDrag(int x1, int y1, int x2, int y2, int ms, int steps) {
  if (ms < 20) ms = 20;
  if (steps < 2) steps = 2;
  if (steps > 120) steps = 120;
  touchSend(true, x1, y1);
  delay(12);
  int per = ms / steps;
  if (per < 1) per = 1;
  for (int i = 1; i <= steps; i++) {
    int x = x1 + (int)((long)(x2 - x1) * i / steps);
    int y = y1 + (int)((long)(y2 - y1) * i / steps);
    touchSend(true, x, y);
    delay(per);
  }
  touchSend(false, x2, y2);
}

static void mouseSend(uint8_t buttons, int dx, int dy, int wheel) {
  if (!g_connected) return;
  if (dx > 127) dx = 127;
  if (dx < -127) dx = -127;
  if (dy > 127) dy = 127;
  if (dy < -127) dy = -127;
  if (wheel > 127) wheel = 127;
  if (wheel < -127) wheel = -127;
  uint8_t r[4] = {buttons, (uint8_t)(int8_t)dx, (uint8_t)(int8_t)dy, (uint8_t)(int8_t)wheel};
  g_mouse.setValue(r, sizeof(r));
  g_mouse.notify();
}

static void mouseMove(int dx, int dy) {
  while (dx != 0 || dy != 0) {
    int sx = dx > 127 ? 127 : (dx < -127 ? -127 : dx);
    int sy = dy > 127 ? 127 : (dy < -127 ? -127 : dy);
    mouseSend(g_mouseButtons, sx, sy, 0);
    dx -= sx;
    dy -= sy;
    delay(8);
  }
}

// 分步限速移动：把 (dx,dy) 拆成若干段，每段位移向量长度 <= step，段间隔 gapMs。
// Android 的 PointerVelocityControl 在速度 < lowThreshold(500px/s) 时严格 1:1，
// 所以 PC 端按 step/gap < 500px/s 选参数即可保证落点精确（且一次 HTTP 请求完成整段移动）。
static void mouseMovePaced(int dx, int dy, int step, int gapMs) {
  if (step < 1) step = 1;
  if (step > 127) step = 127;
  if (gapMs < 0) gapMs = 0;
  while (dx != 0 || dy != 0) {
    int sx, sy;
    float len = sqrtf((float)dx * (float)dx + (float)dy * (float)dy);
    if (len <= (float)step) {
      sx = dx;
      sy = dy;
    } else {
      float k = (float)step / len;
      sx = (int)lroundf((float)dx * k);
      sy = (int)lroundf((float)dy * k);
      // 防呆：不能原地踏步，也不能越过剩余量
      if (sx == 0 && sy == 0) {
        if (dx != 0) sx = dx > 0 ? 1 : -1;
        if (dy != 0) sy = dy > 0 ? 1 : -1;
      }
      if (sx > 127) sx = 127; else if (sx < -127) sx = -127;
      if (sy > 127) sy = 127; else if (sy < -127) sy = -127;
      if (dx > 0 && sx > dx) sx = dx; else if (dx < 0 && sx < dx) sx = dx;
      if (dy > 0 && sy > dy) sy = dy; else if (dy < 0 && sy < dy) sy = dy;
    }
    mouseSend(g_mouseButtons, sx, sy, 0);
    dx -= sx;
    dy -= sy;
    if (dx != 0 || dy != 0) delay(gapMs);
  }
}

static void mouseClick(uint8_t button, int count) {
  for (int i = 0; i < count; i++) {
    g_mouseButtons |= button;
    mouseSend(g_mouseButtons, 0, 0, 0);
    delay(10);
    g_mouseButtons &= (uint8_t)~button;
    mouseSend(g_mouseButtons, 0, 0, 0);
    if (i + 1 < count) delay(25);
  }
}

static void mouseScroll(int steps) {
  int dir = steps > 0 ? 1 : -1;
  if (steps < 0) steps = -steps;
  while (steps-- > 0) {
    mouseSend(g_mouseButtons, 0, 0, dir);
    delay(20);
  }
  mouseSend(g_mouseButtons, 0, 0, 0);
}

// 按住左键拖动：dx/dy 为总位移，ms 为持续时间（相当于手指滑动）
static void mouseSwipe(int dx, int dy, int ms) {
  if (ms < 30) ms = 30;
  g_mouseButtons |= MOUSE_LEFT;
  mouseSend(g_mouseButtons, 0, 0, 0);
  delay(20);
  int steps = ms / 10;
  if (steps < 2) steps = 2;
  int sentX = 0, sentY = 0;
  for (int i = 1; i <= steps; i++) {
    int tx = (int)((long)dx * i / steps);
    int ty = (int)((long)dy * i / steps);
    int sx = tx - sentX;
    int sy = ty - sentY;
    sentX = tx;
    sentY = ty;
    while (sx != 0 || sy != 0) {
      int cx = sx > 127 ? 127 : (sx < -127 ? -127 : sx);
      int cy = sy > 127 ? 127 : (sy < -127 ? -127 : sy);
      mouseSend(g_mouseButtons, cx, cy, 0);
      sx -= cx;
      sy -= cy;
      delay(2);
    }
    delay(8);
  }
  delay(20);
  g_mouseButtons &= (uint8_t)~MOUSE_LEFT;
  mouseSend(g_mouseButtons, 0, 0, 0);
  delay(20);
}

// ============================ 文字 -> 按键 ============================
static bool charToKey(char c, uint8_t& mods, uint8_t& usage) {
  mods = 0;
  if (c >= 'a' && c <= 'z') { usage = (uint8_t)(0x04 + (c - 'a')); return true; }
  if (c >= 'A' && c <= 'Z') { usage = (uint8_t)(0x04 + (c - 'A')); mods = MOD_LSHIFT; return true; }
  if (c >= '1' && c <= '9') { usage = (uint8_t)(0x1E + (c - '1')); return true; }
  if (c == '0') { usage = 0x27; return true; }
  switch (c) {
    case '\n': usage = 0x28; return true;
    case '\t': usage = 0x2B; return true;
    case ' ':  usage = 0x2C; return true;
    case '-': usage = 0x2D; return true;
    case '_': usage = 0x2D; mods = MOD_LSHIFT; return true;
    case '=': usage = 0x2E; return true;
    case '+': usage = 0x2E; mods = MOD_LSHIFT; return true;
    case '[': usage = 0x2F; return true;
    case '{': usage = 0x2F; mods = MOD_LSHIFT; return true;
    case ']': usage = 0x30; return true;
    case '}': usage = 0x30; mods = MOD_LSHIFT; return true;
    case '\\': usage = 0x31; return true;
    case '|': usage = 0x31; mods = MOD_LSHIFT; return true;
    case ';': usage = 0x33; return true;
    case ':': usage = 0x33; mods = MOD_LSHIFT; return true;
    case '\'': usage = 0x34; return true;
    case '"': usage = 0x34; mods = MOD_LSHIFT; return true;
    case '`': usage = 0x35; return true;
    case '~': usage = 0x35; mods = MOD_LSHIFT; return true;
    case ',': usage = 0x36; return true;
    case '<': usage = 0x36; mods = MOD_LSHIFT; return true;
    case '.': usage = 0x37; return true;
    case '>': usage = 0x37; mods = MOD_LSHIFT; return true;
    case '/': usage = 0x38; return true;
    case '?': usage = 0x38; mods = MOD_LSHIFT; return true;
    case '!': usage = 0x1E; mods = MOD_LSHIFT; return true;
    case '@': usage = 0x1F; mods = MOD_LSHIFT; return true;
    case '#': usage = 0x20; mods = MOD_LSHIFT; return true;
    case '$': usage = 0x21; mods = MOD_LSHIFT; return true;
    case '%': usage = 0x22; mods = MOD_LSHIFT; return true;
    case '^': usage = 0x23; mods = MOD_LSHIFT; return true;
    case '&': usage = 0x24; mods = MOD_LSHIFT; return true;
    case '*': usage = 0x25; mods = MOD_LSHIFT; return true;
    case '(': usage = 0x26; mods = MOD_LSHIFT; return true;
    case ')': usage = 0x27; mods = MOD_LSHIFT; return true;
  }
  return false;
}

// 返回 -1 表示全部成功；否则返回第一个无法输入字符的位置(0-based)
static int typeText(const char* s) {
  for (int i = 0; s[i]; i++) {
    uint8_t mods, usage;
    if (!charToKey(s[i], mods, usage)) return i;
    keyTap(mods, usage);
  }
  return -1;
}

// ============================ 预设脚本 ============================
// 【在这里修改你想让手机自动执行的动作】
// 可用函数：keyTap(mods, usage) / consumerTap(usage) / typeText("ascii") /
//           mouseMove(dx,dy) / mouseClick(button,count) / mouseScroll(steps) /
//           mouseSwipe(dx,dy,ms) / releaseAllKeys() / delay(ms)
static void runScript() {
  Serial.println("# script start");
  delay(1500);                                   // 等手机界面稳定
  typeText("hello from esp32-s3");               // 键盘输入一行文字
  keyTap(0, 0x28);                               // 回车
  delay(600);
  consumerTap(0xE9);                             // 音量 +
  delay(400);
  consumerTap(0xEA);                             // 音量 -
  delay(400);
  mouseMove(40, 0);                              // 鼠标右移 40 像素
  mouseClick(MOUSE_LEFT, 1);                     // 左键单击
  delay(400);
  mouseScroll(-3);                               // 向下滚 3 格
  delay(400);
  Serial.println("# script done");
}

// ============================ 指令解析 ============================
static const char* lowerCopy(const String& in, char* out, size_t outSize) {
  size_t n = in.length() < outSize - 1 ? in.length() : outSize - 1;
  for (size_t i = 0; i < n; i++) {
    char c = in[i];
    if (c >= 'A' && c <= 'Z') c = (char)(c - 'A' + 'a');
    out[i] = c;
  }
  out[n] = '\0';
  return out;
}

static bool lookupKey(const char* name, uint8_t& usage) {
  for (size_t i = 0; i < sizeof(kKeyNames) / sizeof(kKeyNames[0]); i++) {
    if (strcmp(name, kKeyNames[i].name) == 0) { usage = (uint8_t)kKeyNames[i].code; return true; }
  }
  if (name[0] == '0' && (name[1] == 'x' || name[1] == 'X')) {
    long v = strtol(name + 2, nullptr, 16);
    if (v >= 0 && v <= 0xFF) { usage = (uint8_t)v; return true; }
  }
  return false;
}

static bool lookupConsumer(const char* name, uint16_t& usage) {
  for (size_t i = 0; i < sizeof(kConsumerNames) / sizeof(kConsumerNames[0]); i++) {
    if (strcmp(name, kConsumerNames[i].name) == 0) { usage = kConsumerNames[i].code; return true; }
  }
  return false;
}

static bool lookupModifier(const char* name, uint8_t& mod) {
  for (size_t i = 0; i < sizeof(kModifierNames) / sizeof(kModifierNames[0]); i++) {
    if (strcmp(name, kModifierNames[i].name) == 0) { mod = (uint8_t)kModifierNames[i].code; return true; }
  }
  return false;
}

// 解析 "ctrl+shift+a" / "esc" / "gui+tab" / "volup" 之类；成功返回 true
static bool parseKeyCombo(const String& specIn, uint8_t& mods, uint16_t& code, bool& isConsumer) {
  char buf[96];
  lowerCopy(specIn, buf, sizeof(buf));
  mods = 0;
  isConsumer = false;

  // 先按 '+' 切分（最后一段是按键，其余是修饰键）
  char* parts[8];
  int n = 0;
  char* p = buf;
  parts[n++] = p;
  while (*p && n < 8) {
    if (*p == '+') { *p = '\0'; parts[n++] = p + 1; }
    p++;
  }
  if (n == 0) return false;

  const char* keyName = parts[n - 1];
  for (int i = 0; i < n - 1; i++) {
    uint8_t m;
    if (!lookupModifier(parts[i], m)) return false;
    mods |= m;
  }

  uint8_t ku;
  if (lookupKey(keyName, ku)) { code = ku; return true; }
  uint16_t cu;
  if (lookupConsumer(keyName, cu)) { code = cu; isConsumer = true; return true; }
  return false;
}

static uint8_t parseButton(const String& s) {
  if (s.equalsIgnoreCase("right")) return MOUSE_RIGHT;
  if (s.equalsIgnoreCase("middle")) return MOUSE_MIDDLE;
  return MOUSE_LEFT;
}

static const char* readyError() {
  if (!g_connected) return "ERR not_connected";
  if (!hidReady())  return "ERR not_ready";
  return nullptr;
}

static bool askAndRun(const String& task, String& logOut, String& errOut, int& countOut);
static void wifiStart();
static void wifiStop();

// 执行一行指令并返回应答行（成功 "OK..." / "PONG"，失败 "ERR <原因>"，空行 ""）
static String execLine(const String& rawLine) {
  String line = rawLine;
  line.trim();
  if (line.length() == 0) return "";

  String cmd = line;
  String args = "";
  int sp = line.indexOf(' ');
  if (sp > 0) {
    cmd = line.substring(0, sp);
    args = line.substring(sp + 1);
    args.trim();
  }
  cmd.toUpperCase();

  if (cmd == "PING") return "PONG";

  if (cmd == "STATUS") {
    char buf[224];
    int mtu = 0, itv = 0, lat = 0, rssi = 0;
    if (g_connected && g_connHandle != 0xFFFF) {
      BLEConnInfo ci = g_server.getConnInfo(g_connHandle);
      if (ci) {
        mtu = ci.getMTU();
        itv = ci.getInterval();
        lat = ci.getLatency();
        rssi = ci.getRSSI();
      }
    }
    snprintf(buf, sizeof(buf),
             "OK connected=%d ready=%d touch=%d kb=%d mouse=%d cons=%d wifi=%d mtu=%d itv=%d lat=%d rssi=%d",
             g_connected ? 1 : 0, hidReady() ? 1 : 0, touchReady() ? 1 : 0,
             subscribed(g_kb) ? 1 : 0, subscribed(g_mouse) ? 1 : 0, subscribed(g_cons) ? 1 : 0,
             WiFi.status() == WL_CONNECTED ? 1 : 0, mtu, itv, lat, rssi);
    return String(buf);
  }

  if (cmd == "TEXT") {
    if (const char* e = readyError()) return String(e);
    int bad = typeText(args.c_str());
    if (bad < 0) return "OK";
    return "ERR unsupported_char_at_" + String(bad);
  }

  if (cmd == "KEY" || cmd == "MEDIA") {
    if (const char* e = readyError()) return String(e);
    uint8_t mods; uint16_t code; bool isConsumer;
    if (!parseKeyCombo(args, mods, code, isConsumer)) return "ERR unknown_key";
    if (isConsumer) consumerTap(code);
    else keyTap(mods, (uint8_t)code);
    return "OK";
  }

  if (cmd == "MOVE") {
    if (const char* e = readyError()) return String(e);
    int dx = 0, dy = 0, step = 0, gap = 0;
    int n = sscanf(args.c_str(), "%d %d %d %d", &dx, &dy, &step, &gap);
    if (n < 2) return "ERR args";
    if (step <= 0) {            // 不带 step：保持旧的快速模式（127px/8ms，用于归零到屏幕角落）
      mouseMove(dx, dy);
      return "OK";
    }
    if (step > 127) step = 127;
    if (gap < 0) gap = 0;
    if (gap > 5000) gap = 5000;
    float len = sqrtf((float)dx * (float)dx + (float)dy * (float)dy);
    int chunks = (int)ceilf(len / (float)step);
    if (chunks > 1 && (long)(chunks - 1) * gap > 9000) return "ERR move_too_long";
    mouseMovePaced(dx, dy, step, gap);
    return "OK";
  }

  // TAP dx dy [step gap] [button]：分步移动 + 左键点击，一次请求完成（单次点击的主路径）
  if (cmd == "TAP") {
    if (const char* e = readyError()) return String(e);
    int dx = 0, dy = 0, step = 0, gap = 0;
    char btn[16] = "left";
    int n = sscanf(args.c_str(), "%d %d %d %d %15s", &dx, &dy, &step, &gap, btn);
    if (n < 2) return "ERR args";
    if (step > 0) {
      if (step > 127) step = 127;
      if (gap < 0) gap = 0;
      if (gap > 5000) gap = 5000;
      float len = sqrtf((float)dx * (float)dx + (float)dy * (float)dy);
      int chunks = (int)ceilf(len / (float)step);
      if (chunks > 1 && (long)(chunks - 1) * gap > 9000) return "ERR move_too_long";
      mouseMovePaced(dx, dy, step, gap);
    } else {
      mouseMove(dx, dy);
    }
    mouseClick(parseButton(String(btn)), 1);
    return "OK";
  }

  // SEQ <cmd1>;<cmd2>;...：一次请求里顺序执行多条指令，遇到 ERR 即停
  if (cmd == "SEQ") {
    if (args.length() == 0) return "ERR usage_SEQ_<cmd;cmd;...>";
    String last = "OK";
    int start = 0;
    while (start <= (int)args.length()) {
      int semi = args.indexOf(';', start);
      String part = semi < 0 ? args.substring(start) : args.substring(start, semi);
      part.trim();
      start = semi < 0 ? (int)args.length() + 1 : semi + 1;
      if (part.length() == 0) continue;
      String head = part;
      int sp2 = part.indexOf(' ');
      if (sp2 > 0) head = part.substring(0, sp2);
      head.toUpperCase();
      if (head == "SEQ") return "ERR nested_seq";
      String r = execLine(part);
      if (r.startsWith("ERR")) return r;
      if (r.length() > 0) last = r;
    }
    return last;
  }

  // ---------------- 绝对坐标触摸（数位板 Report ID 4） ----------------
  // TOUCH x y [holdMs]：在屏幕像素坐标 (x,y) 点击（默认按住 35ms；hold>=500 即为长按）
  if (cmd == "TOUCH" || cmd == "HOLD") {
    if (!g_connected) return "ERR not_connected";
    if (!touchReady()) return "ERR touch_not_ready";
    int x = 0, y = 0, hold = (cmd == "HOLD") ? 700 : 35;
    int n = sscanf(args.c_str(), "%d %d %d", &x, &y, &hold);
    if (n < 2) return "ERR args";
    if (hold < 1) hold = 1;
    if (hold > 30000) hold = 30000;
    touchTap(x, y, hold);
    return "OK";
  }

  // DRAG x1 y1 x2 y2 [ms] [steps]：按下→按 ms 线性滑动到终点→抬起（滑动列表/手势）
  if (cmd == "DRAG") {
    if (!g_connected) return "ERR not_connected";
    if (!touchReady()) return "ERR touch_not_ready";
    int x1 = 0, y1 = 0, x2 = 0, y2 = 0, ms = 240, steps = 12;
    int n = sscanf(args.c_str(), "%d %d %d %d %d %d", &x1, &y1, &x2, &y2, &ms, &steps);
    if (n < 4) return "ERR args";
    if (ms < 20) ms = 20;
    if (ms > 15000) ms = 15000;
    if (steps < 2) steps = 2;
    if (steps > 120) steps = 120;
    touchDrag(x1, y1, x2, y2, ms, steps);
    return "OK";
  }

  if (cmd == "CLICK") {
    if (const char* e = readyError()) return String(e);
    int idx = args.indexOf(' ');
    String b = idx > 0 ? args.substring(0, idx) : args;
    int count = 1;
    if (idx > 0) count = args.substring(idx + 1).toInt();
    if (count < 1) count = 1;
    if (count > 20) count = 20;
    mouseClick(parseButton(b), count);
    return "OK";
  }

  if (cmd == "DOWN" || cmd == "UP") {
    if (const char* e = readyError()) return String(e);
    uint8_t b = parseButton(args);
    if (cmd == "DOWN") g_mouseButtons |= b; else g_mouseButtons &= (uint8_t)~b;
    mouseSend(g_mouseButtons, 0, 0, 0);
    return "OK";
  }

  if (cmd == "SWIPE") {
    if (const char* e = readyError()) return String(e);
    int dx = 0, dy = 0, ms = 400;
    int n = sscanf(args.c_str(), "%d %d %d", &dx, &dy, &ms);
    if (n < 2) return "ERR args";
    if (ms < 30) ms = 30;
    if (ms > 10000) ms = 10000;
    mouseSwipe(dx, dy, ms);
    return "OK";
  }

  if (cmd == "SCROLL") {
    if (const char* e = readyError()) return String(e);
    int steps = args.toInt();
    if (steps > 100) steps = 100;
    if (steps < -100) steps = -100;
    mouseScroll(steps);
    return "OK";
  }

  if (cmd == "WAIT") {
    int ms = args.toInt();
    if (ms < 0) ms = 0;
    if (ms > 60000) ms = 60000;
    delay(ms);
    return "OK";
  }

  if (cmd == "CLEAR") {
    releaseAllKeys();
    g_mouseButtons = 0;
    mouseSend(0, 0, 0, 0);
    if (g_touchDown) touchSend(false, 0, 0);
    return "OK";
  }

  if (cmd == "SCRIPT") {
    if (const char* e = readyError()) return String(e);
    runScript();
    return "OK";
  }

  // ---------------- Wi-Fi 配置（保存到 NVS，掉电不丢） ----------------
  if (cmd == "WIFI") {
    if (args.length() == 0) {
      char buf[192];
      bool up = WiFi.status() == WL_CONNECTED;
      snprintf(buf, sizeof(buf), "OK connected=%d ssid=%s ip=%s rssi=%d",
               up ? 1 : 0, g_wifiSsid.c_str(),
               up ? WiFi.localIP().toString().c_str() : "0.0.0.0",
               up ? (int)WiFi.RSSI() : 0);
      return String(buf);
    }
    if (args.equalsIgnoreCase("clear")) {
      g_prefs.remove("ssid");
      g_prefs.remove("pass");
      g_wifiSsid = "";
      g_wifiPass = "";
      wifiStop();
      return "OK";
    }
    int sp2 = args.indexOf(' ');
    if (sp2 <= 0) return "ERR usage_WIFI_<ssid>_<password>";
    g_wifiSsid = args.substring(0, sp2);
    g_wifiPass = args.substring(sp2 + 1);
    g_wifiPass.trim();
    g_prefs.putString("ssid", g_wifiSsid);
    g_prefs.putString("pass", g_wifiPass);
    wifiStop();
    wifiStart();
    uint32_t t0 = millis();
    while (millis() - t0 < WIFI_CONNECT_TIMEOUT_MS) {
      if (WiFi.status() == WL_CONNECTED) break;
      delay(100);
    }
    if (WiFi.status() == WL_CONNECTED) {
      char buf[128];
      snprintf(buf, sizeof(buf), "OK ip=%s rssi=%d",
               WiFi.localIP().toString().c_str(), (int)WiFi.RSSI());
      return String(buf);
    }
    return "ERR wifi_timeout";
  }

  // ---------------- 大模型配置 ----------------
  if (cmd == "MODEL") {
    if (args.length() == 0) return "OK model=" + g_llmModel;
    g_llmModel = args;
    g_prefs.putString("model", g_llmModel);
    return "OK model=" + g_llmModel;
  }

  if (cmd == "NET") {
    char buf[256];
    bool up = WiFi.status() == WL_CONNECTED;
    snprintf(buf, sizeof(buf), "OK wifi=%d ssid=%s ip=%s rssi=%d model=%s url=%s",
             up ? 1 : 0, g_wifiSsid.c_str(),
             up ? WiFi.localIP().toString().c_str() : "0.0.0.0",
             up ? (int)WiFi.RSSI() : 0, g_llmModel.c_str(), g_llmUrl.c_str());
    return String(buf);
  }

  // ---------------- 自然语言 -> 大模型 -> HID 指令 ----------------
  if (cmd == "ASK") {
    if (args.length() == 0) return "ERR usage_ASK_<task>";
    String logOut, err;
    int n = 0;
    bool ok = askAndRun(args, logOut, err, n);
    return ok ? ("OK n=" + String(n)) : ("ERR " + err);
  }

  return "ERR unknown_command";
}

static void handleCommand(const String& line) {
  String reply = execLine(line);
  if (reply.length() > 0) Serial.println(reply);
}

// ============================ 快速命令通道（TCP 81） ============================
// 客户端保持一条 TCP 长连接，按行发指令（\n 结尾，一次可写多行），固件每读到一行立即执行并回一行
// "OK..." / "ERR ..."（空应答只回 "\n"）。相比 HTTP /raw：没有每次建连 + HTTP 解析开销，
// 触发零等待（读到行尾即执行），配合客户端持久连接把单条指令本地开销降到 ~10ms 级。
static NetworkServer g_tcp(WEB_PORT + 1);
static bool g_tcpStarted = false;
struct TcpConn {
  NetworkClient cli;
  String buf;
};
static TcpConn g_tcpConns[4];

static void startTcpServer() {
  if (g_tcpStarted) return;
  g_tcp.begin();
  g_tcp.setNoDelay(true);
  g_tcpStarted = true;
  Serial.printf("# fast tcp channel on port %d\n", WEB_PORT + 1);
}

static void stopTcpServer() {
  for (auto& c : g_tcpConns) {
    if (c.cli) c.cli.stop();
    c.buf = "";
  }
  if (g_tcpStarted) {
    g_tcp.stop();
    g_tcpStarted = false;
  }
}

static void tcpLoop() {
  if (!g_tcpStarted) return;
  if (g_tcp.hasClient()) {
    NetworkClient nc = g_tcp.accept();
    if (nc) {
      int slot = -1;
      for (int i = 0; i < 4; i++) {
        if (!g_tcpConns[i].cli) { slot = i; break; }
      }
      if (slot < 0) {          // 没有空位：踢掉最老的一条
        g_tcpConns[0].cli.stop();
        g_tcpConns[0].buf = "";
        slot = 0;
      }
      g_tcpConns[slot].cli = nc;
      g_tcpConns[slot].cli.setNoDelay(true);
      g_tcpConns[slot].buf = "";
      g_tcpConns[slot].buf.reserve(128);
    }
  }
  for (auto& c : g_tcpConns) {
    if (!c.cli) continue;
    if (!c.cli.connected()) {
      c.cli.stop();
      c.buf = "";
      continue;
    }
    int guard = 0;
    while (c.cli.available() > 0 && guard++ < 4096) {
      int ch = c.cli.read();
      if (ch < 0) break;
      if (ch == '\r') continue;
      if (ch == '\n') {
        String line = c.buf;
        c.buf = "";
        String reply = execLine(line);
        if (reply.length() > 0) c.cli.write((const uint8_t*)reply.c_str(), reply.length());
        c.cli.write('\n');
      } else if (c.buf.length() < 900) {
        c.buf += (char)ch;
      }
    }
  }
}

// ============================ Wi-Fi 管理 ============================
static void wifiLoadConfig() {
  g_prefs.begin("hidcfg", false);
  g_wifiSsid = g_prefs.getString("ssid", SECRET_WIFI_SSID);
  g_wifiPass = g_prefs.getString("pass", SECRET_WIFI_PASS);
  g_llmModel = g_prefs.getString("model", SECRET_LLM_MODEL);
  g_llmUrl   = g_prefs.getString("url", SECRET_LLM_URL);
  g_llmKey   = g_prefs.getString("key", SECRET_LLM_KEY);
}

static void startWebServer();

static void wifiStart() {
  if (g_wifiSsid.length() == 0) {
    Serial.println("# wifi: no ssid configured (send: WIFI <ssid> <password>)");
    return;
  }
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.setSleep(false);
  WiFi.setTxPower(WIFI_POWER_19_5dBm);   // 最大发射功率，弱信号环境下降低丢包/延迟
  WiFi.begin(g_wifiSsid.c_str(), g_wifiPass.c_str());
  g_wifiStarted = true;
  g_wifiUp = false;
  g_wifiRetryAt = millis() + WIFI_CONNECT_TIMEOUT_MS;
  Serial.printf("# wifi connecting to \"%s\" ...\n", g_wifiSsid.c_str());
}

static void wifiStop() {
  stopTcpServer();
  if (g_webStarted) { g_web.stop(); g_webStarted = false; }
  if (g_mdnsStarted) { MDNS.end(); g_mdnsStarted = false; }
  WiFi.disconnect(true);
  WiFi.mode(WIFI_OFF);
  g_wifiStarted = false;
  g_wifiUp = false;
}

static void wifiLoop() {
  if (!g_wifiStarted) return;
  if (WiFi.status() == WL_CONNECTED) {
    if (!g_wifiUp) {
      g_wifiUp = true;
      Serial.printf("# wifi connected: ssid=%s ip=%s rssi=%d\n",
                    g_wifiSsid.c_str(), WiFi.localIP().toString().c_str(), (int)WiFi.RSSI());
      startWebServer();
      startTcpServer();
      if (MDNS.begin(MDNS_NAME)) {
        MDNS.addService("http", "tcp", WEB_PORT);
        g_mdnsStarted = true;
        Serial.printf("# web ui: http://%s/  or  http://%s.local/\n",
                      WiFi.localIP().toString().c_str(), MDNS_NAME);
      } else {
        Serial.printf("# web ui: http://%s/\n", WiFi.localIP().toString().c_str());
      }
    }
    return;
  }
  if (g_wifiUp) {
    g_wifiUp = false;
    stopTcpServer();
    if (g_webStarted) { g_web.stop(); g_webStarted = false; }
    if (g_mdnsStarted) { MDNS.end(); g_mdnsStarted = false; }
    Serial.println("# wifi lost, retrying...");
    g_wifiRetryAt = millis() + 1000;
  }
  if ((int32_t)(millis() - g_wifiRetryAt) >= 0) {
    g_wifiRetryAt = millis() + WIFI_CONNECT_TIMEOUT_MS;
    WiFi.disconnect();
    WiFi.begin(g_wifiSsid.c_str(), g_wifiPass.c_str());
    Serial.println("# wifi retry");
  }
}

// ============================ 大模型（固件内直连） ============================
// 与 tools/agent.py 的 SYSTEM_PROMPT 保持一致
static const char kSystemPrompt[] = R"PROMPT(你是一个通过蓝牙键鼠(HID)控制 Android 手机的指令规划器。
你只能输出一段 JSON 字符串数组，数组每个元素是一条要发给 ESP32-S3 的指令，不要输出任何解释文字或 Markdown。

可用指令（全部大写开头，参数用空格分隔）：
- WAIT <毫秒>                      等待，例如 WAIT 800
- TEXT <ascii文本>                 用键盘逐字输入，只允许英文字母/数字/半角符号/空格，不支持中文
- KEY <键名>                       按一次键，例如 KEY enter / KEY esc / KEY tab / KEY space / KEY backspace / KEY delete
- KEY <修饰键>+<键名>              组合键，修饰键: ctrl shift alt gui(即Win/Meta)，可叠加，例如 KEY ctrl+a、KEY gui+tab、KEY shift+tab
- KEY <方向/编辑键>                 up down left right home end pageup pagedown insert
- MEDIA <功能>                     媒体/系统键: play_pause next prev stop mute volup voldown
                                   ac_home(回主屏) ac_back(返回) ac_search(搜索) brightness_up brightness_down
- MOVE <dx> <dy>                   鼠标相对移动(像素)，例如 MOVE 40 0 向右，MOVE 0 60 向下，负数为反方向
- CLICK <left|right|middle> [次数]  鼠标点击，默认 1 次，例如 CLICK left 2
- DOWN <left|right|middle>         按下鼠标键不松开
- UP <left|right|middle>           松开鼠标键
- SWIPE <dx> <dy> [毫秒]           按住左键拖动(相当于手指滑动/列表滚动)，例如 SWIPE 0 -400 400 表示向上滑(页面向下翻)
- SCROLL <格数>                    滚轮，正数向上，负数向下，例如 SCROLL -3
- CLEAR                            松开所有按键和鼠标键

Android 常用映射：
- 返回上一级 = KEY esc
- 回到桌面   = MEDIA ac_home
- 最近任务   = KEY gui+tab
- 通知栏     = KEY gui+n
- 搜索       = MEDIA ac_search
- 音量       = MEDIA volup / MEDIA voldown / MEDIA mute
- 播放/暂停  = MEDIA play_pause，下一首 = MEDIA next，上一首 = MEDIA prev

规则：
1. 你无法看到屏幕，也无法直接输入中文（HID 键盘只能打 ASCII）。需要中文内容时，改用系统入口（如 MEDIA ac_search）或如实告知做不到。
2. 动作之间留出等待：界面切换后加 WAIT 600~1500，输入文字后加 WAIT 300。
3. 鼠标移动是相对位移，幅度要保守（单次建议 20~120 像素），宁可分多次小步移动。
4. 指令数量控制在 40 条以内；只输出 JSON 数组本身，例如：
["WAIT 500","KEY esc","MEDIA volup","MOVE 30 0","CLICK left 1"]
)PROMPT";

// 大模型计划里允许出现的指令（白名单，防止把垃圾指令发给执行器）
static bool planCmdAllowed(const String& cmd) {
  int sp = cmd.indexOf(' ');
  String head = sp > 0 ? cmd.substring(0, sp) : cmd;
  head.toUpperCase();
  static const char* kAllowed[] = {"WAIT", "TEXT", "KEY", "MEDIA", "MOVE", "CLICK",
                                   "DOWN", "UP", "SWIPE", "SCROLL", "CLEAR"};
  for (size_t i = 0; i < sizeof(kAllowed) / sizeof(kAllowed[0]); i++) {
    if (head == kAllowed[i]) return true;
  }
  return false;
}

static String normalizePlanCmd(const String& in) {
  String s = in;
  s.trim();
  if (s.length() == 0) return s;
  // TEXT 保留参数内部空格，只做首尾裁剪
  if (s.length() > 5 && strncasecmp(s.c_str(), "TEXT ", 5) == 0) {
    return String("TEXT ") + s.substring(5);
  }
  String out;
  bool lastSpace = false;
  for (size_t i = 0; i < s.length(); i++) {
    char c = s[i];
    if (c == ' ' || c == '\t' || c == '\r' || c == '\n') {
      if (!lastSpace) out += ' ';
      lastSpace = true;
    } else {
      out += c;
      lastSpace = false;
    }
  }
  out.trim();
  return out;
}

static String oneLine(const char* s) {
  String o;
  for (const char* p = s; p && *p; p++) {
    char c = *p;
    o += (c == '\n' || c == '\r') ? ' ' : c;
  }
  return o;
}

// 调大模型 -> 解析 JSON 数组 -> 逐条执行 HID 指令
static bool askAndRun(const String& task, String& logOut, String& errOut, int& countOut) {
  logOut = "";
  errOut = "";
  countOut = 0;
  if (WiFi.status() != WL_CONNECTED) { errOut = "wifi_not_connected"; return false; }
  if (!g_connected) { errOut = "phone_not_connected"; return false; }
  if (!hidReady())  { errOut = "phone_not_ready"; return false; }

  JsonDocument req;
  req["model"] = g_llmModel;
  JsonArray msgs = req["messages"].to<JsonArray>();
  JsonObject sys = msgs.add<JsonObject>();
  sys["role"] = "system";
  sys["content"] = kSystemPrompt;
  JsonObject usr = msgs.add<JsonObject>();
  usr["role"] = "user";
  usr["content"] = task;
  req["temperature"] = 0.2;
  req["max_tokens"] = 1024;
  req["stream"] = false;

  String body;
  serializeJson(req, body);
  Serial.printf("# ask model=%s task=%s\n", g_llmModel.c_str(), task.c_str());

  uint32_t t0 = millis();
  WiFiClient client;
  HTTPClient http;
  http.setConnectTimeout(10000);
  http.setTimeout(LLM_HTTP_TIMEOUT_MS);
  if (!http.begin(client, g_llmUrl)) { errOut = "http_begin_failed"; return false; }
  http.addHeader("Content-Type", "application/json");
  http.addHeader("Authorization", "Bearer " + g_llmKey);
  int code = http.POST((uint8_t*)body.c_str(), body.length());
  String resp = http.getString();
  http.end();
  uint32_t cost = millis() - t0;

  if (code <= 0) {
    Serial.printf("# http error %d after %ums\n", code, (unsigned)cost);
    errOut = "llm_connect_" + String(code);
    return false;
  }
  if (code != 200) {
    Serial.printf("# http %d after %ums: %s\n", code, (unsigned)cost,
                  oneLine(resp.substring(0, 180).c_str()).c_str());
    errOut = "llm_http_" + String(code);
    return false;
  }

  JsonDocument doc;
  DeserializationError de = deserializeJson(doc, resp);
  if (de) {
    Serial.printf("# bad response json: %s\n", de.c_str());
    errOut = "llm_bad_json";
    return false;
  }
  const char* content = doc["choices"][0]["message"]["content"] | "";
  Serial.printf("# llm reply (%ums): %s\n", (unsigned)cost, oneLine(content).c_str());

  String s(content);
  int lb = s.indexOf('[');
  int rb = s.lastIndexOf(']');
  if (lb < 0 || rb <= lb) { errOut = "llm_no_plan"; return false; }
  String arr = s.substring(lb, rb + 1);

  JsonDocument planDoc;
  if (deserializeJson(planDoc, arr)) { errOut = "llm_bad_plan"; return false; }
  JsonArray items = planDoc.as<JsonArray>();
  if (items.isNull()) { errOut = "llm_bad_plan"; return false; }

  std::vector<String> cmds;
  cmds.reserve(48);
  for (JsonVariant v : items) {
    if (!v.is<const char*>()) { errOut = "llm_bad_plan"; return false; }
    String c = normalizePlanCmd(String(v.as<const char*>()));
    if (c.length() == 0) continue;
    if (!planCmdAllowed(c)) {
      Serial.printf("# rejected plan cmd: %s\n", c.c_str());
      errOut = "llm_bad_cmd";
      return false;
    }
    if (cmds.size() < 48) cmds.push_back(c);
  }
  if (cmds.empty()) { errOut = "llm_empty_plan"; return false; }
  countOut = (int)cmds.size();

  logOut = "plan(" + String(countOut) + "):\n";
  for (int i = 0; i < countOut; i++) {
    logOut += "  " + String(i + 1) + ". " + cmds[i] + "\n";
  }
  for (int i = 0; i < countOut; i++) {
    Serial.printf("# exec %d/%d: %s\n", i + 1, countOut, cmds[i].c_str());
    String r = execLine(cmds[i]);
    if (!r.startsWith("OK") && r != "PONG") {
      errOut = "cmd_" + String(i + 1) + "_" + r;
      logOut += "失败: " + cmds[i] + " -> " + r + "\n";
      return false;
    }
  }
  logOut += "全部执行完成";
  return true;
}

// ============================ 网页遥控 http://<ip>/ ============================
static const char kWebPage[] PROGMEM = R"HTML(<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ESP32-S3 蓝牙键鼠</title>
<style>
  :root { --bg:#f4f5f7; --card:#fff; --ink:#1f2329; --sub:#6b7280; --line:#e5e7eb; --pri:#2563eb; }
  * { box-sizing:border-box; }
  body { margin:0; padding:16px; background:var(--bg); color:var(--ink);
         font:15px/1.55 system-ui,-apple-system,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif; }
  .wrap { max-width:580px; margin:0 auto; }
  h1 { font-size:19px; margin:4px 0 12px; }
  .card { background:var(--card); border:1px solid var(--line); border-radius:12px; padding:14px; margin-bottom:12px; }
  .row { display:flex; flex-wrap:wrap; gap:8px; align-items:center; }
  .chip { font-size:12px; padding:3px 10px; border-radius:999px; background:#eef2ff; color:#3730a3; }
  .chip.ok { background:#dcfce7; color:#166534; }
  .chip.bad { background:#fee2e2; color:#991b1b; }
  textarea, input[type=text] { width:100%; border:1px solid var(--line); border-radius:10px; padding:10px 12px; font:inherit; outline:none; background:#fff; color:var(--ink); }
  textarea:focus, input:focus { border-color:var(--pri); }
  textarea { min-height:78px; resize:vertical; }
  button { border:0; border-radius:10px; padding:9px 14px; font:inherit; cursor:pointer; background:#e5e7eb; color:var(--ink); }
  button.pri { background:var(--pri); color:#fff; }
  button:disabled { opacity:.55; cursor:default; }
  .quick button { font-size:13px; padding:6px 11px; background:#f3f4f6; border:1px solid var(--line); }
  pre { background:#0f172a; color:#e2e8f0; border-radius:10px; padding:10px 12px; font-size:12.5px; white-space:pre-wrap; word-break:break-word; margin:10px 0 0; min-height:42px; }
  .sub { color:var(--sub); font-size:12px; }
</style>
</head>
<body>
<div class="wrap">
  <h1>ESP32-S3 蓝牙键鼠遥控</h1>

  <div class="card">
    <div class="row" id="status"><span class="chip">读取状态…</span></div>
    <div class="sub" id="ip" style="margin-top:8px;"></div>
  </div>

  <div class="card">
    <textarea id="q" placeholder="用自然语言描述要让手机做的事，例如：回到桌面；把音量加两格；输入 hello 然后回车"></textarea>
    <div class="row" style="margin-top:10px;">
      <button class="pri" id="go" onclick="ask()">交给大模型执行</button>
      <span class="sub" id="hint"></span>
    </div>
    <div class="row quick" style="margin-top:10px;">
      <button onclick="fill('回到手机桌面')">回桌面</button>
      <button onclick="fill('按一下返回键')">返回</button>
      <button onclick="fill('把音量加两格')">音量+</button>
      <button onclick="fill('把音量减两格')">音量-</button>
      <button onclick="fill('播放或暂停音乐')">播放/暂停</button>
      <button onclick="fill('输入 hello 然后按回车')">输入 hello</button>
    </div>
    <pre id="log">等待指令…</pre>
  </div>

  <div class="card">
    <div class="sub" style="margin:0 0 8px;">直接发送 HID 指令（不经过大模型）</div>
    <div class="row">
      <input type="text" id="raw" placeholder="例如 KEY esc / MEDIA ac_home / SCROLL -3" style="flex:1;min-width:180px;">
      <button onclick="rawSend()">发送</button>
    </div>
    <pre id="rawlog">-</pre>
  </div>
</div>
<script>
const $ = function(id){ return document.getElementById(id); };
function fill(t){ $('q').value = t; $('q').focus(); }
async function refresh(){
  try {
    const j = await (await fetch('/status')).json();
    const chips = [];
    chips.push(j.wifi ? '<span class="chip ok">Wi-Fi ' + j.ssid + ' ' + j.rssi + 'dBm</span>' : '<span class="chip bad">Wi-Fi 未连接</span>');
    chips.push(j.ready ? '<span class="chip ok">手机已就绪</span>' : (j.ble ? '<span class="chip">手机已连接(未订阅)</span>' : '<span class="chip bad">手机未连接</span>'));
    chips.push('<span class="chip">模型 ' + j.model + '</span>');
    $('status').innerHTML = chips.join('');
    $('ip').textContent = j.wifi ? ('板子地址 http://' + j.ip + '/') : '';
  } catch(e) {
    $('status').innerHTML = '<span class="chip bad">连接板子失败</span>';
  }
}
async function ask(){
  const q = $('q').value.trim();
  if (!q) return;
  $('go').disabled = true; $('hint').textContent = '模型思考并执行中，请稍候…';
  $('log').textContent = '> ' + q + '\n请求大模型中…';
  try {
    const r = await fetch('/ask', {method:'POST', headers:{'Content-Type':'application/x-www-form-urlencoded'}, body:'q=' + encodeURIComponent(q)});
    const j = await r.json();
    $('log').textContent = '> ' + q + '\n' + (j.log || '') + (j.ok ? '\n✓ 执行完成' : '\n✗ 失败: ' + j.err);
  } catch(e) {
    $('log').textContent = '> ' + q + '\n请求失败: ' + e;
  }
  $('go').disabled = false; $('hint').textContent = '';
}
async function rawSend(){
  const c = $('raw').value.trim();
  if (!c) return;
  try {
    const r = await fetch('/raw', {method:'POST', headers:{'Content-Type':'application/x-www-form-urlencoded'}, body:'cmd=' + encodeURIComponent(c)});
    const j = await r.json();
    $('rawlog').textContent = '$ ' + c + '\n' + j.reply;
  } catch(e) {
    $('rawlog').textContent = '$ ' + c + '\n请求失败: ' + e;
  }
}
refresh(); setInterval(refresh, 3000);
</script>
</body>
</html>
)HTML";

static void webSendJson(JsonDocument& d) {
  String s;
  serializeJson(d, s);
  g_web.send(200, "application/json; charset=utf-8", s);
}

static void webHandleRoot() {
  g_web.send_P(200, "text/html; charset=utf-8", kWebPage);
}

static void webHandleStatus() {
  JsonDocument d;
  bool up = WiFi.status() == WL_CONNECTED;
  d["wifi"] = up;
  d["ssid"] = g_wifiSsid;
  d["ip"] = up ? WiFi.localIP().toString() : String("");
  d["rssi"] = up ? (int)WiFi.RSSI() : 0;
  d["ble"] = g_connected;
  d["ready"] = hidReady();
  d["touch"] = touchReady();
  if (g_connected && g_connHandle != 0xFFFF) {
    BLEConnInfo ci = g_server.getConnInfo(g_connHandle);
    if (ci) {
      d["mtu"] = ci.getMTU();
      d["itv"] = ci.getInterval();
      d["lat"] = ci.getLatency();
      d["ble_rssi"] = ci.getRSSI();
    }
  }
  d["model"] = g_llmModel;
  webSendJson(d);
}

static void webHandleAsk() {
  String task = g_web.arg("q");
  task.trim();
  JsonDocument d;
  if (task.length() == 0) {
    d["ok"] = false;
    d["err"] = "empty_task";
    d["log"] = "";
    d["n"] = 0;
    webSendJson(d);
    return;
  }
  String logOut, err;
  int n = 0;
  bool ok = askAndRun(task, logOut, err, n);
  d["ok"] = ok;
  d["err"] = err;
  d["log"] = logOut;
  d["n"] = n;
  webSendJson(d);
}

static void webHandleRaw() {
  String cmd = g_web.arg("cmd");
  cmd.trim();
  JsonDocument d;
  d["reply"] = cmd.length() == 0 ? String("ERR empty") : execLine(cmd);
  webSendJson(d);
}

static void startWebServer() {
  static bool handlersReady = false;
  if (!handlersReady) {
    g_web.on("/", HTTP_GET, webHandleRoot);
    g_web.on("/status", HTTP_GET, webHandleStatus);
    g_web.on("/ask", HTTP_GET, webHandleAsk);
    g_web.on("/ask", HTTP_POST, webHandleAsk);
    g_web.on("/raw", HTTP_GET, webHandleRaw);
    g_web.on("/raw", HTTP_POST, webHandleRaw);
    g_web.onNotFound([]() { g_web.send(404, "text/plain", "not found"); });
    handlersReady = true;
  }
  if (g_webStarted) return;
  g_web.begin();
  g_webStarted = true;
}

// ============================ setup / loop ============================
static String g_lineBuf;

void setup() {
  Serial.setRxBufferSize(1024);
  Serial.begin(115200);
  delay(300);
  pinMode(BUTTON_PIN, INPUT_PULLUP);

  Serial.println();
  Serial.println("# ESP32-S3 BLE HID booting...");

  // 1) 初始化 BLE 协议栈并设置广播名
  BTStatus st = BLE.begin(DEVICE_NAME);
  if (!st) {
    Serial.printf("# BLE init failed: %s\n", st.toString());
    while (true) delay(1000);
  }
  // 1.5) ATT MTU 拉满 517（单包吞吐拉满；对已建立连接无效，必须在连接前设置）
  BTStatus mst = BLE.setMTU(517);
  Serial.printf("# BLE setMTU(517): %s\n", mst.toString());
  BLE.setPower(9);   // 最大发射功率 +9dBm

  // 2) 安全参数：Just Works 配对 + 绑定 + LE Secure Connections
  BLESecurity sec = BLE.getSecurity();
  sec.setIOCapability(BLEIOCapability::NoInputNoOutput);
  sec.setAuthenticationMode(true, false, true);   // bonding=true, mitm=false, sc=true

  // 3) GATT 服务端 + 连接/断开回调
  g_server = BLE.createServer();
  g_server.onConnect([](BLEServer& s, const BLEConnInfo& conn) {
    (void)s; (void)conn;
    g_connected = true;
    g_autoRan = false;
    g_connHandle = conn.getHandle();
    g_fastConnPending = true;      // 连接后请求 7.5~15ms 快连接间隔（在 loop 里发，避开回调上下文）
    Serial.printf("# ble connected (handle=%u mtu=%u itv=%u)\n", conn.getHandle(), conn.getMTU(), conn.getInterval());
  });
  g_server.onDisconnect([](BLEServer& s, const BLEConnInfo& conn, uint8_t reason) {
    (void)s; (void)conn;
    g_connected = false;
    g_needAdv = true;
    g_autoRan = false;
    g_mouseButtons = 0;
    g_touchDown = false;
    g_connHandle = 0xFFFF;
    g_fastConnPending = false;
    Serial.printf("# ble disconnected (reason 0x%02X)\n", reason);
  });

  // 4) HID 设备：设备信息服务 + 电池服务 + HID 服务
  g_hid = new BLEHIDDevice(g_server);
  g_hid->manufacturer(DEVICE_MANUFACTURER);
  g_hid->pnp(0x02, 0xE502, 0xA111, 0x0210);
  g_hid->hidInfo(0x00, 0x02);                 // 0x02 = NormallyConnectable
  g_hid->reportMap(kReportMap, sizeof(kReportMap));

  g_kb    = g_hid->inputReport(REPORT_ID_KEYBOARD);
  g_mouse = g_hid->inputReport(REPORT_ID_MOUSE);
  g_cons  = g_hid->inputReport(REPORT_ID_CONSUMER);
  g_touch = g_hid->inputReport(REPORT_ID_TOUCH);
  g_hid->outputReport(REPORT_ID_KEYBOARD);    // 键盘 LED 输出报告（接收手机端状态）
  g_hid->setBatteryLevel(100);

  // 5) 启动服务并开始广播（HID 服务 UUID 由 BLEHIDDevice 自动加入广播）
  BTStatus sst = g_server.start();
  if (!sst) {
    Serial.printf("# server start failed: %s\n", sst.toString());
  }

  BLEAdvertising adv = BLE.getAdvertising();
  adv.setAppearance(BLE_APPEARANCE_HID_GENERIC);   // 复合 HID 设备
  adv.setScanResponse(true);
  adv.setMinPreferred(0x06);
  adv.setMaxPreferred(0x20);
  adv.start();

  // 6) Wi-Fi 与大模型配置（NVS 里保存的优先，其次 include/secrets.h）
  wifiLoadConfig();
  wifiStart();

  Serial.println("# READY (BLE advertising as " DEVICE_NAME ")");
}

void loop() {
  // 1) 串口指令（逐字符累积到一行）
  while (Serial.available() > 0) {
    char c = (char)Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      String line = g_lineBuf;
      g_lineBuf = "";
      handleCommand(line);
    } else if (g_lineBuf.length() < 900) {
      g_lineBuf += c;
    }
  }

  // 2) Wi-Fi 连接维护 + 内置网页服务 + 快速 TCP 命令通道
  wifiLoop();
  if (g_webStarted && WiFi.status() == WL_CONNECTED) {
    g_web.handleClient();
  }
  tcpLoop();

  // 2.5) 连接建立后请求快连接参数（7.5~15ms，零延迟）+ 2M PHY + 最大数据长度
  if (g_fastConnPending && g_connected && g_connHandle != 0xFFFF) {
    g_fastConnPending = false;
    BLEConnParams cp;
    cp.minInterval = 6;     // 7.5ms
    cp.maxInterval = 12;    // 15ms
    cp.latency = 0;
    cp.timeout = 200;       // 2s
    BTStatus cs = g_server.updateConnParams(g_connHandle, cp);
    Serial.printf("# request fast conn params: %s\n", cs.toString());
  }

  // 3) 断线后重新广播
  if (g_needAdv) {
    g_needAdv = false;
    delay(100);
    BLE.startAdvertising();
    Serial.println("# advertising again");
  }

  // 3) 手机就绪后自动执行一次预设脚本
  if (hidReady() && !g_autoRan) {
    g_autoRan = true;
    Serial.println("# phone ready (subscribed)");
#if AUTO_RUN_SCRIPT_ON_CONNECT
    runScript();
#endif
  }

  // 4) BOOT 键触发预设脚本（下降沿 + 简单消抖）
  static bool lastBtn = true;
  static uint32_t lastChange = 0;
  bool btn = digitalRead(BUTTON_PIN);
  if (btn != lastBtn && millis() - lastChange > 40) {
    lastChange = millis();
    lastBtn = btn;
    if (!btn) {   // 按下
      if (hidReady()) {
        Serial.println("# button pressed -> run script");
        runScript();
      } else {
        Serial.println("# button pressed but phone not ready");
      }
    }
  }

  delay(1);
}
