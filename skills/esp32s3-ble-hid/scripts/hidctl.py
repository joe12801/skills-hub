"""ESP32 BLE HID 控制封装（快速版）：所有输入（触摸/鼠标/键盘/媒体键）都从这里经 ESP32 发出。
adb 只用于截图/读 UI 树做观察与校验（见 phone.py）。

两种通道：
  - 快速通道（默认）：TCP 81 长连接，按行分包（每条指令一行，\n 结尾），固件读到行尾立即执行，
    没有每次建连/HTTP 解析开销；断线自动重连，不可用时退回 HTTP /raw。
  - 兼容通道：HTTP GET /raw?cmd=...（旧固件/兜底）。

输入方式（v3 起）：绝对坐标触摸（数位板 Report ID 4）——固件按 1080x2400 像素线性映射到 0..32767，
Android 识别为真触屏，直接落点，无指针加速/漂移，不需要移动光标和截图校验。
  - touch(x, y)        点击（默认按住 35ms）
  - hold(x, y, ms)     长按
  - drag(x1,y1,x2,y2)  按住滑动（列表滚动/手势）
旧鼠标接口（move_to/click/swipe/home）保留兼容，但自动化流程不再使用。

用法:
  python hidctl.py touch X Y
  python hidctl.py hold X Y [ms]
  python hidctl.py drag X1 Y1 X2 Y2 [ms] [steps]
  python hidctl.py ping | status
  python hidctl.py text "hello" / key enter / media ac_home / raw "CMD ..."
"""
import json
import math
import os
import socket
import sys
import threading
import time
import urllib.parse
import urllib.request

HOST = os.environ.get("ESP32_HOST", "esp32hid.local")   # 固件 mDNS 名；也可设 ESP32_HOST=<板子IP>
TCP_PORT = int(os.environ.get("ESP32_PORT", "81"))
BOARD = "http://%s/raw" % HOST
W, H = 1080, 2400          # 手机分辨率
STEP = 110                 # 旧鼠标接口：每个鼠标报告的最大向量位移（<=127）
GAP = 150                  # 旧鼠标接口：相邻报告间隔 ms
STATE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".cursor.json")

_sock = None
_sock_lock = threading.Lock()
_tcp_skip_until = 0.0      # TCP 不可用时，这段时间内直接走 HTTP


# ---------------- 快速通道：TCP 长连接 ----------------
def _tcp_connect(timeout=3.0):
    s = socket.create_connection((HOST, TCP_PORT), timeout=timeout)
    try:
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except OSError:
        pass
    s.settimeout(timeout)
    return s


def _tcp_cmd(cmd, timeout=15):
    """发一行指令读一行应答；失败返回 None（调用方退回 HTTP）。"""
    global _sock
    with _sock_lock:
        for _ in range(2):
            try:
                if _sock is None:
                    _sock = _tcp_connect()
                _sock.settimeout(timeout)
                _sock.sendall((cmd + "\n").encode("utf-8"))
                buf = b""
                while not buf.endswith(b"\n"):
                    chunk = _sock.recv(4096)
                    if not chunk:
                        raise ConnectionError("closed")
                    buf += chunk
                    if len(buf) > 65536:
                        raise ConnectionError("reply too long")
                return buf.decode("utf-8", "replace").strip()
            except Exception:
                try:
                    if _sock is not None:
                        _sock.close()
                except Exception:
                    pass
                _sock = None
        return None


def close():
    """主动关闭 TCP 长连接（进程退出前可调用）。"""
    global _sock
    with _sock_lock:
        if _sock is not None:
            try:
                _sock.close()
            except Exception:
                pass
            _sock = None


def _http_cmd(cmd, timeout=15):
    url = BOARD + "?cmd=" + urllib.parse.quote(cmd)
    with urllib.request.urlopen(url, timeout=timeout) as r:
        txt = r.read().decode("utf-8", "replace").strip()
    try:
        j = json.loads(txt)
        if isinstance(j, dict) and "reply" in j:
            return str(j["reply"])
    except Exception:
        pass
    return txt


def hid(cmd, timeout=15):
    """发送一条固件指令并返回应答文本（'OK...' / 'ERR ...'）。"""
    global _tcp_skip_until
    if time.time() >= _tcp_skip_until:
        r = _tcp_cmd(cmd, timeout)
        if r is not None:
            return r
        _tcp_skip_until = time.time() + 60   # 60s 内直接走 HTTP，避免每条指令都等 TCP 超时
    return _http_cmd(cmd, timeout)


