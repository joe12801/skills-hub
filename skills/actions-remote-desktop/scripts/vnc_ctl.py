#!/usr/bin/env python3
"""带输入能力的 VNC 客户端：走 WebSocket→RFB，可截图、可发鼠标键盘事件。

用法：
  vnc_ctl.py --host H:P --user U --pass P shot out.png
  vnc_ctl.py --host H:P --user U --pass P click X Y
  vnc_ctl.py --host H:P --user U --pass P type "text"
  vnc_ctl.py --host H:P --user U --pass P key Return
  vnc_ctl.py --host H:P --user U --pass P keyctrl a
"""
import argparse
import base64
import socket
import ssl
import struct
import sys
import time
import zlib

KEYSYM = {
    "Enter": 0xFF0D, "Return": 0xFF0D, "Tab": 0xFF09, "BackSpace": 0xFF08,
    "Escape": 0xFF1B, "Esc": 0xFF1B, "Space": 0x0020, "Delete": 0xFFFF,
    "Up": 0xFF52, "Down": 0xFF54, "Left": 0xFF51, "Right": 0xFF53,
    "Home": 0xFF50, "End": 0xFF57, "PageUp": 0xFF55, "PageDown": 0xFF56,
    "Shift_L": 0xFFE1, "Control_L": 0xFFE3, "Alt_L": 0xFFE9,
}

CTRL = 0xFFE3
SHIFT = 0xFFE1


def keysym_for(ch):
    """X11 keysym：Latin-1 可打印字符的 keysym 就等于其码点，直接发即可。"""
    if ch in KEYSYM:
        return KEYSYM[ch]
    if ch == "\n":
        return 0xFF0D
    if ch == "\t":
        return 0xFF09
    o = ord(ch)
    if 0x20 <= o <= 0x7E:
        return o
    if 0xA0 <= o <= 0xFF:
        return o
    return None


class WS:
    def __init__(self, sock):
        self.s = sock
        self.buf = bytearray()

    def _raw(self, n):
        out = b""
        while len(out) < n:
            c = self.s.recv(n - len(out))
            if not c:
                raise SystemExit("connection closed")
            out += c
        return out

    def read(self, n):
        while len(self.buf) < n:
            b1, b2 = self._raw(2)
            op, ln = b1 & 0x0F, b2 & 0x7F
            if ln == 126:
                ln = struct.unpack("!H", self._raw(2))[0]
            elif ln == 127:
                ln = struct.unpack("!Q", self._raw(8))[0]
            payload = self._raw(ln) if ln else b""
            if op == 8:
                raise SystemExit("server closed websocket")
            if op in (9, 10):
                continue
            self.buf += payload
        out = bytes(self.buf[:n])
        del self.buf[:n]
        return out

    def send(self, d):
        n = len(d)
        h = struct.pack("!B", 0x82)
        if n < 126:
            h += struct.pack("!B", n | 0x80)
        elif n < 65536:
            h += struct.pack("!BH", 126 | 0x80, n)
        else:
            h += struct.pack("!BI", 127 | 0x80, n)
        m = b"\x77\x66\x55\x44"
        self.s.sendall(h + m + bytes(b ^ m[i % 4] for i, b in enumerate(d)))


