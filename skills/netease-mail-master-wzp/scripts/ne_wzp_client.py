#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ne_wzp_client.py — 网易邮箱大师 (com.netease.mobimail 7.19.1) WZP 协议纯 Python 客户端

协议来源（逆向 classes3/5.dex）:
  * 帧格式 / ehs / 握手 / AES 加密: k/p/f/u/c/a/{a,d}, k/p/f/u/a/{a,b,c,d,e,f,g}, k/p/f/u/b/{a,b,c,d}
  * 连接 / locate: k/p/f/c/k/e, k/p/f/c/k/n/{a..l}, k/p/f/c/k/i, k/p/f/c/k/f
  * 业务 RPC: k/p/g/g/{s,c,q,o,m,n,k}, k/p/g/f/{d,i}, com/netease/mailwzp/wmsvr/*

WZP 帧 (version 1, 首字节 0xD1):
    d1 | tag(u16 BE) | appId(u16) | serviceId(u16) | serialId(u16)
       [responseCode(u16) 仅当 tag&0x4000]
       [varint ehsLen     仅当 tag&0x2000]
       [varint bodyLen    仅当 tag&0x1000]
       ehsBytes | bodyBytes
    ehs 条目: code(u16 BE) | len(varint) | value
    加密(tag&0x8000 且非握手明文): ehs、body 各自独立用 AES-128-CBC/PKCS7 加密，
        key = 握手时客户端生成的 16 字节随机数 E，IV = b"0102030405060708"（每次重置）。
    压缩(tag&0x0400): body 按 COMPRESS_TYPE(3) 的 lz4/gzip/deflate 压缩（先压缩后加密）。

握手（实测 key 201）:
    客户端 -> 服务端: tag=0x3000（EHS|BODY，明文）, appId=1, serviceId=0, serial=1,
        ehs: RSA_PUBKEY_VERSION(1)=u16(201), RSA_PUBKEY_MD5(2)=MD5(HEXUPPER(n)+","+HEXUPPER(e)),
             TRACE_ID(20)="mobimailandroid|<uuid>.1.<serial>"
        body: RSA/ECB/PKCS1Padding(公钥 201, 来自 wzp.res) 加密 16 字节 E
    服务端 -> 客户端: responseCode=100 表示成功，之后所有帧用 AES(key=E) 加解密。
    responseCode=496: 公钥过期，body 为旧公钥可解的新公钥(X509)，重发握手；495: 握手失败。

locate（明文，不走握手，TCP 8080）:
    tag=0x2000|0x1000, appId=0, serviceId=1, serial 自增,
    ehs: TRACE_ID(20) = "mobimailandroid|<uuid>.1.<serial>"
    body: {"appid":"3","srvids":[<serviceId>],"user":"<account>"}
    响应 JSON: {"srvs":{"4":["117.135.207.27:443", ...]}, "srvs_v6": {...}}

账号级登录: appId=3, serviceId=4（wzpa:loginone）；
邮件业务 RPC（mbox:*/wzp:*/wzpm:*）: appId=3, serviceId=128（WZPMRequestMessage 统一服务号）。
公共 ehs: masterfp(275)/masterdi(276)/sdid(277)（可选），登录后请求还要 SID(257)/COOKIE(258)/HOST(512)/USERINFO(22)。