# ---------------- 绝对坐标触摸（数位板） ----------------
def touch(x, y, hold=35):
    """点击屏幕像素坐标 (x, y)。"""
    return hid("TOUCH %d %d %d" % (int(x), int(y), int(hold)))


def hold(x, y, ms=700):
    """长按 (x, y) ms 毫秒。"""
    return hid("HOLD %d %d %d" % (int(x), int(y), int(ms)), timeout=5 + ms / 1000.0)


def drag(x1, y1, x2, y2, ms=240, steps=12):
    """按住从 (x1,y1) 滑到 (x2,y2)，耗时 ms 毫秒。"""
    return hid("DRAG %d %d %d %d %d %d" % (int(x1), int(y1), int(x2), int(y2), int(ms), int(steps)),
               timeout=5 + ms / 1000.0)


# ---------------- 旧鼠标接口（保留兼容） ----------------
def _load():
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
        x, y = int(d["x"]), int(d["y"])
        if 0 <= x < W and 0 <= y < H:
            return (x, y)
    except Exception:
        pass
    return None


def _save(pos):
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"x": int(pos[0]), "y": int(pos[1])}, f)
    os.replace(tmp, STATE_FILE)


def _forget():
    try:
        os.remove(STATE_FILE)
    except OSError:
        pass


def home():
    r = hid("MOVE 5000 5000")
    if r.startswith("OK"):
        _save((W - 1, H - 1))
    return r


def where():
    p = _load()
    if p is None:
        home()
        p = (W - 1, H - 1)
    return p


def _timeout(dx, dy):
    n = max(1, math.ceil(math.hypot(dx, dy) / float(STEP)))
    return 5 + n * GAP / 1000.0


def _clamp(x, y):
    return max(0, min(W - 1, int(x))), max(0, min(H - 1, int(y)))


def move_to(x, y):
    x, y = _clamp(x, y)
    cx, cy = where()
    dx, dy = x - cx, y - cy
    if dx == 0 and dy == 0:
        return "OK"
    r = hid("MOVE %d %d %d %d" % (dx, dy, STEP, GAP), timeout=_timeout(dx, dy))
    if r.startswith("OK"):
        _save((x, y))
    return r


def click(x=None, y=None, button="left"):
    if x is None or y is None:
        return hid("CLICK " + button)
    x, y = _clamp(x, y)
    cx, cy = where()
    dx, dy = x - cx, y - cy
    r = hid("TAP %d %d %d %d %s" % (dx, dy, STEP, GAP, button), timeout=_timeout(dx, dy))
    if r.startswith("OK"):
        _save((x, y))
    return r


def swipe(dx, dy, ms=400):
    ms = int(ms)
    r = hid("SWIPE %d %d %d" % (int(dx), int(dy), ms), timeout=8 + ms / 1000.0)
    _forget()
    return r


def main():
    a = sys.argv[1:]
    if not a:
        print(__doc__)
        return
    c = a[0]
    if c == "touch":
        print(touch(a[1], a[2], a[3] if len(a) > 3 else 35))
    elif c == "hold":
        print(hold(a[1], a[2], a[3] if len(a) > 3 else 700))
    elif c == "drag":
        print(drag(a[1], a[2], a[3], a[4], a[5] if len(a) > 5 else 240, a[6] if len(a) > 6 else 12))
    elif c == "ping":
        print(hid("PING"))
    elif c == "status":
        print(hid("STATUS"))
    elif c == "move":
        print(move_to(a[1], a[2]))
    elif c == "click":
        print(click(a[1], a[2], a[3] if len(a) > 3 else "left"))
    elif c == "clickhere":
        print(hid("CLICK left"))
    elif c == "home":
        print(home())
    elif c == "where":
        print(where())
    elif c == "text":
        print(hid("TEXT " + " ".join(a[1:])))
    elif c == "key":
        print(hid("KEY " + " ".join(a[1:])))
    elif c == "media":
        print(hid("MEDIA " + " ".join(a[1:])))
    elif c == "swipe":
        print(swipe(a[1], a[2], a[3] if len(a) > 3 else 400))
    elif c == "raw":
        print(hid(" ".join(a[1:])))
    else:
        print("unknown:", c)


if __name__ == "__main__":
    main()