class VNC:
    def __init__(self, hostport, user, password, timeout=40):
        host, port = hostport.rsplit(":", 1)
        key = base64.b64encode(b"wb-vnc-ctl-000001").decode()
        req = (
            f"GET /websockify HTTP/1.1\r\nHost: {hostport}\r\nUpgrade: websocket\r\n"
            f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\nSec-WebSocket-Protocol: binary\r\n"
            f"Authorization: Basic {base64.b64encode(f'{user}:{password}'.encode()).decode()}\r\n"
            f"Origin: https://{hostport}\r\n\r\n"
        ).encode()
        ctx = ssl.create_default_context()
        self.sock = socket.create_connection((host, int(port)), timeout=timeout)
        self.s = ctx.wrap_socket(self.sock, server_hostname=host)
        self.s.settimeout(timeout)
        self.s.sendall(req)
        head = b""
        while b"\r\n\r\n" not in head:
            head += self.s.recv(4096)
        if b"101" not in head.split(b"\r\n")[0]:
            raise SystemExit("ws upgrade failed: " + head[:200].decode(errors="replace"))
        self.ws = WS(self.s)

        self.ws.read(12)
        self.ws.send(b"RFB 003.008\n")
        n = self.ws.read(1)[0]
        types = list(self.ws.read(n))
        if 1 not in types:
            raise SystemExit(f"security types {types} (None required)")
        self.ws.send(struct.pack("!B", 1))
        res = struct.unpack("!I", self.ws.read(4))[0]
        if res != 0:
            raise SystemExit(f"security result {res}")
        self.ws.send(struct.pack("!B", 1))

        self.width, self.height = struct.unpack("!HH", self.ws.read(4))
        self.ws.read(16)
        nl = struct.unpack("!I", self.ws.read(4))[0]
        self.name = self.ws.read(nl).decode(errors="replace")
        self.ws.send(struct.pack("!BBH", 2, 0, 1) + struct.pack("!i", 0))

    def request(self, x=0, y=0, w=None, h=None):
        w = w or self.width
        h = h or self.height
        self.ws.send(struct.pack("!BBHHHH", 3, 0, x, y, w, h))

    def drain(self, seconds=0.0):
        """读取并丢弃待处理的服务器消息，避免缓冲区堆积。"""
        end = time.time() + seconds
        try:
            while True:
                if seconds and time.time() >= end:
                    break
                self._skip_message(nonblocking=bool(seconds))
        except Exception:
            pass

    def _skip_message(self, nonblocking=False):
        m = self.ws.read(1)[0]
        if m == 0:
            self.ws.read(1)
            nr = struct.unpack("!H", self.ws.read(2))[0]
            for _ in range(nr):
                x, y, rw, rh, enc = struct.unpack("!HHHHi", self.ws.read(12))
                if enc == 0:
                    self.ws.read(rw * rh * 4)
                elif enc == 1:
                    pass
                elif enc in (-223, -224):
                    pass
                else:
                    raise SystemExit(f"unsupported encoding {enc}")
        elif m == 1:
            self.ws.read(1)
            self.ws.read(2)
            nc = struct.unpack("!H", self.ws.read(2))[0]
            self.ws.read(nc * 6)
        elif m == 2:
            pass
        elif m == 3:
            self.ws.read(3)
            ln = struct.unpack("!I", self.ws.read(4))[0]
            self.ws.read(ln)
        elif m == 150:
            pass
        else:
            raise SystemExit(f"unknown server message {m}")

    def framebuffer(self, x=0, y=0, w=None, h=None):
        """抓取一块画面，返回 (w,h,canvas BGRA) 。"""
        w = w or self.width
        h = h or self.height
        canvas = bytearray(w * h * 4)
        self.request(x, y, w, h)
        deadline = time.time() + 40
        while time.time() < deadline:
            m = self.ws.read(1)[0]
            if m == 0:
                self.ws.read(1)
                nr = struct.unpack("!H", self.ws.read(2))[0]
                got = False
                for _ in range(nr):
                    rx, ry, rw, rh, enc = struct.unpack("!HHHHi", self.ws.read(12))
                    if enc != 0:
                        raise SystemExit(f"need raw, got {enc}")
                    px = self.ws.read(rw * rh * 4)
                    for row in range(rh):
                        src = row * rw * 4
                        dst = ((ry - y + row) * w + (rx - x)) * 4
                        if dst < 0 or dst + rw * 4 > len(canvas):
                            continue
                        canvas[dst:dst + rw * 4] = px[src:src + rw * 4]
                    got = True
                if got and nr >= 1:
                    return w, h, canvas
            elif m == 1:
                self.ws.read(1)
                self.ws.read(2)
                nc = struct.unpack("!H", self.ws.read(2))[0]
                self.ws.read(nc * 6)
            elif m == 2:
                pass
            elif m == 3:
                self.ws.read(3)
                ln = struct.unpack("!I", self.ws.read(4))[0]
                self.ws.read(ln)
        raise SystemExit("framebuffer timeout")

    def pointer(self, x, y, mask=0):
        self.ws.send(struct.pack("!BBHH", 5, mask, x, y))

    def click(self, x, y):
        self.pointer(x, y, 0)
        time.sleep(0.12)
        self.pointer(x, y, 1)
        time.sleep(0.12)
        self.pointer(x, y, 0)
        time.sleep(0.08)

    def key(self, keysym, down=True):
        self.ws.send(struct.pack("!BBxxI", 4, 1 if down else 0, keysym))

    def tap(self, keysym, mods=()):
        for m in mods:
            self.key(m, True)
            time.sleep(0.03)
        self.key(keysym, True)
        time.sleep(0.05)
        self.key(keysym, False)
        for m in reversed(mods):
            time.sleep(0.03)
            self.key(m, False)
        time.sleep(0.05)

    def type_text(self, text):
        """逐字符输入。可打印 ASCII/Latin-1 直接发码点，不需要 Shift。"""
        for ch in text:
            ks = keysym_for(ch)
            if ks is None:
                continue
            self.tap(ks)