会话保存在 $NE_WZP_HOME/sessions/ne_session_<account>.json（默认 ~/.ne_wzp），
其中含 sid/cookie/token 等登录态凭据，只留在本机，不要提交到仓库或发给他人。
"""

import argparse
import base64
import gzip
import hashlib
import json
import os
import socket
import struct
import sys
import time
import uuid

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import padding as asym_padding

HERE = os.path.dirname(os.path.abspath(__file__))
WZP_RES_PATH = os.path.join(HERE, "wzp.res")
# 会话目录：默认 ~/.ne_wzp/sessions，可用环境变量 NE_WZP_HOME 改到别处
WZP_HOME = os.environ.get("NE_WZP_HOME") or os.path.join(os.path.expanduser("~"), ".ne_wzp")
SESS_DIR = os.path.join(WZP_HOME, "sessions")

# ----------------------------------------------------------------------------
# 常量
# ----------------------------------------------------------------------------
WZP_B0 = 0xD1  # 0xD0 | version(1)

TAG_ENCRYPTED = 0x8000
TAG_HAS_RESPONSE_CODE = 0x4000
TAG_HAS_EXTRA_HEADER = 0x2000
TAG_HAS_BODY = 0x1000
TAG_HEART_BEAT = 0x0800
TAG_COMPRESSED = 0x0400
TAG_CHUNKED = 0x0200
TAG_BROADCAST = 0x0100
TAG_SILENT = 0x0080
TAG_FORCE_CLOSE = 0x0040
TAG_TESTER = 0x0020

# WZPCommEHCode
EH_BODY_DIGEST = 0
EH_RSA_PUBKEY_VERSION = 1
EH_RSA_PUBKEY_MD5 = 2
EH_COMPRESS_TYPE = 3
EH_CLIENT_IP = 5
EH_AUTHED_USER = 6
EH_PRIORITY = 8
EH_STREAM_UID = 9
EH_EXPIRED_TIME = 10
EH_CHUNKED_SEQ_NUM = 11
EH_CHUNKED_STATUS_FLAG = 12
EH_TRACE_ID = 20
EH_DOMAIN = 21
EH_SYSTEM_INFO = 22
EH_USERINFO = 22  # MEHCode.USERINFO 也是 22（登录后请求用）
EH_WZPE_CONF_ID = 514
EH_MAX_COMMON_HEADER_CODE = 1024

# MEHCode
MEH_FUNC_ID = 256
MEH_SID = 257
MEH_COOKIE = 258
MEH_REQ_EXT_JSON = 259
MEH_RES_EXT_JSON = 336
MEH_RES_DATA_TYPE = 337
MEH_RES_CODE = 338
MEH_REQ_HOST = 512
MEH_REQ_TIME_OUT = 513
MEH_METHOD = 768

# WZPSCode（登录/账号类 ehs）
SC_METHOD = 256
SC_SID = 257
SC_CLOUD_ID = 262
SC_TOKEN = 263
SC_METHOD_TYPE = 768
SC_SEED_TOKEN = 266
SC_EH_VERSION = 267
SC_EH_SEED = 268
SC_COOKIE = 269
SC_DEVICE_ID = 270
SC_APP_VER_INNER = 271
SC_DEV_TYPE = 272
SC_CODE_111 = 273
SC_CODE_112 = 274
SC_MASTERFP = 275
SC_MASTERDI = 276
SC_SDID = 277
SC_CODE_118 = 280

AES_IV = b"0102030405060708"

# App 常量（e0.c: a=versionCode, b=appId；df/product 在 b==3 时为 mbmail_android）
APP_ID = 3
PRODUCT = "mbmail_android"
APP_VER = "7.19.1"
APP_VER_INT = "398"
CHANNEL = "mobimailandroid"
OS_VERSION = "9"

DEFAULT_LOCATE = [
    "lbs.mail.163.com:8080",
    "103.129.252.78:8080",
    "123.126.97.69:8080",
    "220.181.14.171:8080",
]

# 握手服务
HANDSHAKE_APP_ID = 1
HANDSHAKE_SERVICE_ID = 0
HANDSHAKE_PUBKEY_VERSION = 201  # wzp.res 的 key 201（1024-bit），实测抓包确认
# 账号级 WZP 请求
ACCOUNT_APP_ID = 3
ACCOUNT_SERVICE_ID = 4
# 邮件业务 WZPMRequestMessage(k/p/g/g/q) 统一走 serviceId=128（实测 mbox:getAllFolders /
# wzp:listMessages / wzp:getMessageInfos / wzpm:asyncReadMessage / wzpm:getMessageData）
SERVICE_ID = 128
# master 通道（s.a(Object)/s.b(Object) 用 "master@master.com"）：wzpmmc:appinit 设备注册
MASTER_SERVICE_ID = 152
MASTER_ACCOUNT = "master@master.com"
# 流式 getMessageData
STREAM_APP_ID = 3
STREAM_SERVICE_ID = 128

# 设备标识：不再硬编码某台真机的 uuid。Session 没有 device_id 时随机生成 uuid4 并随会话落盘，
# 同一个 session 后续请求（握手 TRACE_ID、loginone 的 device-id）都用这同一个值。
_FALLBACK_DEVICE_ID = str(uuid.uuid4())
DEFAULT_MASTERFP = ""
DEFAULT_MASTERDI = ""
DEFAULT_SDID = ""


class WzpError(Exception):
    pass


class WzpProtocolError(WzpError):
    pass


# ----------------------------------------------------------------------------
# 基础编码
# ----------------------------------------------------------------------------
def varint(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def read_varint(buf, i=0):
    r = 0
    s = 0
    while True:
        if i >= len(buf):
            raise WzpProtocolError("varint truncated")
        c = buf[i]
        i += 1
        r |= (c & 0x7F) << s
        if not (c & 0x80):
            return r, i
        s += 7
        if s > 35:
            raise WzpProtocolError("varint too long")


def enc_ehs_item(code, value):
    if isinstance(value, str):
        value = value.encode("utf-8")
    elif isinstance(value, int):
        # 整数型 ehs（如 RSA_PUBKEY_VERSION）：<=0xffff 用 2 字节大端
        if 0 <= value <= 0xFFFF:
            value = struct.pack(">H", value)
        elif -0x80000000 <= value <= 0x7FFFFFFF:
            value = struct.pack(">i", value)
        else:
            value = struct.pack(">q", value)
    return struct.pack(">H", code) + varint(len(value)) + value


def encode_ehs(items):
    out = bytearray()
    for code, value in items:
        if value is None:
            continue
        out += enc_ehs_item(code, value)
    return bytes(out)


def parse_ehs(raw):
    out = []
    i = 0
    while i < len(raw):
        if i + 2 > len(raw):
            break
        code = struct.unpack_from(">H", raw, i)[0]
        i += 2
        ln, i = read_varint(raw, i)
        val = raw[i:i + ln]
        i += ln
        out.append((code, val))
    return out


def ehs_get(ehs, code, default=None):
    for c, v in ehs:
        if c == code:
            return v
    return default


# ----------------------------------------------------------------------------
# 加解密
# ----------------------------------------------------------------------------
def aes_encrypt(key, data):
    if not data:
        return b""
    pad = 16 - (len(data) % 16)
    data = data + bytes([pad]) * pad
    c = Cipher(algorithms.AES(key), modes.CBC(AES_IV)).encryptor()
    return c.update(data) + c.finalize()


def aes_decrypt(key, data):
    if not data:
        return b""
    if len(data) % 16:
        raise WzpProtocolError("ciphertext not block aligned: %d" % len(data))
    c = Cipher(algorithms.AES(key), modes.CBC(AES_IV)).decryptor()
    out = c.update(data) + c.finalize()
    if out:
        pad = out[-1]
        if 1 <= pad <= 16 and out[-pad:] == bytes([pad]) * pad:
            out = out[:-pad]
    return out


def load_wzp_res(path=WZP_RES_PATH):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_pubkey(version=0, res_path=WZP_RES_PATH):
    res = load_wzp_res(res_path)
    pem = res["keys"][str(version)]
    return serialization.load_pem_public_key(pem.encode("utf-8"))


def pubkey_md5(pub):
    """RSA_PUBKEY_MD5 = MD5(HEXUPPER(modulus) + "," + HEXUPPER(exponent))（k/p/f/u/a/e;->a(BigInteger,BigInteger)）。"""
    nums = pub.public_numbers()
    nb = nums.n.to_bytes((nums.n.bit_length() + 7) // 8, "big")
    eb = nums.e.to_bytes((nums.e.bit_length() + 7) // 8, "big")
    s = nb.hex().upper() + "," + eb.hex().upper()
    return hashlib.md5(s.encode("ascii")).digest()


def rsa_public_decrypt(pub, data):
    """用 RSA 公钥做解密运算（496 场景：服务端用私钥签名/加密的新公钥，m = c^e mod n）。"""
    nums = pub.public_numbers()
    c = int.from_bytes(data, "big")
    m = pow(c, nums.e, nums.n)
    ln = (nums.n.bit_length() + 7) // 8
    return m.to_bytes(ln, "big")


# ----------------------------------------------------------------------------
# WZP 单元
# ----------------------------------------------------------------------------
class Unit:
    __slots__ = ("tag", "app_id", "service_id", "serial_id", "rc", "ehs", "body", "raw_len")

    def __init__(self, tag=0, app_id=0, service_id=0, serial_id=0, rc=None, ehs=None, body=b""):
        self.tag = tag
        self.app_id = app_id
        self.service_id = service_id
        self.serial_id = serial_id
        self.rc = rc
        self.ehs = ehs or []
        self.body = body or b""
        self.raw_len = 0

    def ehs_get(self, code, default=None):
        return ehs_get(self.ehs, code, default)

    def ehs_str(self, code, default=None):
        v = ehs_get(self.ehs, code)
        if v is None:
            return default
        try:
            return v.decode("utf-8")
        except Exception:
            return v.hex()

    def body_json(self):
        if not self.body:
            return None
        return json.loads(self.body.decode("utf-8"))

    def __repr__(self):
        return "<Unit tag=0x%04x app=%d svc=%d ser=%d rc=%s ehs=%s body=%dB>" % (
            self.tag, self.app_id, self.service_id, self.serial_id, self.rc,
            [c for c, _ in self.ehs], len(self.body))


def decompress_body(body, ctype):
    ctype = (ctype or "").lower()
    if ctype == "gzip":
        return gzip.decompress(body)
    if ctype in ("deflate", "zlib"):
        try:
            return __import__("zlib").decompress(body)
        except Exception:
            return __import__("zlib").decompress(body, -15)
    if ctype == "lz4":
        try:
            import lz4.frame
            return lz4.frame.decompress(body)
        except Exception:
            try:
                import lz4.block
                return lz4.block.decompress(body)
            except Exception as e:
                raise WzpProtocolError("lz4 decompress failed: %r" % (e,))
    raise WzpProtocolError("unknown compress type: %r" % (ctype,))


def compress_body(body, ctype="gzip"):
    if ctype == "gzip":
        return gzip.compress(body)
    if ctype in ("deflate", "zlib"):
        import zlib
        return zlib.compress(body)
    raise WzpProtocolError("unsupported compress type: %r" % (ctype,))


# ----------------------------------------------------------------------------
# 连接
# ----------------------------------------------------------------------------
class WzpConn:
    """一条 WZP TCP 连接（明文 locate 或加密业务连接）。"""

    def __init__(self, host, port=443, timeout=10.0, handshake=True, verbose=False, device_id=None):
        self.host = host
        self.port = port
        self.verbose = verbose
        self.timeout = timeout
        self.device_id = device_id or _FALLBACK_DEVICE_ID
        self.sock = socket.create_connection((host, port), timeout=timeout)
        try:
            self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        self.sock.settimeout(timeout)
        self.buf = b""
        self.key = None
        self.serial = 0
        self.pending = []
        self.closed = False
        if handshake:
            self._handshake()

    # ---- 低层收发 ----
    def _recv_exact(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                self.closed = True
                raise WzpProtocolError("connection closed by peer (want %d, have %d)" % (n, len(self.buf)))
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def _recv_varint(self):
        r = 0
        s = 0
        while True:
            b = self._recv_exact(1)[0]
            r |= (b & 0x7F) << s
            if not (b & 0x80):
                return r
            s += 7
            if s > 35:
                raise WzpProtocolError("varint too long")

    def _sendall(self, data):
        self.sock.sendall(data)

    # ---- 组帧 ----
    @staticmethod
    def build_frame(unit, key=None, plaintext=False, compress=None):
        ehs_raw = encode_ehs(unit.ehs)
        body_raw = unit.body or b""
        tag = unit.tag
        if compress:
            body_raw = compress_body(body_raw, compress)
            tag |= TAG_COMPRESSED
        if key is not None and not plaintext:
            ehs_out = aes_encrypt(key, ehs_raw) if ehs_raw else b""
            body_out = aes_encrypt(key, body_raw) if body_raw else b""
            if ehs_out:
                tag |= TAG_HAS_EXTRA_HEADER
            if body_out:
                tag |= TAG_HAS_BODY
            tag |= TAG_ENCRYPTED
        else:
            ehs_out = ehs_raw
            body_out = body_raw
            if ehs_out:
                tag |= TAG_HAS_EXTRA_HEADER
            if body_out:
                tag |= TAG_HAS_BODY
        frame = bytearray()
        frame.append(WZP_B0)
        frame += struct.pack(">HHHH", tag, unit.app_id, unit.service_id, unit.serial_id)
        if tag & TAG_HAS_RESPONSE_CODE:
            frame += struct.pack(">H", unit.rc or 0)
        if ehs_out:
            frame += varint(len(ehs_out))
        if body_out:
            frame += varint(len(body_out))
        frame += ehs_out
        frame += body_out
        return bytes(frame)

    # ---- 读帧 ----
    def read_unit(self):
        b0 = self._recv_exact(1)[0]
        if (b0 & 0xF0) != 0xD0:
            raise WzpProtocolError("bad magic byte 0x%02x" % b0)
        ver = b0 & 0x03
        if ver != 1:
            raise WzpProtocolError("unsupported frame version %d" % ver)
        tag, app_id, service_id, serial_id = struct.unpack(">HHHH", self._recv_exact(8))
        rc = None
        if tag & TAG_HAS_RESPONSE_CODE:
            rc = struct.unpack(">H", self._recv_exact(2))[0]
        ehs_len = self._recv_varint() if (tag & TAG_HAS_EXTRA_HEADER) else 0
        body_len = self._recv_varint() if (tag & TAG_HAS_BODY) else 0
        ehs_raw = self._recv_exact(ehs_len) if ehs_len else b""
        body_raw = self._recv_exact(body_len) if body_len else b""
        if tag & TAG_ENCRYPTED:
            if self.key is None:
                raise WzpProtocolError("encrypted frame before handshake (rc=%s)" % rc)
            ehs_raw = aes_decrypt(self.key, ehs_raw)
            body_raw = aes_decrypt(self.key, body_raw)
        ehs = parse_ehs(ehs_raw) if ehs_raw else []
        if tag & TAG_COMPRESSED:
            ctype = ehs_get(ehs, EH_COMPRESS_TYPE)
            body_raw = decompress_body(body_raw, ctype.decode("utf-8", "replace") if ctype else "gzip")
        u = Unit(tag, app_id, service_id, serial_id, rc, ehs, body_raw)
        if self.verbose:
            print("[<-] %r" % (u,))
            if u.body[:200]:
                print("     body[:200]=%r" % (u.body[:200],))
        return u

    # ---- 握手 ----
    def _handshake(self):
        E = os.urandom(16)
        # 实测抓包: 握手用 key 201（1024-bit），ehs 必须带
        # RSA_PUBKEY_VERSION=201、RSA_PUBKEY_MD5=MD5(HEXUPPER(n)+","+HEXUPPER(e))、TRACE_ID。
        pub = load_pubkey(HANDSHAKE_PUBKEY_VERSION)
        enc = pub.encrypt(E, asym_padding.PKCS1v15())
        self.serial += 1
        # 握手帧 tag=0（k/p/f/u/c/a/d;->e() 里 b(WZPTag.ENCRYPTED) 清位，最终只带
        # HAS_EXTRA_HEADER|HAS_BODY=0x3000，明文发送）
        unit = Unit(tag=0, app_id=HANDSHAKE_APP_ID, service_id=HANDSHAKE_SERVICE_ID,
                    serial_id=self.serial,
                    ehs=[
                        (EH_RSA_PUBKEY_VERSION, HANDSHAKE_PUBKEY_VERSION),
                        (EH_RSA_PUBKEY_MD5, pubkey_md5(pub)),
                        (EH_TRACE_ID, _trace_id(self.serial, self.device_id).encode("utf-8")),
                    ],
                    body=enc)
        frame = self.build_frame(unit, key=None, plaintext=True)
        if self.verbose:
            print("[->] handshake app=1 svc=0 ser=%d body=%dB ehs=%s" % (self.serial, len(enc), unit.ehs))
        self._sendall(frame)
        resp = self.read_unit()
        if resp.rc == 100:
            self.key = E
            if self.verbose:
                print("[**] handshake ok (rc=100), AES key=%s" % E.hex())
            return
        if resp.rc == 496:
            # 公钥过期：body 为旧公钥解出的新公钥 X509(SubjectPublicKeyInfo)，用 RSA 公钥运算恢复
            try:
                der = rsa_public_decrypt(pub, resp.body)
                idx = der.find(b"\x30\x82")
                if idx > 0:
                    der = der[idx:]
                newpub = serialization.load_der_public_key(der)
                enc2 = newpub.encrypt(E, asym_padding.PKCS1v15())
                self.serial += 1
                unit2 = Unit(tag=TAG_ENCRYPTED, app_id=HANDSHAKE_APP_ID, service_id=HANDSHAKE_SERVICE_ID,
                             serial_id=self.serial,
                             ehs=[(EH_RSA_PUBKEY_VERSION, resp.ehs_get(EH_RSA_PUBKEY_VERSION) or 0)],
                             body=enc2)
                self._sendall(self.build_frame(unit2, key=None, plaintext=True))
                resp2 = self.read_unit()
                if resp2.rc == 100:
                    self.key = E
                    return
                raise WzpError("handshake failed after pubkey refresh: rc=%s" % resp2.rc)
            except WzpError:
                raise
            except Exception as e:
                raise WzpError("handshake 496 and pubkey refresh failed: %r" % (e,))
        raise WzpError("handshake failed: rc=%s ehs=%s body=%r" % (resp.rc, resp.ehs, resp.body[:120]))

    # ---- 请求 ----
    def request(self, app_id, service_id, ehs, body=b"", serial=None, timeout=None, compress=None,
                wait=True):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        if serial is None:
            self.serial += 1
            serial = self.serial
        unit = Unit(tag=0, app_id=app_id, service_id=service_id, serial_id=serial, ehs=ehs, body=body)
        frame = self.build_frame(unit, key=self.key, plaintext=(self.key is None), compress=compress)
        if self.verbose:
            print("[->] app=%d svc=%d ser=%d ehs=%s body=%dB (%r)" % (
                app_id, service_id, serial, [(c, (v[:40] if isinstance(v, bytes) else v)) for c, v in ehs], len(body), body[:160]))
        self._sendall(frame)
        if not wait:
            return serial
        old_timeout = self.sock.gettimeout()
        if timeout:
            self.sock.settimeout(timeout)
        try:
            while True:
                if self.pending:
                    u = self.pending.pop(0)
                else:
                    u = self.read_unit()
                if u.serial_id == serial and (u.tag & TAG_HAS_RESPONSE_CODE):
                    return u
                self.pending.append(u)
        finally:
            if timeout:
                self.sock.settimeout(old_timeout)

    def close(self):
        try:
            self.sock.close()
        except Exception:
            pass
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


# ----------------------------------------------------------------------------
# locate
# ----------------------------------------------------------------------------
def _trace_id(serial, device_id=None):
    return "%s|%s.1.%d" % (CHANNEL, device_id or _FALLBACK_DEVICE_ID, serial)


def locate(service_id, user=None, app_id=APP_ID, timeout=8.0, verbose=False, hosts=None, device_id=None):
    """连接 locate 服务器（明文 WZP），返回 [(ip, port), ...]。"""
    body = {"appid": str(app_id), "srvids": [service_id]}
    if user:
        body["user"] = user
    body_bytes = json.dumps(body, separators=(",", ":")).encode("utf-8")
    last_err = None
    for hostport in (hosts or DEFAULT_LOCATE):
        host, _, port = hostport.partition(":")
        port = int(port or 8080)
        try:
            conn = WzpConn(host, port, timeout=timeout, handshake=False, verbose=verbose, device_id=device_id)
        except Exception as e:
            last_err = e
            continue
        try:
            serial = 1
            ehs = [(EH_TRACE_ID, _trace_id(serial, device_id).encode("utf-8"))]
            resp = conn.request(0, 1, ehs, body_bytes, serial=serial, timeout=timeout)
            if resp.rc != 200:
                last_err = WzpError("locate rc=%s body=%r" % (resp.rc, resp.body[:120]))
                continue
            j = resp.body_json() or {}
            srvs = j.get("srvs") or {}
            lst = srvs.get(str(service_id)) or []
            out = []
            for item in lst:
                ip, _, p = item.rpartition(":")
                out.append((ip, int(p or 443)))
            if not out:
                last_err = WzpError("locate returned no address: %s" % (j,))
                continue
            return out
        except Exception as e:
            last_err = e
        finally:
            conn.close()
    raise WzpError("locate failed: %r" % (last_err,))


# ----------------------------------------------------------------------------
# 会话（含 d$b 登录上下文）
# ----------------------------------------------------------------------------
class Session:
    """对应 App 的 k/p/n/b (d$b) + 设备/指纹常量。"""

    def __init__(self, data=None):
        d = data or {}
        self.account = d.get("account", "")
        self.password = d.get("password", "")  # 明文，仅本地保存时可选
        self.device_id = (d.get("device_id") or (d.get("device") or {}).get("uuid")
                          or str(uuid.uuid4()))
        self.masterfp = d.get("masterfp", "")
        self.masterdi = d.get("masterdi", "")
        self.sdid = d.get("sdid", "")
        self.channel = d.get("channel") or CHANNEL
        self.app_ver = d.get("app_ver") or APP_VER
        self.app_ver_int = d.get("app_ver_int") or APP_VER_INT
        self.os_version = d.get("os_version") or OS_VERSION
        # d$b 字段
        self.sid = d.get("sid", "")
        self.cookie = d.get("cookie", "")
        self.host = d.get("host", "")
        self.xhost = d.get("xhost", "")
        self.sess_token = d.get("sess_token", "")
        self.auth_token = d.get("auth_token", "")
        self.uid = d.get("uid", "")
        self.aid = d.get("aid", "")
        self.is_mbind = bool(d.get("is_mbind", False))
        self.coremail_token = d.get("coremail_token", "")
        self.mixmail_token = d.get("mixmail_token", "")
        self.ntessess_token = d.get("ntessess_token", "")
        self.urssdk_token = d.get("urssdk_token", "")
        self.extra = d.get("wzp_extra", {})

    def to_dict(self):
        return {
            "account": self.account,
            "device_id": self.device_id,
            "masterfp": self.masterfp,
            "masterdi": self.masterdi,
            "sdid": self.sdid,
            "channel": self.channel,
            "app_ver": self.app_ver,
            "app_ver_int": self.app_ver_int,
            "os_version": self.os_version,
            "sid": self.sid,
            "cookie": self.cookie,
            "host": self.host,
            "xhost": self.xhost,
            "sess_token": self.sess_token,
            "auth_token": self.auth_token,
            "uid": self.uid,
            "aid": self.aid,
            "is_mbind": self.is_mbind,
            "coremail_token": self.coremail_token,
            "mixmail_token": self.mixmail_token,
            "ntessess_token": self.ntessess_token,
            "urssdk_token": self.urssdk_token,
            "wzp_extra": self.extra,
        }

    def common_ehs(self):
        ehs = []
        if self.masterfp:
            ehs.append((SC_MASTERFP, self.masterfp.encode("utf-8")))
        if self.masterdi:
            ehs.append((SC_MASTERDI, self.masterdi.encode("utf-8")))
        if self.sdid:
            ehs.append((SC_SDID, self.sdid.encode("utf-8")))
        return ehs

    def session_ehs(self):
        """WZPMRequestMessage(k/p/g/g/q) 追加的 ehs：FUNC_ID/SID/COOKIE/HOST/USERINFO。"""
        ehs = []
        if self.sid:
            ehs.append((MEH_SID, self.sid.encode("utf-8")))
        if self.cookie:
            ehs.append((MEH_COOKIE, self.cookie.encode("utf-8")))
        host = self.host or ""
        if host:
            ehs.append((MEH_REQ_HOST, host.encode("utf-8")))
        uid = self.uid or ""
        ehs.append((EH_USERINFO, ("%d|%s" % (APP_ID, uid)).encode("utf-8")))
        return ehs


def session_path(account):
    safe = account.replace("@", "@").replace("/", "_")
    return os.path.join(SESS_DIR, "ne_session_%s.json" % safe)


def load_session(account, path=None):
    p = path or session_path(account)
    if os.path.exists(p):
        with open(p, "r", encoding="utf-8") as f:
            raw = json.load(f)
        s = Session(raw)
        s.account = raw.get("account") or account
        return s, p
    s = Session({"account": account})
    return s, p


def save_session(sess, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    raw = {}
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                raw = json.load(f)
        except Exception:
            raw = {}
    raw.update(sess.to_dict())
    raw["account"] = sess.account
    raw["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(raw, f, ensure_ascii=False, indent=1)
    return path


# ----------------------------------------------------------------------------
# 登录（wzpa:loginone）
# ----------------------------------------------------------------------------
def md5_hex(s):
    if isinstance(s, str):
        s = s.encode("utf-8")
    return hashlib.md5(s).hexdigest()


def build_loginone_body(sess, account, password):
    body = {
        "funcid": "loginone",
        "username": account,
        "password": md5_hex(password),
        "passtype": "0",
        "df": PRODUCT,
        "product": PRODUCT,
        "type": "1",
        "app-version": sess.app_ver,
        "os-version": sess.os_version,
        "channel": sess.channel,
        "device-id": sess.device_id,
        "returnUrs": "true",
        "returnToken": "true",
    }
    return body


def parse_loginone_response(resp_body):
    j = json.loads(resp_body.decode("utf-8"))
    return j


def apply_login_extra(sess, extra):
    """把 loginone 响应 extraData 映射到 Session（对应 k/p/g/f/d;->a(JSONObject,String)）。"""
    g = extra.get
    sess.sid = g("sid", sess.sid) or sess.sid
    sess.host = g("host", sess.host) or sess.host
    sess.xhost = g("xhost", sess.xhost) or sess.xhost
    sess.uid = g("uid", sess.uid) or sess.uid
    if extra.get("aid"):
        sess.aid = str(extra.get("aid"))
    sess.is_mbind = bool(extra.get("isMbind", sess.is_mbind))
    sess.coremail_token = g("coremailToken", sess.coremail_token) or sess.coremail_token
    sess.mixmail_token = g("mixmailToken", sess.mixmail_token) or sess.mixmail_token
    sess.ntessess_token = g("ntessessToken", sess.ntessess_token) or sess.ntessess_token
    sess.urssdk_token = g("urssdkToken", sess.urssdk_token) or sess.urssdk_token
    sess.auth_token = g("authToken", sess.auth_token) or sess.auth_token
    cookies = extra.get("cookie") or []
    for c in cookies:
        if not isinstance(c, str):
            continue
        up = c.upper()
        if up.startswith("COREMAIL"):
            sess.cookie = c
        elif up.startswith("P_INFO") and not sess.uid:
            sess.uid = c[7:]
        elif up.startswith("MAIL_SESS") or up.startswith("QIYE_SESS"):
            sess.sess_token = c[10:]
    return sess


def appinit_device(sess, verbose=False):
    """新设备注册：wzpmmc:appinit（appId=3, serviceId=152, 账号 master@master.com）。

    对应 App 的 Lk/p/g/f/j/g;->a(String)（DeviceEncryptRequest）+ Lk/p/g/g/j：
    body 是设备信息 JSON（deviceId/devType/appVersion/configId），
    响应 {"code":200,"data":{"masterfp":"...","sdid":"...","checkLmm":false}}。
    把 masterfp/sdid 写回 sess —— 之后 wzpa:loginone 带上它们就是「已登记设备」。
    """
    body = {
        "deviceId": sess.device_id,
        "devType": "android",
        "appVersion": sess.app_ver,
        "configId": 3,
    }
    addrs = locate(MASTER_SERVICE_ID, MASTER_ACCOUNT, verbose=verbose, device_id=sess.device_id)
    if verbose:
        print("[**] appinit locate svc=%d -> %s" % (MASTER_SERVICE_ID, addrs))
    conn = WzpConn(addrs[0][0], addrs[0][1], timeout=10.0, handshake=True, verbose=verbose,
                   device_id=sess.device_id)
    try:
        ehs = [
            (MEH_FUNC_ID, b"wzpmmc:appinit"),
            (EH_USERINFO, ("%d|%s" % (APP_ID, MASTER_ACCOUNT)).encode("utf-8")),
        ]
        resp = conn.request(APP_ID, MASTER_SERVICE_ID, ehs,
                            json.dumps(body, separators=(",", ":")), timeout=15.0)
        if verbose:
            print("[**] appinit rc=%s body=%s" % (resp.rc, resp.body[:400]))
        if resp.rc not in (None, 200):
            raise WzpError("wzpmmc:appinit rc=%s body=%r" % (resp.rc, resp.body[:200]))
        j = json.loads(resp.body.decode("utf-8"))
        if j.get("code") != 200:
            raise WzpError("wzpmmc:appinit failed: %s" % json.dumps(j, ensure_ascii=False)[:300])
        data = j.get("data") or {}
        if data.get("masterfp"):
            sess.masterfp = data["masterfp"]
        if data.get("sdid"):
            sess.sdid = str(data["sdid"])
        return data
    finally:
        conn.close()


def wzp_login(sess, password, service_id=ACCOUNT_SERVICE_ID, verbose=False, conn=None,
              auto_register=True):
    """执行 wzpa:loginone，成功后返回 (sess, 原始响应 json)。

    auto_register=True 且会话还没有 masterfp/sdid 时，先调 wzpmmc:appinit 登记设备
    （新 device_id 不登记直接登录容易被风控返回 cause=OM_RETURN_RISK）。
    """
    if auto_register and (not sess.masterfp or not sess.sdid):
        try:
            appinit_device(sess, verbose=verbose)
        except Exception as e:
            if verbose:
                print("[!!] appinit 设备注册失败（继续尝试直接登录）: %r" % (e,))
    body = build_loginone_body(sess, sess.account, password)
    ehs = sess.common_ehs() + [
        (MEH_FUNC_ID, b"wzpa:loginone"),
        (SC_APP_VER_INNER, sess.device_id.encode("utf-8")),
        (SC_DEV_TYPE, PRODUCT.encode("utf-8")),
        (SC_CODE_112, sess.app_ver.encode("utf-8")),
    ]
    own = conn is None
    if own:
        addrs = locate(service_id, sess.account, verbose=verbose, device_id=sess.device_id)
        if verbose:
            print("[**] locate svc=%d -> %s" % (service_id, addrs))
        conn = WzpConn(addrs[0][0], addrs[0][1], timeout=10.0, handshake=True, verbose=verbose,
                       device_id=sess.device_id)
    try:
        resp = conn.request(APP_ID, service_id, ehs, body, timeout=12.0)
        if verbose:
            print("[**] loginone resp rc=%s body=%s" % (resp.rc, resp.body[:500]))
        j = parse_loginone_response(resp.body)
        if j.get("result"):
            if j.get("risk") and not j.get("sid"):
                raise WzpError("login risk account with no sid: %s" % (j,))
            # wzpa:loginone 的响应是平铺 JSON（无 extraData 包装）；兼容两种结构
            extra = j.get("extraData") or j
            apply_login_extra(sess, extra)
            return sess, j
        # 失败：打印错误
        raise WzpError("loginone failed: code=%s tdCode=%s tdSubCode=%s msg=%s raw=%s" % (
            j.get("code"), j.get("tdCode"), j.get("tdSubCode"), j.get("msg"), json.dumps(j, ensure_ascii=False)[:500]))
    finally:
        if own:
            conn.close()


# ----------------------------------------------------------------------------
# 业务请求封装
# ----------------------------------------------------------------------------
class WzpMailClient:
    def __init__(self, sess, service_id=SERVICE_ID, verbose=False):
        self.sess = sess
        self.service_id = service_id
        self.verbose = verbose
        self.conn = None
        self.addrs = []

    def connect(self, service_id=None, stream=False):
        svc = service_id or (STREAM_SERVICE_ID if stream else self.service_id)
        self.addrs = locate(svc, self.sess.account, verbose=self.verbose, device_id=self.sess.device_id)
        self.conn = WzpConn(self.addrs[0][0], self.addrs[0][1], timeout=15.0, handshake=True,
                            verbose=self.verbose, device_id=self.sess.device_id)
        return self.conn

    def close(self):
        if self.conn:
            self.conn.close()
            self.conn = None

    def call(self, func_id, body, service_id=None, app_id=APP_ID, extra_ehs=None, timeout=15.0, compress=None):
        if self.conn is None or self.conn.closed:
            self.connect(service_id=service_id)
        ehs = self.sess.common_ehs() + self.sess.session_ehs() + [(MEH_FUNC_ID, func_id.encode("utf-8"))]
        if extra_ehs:
            ehs += extra_ehs
        resp = self.conn.request(app_id, service_id or self.service_id, ehs, body, timeout=timeout, compress=compress)
        if resp.rc not in (None, 200):
            raise WzpError("wzp %s rc=%s body=%r" % (func_id, resp.rc, resp.body[:300]))
        return resp

    def call_json(self, func_id, body, **kw):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        r = self.call(func_id, body, **kw)
        if not r.body:
            return None
        return json.loads(r.body.decode("utf-8"))

    # ---- 邮件读取（业务请求统一走 serviceId=128，WZPMRequestMessage k/p/g/g/q） ----
    def get_folders(self):
        """mbox:getAllFolders → [{"id":1,"name":"收件箱","flags":{...}}, ...]"""
        return self.call_json("mbox:getAllFolders", b"", service_id=SERVICE_ID)

    def list_messages(self, fid=1, limit=20, sent_date="", read=None, label0=None, desc=None):
        """wzp:listMessages → [mid, ...]（WmsvrFolder$d 字段：sentDate/fids/read/label0/desc/limit）"""
        body = {"sentDate": sent_date}
        if fid == "flaged":
            body["label0"] = 1
        else:
            body["fids"] = [int(fid)]
        if read is not None and read >= 0:
            body["read"] = int(read)
        if label0 is not None and label0 >= 0:
            body["label0"] = int(label0)
        if desc is not None and desc >= 0:
            body["desc"] = int(desc)
        body["limit"] = int(limit)
        return self.call_json("wzp:listMessages", body, service_id=SERVICE_ID)

    def get_message_infos(self, ids, filter_=None):
        """wzp:getMessageInfos → [{fid, subject, flags, mid, hmid, sentDate, size, from, to, tag, ...}]"""
        body = {"ids": list(ids), "returnThreadsInfo": True, "returnTag": True, "returnMerch": True}
        if filter_:
            body["filter"] = list(filter_)
        return self.call_json("wzp:getMessageInfos", body, service_id=SERVICE_ID)

    def read_message(self, mid, full=False):
        """wzpm:asyncReadMessage → 邮件结构 JSON（from/to/subject/sentDate/html/text/attachments）"""
        if full:
            body = {
                "id": mid, "mode": "both", "autoName": False, "unlock": True, "header": True,
                "returnHeaders": {"From": ""},
            }
        else:
            body = {"id": mid}
        return self.call_json("wzpm:asyncReadMessage", body, service_id=SERVICE_ID, timeout=20.0)

    def get_message_data(self, mid, part, offset=0, timeout=30.0, max_bytes=None):
        """wzpm:getMessageData（k/p/g/g/k 流式请求）：JSON 放 ehs REQ_EXT_JSON(259)，
        响应 body 为 part 原始内容；若 tag 带 CHUNKED 则按 CHUNKED_STATUS_FLAG(1=还有,2=最后) 收完。"""
        if self.conn is None or self.conn.closed:
            self.connect(service_id=SERVICE_ID)
        ext = {"mid": mid, "part": int(part)}
        if offset:
            ext["offset"] = int(offset)
        ext_bytes = json.dumps(ext, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        ehs = self.sess.common_ehs() + self.sess.session_ehs() + [
            (MEH_FUNC_ID, b"wzpm:getMessageData"),
            (MEH_REQ_EXT_JSON, ext_bytes),
        ]
        conn = self.conn
        ser = conn.request(APP_ID, SERVICE_ID, ehs, b"", timeout=timeout, wait=False)
        out = bytearray()
        old_timeout = conn.sock.gettimeout()
        conn.sock.settimeout(timeout)
        try:
            while True:
                u = conn.pending.pop(0) if conn.pending else conn.read_unit()
                if u.serial_id != ser:
                    conn.pending.append(u)
                    continue
                if u.rc not in (None, 200):
                    raise WzpError("wzpm:getMessageData rc=%s ehs=%s body=%r" % (u.rc, u.ehs, u.body[:200]))
                out += u.body or b""
                if max_bytes and len(out) >= max_bytes:
                    break
                if not (u.tag & TAG_CHUNKED):
                    break
                st = u.ehs_get(EH_CHUNKED_STATUS_FLAG)
                if st is not None and (st[0] if isinstance(st, (bytes, bytearray)) else st) == 2:
                    break
                # 否则继续读后续分块
                if self.verbose:
                    print("[..] chunk %d bytes, total %d" % (len(u.body or b""), len(out)))
        finally:
            conn.sock.settimeout(old_timeout)
        return bytes(out)

    def fetch_mail(self, mid, decode=True):
        """便捷方法：asyncReadMessage + 下载 text/html 两个 part，返回 (struct, {part_id: bytes})"""
        import quopri
        info = self.read_message(mid)
        parts = {}
        for key in ("text", "html"):
            p = info.get(key)
            if not p or "id" not in p:
                continue
            raw = self.get_message_data(mid, p["id"], timeout=30.0)
            enc = (p.get("encoding") or "").lower()
            if decode and enc == "quoted-printable":
                raw = quopri.decodestring(raw)
            elif decode and enc == "base64":
                raw = base64.b64decode(raw)
            parts[key] = raw
        return info, parts

    # ---- 发信（mbox:compose；ComposeRequest k/p/g/f/j/b 两步状态机，svc=128） ----
    @staticmethod
    def _compose_res_code(resp):
        """响应 ehs RES_CODE(338)：通常为 {"code":"S_OK"}；也兼容纯字符串 "200"。"""
        raw = ehs_get(resp.ehs, MEH_RES_CODE)
        if not raw:
            return None
        txt = raw.decode("utf-8", "replace").strip()
        try:
            j = json.loads(txt)
            if isinstance(j, dict):
                return str(j.get("code") or j.get("rc") or "")
        except Exception:
            pass
        return txt

    def compose_step1(self, service_id=SERVICE_ID):
        """mbox:compose 第 1 步：body 为常量 "{}"（k/p/g/f/i;->a()）。
        响应形如 "(draftId)"（ComposeRequest;->a(s$g) 用 substring(1,len-1) 取 draftId）。"""
        resp = self.call("mbox:compose", b"{}", service_id=service_id)
        txt = (resp.body or b"").decode("utf-8", "replace").strip()
        code = self._compose_res_code(resp)
        if self.verbose:
            print("[compose] step1 rc=%s code=%r body=%r" % (resp.rc, code, txt[:200]))
        if code and code not in ("200", "S_OK", "S_PARTIAL_OK"):
            raise WzpError("mbox:compose step1 code=%s body=%r" % (code, txt[:300]))
        draft_id = txt
        if len(draft_id) >= 2 and draft_id[0] == "(" and draft_id[-1] == ")":
            draft_id = draft_id[1:-1].strip()
        if len(draft_id) >= 2 and draft_id[0] == '"' and draft_id[-1] == '"':
            draft_id = draft_id[1:-1]
        if draft_id.startswith("{"):
            j = json.loads(draft_id)
            draft_id = str(j.get("id") or j.get("draftId") or j.get("sid") or "")
        return draft_id

    @staticmethod
    def build_compose_payload(draft_id, account, to, subject, body, cc=None, bcc=None,
                              html=True, action="deliver", save_sent=True, priority=3,
                              schedule_date=None):
        """复刻 k/p/g/f/i;->a(String draftId, k/p/n/u, String account)（deliver/schedule）
        与 a(Z, k/p/n/u, String draftId, String account)（save）的请求体。"""
        attrs = {
            "id": draft_id,
            "account": account,
            "subject": subject or "",
            "content": body or "",
            "saveSentCopy": bool(save_sent),
            "priority": int(priority),
            "isHtml": bool(html),
            "to": [str(x) for x in (to or [])],
            "cc": [str(x) for x in (cc or [])],
            "bcc": [str(x) for x in (bcc or [])],
        }
        payload = {
            "id": draft_id,
            "action": action if action in ("deliver", "save", "schedule") else "deliver",
        }
        if payload["action"] == "save":
            # 草稿：a(Z,u,draftId,account) 走 a(JSONObject, content|headers)
            payload["notReturn"] = ["content", "headers"]
        elif payload["action"] == "schedule":
            # 定时：u.D()>0 → action=schedule + notifyEML + attrs.scheduleDate(ms)
            payload["notifyEML"] = True
            if schedule_date:
                attrs["scheduleDate"] = int(schedule_date)
        else:
            payload["returnInfo"] = True
            payload["returnSavedSent"] = True
        payload["attrs"] = attrs
        return payload

    def send_mail(self, to, subject, body, cc=None, bcc=None, html=True, action="deliver",
                  priority=3, save_sent=True, draft_id=None, schedule_date=None,
                  service_id=SERVICE_ID):
        """两步发信：step1 取 draftId → step2 deliver（或 save 存草稿 / schedule 定时）。
        to/cc/bcc 元素为地址字符串（可带显示名，如 '"张三" <a@b.com>' 或 'a@b.com'）。
        返回 {"draft_id", "code", "raw", ["msid"], ["mid"], ["response"]}。"""
        if draft_id is None:
            draft_id = self.compose_step1(service_id=service_id)
        payload = self.build_compose_payload(draft_id, self.sess.account, to, subject, body,
                                             cc=cc, bcc=bcc, html=html, action=action,
                                             save_sent=save_sent, priority=priority,
                                             schedule_date=schedule_date)
        data = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        if self.verbose:
            preview = data[:600].decode("utf-8", "replace")
            print("[compose] step2 draft=%s action=%s payload=%s..." % (draft_id, action, preview))
        resp = self.call("mbox:compose", data, service_id=service_id, timeout=30.0)
        txt = (resp.body or b"").decode("utf-8", "replace")
        code = self._compose_res_code(resp)
        if self.verbose:
            print("[compose] step2 rc=%s code=%r body=%r" % (resp.rc, code, txt[:500]))
        if code and code not in ("200", "S_OK", "S_PARTIAL_OK"):
            raise WzpError("mbox:compose step2 code=%s body=%r" % (code, txt[:400]))
        out = {"draft_id": draft_id, "code": code, "raw": txt}
        try:
            j = json.loads(txt) if txt.strip() else {}
        except Exception:
            j = None
        if isinstance(j, dict):
            out["response"] = j
            ss = j.get("savedSent")
            if isinstance(ss, dict) and "mid" in ss:
                out["msid"] = ss.get("msid")
                out["mid"] = "%s:%s" % (ss.get("msid"), ss.get("mid"))
        return out

    # ---- 邮件管理（WmsvrFolder：deleteMessages / updateMessageInfos / updateMessageTags） ----
    def delete_messages(self, ids, service_id=SERVICE_ID):
        """mbox:deleteMessages，body {"ids":[...]}（进已删除/草稿直接删）。"""
        return self.call_json("mbox:deleteMessages", {"ids": list(ids)}, service_id=service_id)

    def update_message_infos(self, ids, attrs, service_id=SERVICE_ID):
        """mbox:updateMessageInfos，body {"ids":[...],"attrs":{...}}；attrs 如 {"fid":4} 移动到已删除。"""
        return self.call_json("mbox:updateMessageInfos", {"ids": list(ids), "attrs": attrs},
                              service_id=service_id)

    def update_message_tags(self, ids, tags, op="add", service_id=SERVICE_ID):
        """mbox:updateMessageTags，body {"ids":[...], "add"|"set"|"delete":[...]}。"""
        return self.call_json("mbox:updateMessageTags", {"ids": list(ids), op: list(tags)},
                              service_id=service_id)


# ----------------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------------
def cmd_probe(args):
    addrs = locate(args.service, args.user, verbose=True)
    print("locate svc=%d user=%s -> %s" % (args.service, args.user, addrs))
    conn = WzpConn(addrs[0][0], addrs[0][1], timeout=10.0, handshake=True, verbose=True)
    print("handshake ok, key=%s" % conn.key.hex())
    conn.close()


def cmd_login(args):
    if not args.account:
        raise SystemExit("请用 --account 指定邮箱账号，例如: --account you@126.com login --password '***'")
    sess, path = load_session(args.account)
    if args.masterfp:
        sess.masterfp = args.masterfp
    if args.masterdi:
        sess.masterdi = args.masterdi
    if args.sdid:
        sess.sdid = args.sdid
    sess, j = wzp_login(sess, args.password, verbose=True)
    save_session(sess, path)
    print("\nLOGIN OK")
    for k in ("sid", "host", "xhost", "uid", "aid", "is_mbind", "cookie", "sess_token", "auth_token",
              "coremail_token", "mixmail_token", "ntessess_token", "urssdk_token"):
        v = getattr(sess, k)
        if isinstance(v, str) and len(v) > 80:
            v = v[:80] + "..."
        print("  %-16s %s" % (k, v))
    print("  saved -> %s" % path)


def cmd_register(args):
    if not args.account:
        raise SystemExit("请用 --account 指定邮箱账号，例如: --account you@126.com register")
    sess, path = load_session(args.account)
    data = appinit_device(sess, verbose=True)
    save_session(sess, path)
    print("device_id :", sess.device_id)
    print("sdid      :", sess.sdid)
    mfp = sess.masterfp or ""
    print("masterfp  :", (mfp[:60] + "...") if len(mfp) > 60 else mfp)
    print("saved ->", path)


def _open_client(args):
    if not args.account:
        raise SystemExit("请用 --account 指定邮箱账号（或设置环境变量 NE_ACCOUNT）")
    sess, path = load_session(args.account)
    if not sess.sid:
        raise WzpError("会话缺少 sid（%s 不存在或未登录），请先执行 login" % path)
    cli = WzpMailClient(sess, verbose=getattr(args, "verbose", False))
    return cli, sess


def cmd_folders(args):
    cli, sess = _open_client(args)
    try:
        for f in cli.get_folders():
            print("%4s  %-10s %s" % (f.get("id"), f.get("name"), json.dumps(f.get("flags", {}), ensure_ascii=False)))
    finally:
        cli.close()


def cmd_list(args):
    cli, sess = _open_client(args)
    try:
        ids = cli.list_messages(fid=args.fid, limit=args.limit, sent_date=args.sent_date)
        print("ids (%d): %s" % (len(ids), ids[:3]))
        if not ids:
            return
        infos = cli.get_message_infos(ids)
        for it in infos:
            flags = it.get("flags") or {}
            mark = " " if flags.get("read") else "*"
            att = "📎" if flags.get("attached") else "  "
            print("%s%s %-22s %-40s %s" % (mark, att, it.get("mid"), (it.get("subject") or "")[:40], it.get("from")))
            if args.json:
                print(json.dumps(it, ensure_ascii=False))
    finally:
        cli.close()


def cmd_read(args):
    cli, sess = _open_client(args)
    try:
        mid = args.mid
        if mid == "last":
            ids = cli.list_messages(fid=args.fid, limit=1)
            if not ids:
                print("no messages")
                return
            mid = ids[0]
        info, parts = cli.fetch_mail(mid)
        print("mid      :", mid)
        print("subject  :", info.get("subject"))
        print("from     :", info.get("from"))
        print("to       :", info.get("to"))
        print("sentDate :", info.get("sentDate"))
        for k, v in parts.items():
            print("%-8s : %d bytes" % (k, len(v)))
        if args.save:
            os.makedirs(os.path.dirname(args.save), exist_ok=True) if os.path.dirname(args.save) else None
            for k, v in parts.items():
                ext = ".html" if k == "html" else ".txt"
                p = args.save + ext
                with open(p, "wb") as f:
                    f.write(v)
                print("saved ->", p)
        if args.print_text and "text" in parts:
            sys.stdout.write(parts["text"].decode("utf-8", "replace")[:4000])
    finally:
        cli.close()


def cmd_send(args):
    cli, sess = _open_client(args)
    try:
        body = args.body
        if args.body_file:
            with open(args.body_file, "r", encoding="utf-8") as f:
                body = f.read()
        if body is None:
            body = ""
        if args.plain:
            html = False
        else:
            html = True
            if "<" not in body:
                # 纯文本自动包一层 <pre>/<div>，避免 HTML 模式下换行丢失
                esc = (body.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                           .replace("\n", "<br>\n"))
                body = "<div>%s</div>" % esc
        to = [x for x in (args.to or []) if x]
        cc = [x for x in (args.cc or []) if x]
        bcc = [x for x in (args.bcc or []) if x]
        if not to and args.action != "save":
            raise WzpError("缺少收件人 --to")
        res = cli.send_mail(to, args.subject or "", body, cc=cc, bcc=bcc, html=html,
                            action=args.action, priority=args.priority, draft_id=args.draft_id,
                            schedule_date=args.schedule_date)
        print("draft_id :", res.get("draft_id"))
        print("code     :", res.get("code"))
        if res.get("mid"):
            print("savedSent:", res["mid"])
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        elif not res.get("mid") and args.action == "deliver":
            print("raw      :", (res.get("raw") or "")[:500])
    finally:
        cli.close()


def cmd_delete(args):
    cli, sess = _open_client(args)
    try:
        mids = list(args.mid)
        r = cli.delete_messages(mids)
        print("delete:", mids, "->", r)
    finally:
        cli.close()


def cmd_move(args):
    cli, sess = _open_client(args)
    try:
        mids = list(args.mid)
        r = cli.update_message_infos(mids, {"fid": int(args.fid)})
        print("move:", mids, "-> fid", args.fid, "->", r)
    finally:
        cli.close()


def main():
    ap = argparse.ArgumentParser(description="网易邮箱大师 WZP 纯 Python 客户端")
    ap.add_argument("--account", default=os.environ.get("NE_ACCOUNT"),
                    help="邮箱账号（或环境变量 NE_ACCOUNT）；除 probe 外都需要")
    ap.add_argument("--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd")

    p = sub.add_parser("probe", help="测试 locate + 握手")
    p.add_argument("--service", type=int, default=ACCOUNT_SERVICE_ID)
    p.add_argument("--user", default=None)
    p.set_defaults(func=cmd_probe)

    p = sub.add_parser("register", help="wzpmmc:appinit 新设备注册（拿 masterfp/sdid，login 会自动调用）")
    p.set_defaults(func=cmd_register)

    p = sub.add_parser("login", help="wzpa:loginone 登录（拿到 sid/cookie/host/authToken 等）")
    p.add_argument("--password", default=None)
    p.add_argument("--masterfp", default=None)
    p.add_argument("--masterdi", default=None)
    p.add_argument("--sdid", default=None)
    p.set_defaults(func=cmd_login)

    p = sub.add_parser("folders", help="mbox:getAllFolders 列出文件夹")
    p.set_defaults(func=cmd_folders)

    p = sub.add_parser("list", help="wzp:listMessages + getMessageInfos 列出邮件")
    p.add_argument("--fid", default="1", help="文件夹 id（1=收件箱）或 flaged")
    p.add_argument("--limit", type=int, default=10)
    p.add_argument("--sent-date", default="")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("read", help="读取邮件结构并下载 text/html 正文")
    p.add_argument("--mid", default="last", help="消息 id，或 last 表示最新一封")
    p.add_argument("--fid", default="1")
    p.add_argument("--save", default=None, help="保存前缀（生成 .html/.txt）")
    p.add_argument("--print-text", action="store_true")
    p.set_defaults(func=cmd_read)

    p = sub.add_parser("send", help="mbox:compose 发信（两步状态机）")
    p.add_argument("--to", action="append", default=[], help="收件人，可重复/逗号分隔")
    p.add_argument("--cc", action="append", default=[])
    p.add_argument("--bcc", action="append", default=[])
    p.add_argument("--subject", default="")
    p.add_argument("--body", default=None)
    p.add_argument("--body-file", default=None)
    p.add_argument("--plain", action="store_true", help="纯文本模式（isHtml=false）")
    p.add_argument("--action", default="deliver", choices=["deliver", "save", "schedule"])
    p.add_argument("--priority", type=int, default=3)
    p.add_argument("--schedule-date", type=int, default=None, help="定时发送时间（epoch 毫秒），配合 --action schedule")
    p.add_argument("--draft-id", default=None)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_send)

    p = sub.add_parser("delete", help="mbox:deleteMessages 删除邮件/草稿")
    p.add_argument("--mid", action="append", required=True)
    p.set_defaults(func=cmd_delete)

    p = sub.add_parser("move", help="mbox:updateMessageInfos 移动邮件到指定文件夹")
    p.add_argument("--mid", action="append", required=True)
    p.add_argument("--fid", type=int, required=True, help="目标文件夹 id（4=已删除, 1=收件箱 ...）")
    p.set_defaults(func=cmd_move)

    args = ap.parse_args()
    if not getattr(args, "func", None):
        ap.print_help()
        return
    if args.cmd == "login" and args.password is None:
        args.password = os.environ.get("NE_PASSWORD") or input("password: ")
    # --to/--cc/--bcc 支持逗号分隔与重复参数
    for attr in ("to", "cc", "bcc"):
        if hasattr(args, attr):
            flat = []
            for v in getattr(args, attr):
                flat += [x.strip() for x in v.split(",") if x.strip()]
            setattr(args, attr, flat)
    args.func(args)


if __name__ == "__main__":
    main()