def write_png(path, w, h, canvas):
    rgb = bytearray(w * h * 3)
    for i in range(w * h):
        o = i * 4
        p = i * 3
        rgb[p] = canvas[o + 2]
        rgb[p + 1] = canvas[o + 1]
        rgb[p + 2] = canvas[o]
    raw = bytearray()
    stride = w * 3
    for y in range(h):
        raw += b"\x00" + rgb[y * stride:(y + 1) * stride]

    def ck(t, d):
        c = t + d
        return struct.pack("!I", len(d)) + c + struct.pack("!I", zlib.crc32(c) & 0xFFFFFFFF)

    with open(path, "wb") as f:
        f.write(
            b"\x89PNG\r\n\x1a\n"
            + ck(b"IHDR", struct.pack("!IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + ck(b"IDAT", zlib.compress(bytes(raw), 6))
            + ck(b"IEND", b"")
        )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", required=True)
    ap.add_argument("--user", required=True)
    ap.add_argument("--pass", dest="password", required=True)
    ap.add_argument("cmd")
    ap.add_argument("args", nargs="*")
    a = ap.parse_args()

    v = VNC(a.host, a.user, a.password)
    print(f"connected {v.width}x{v.height} desktop={v.name!r}")

    if a.cmd == "shot":
        out = a.args[0] if a.args else "/tmp/vnc.png"
        w, h, canvas = v.framebuffer()
        write_png(out, w, h, canvas)
        sample = [bytes(canvas[i:i + 4]) for i in range(0, w * h * 4, 4000)]
        print(f"saved {out} distinct={len(set(sample))}")
    elif a.cmd == "click":
        x, y = int(a.args[0]), int(a.args[1])
        v.click(x, y)
        print(f"clicked {x},{y}")
    elif a.cmd == "clearandtype":
        v.tap(ord("a"), mods=(CTRL,))
        time.sleep(0.2)
        v.tap(KEYSYM["BackSpace"])
        time.sleep(0.2)
        v.type_text(" ".join(a.args))
        print("cleared and typed")
    elif a.cmd == "type":
        v.type_text(" ".join(a.args))
        print("typed")
    elif a.cmd == "key":
        name = a.args[0]
        v.tap(KEYSYM.get(name, 0xFF0D))
        print(f"key {name}")
    elif a.cmd == "keyctrl":
        v.tap(keysym_for(a.args[0]), mods=(CTRL,))
        print(f"ctrl+{a.args[0]}")
    elif a.cmd == "shotat":
        out, x, y, w, h = a.args[0], int(a.args[1]), int(a.args[2]), int(a.args[3]), int(a.args[4])
        fw, fh, canvas = v.framebuffer(x, y, w, h)
        write_png(out, fw, fh, canvas)
        print(f"saved {out}")
    else:
        raise SystemExit(f"unknown cmd {a.cmd}")


if __name__ == "__main__":
    main()
