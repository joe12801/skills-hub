# -*- coding: utf-8 -*-
"""
v4 user 999 identity harness (NO spawn gating, NO framework Java hooks, NO native inline hooks).

Key upgrades over v3:
1. Acquisition: device-side pure-shell-builtin /proc scanner freezes (SIGSTOP) any process whose
   cmdline starts with com.kuaishou.nebula AND real UID satisfies 99900000 <= uid < 100000000.
   PC attaches via Frida, loads script, sends SIGCONT (kill -CONT). Never touches user 0.
2. Minimal Java hook footprint (avoids weapon/p0/gk reflection hook detection of framework APIs):
   - Watermelon.jniCommand: gRdi/gRdi2, socSerial, sno/psno, plus NEW:
       0x11001a (getDu)   -> "2@" + 32 hex (IDENT.duHash)
       0x120005 (nzz)     -> JSON values replaced with fresh "fuels:<16B b64>" style strings
       0x120002 (ckro su) -> "" (no su binary found)
       0x11000c (crtt)    -> keep hardware name, tweak numeric "0" slightly
   - OaidHelper / OaidHelperGrowth -> fake OAID (proven to land in k97).
   - Watermelon.ssec (JSON input bytes) & atlasEncrypt (ztdfp deviceInfo protobuf input bytes):
     idempotent egress rewrite of k31 / k111 / k39 (boot ms) / k5 & k93.20 (storage) / k46 (RAM).
     Only touches messages proven to be deviceInfo (has fields 31 & 111 and 22/27), never _5 status.
3. Guards: user 0 nebula running -> force-stop user 0; verify stopped="true" & u0 md5; unhooked
   user 999 nebula (outside attach window) -> SIGSTOP + force-stop user 999; Frida heartbeat.
"""
import base64
import gzip
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time

BASE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.join(BASE, '_u999_frida')
os.makedirs(WORK, exist_ok=True)
IDENT_PATH = os.path.join(WORK, 'identity_v4.json')
LOG_PATH = os.path.join(WORK, 'harness_v4.log')
STOP_PATH = os.path.join(WORK, 'STOP_V4')
DEV_STOP_PATH = '/data/local/tmp/_v4_freezer_stop'
BRIDGE_BUNDLE = os.environ.get(
    'KS_U999_BRIDGE_BUNDLE', os.path.join(BASE, '_moji_read', 'fbridge', 'java-bridge.bundle.js')
)
SERIAL = os.environ.get('KS_ADB_SERIAL', '')
MAIN_UID = os.environ.get('KS_MAIN_UID', '')
PKG = 'com.kuaishou.nebula'
TARGET_USER = 999

os.environ['MSYS_NO_PATHCONV'] = '1'


def _require_serial():
    if not SERIAL:
        raise RuntimeError('KS_ADB_SERIAL env var is required (explicit target ADB serial, refuses implicit device)')


def _u0_md5_targets():
    paths = []
    if MAIN_UID:
        paths.append('/data/data/com.kuaishou.nebula/files/.eve_kakarotto_%s' % MAIN_UID)
    paths.append('/data/data/com.kuaishou.nebula/files/.sttdd2')
    return ' '.join(paths)


def sh_root(cmd, timeout=20):
    _require_serial()
    from adb_safe import run_adb
    b64 = base64.b64encode(cmd.encode('utf-8')).decode('ascii')
    out, rc = '', 0
    for _attempt in range(4):
        out, rc = run_adb(['shell', 'echo %s | base64 -d | su -c sh' % b64], timeout=timeout)
        if rc == 0 and '[TIMEOUT' not in out:
            return out
        time.sleep(0.5)
    if rc != 0:
        out += '\n[rc=%s]' % rc
    return out


def su_script(script, timeout=20):
    return sh_root(script, timeout=timeout)


def log_line(msg):
    line = '%s %s\n' % (time.strftime('%Y-%m-%d %H:%M:%S'), msg)
    try:
        with open(LOG_PATH, 'a', encoding='utf-8') as f:
            f.write(line)
    except Exception:
        pass
    print(line.rstrip(), flush=True)


def luhn_imei(tac8, serial6):
    digits = tac8 + serial6
    total = 0
    for i, ch in enumerate(digits):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return digits + str((10 - (total % 10)) % 10)


def make_identity(force_new=False):
    if os.path.exists(IDENT_PATH) and not force_new:
        with open(IDENT_PATH, 'r', encoding='utf-8') as f:
            d = json.load(f)
        changed = False
        for k, fn in [
            ('wifiMac', lambda: 'ac:c1:ee:%02x:%02x:%02x' % (secrets.randbelow(256), secrets.randbelow(256), secrets.randbelow(256))),
            ('bssid', lambda: 'dc:fe:18:%02x:%02x:%02x' % (secrets.randbelow(256), secrets.randbelow(256), secrets.randbelow(256))),
            ('blueMac', lambda: ('AC:C1:EE:%02X:%02X:%02X' % (secrets.randbelow(256), secrets.randbelow(256), secrets.randbelow(256))).upper()),
            ('wifiSsid', lambda: 'TP-LINK_%04X' % secrets.randbelow(65536)),
            ('simOperator', lambda: '46000'),
        ]:
            if k not in d:
                d[k] = fn()
                changed = True
        if changed:
            with open(IDENT_PATH, 'w', encoding='utf-8') as f:
                json.dump(d, f, ensure_ascii=False, indent=2)
        return d
    imei = luhn_imei('86141403', '%06d' % secrets.randbelow(1000000))
    imei2 = luhn_imei('86141403', '%06d' % secrets.randbelow(1000000))
    alpha = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ'
    android_id = secrets.token_hex(8)
    fuels_map = {}
    for k in '12345678':
        fuels_map[k] = base64.b64encode(hashlib.sha256(('fuels-v4:' + android_id + ':' + k).encode()).digest()[:16]).decode('ascii')
    ident = {
        'androidId': android_id,
        'imei': imei,
        'imei2': imei2,
        'meid': '99' + imei[:12],
        'serial': secrets.token_hex(4),
        'oaid': secrets.token_hex(8),
        'iccid': '898600' + '%014d' % secrets.randbelow(100000000000000),
        'imsi': '46000' + '%010d' % secrets.randbelow(10000000000),
        'rilSno': ''.join(secrets.choice(alpha) for _ in range(12)),
        'rilPsno': '99' + '%012d' % secrets.randbelow(1000000000000),
        'socSerial': str(1000000000 + secrets.randbelow(9000000000)),
        'wifiMac': 'ac:c1:ee:%02x:%02x:%02x' % (secrets.randbelow(256), secrets.randbelow(256), secrets.randbelow(256)),
        'bssid': 'dc:fe:18:%02x:%02x:%02x' % (secrets.randbelow(256), secrets.randbelow(256), secrets.randbelow(256)),
        'blueMac': ('AC:C1:EE:%02X:%02X:%02X' % (secrets.randbelow(256), secrets.randbelow(256), secrets.randbelow(256))).upper(),
        'wifiSsid': 'TP-LINK_%04X' % secrets.randbelow(65536),
        'simOperator': '46000',
        'duHash': hashlib.md5(('du-v4:' + android_id).encode()).hexdigest(),
        'fuelsMap': fuels_map,
        'fuelsToken': 'fuels:' + fuels_map['1'],
        # fake boot wall-clock ~26h17m ago (different from real boot shared with main account)
        'bootMs': int(time.time() * 1000) - (26 * 3600 + 17 * 60) * 1000 - secrets.randbelow(50000),
        # storage total bytes: multiple of 4096, close to 112GiB but distinct
        'storageBytes': 120294608896 - (134501 * 4096),
        # RAM MemTotal bytes: multiple of 1024, slightly shifted
        'ramBytes': 5987266560 - 33554432,
        'mem0': 3308696535 - 4194304,
    }
    with open(IDENT_PATH, 'w', encoding='utf-8') as f:
        json.dump(ident, f, ensure_ascii=False, indent=2)
    return ident


HOOK_JS = r"""
'use strict';
var IDENT = __IDENT_JSON__;
var REAL_VALUE_MAP = __REAL_VALUE_MAP_JSON__;
var REAL_MAC_MAP = __REAL_MAC_MAP_JSON__;

function revStr(s) {
    var a = String(s).split('');
    a.reverse();
    return a.join('');
}
function mulberry32(a) {
    return function() {
        var t = a += 0x6D2B79F5;
        t = Math.imul(t ^ (t >>> 15), t | 1);
        t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
        return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
}
function hashSeed(str) {
    var h = 2166136261 >>> 0;
    for (var i = 0; i < str.length; i++) {
        h ^= str.charCodeAt(i);
        h = Math.imul(h, 16777619);
    }
    return h >>> 0;
}
function makeStatGroup(seedStr) {
    var rnd = mulberry32(hashSeed(seedStr));
    var items = [];
    for (var i = 0; i < 5; i++) {
        var sec = 1150000 + Math.floor(rnd() * 800000);
        var nsec = 100000000 + Math.floor(rnd() * 899999999);
        items.push(revStr(String(nsec)) + '::' + revStr(String(sec)));
    }
    return items.join('|');
}
var G_RDI1 = makeStatGroup(IDENT.androidId + ':gRdi1');
var G_RDI2 = makeStatGroup(IDENT.androidId + ':gRdi2');
var K31_VAL = IDENT.fuelsToken;
var K111_VAL = '2@' + IDENT.duHash;
var K39_VAL = String(IDENT.bootMs);
var K5_VAL = String(IDENT.storageBytes);
var K46_VAL = String(IDENT.ramBytes);

function asciiBytes(s) {
    var out = [];
    for (var i = 0; i < s.length; i++) out.push(s.charCodeAt(i) & 0xff);
    return out;
}
function varintBytes(v) {
    var out = [];
    v = Number(v);
    while (v > 127) {
        out.push((v & 0x7f) | 0x80);
        v = Math.floor(v / 128);
    }
    out.push(v & 0x7f);
    return out;
}

Java.perform(function () {
    // Enlarge MAIN THREAD's own sigaltstack to 1MB (forked from zygote with 16KB; never re-set by bionic).
    // Runs pure native calls on main thread via scheduleOnMainThread (zero JNI).
    try {
        Java.scheduleOnMainThread(function () {
            try {
                var libc = Process.getModuleByName('libc.so');
                var fSig = new NativeFunction(libc.getExportByName('sigaltstack'), 'int', ['pointer', 'pointer']);
                var fMap = new NativeFunction(libc.getExportByName('mmap'), 'pointer', ['pointer', 'ulong', 'int', 'int', 'int', 'long']);
                var p = Memory.alloc(64); p.writeByteArray(new ArrayBuffer(64));
                fSig(NULL, p);
                var oldSz = p.add(16).readU64().toNumber();
                if (oldSz < 0x100000) {
                    var m = fMap(ptr(0), 0x100000, 3, 0x22, -1, 0);
                    if (!m.isNull() && m.toString().length <= 14) {
                        var st = Memory.alloc(32); st.writeByteArray(new ArrayBuffer(32));
                        st.add(0).writePointer(m);
                        st.add(8).writeU32(0);
                        st.add(16).writeU64(0x100000);
                        fSig(st, NULL);
                        if (!globalThis.__keepStacks) globalThis.__keepStacks = [];
                        globalThis.__keepStacks.push(st);
                    }
                }
                var p2 = Memory.alloc(64); p2.writeByteArray(new ArrayBuffer(64));
                fSig(NULL, p2);
                send({ tag: 'main-sastack', pid: Process.id, before: oldSz, after: p2.add(16).readU64().toNumber(), tid: Process.getCurrentThreadId() });
            } catch (e) {
                send({ tag: 'main-sastack-err', pid: Process.id, err: String(e) });
            }
        });
    } catch (e) {
        send({ tag: 'main-sastack-err', pid: Process.id, err: 'sched: ' + String(e) });
    }
    var status = [];
    var JStr = Java.use('java.lang.String');
    var B64 = Java.use('android.util.Base64');
    var Arrays = Java.use('java.util.Arrays');

    function jbytesToJsArr(jb) {
        var out = new Array(jb.length);
        for (var i = 0; i < jb.length; i++) out[i] = jb[i] & 0xff;
        return out;
    }
    function jsArrToJBytes(arr) {
        var s = new Array(arr.length);
        for (var i = 0; i < arr.length; i++) s[i] = arr[i] > 127 ? arr[i] - 256 : arr[i];
        return Java.array('byte', s);
    }
    function strToJBytesUtf8(s) {
        return JStr.$new(s).getBytes('UTF-8');
    }
    function jbytesToStrUtf8(jb) {
        return String(JStr.$new(jb, 'UTF-8'));
    }

    // --- BEGIN PURE SCRUB ---
    // Pure-JS protobuf exact-value scrubber (no JNI): replaces ONLY fields whose payload
    // exactly equals a known real hardware identifier string. Never touches 'KWE_NPN'
    // or per-launch random nonces (f109 / k109).
    function pbReadVarint(arr, posObj) {
        var r = 0, sh = 0;
        while (true) {
            if (posObj.p >= arr.length || sh > 63) return null;
            var b = arr[posObj.p++] & 0xff;
            r += (b & 0x7f) * Math.pow(2, sh);
            if ((b & 0x80) === 0) break;
            sh += 7;
        }
        return r;
    }
    function pbVarintBytes(v) {
        var out = [];
        v = Math.floor(v);
        while (v > 127) { out.push((v & 0x7f) | 0x80); v = Math.floor(v / 128); }
        out.push(v & 0x7f);
        return out;
    }
    function pbAsciiOrNull(barr) {
        var n = barr.length;
        if (n < 6 || n > 512) return null;
        var s = '';
        for (var i = 0; i < n; i++) {
            var c = barr[i] & 0xff;
            if (c < 0x20 || c > 0x7e) return null;
            s += String.fromCharCode(c);
        }
        return s;
    }
    function pbAsciiBytes(s) {
        var out = [];
        for (var i = 0; i < s.length; i++) out.push(s.charCodeAt(i) & 0x7f);
        return out;
    }
    function scrubRealValuesJsArr(arr, map) {
        var n = arr.length, p = 0, out = [], fields = [];
        while (p < n) {
            var start = p;
            var posObj = { p: p };
            var tag = pbReadVarint(arr, posObj);
            if (tag === null || tag <= 0) return { arr: arr, fields: [] };
            var fn = Math.floor(tag / 8), wt = tag & 7;
            if (fn <= 0) return { arr: arr, fields: [] };
            if (wt === 0) {
                if (pbReadVarint(arr, posObj) === null) return { arr: arr, fields: [] };
            } else if (wt === 2) {
                var ln = pbReadVarint(arr, posObj);
                if (ln === null || ln < 0 || posObj.p + ln > n) return { arr: arr, fields: [] };
                var pstart = posObj.p;
                posObj.p += ln;
                var payload = arr.slice(pstart, pstart + ln);
                var ps = pbAsciiOrNull(payload);
                if (ps !== null && Object.prototype.hasOwnProperty.call(map, ps)) {
                    var rep = pbAsciiBytes(map[ps]);
                    var hdr = pbVarintBytes(tag).concat(pbVarintBytes(rep.length));
                    for (var a = 0; a < hdr.length; a++) out.push(hdr[a]);
                    for (var b = 0; b < rep.length; b++) out.push(rep[b]);
                    fields.push('f' + fn);
                    p = posObj.p;
                    continue;
                }
            } else if (wt === 5) {
                posObj.p += 4;
                if (posObj.p > n) return { arr: arr, fields: [] };
            } else if (wt === 1) {
                posObj.p += 8;
                if (posObj.p > n) return { arr: arr, fields: [] };
            } else {
                return { arr: arr, fields: [] };
            }
            for (var k = start; k < posObj.p; k++) out.push(arr[k]);
            p = posObj.p;
        }
        return { arr: out, fields: fields };
    }
    // --- END PURE SCRUB ---

    function scrubRealValuesJb(jb) {
        try {
            var arr = jbytesToJsArr(jb);
            var r = scrubRealValuesJsArr(arr, REAL_VALUE_MAP);
            if (r.fields.length === 0) return { data: jb, fields: [] };
            return { data: jsArrToJBytes(r.arr), fields: r.fields };
        } catch (e) {
            return { data: jb, fields: [] };
        }
    }

    // Idempotent k93 JSON field patcher
    function patchK93Json(s) {
        try {
            var o = JSON.parse(s);
            if (o && typeof o === 'object') {
                if (o['20'] !== undefined) o['20'] = IDENT.storageBytes;
                if (o['28'] !== undefined) o['28'] = G_RDI2;
                return JSON.stringify(o);
            }
        } catch (e) {}
        return s;
    }

    // Patch ssec JSON input (only when it is a kNN deviceInfo map)
    function rewriteSsecJson(jb) {
        try {
            var s = jbytesToStrUtf8(jb);
            var t = s.replace(/^\s+/, '');
            if (t.charAt(0) !== '{') return { data: jb, patched: false };
            var obj = JSON.parse(s);
            if (!obj || typeof obj !== 'object') return { data: jb, patched: false };
            var keys = [];
            var allKeys0 = Object.keys(obj);
            for (var ki = 0; ki < allKeys0.length; ki++) {
                var kk0 = allKeys0[ki];
                if (typeof obj[kk0] === 'string' && Object.prototype.hasOwnProperty.call(REAL_VALUE_MAP, obj[kk0])) {
                    obj[kk0] = REAL_VALUE_MAP[obj[kk0]];
                    keys.push(kk0 + '(rv)');
                }
            }
            if (obj.k31 === undefined && obj.k111 === undefined && obj.k39 === undefined) {
                if (keys.length === 0) return { data: jb, patched: false };
                return { data: strToJBytesUtf8(JSON.stringify(obj)), patched: true, keys: keys };
            }
            if (obj.k31 !== undefined && obj.k31 !== K31_VAL) { obj.k31 = K31_VAL; keys.push('k31'); }
            if (obj.k111 !== undefined && obj.k111 !== K111_VAL) { obj.k111 = K111_VAL; keys.push('k111'); }
            if (obj.k39 !== undefined && obj.k39 !== K39_VAL) { obj.k39 = K39_VAL; keys.push('k39'); }
            if (obj.k5 !== undefined && obj.k5 !== K5_VAL) { obj.k5 = K5_VAL; keys.push('k5'); }
            if (obj.k46 !== undefined && obj.k46 !== K46_VAL) { obj.k46 = K46_VAL; keys.push('k46'); }
            if (obj.k97 !== undefined && obj.k97 !== IDENT.oaid) { obj.k97 = IDENT.oaid; keys.push('k97'); }
            if (obj.k101 !== undefined && obj.k101 !== IDENT.socSerial) { obj.k101 = IDENT.socSerial; keys.push('k101'); }
            if (obj.k105 !== undefined && obj.k105 !== G_RDI1) { obj.k105 = G_RDI1; keys.push('k105'); }
            if (typeof obj.k93 === 'string') {
                var nk93 = patchK93Json(obj.k93);
                if (nk93 !== obj.k93) { obj.k93 = nk93; keys.push('k93'); }
            }
            return { data: strToJBytesUtf8(JSON.stringify(obj)), patched: keys.length > 0, keys: keys };
        } catch (e) {
            return { data: jb, patched: false, err: String(e) };
        }
    }

    // Parse top-level protobuf into records; returns null on any wire-format anomaly
    function parseProto(jb) {
        var arr = jbytesToJsArr(jb);
        var n = arr.length;
        var p = 0;
        var recs = [];
        var fset = {};
        function rv() {
            var r = 0, sh = 0;
            while (true) {
                if (p >= n || sh > 63) throw 'bad varint';
                var b = arr[p++];
                r += (b & 0x7f) * Math.pow(2, sh);
                if ((b & 0x80) === 0) break;
                sh += 7;
            }
            return r;
        }
        try {
            while (p < n) {
                var start = p;
                var tag = rv();
                var fn = Math.floor(tag / 8);
                var wt = tag & 7;
                if (fn <= 0) return null;
                if (wt === 0) {
                    rv();
                } else if (wt === 2) {
                    var ln = rv();
                    if (ln < 0 || p + ln > n) return null;
                    p += ln;
                } else if (wt === 5) {
                    p += 4;
                    if (p > n) return null;
                } else if (wt === 1) {
                    p += 8;
                    if (p > n) return null;
                } else {
                    return null;
                }
                fset[fn] = true;
                recs.push({ fn: fn, wt: wt, start: start, end: p });
            }
        } catch (e) {
            return null;
        }
        return { arr: arr, recs: recs, fset: fset };
    }

    function rewriteDeviceInfoProto(jb) {
        var pp = parseProto(jb);
        if (!pp) return { data: jb, patched: false };
        var fset = pp.fset;
        // Must be a deviceInfo protobuf: _1 and _3 both contain 31 & 111 and 22/27. Status _5 does not.
        if (!(fset[31] && fset[111] && (fset[22] || fset[27]))) {
            return { data: jb, patched: false };
        }
        var arr = pp.arr;
        var out = [];
        var fieldsPatched = [];
        for (var r = 0; r < pp.recs.length; r++) {
            var rec = pp.recs[r];
            var fn = rec.fn, wt = rec.wt;
            if (wt === 2 && (fn === 5 || fn === 17 || fn === 31 || fn === 39 || fn === 46 || fn === 108 || fn === 111 || fn === 93 || fn === 97 || fn === 101 || fn === 105)) {
                // Extract payload start: tag varint + length varint
                var p2 = rec.start;
                while (p2 < rec.end && (arr[p2] & 0x80) !== 0) p2++;
                p2++;
                while (p2 < rec.end && (arr[p2] & 0x80) !== 0) p2++;
                p2++;
                var payloadArr = arr.slice(p2, rec.end);
                var sval = null;
                if (fn === 5) sval = K5_VAL;
                else if (fn === 31) sval = K31_VAL;
                else if (fn === 39) sval = K39_VAL;
                else if (fn === 46) sval = K46_VAL;
                else if (fn === 111) sval = K111_VAL;
                else if (fn === 97) sval = IDENT.oaid;
                else if (fn === 101) sval = IDENT.socSerial;
                else if (fn === 105) sval = G_RDI1;
                else if (fn === 17) {
                    var s17 = jbytesToStrUtf8(jsArrToJBytes(payloadArr));
                    if (s17.indexOf('KWE') !== 0 && (/^(\d{1,3}\.){3}\d{1,3}$/.test(s17) || s17.indexOf(':') >= 0)) {
                        sval = 'KWE_N';
                    }
                } else if (fn === 108) {
                    var s108 = jbytesToStrUtf8(jsArrToJBytes(payloadArr));
                    if (s108 !== '{}') sval = '{}';
                } else if (fn === 93) {
                    var jbSub = jsArrToJBytes(payloadArr);
                    var s93 = jbytesToStrUtf8(jbSub);
                    var ns93 = patchK93Json(s93);
                    if (ns93 !== s93) {
                        var nb93 = jbytesToJsArr(strToJBytesUtf8(ns93));
                        var tag93 = varintBytes((fn << 3) | 2);
                        var ln93 = varintBytes(nb93.length);
                        for (var a1 = 0; a1 < tag93.length; a1++) out.push(tag93[a1]);
                        for (var a2 = 0; a2 < ln93.length; a2++) out.push(ln93[a2]);
                        for (var a3 = 0; a3 < nb93.length; a3++) out.push(nb93[a3]);
                        fieldsPatched.push('f93');
                        continue;
                    }
                }
                if (sval !== null) {
                    var vb = asciiBytes(sval);
                    var tb = varintBytes((fn << 3) | 2);
                    var lb = varintBytes(vb.length);
                    for (var b1 = 0; b1 < tb.length; b1++) out.push(tb[b1]);
                    for (var b2 = 0; b2 < lb.length; b2++) out.push(lb[b2]);
                    for (var b3 = 0; b3 < vb.length; b3++) out.push(vb[b3]);
                    fieldsPatched.push('f' + fn);
                    continue;
                }
            }
            for (var k = rec.start; k < rec.end; k++) out.push(arr[k]);
        }
        if (fieldsPatched.length === 0) return { data: jb, patched: false, fields: [] };
        var resJb = jsArrToJBytes(out);
        return { data: resJb, patched: true, fields: fieldsPatched };
    }

    // --- BEGIN NEW CLEANERS ---
    // Pure-JS MD5 (RFC 1321) over UTF-8 bytes, returns 32-char lowercase hex
    function md5Hex(str) {
        var s = String(str);
        var b = [];
        for (var i = 0; i < s.length; i++) {
            var c = s.charCodeAt(i);
            if (c < 0x80) b.push(c);
            else if (c < 0x800) { b.push(0xc0 | (c >> 6), 0x80 | (c & 0x3f)); }
            else if (c >= 0xd800 && c <= 0xdbff && i + 1 < s.length && s.charCodeAt(i + 1) >= 0xdc00 && s.charCodeAt(i + 1) <= 0xdfff) {
                var u = 0x10000 + ((c - 0xd800) << 10) + (s.charCodeAt(++i) - 0xdc00);
                b.push(0xf0 | (u >> 18), 0x80 | ((u >> 12) & 0x3f), 0x80 | ((u >> 6) & 0x3f), 0x80 | (u & 0x3f));
            } else {
                b.push(0xe0 | (c >> 12), 0x80 | ((c >> 6) & 0x3f), 0x80 | (c & 0x3f));
            }
        }
        var origLen = b.length;
        b.push(0x80);
        while (b.length % 64 !== 56) b.push(0);
        var bitLo = (origLen * 8) >>> 0;
        var bitHi = Math.floor(origLen / 536870912) >>> 0;
        for (var t = 0; t < 4; t++) b.push((bitLo >>> (8 * t)) & 0xff);
        for (var t2 = 0; t2 < 4; t2++) b.push((bitHi >>> (8 * t2)) & 0xff);
        var a0 = 0x67452301, b0 = 0xefcdab89, c0 = 0x98badcfe, d0 = 0x10325476;
        var shifts = [7,12,17,22,7,12,17,22,7,12,17,22,7,12,17,22,5,9,14,20,5,9,14,20,5,9,14,20,5,9,14,20,4,11,16,23,4,11,16,23,4,11,16,23,4,11,16,23,6,10,15,21,6,10,15,21,6,10,15,21,6,10,15,21];
        var K = [];
        for (var k0 = 1; k0 <= 64; k0++) K.push(Math.floor(Math.abs(Math.sin(k0)) * 4294967296));
        for (var off = 0; off < b.length; off += 64) {
            var M = new Array(16);
            for (var j = 0; j < 16; j++) {
                var p = off + j * 4;
                M[j] = (b[p] | (b[p + 1] << 8) | (b[p + 2] << 16) | (b[p + 3] << 24)) >>> 0;
            }
            var A = a0, B = b0, C = c0, D = d0;
            for (var k = 0; k < 64; k++) {
                var F, g;
                if (k < 16) { F = (B & C) | ((~B) & D); g = k; }
                else if (k < 32) { F = (D & B) | ((~D) & C); g = (5 * k + 1) % 16; }
                else if (k < 48) { F = B ^ C ^ D; g = (3 * k + 5) % 16; }
                else { F = C ^ (B | (~D)); g = (7 * k) % 16; }
                F = (F + A + K[k] + M[g]) >>> 0;
                A = D; D = C; C = B;
                var sh = shifts[k];
                B = (B + (((F << sh) | (F >>> (32 - sh))) >>> 0)) >>> 0;
            }
            a0 = (a0 + A) >>> 0; b0 = (b0 + B) >>> 0; c0 = (c0 + C) >>> 0; d0 = (d0 + D) >>> 0;
        }
        var out = '';
        var words = [a0, b0, c0, d0];
        for (var w = 0; w < 4; w++) {
            for (var byteIdx = 0; byteIdx < 4; byteIdx++) {
                var bv = (words[w] >>> (byteIdx * 8)) & 0xff;
                out += (bv < 16 ? '0' : '') + bv.toString(16);
            }
        }
        return out;
    }

    // Remove frida-related path tokens from colon-separated path lists (preserving surrounding ':' and '@')
    function cleanFridaSeg(seg) {
        if (!/frida/i.test(seg)) return seg;
        var prev = seg, next = seg, guard = 0;
        do {
            prev = next;
            next = next.replace(/(^|[@])(?:\/memfd:)?[^:@]*frida[^:@]*:/gi, '$1');
            next = next.replace(/:(?:\/memfd:)?[^:@]*frida[^:@]*(?=:|@|$)/gi, '');
            guard++;
        } while (next !== prev && guard < 20);
        return next;
    }
    function cleanDs1Frida(s) {
        if (typeof s !== 'string' || !/frida/i.test(s)) return s;
        var segs = s.split('@');
        for (var i = 0; i < segs.length; i++) segs[i] = cleanFridaSeg(segs[i]);
        return segs.join('@');
    }

    // Deep exact-value protobuf scrubber (REAL_VALUE_MAP exact + REAL_MAC_MAP case-insensitive exact).
    // Recurses into nested length-delimited messages that parse cleanly. Returns byte-identical input
    // whenever nothing matched (so opaque/random bytes are never altered).
    function scrubPbRecursiveArr(arr, depth, changedPaths, pathStr) {
        var n = arr.length, p = 0, out = [], recs = [];
        if (n < 2) return { valid: false, arr: arr };
        while (p < n) {
            var start = p;
            var posObj = { p: p };
            var tag = pbReadVarint(arr, posObj);
            if (tag === null || tag <= 0) return { valid: false, arr: arr };
            var fn = Math.floor(tag / 8), wt = tag & 7;
            if (fn <= 0 || fn > 536870911) return { valid: false, arr: arr };
            var pstart, pend;
            if (wt === 0) {
                if (pbReadVarint(arr, posObj) === null) return { valid: false, arr: arr };
            } else if (wt === 2) {
                var ln = pbReadVarint(arr, posObj);
                if (ln === null || ln < 0 || posObj.p + ln > n) return { valid: false, arr: arr };
                pstart = posObj.p;
                pend = pstart + ln;
                posObj.p = pend;
            } else if (wt === 5) {
                posObj.p += 4;
                if (posObj.p > n) return { valid: false, arr: arr };
            } else if (wt === 1) {
                posObj.p += 8;
                if (posObj.p > n) return { valid: false, arr: arr };
            } else {
                return { valid: false, arr: arr };
            }
            recs.push({ start: start, end: posObj.p, fn: fn, wt: wt, tag: tag, pstart: pstart, pend: pend });
            p = posObj.p;
        }
        var changed = false;
        for (var r = 0; r < recs.length; r++) {
            var rec = recs[r];
            var newPayload = null;
            if (rec.wt === 2 && rec.pend > rec.pstart) {
                var payload = arr.slice(rec.pstart, rec.pend);
                var ps = pbAsciiOrNull(payload);
                var curPath = pathStr ? (pathStr + '.f' + rec.fn) : ('f' + rec.fn);
                if (ps !== null) {
                    if (Object.prototype.hasOwnProperty.call(REAL_VALUE_MAP, ps)) {
                        newPayload = asciiBytes(String(REAL_VALUE_MAP[ps]));
                        changedPaths.push(curPath);
                    } else {
                        var ml = ps.toLowerCase();
                        if (Object.prototype.hasOwnProperty.call(REAL_MAC_MAP, ml)) {
                            newPayload = asciiBytes(String(REAL_MAC_MAP[ml]));
                            changedPaths.push(curPath + '(mac)');
                        }
                    }
                }
                if (newPayload === null && depth < 6 && payload.length >= 2 && payload.length <= 65536) {
                    var childPaths = [];
                    var cr = scrubPbRecursiveArr(payload, depth + 1, childPaths, curPath);
                    if (cr.valid && childPaths.length > 0) {
                        newPayload = cr.arr;
                        for (var ci = 0; ci < childPaths.length; ci++) changedPaths.push(childPaths[ci]);
                    }
                }
            }
            if (newPayload !== null) {
                changed = true;
                var tb = pbVarintBytes(rec.tag);
                var lb = pbVarintBytes(newPayload.length);
                for (var a = 0; a < tb.length; a++) out.push(tb[a]);
                for (var b = 0; b < lb.length; b++) out.push(lb[b]);
                for (var c = 0; c < newPayload.length; c++) out.push(newPayload[c]);
            } else {
                for (var k = rec.start; k < rec.end; k++) out.push(arr[k]);
            }
        }
        return { valid: true, arr: changed ? out : arr };
    }

    function scrubPbDeepJb(jb) {
        try {
            var arr = jbytesToJsArr(jb);
            var paths = [];
            var r = scrubPbRecursiveArr(arr, 0, paths, '');
            if (!paths.length) return { data: jb, fields: [] };
            return { data: jsArrToJBytes(r.arr), fields: paths.slice(0, 24) };
        } catch (e) {
            return { data: jb, fields: [] };
        }
    }

    // Authoritative ztdfp JSON cleaner (top-level array or single object; preserves top structure)
    function rewriteZtdfpJson(jb) {
        var s = jbytesToStrUtf8(jb);
        var t = s.replace(/^\s+/, '');
        if (t.charAt(0) !== '{' && t.charAt(0) !== '[') return { isJson: false, data: jb, patched: false, tags: [] };
        var jd;
        try { jd = JSON.parse(s); } catch (e) { return { isJson: false, data: jb, patched: false, tags: [] }; }
        var isArr = Object.prototype.toString.call(jd) === '[object Array]';
        var items = isArr ? jd : [jd];
        var tags = [];
        for (var ii = 0; ii < items.length; ii++) {
            var it = items[ii];
            if (!it || typeof it !== 'object') continue;
            var scene = String(it['4'] || '');
            var dsec = it['data_section'];
            if (!dsec || Object.prototype.toString.call(dsec) !== '[object Array]') continue;
            for (var ri = 0; ri < dsec.length; ri++) {
                var row = dsec[ri];
                if (!row || typeof row !== 'object') continue;
                var rkeys = Object.keys(row);
                for (var ki = 0; ki < rkeys.length; ki++) {
                    var kk = rkeys[ki];
                    if (typeof row[kk] === 'string' && Object.prototype.hasOwnProperty.call(REAL_VALUE_MAP, row[kk])) {
                        row[kk] = REAL_VALUE_MAP[row[kk]];
                        tags.push('rv:' + kk);
                    }
                }
                // 100102 (device env fingerprint 45 keys)
                if (scene === '100102' || (row['1'] !== undefined && row['42'] !== undefined && row['52'] !== undefined)) {
                    if (typeof row['1'] === 'string' && /frida/i.test(row['1'])) {
                        var n1 = cleanDs1Frida(row['1']);
                        if (n1 !== row['1']) { row['1'] = n1; tags.push('k1:frida'); }
                    }
                    if (row['2'] !== undefined && typeof row['2'] === 'string' && row['2'].indexOf('KWE') !== 0) {
                        row['2'] = 'KWE_N'; tags.push('k2');
                    }
                    if (row['3'] !== undefined && typeof row['3'] === 'string' && row['3'].indexOf('KWE') !== 0) {
                        row['3'] = 'KWE_N'; tags.push('k3');
                    }
                    if (row['42'] !== undefined && row['42'] !== '0') {
                        row['42'] = '0'; tags.push('k42');
                    }
                    if (row['48'] !== undefined && typeof row['48'] === 'string' && row['48'] !== IDENT.oaid && row['48'].indexOf('KWE') !== 0) {
                        row['48'] = IDENT.oaid; tags.push('k48');
                    }
                    if (row['52'] !== undefined && typeof row['52'] === 'string' && row['52'].indexOf('KWE') !== 0) {
                        row['52'] = 'KWE_PE'; tags.push('k52');
                    }
                }
                // 100105 (arp / duHash / gRdi2)
                if (scene === '100105' || row['md'] !== undefined || row['arp'] !== undefined) {
                    if (row['md'] !== undefined && row['md'] !== K111_VAL) { row['md'] = K111_VAL; tags.push('md'); }
                    if (row['dinfon'] !== undefined && row['dinfon'] !== G_RDI2) { row['dinfon'] = G_RDI2; tags.push('dinfon'); }
                    if (typeof row['arp'] === 'string') {
                        var asegs = row['arp'].split('@');
                        if (asegs.length >= 2 && asegs[0] !== IDENT.bssid && /^([0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}$/.test(asegs[0])) {
                            asegs[0] = IDENT.bssid;
                            row['arp'] = asegs.join('@');
                            tags.push('arp0');
                        }
                    }
                }
                // 100108 (ttv env label + verifiedbootstate)
                if (scene === '100108' || (row['0'] !== undefined && row['4'] !== undefined && row['5'] !== undefined && rkeys.length <= 4)) {
                    if (Object.prototype.hasOwnProperty.call(row, '0')) { delete row['0']; tags.push('del0'); }
                    if (row['4'] !== undefined && row['4'] !== 'green') { row['4'] = 'green'; tags.push('k4:green'); }
                }
            }
        }
        if (tags.length === 0) return { isJson: true, data: jb, patched: false, tags: [] };
        return { isJson: true, data: strToJBytesUtf8(JSON.stringify(jd)), patched: true, tags: tags };
    }

    function checkRiskFlagsOnText(txt) {
        var t = ' ' + String(txt).toLowerCase() + ' ';
        var flags = [];
        if (t.indexOf('frida') >= 0) flags.push('frida');
        if (t.indexOf('xiaozhi') >= 0) flags.push('xiaozhi');
        if (t.indexOf('magisk') >= 0) flags.push('magisk');
        if (t.indexOf('xposed') >= 0) flags.push('xposed');
        if (t.indexOf('yztc') >= 0) flags.push('yztc');
        if (t.indexOf('/sbin/su') >= 0) flags.push('/sbin/su');
        if (/[^\d]27042[^\d]/.test(t)) flags.push('27042');
        if (/[^a-z]orange[^a-z]/.test(t)) flags.push('orange');
        return flags;
    }

    var PK_BAD_SET = {
        'com.topjohnwu.magisk': true,
        'com.yztc.studio.plugin': true,
        'org.meowcat.edxposed.manager': true,
        'com.xiaozhi.assistant': true
    };

    // Pure-JS module_section cleaner (keeps 11035/11036/11037/11038/11017 self-consistent)
    function rewritePrivacykitJsonText(txt) {
        var jd;
        try { jd = JSON.parse(txt); } catch (e) { return { txt: txt, patched: false, tags: [], risks: [] }; }
        if (!jd || typeof jd !== 'object' || !jd.module_section || typeof jd.module_section !== 'object') {
            return { txt: txt, patched: false, tags: [], risks: checkRiskFlagsOnText(txt) };
        }
        var ms = jd.module_section;
        var apps = ms['10000'];
        if (!apps || Object.prototype.toString.call(apps) !== '[object Array]') {
            return { txt: txt, patched: false, tags: [], risks: checkRiskFlagsOnText(txt) };
        }
        var newApps = [];
        var removed = 0;
        for (var i = 0; i < apps.length; i++) {
            var a = apps[i];
            var pkg = (a && typeof a === 'object' && a['2'] !== undefined && a['2'] !== null) ? String(a['2']) : '';
            if (PK_BAD_SET[pkg]) {
                removed++;
            } else {
                newApps.push(a);
            }
        }
        if (removed === 0) {
            return { txt: txt, patched: false, tags: [], risks: checkRiskFlagsOnText(txt) };
        }
        var v8 = 0, v9 = 0, pkgs = [];
        for (var j = 0; j < newApps.length; j++) {
            var it = newApps[j];
            var iv = (it && typeof it === 'object') ? Number(it['5']) : 0;
            if (isNaN(iv)) iv = 0;
            if (iv === 1) v9++; else v8++;
            pkgs.push(it && typeof it === 'object' && it['2'] !== undefined && it['2'] !== null ? String(it['2']) : '');
        }
        pkgs.sort();
        var msNew = {};
        for (var k in ms) { if (Object.prototype.hasOwnProperty.call(ms, k)) msNew[k] = ms[k]; }
        msNew['10000'] = newApps;
        msNew['11035'] = v8;
        msNew['11036'] = v9;
        msNew['11037'] = v8 + v9;
        msNew['11038'] = md5Hex(pkgs.join(''));
        var msCopy = {};
        for (var k2 in msNew) { if (Object.prototype.hasOwnProperty.call(msNew, k2) && k2 !== '11017') msCopy[k2] = msNew[k2]; }
        // Java org.json.JSONStringer escapes '/' as '\/' ; length() is UTF-16 length == JS .length
        var javaLikeLen = JSON.stringify(msCopy).replace(/\//g, '\\/').length;
        msNew['11017'] = javaLikeLen;
        jd.module_section = msNew;
        var outTxt = JSON.stringify(jd);
        return { txt: outTxt, patched: true, tags: ['pkApps:-' + removed], risks: checkRiskFlagsOnText(outTxt) };
    }

    function gzipDecompressToStr(jb) {
        var BAIS = Java.use('java.io.ByteArrayInputStream');
        var GZIS = Java.use('java.util.zip.GZIPInputStream');
        var baosIn = BAIS.$new(jb);
        var gzin = GZIS.$new(baosIn);
        var out = [];
        var tmp = Java.array('byte', new Array(4096).fill(0));
        while (true) {
            var r = gzin.read(tmp, 0, 4096);
            if (r === null || Number(r) <= 0) break;
            var nn = Number(r);
            for (var i = 0; i < nn; i++) out.push(tmp[i] & 0xff);
            if (out.length > 16777216) break;
        }
        try { gzin.close(); } catch (e) {}
        return jbytesToStrUtf8(jsArrToJBytes(out));
    }

    function gzipCompressStrToJb(s) {
        var BAOS = Java.use('java.io.ByteArrayOutputStream');
        var GZOS = Java.use('java.util.zip.GZIPOutputStream');
        var jb = strToJBytesUtf8(s);
        var baos = BAOS.$new();
        var gz = GZOS.$new(baos);
        gz.write(jb, 0, jb.length);
        gz.finish();
        gz.close();
        return baos.toByteArray();
    }

    function rewritePrivacykitJb(jb) {
        if (!jb || jb.length < 2) return { data: jb, patched: false, isGzip: false, tags: [], risks: [] };
        var b0 = jb[0] & 0xff, b1 = jb[1] & 0xff;
        if (b0 === 0x1f && b1 === 0x8b) {
            try {
                var txt = gzipDecompressToStr(jb);
                var r = rewritePrivacykitJsonText(txt);
                if (!r.patched) {
                    return { data: jb, patched: false, isGzip: true, tags: [], risks: r.risks || [] };
                }
                var gzJb = gzipCompressStrToJb(r.txt);
                return { data: gzJb, patched: true, isGzip: true, tags: r.tags || [], risks: r.risks || [] };
            } catch (e) {
                return { data: jb, patched: false, isGzip: true, tags: ['pkGzErr'], risks: [] };
            }
        }
        // Non-gzip: only exact deep PB scrub (byte-identical for non-PB / no-match)
        var sp = scrubPbDeepJb(jb);
        var ptxt = jbytesToStrUtf8(sp.data);
        return { data: sp.data, patched: sp.fields.length > 0, isGzip: false, tags: (sp.fields || []).slice(0, 8), risks: checkRiskFlagsOnText(ptxt) };
    }
    // --- END NEW CLEANERS ---

    function hookAllOverloads(cls, mname, retVal) {
        try {
            var m = cls[mname];
            if (!m) { status.push('miss:' + mname); return; }
            var ovs = m.overloads;
            for (var i = 0; i < ovs.length; i++) {
                (function (ov) {
                    ov.implementation = function () { return retVal; };
                })(ovs[i]);
            }
            status.push('ok:' + mname + '(' + ovs.length + ')');
        } catch (e) { status.push('err:' + mname + ':' + e); }
    }

    function hookOaidClass(cn) {
        try {
            var C = Java.use(cn);
            hookAllOverloads(C, 'getOaidInner', IDENT.oaid);
            hookAllOverloads(C, 'getIdImpl', IDENT.oaid);
            ['OAID', 'OAID_B', 'LOCAL_OAID'].forEach(function (fn) {
                try { C[fn].value = IDENT.oaid; } catch (e) {}
            });
            status.push('ok:' + cn);
        } catch (e) { status.push('miss:' + cn); }
    }
    hookOaidClass('com.kuaishou.romid.inlet.OaidHelper');
    hookOaidClass('com.kuaishou.romid.inlet.OaidHelperGrowth');

    // Unified framework-level identity (so post-privacy-consent collection never sees real hardware)
    function filterName(key, expected) {
        return function (a) { return String(a[key]) === expected; };
    }
    try {
        var Sec = Java.use('android.provider.Settings$Secure');
        hookAllOverloadsFilter(Sec, 'getString', IDENT.androidId, filterName(1, 'android_id'));
        var Sys = Java.use('android.provider.Settings$System');
        hookAllOverloadsFilter(Sys, 'getString', IDENT.androidId, filterName(1, 'android_id'));
    } catch (e) { status.push('err:Settings:' + e); }
    try {
        var Aid = Java.use('com.kwai.privacykit.interceptor.AndroidIdInterceptor');
        hookAllOverloadsFilter(Aid, 'getString', IDENT.androidId, filterName(1, 'android_id'));
    } catch (e) { status.push('miss:AndroidIdInterceptor'); }
    try {
        var TM = Java.use('android.telephony.TelephonyManager');
        hookAllOverloads(TM, 'getDeviceId', IDENT.imei);
        hookAllOverloads(TM, 'getImei', IDENT.imei);
        hookAllOverloads(TM, 'getMeid', IDENT.meid);
        hookAllOverloads(TM, 'getSubscriberId', IDENT.imsi);
        hookAllOverloads(TM, 'getSimSerialNumber', IDENT.iccid);
        hookAllOverloads(TM, 'getLine1Number', '');
        hookAllOverloads(TM, 'getSimOperator', IDENT.simOperator);
        hookAllOverloads(TM, 'getNetworkOperator', IDENT.simOperator);
        hookAllOverloads(TM, 'getSimOperatorName', '中国移动');
        hookAllOverloads(TM, 'getNetworkOperatorName', '中国移动');
    } catch (e) { status.push('err:TM:' + e); }
    try {
        var Build = Java.use('android.os.Build');
        Build.getSerial.implementation = function () { return IDENT.serial; };
        try { Build.SERIAL.value = IDENT.serial; } catch (e) {}
    } catch (e) {}
    try {
        var SP = Java.use('android.os.SystemProperties');
        function propVal(k) {
            k = String(k);
            if (k === 'ro.serialno' || k === 'ro.boot.serialno') return IDENT.serial;
            if (k === 'ro.ril.oem.sno') return IDENT.rilSno;
            if (k === 'ro.ril.oem.psno') return IDENT.rilPsno;
            if (k.indexOf('imei') >= 0 && (k.indexOf('ro.ril') === 0 || k.indexOf('persist.radio') === 0)) return IDENT.imei;
            if (k.indexOf('meid') >= 0 && (k.indexOf('ro.ril') === 0 || k.indexOf('persist.radio') === 0)) return IDENT.meid;
            if (k === 'ro.boot.verifiedbootstate' || k === 'vendor.boot.verifiedbootstate') return 'green';
            if (k === 'ro.secureboot.lockstate') return 'locked';
            return null;
        }
        var sp1 = SP.get.overload('java.lang.String');
        sp1.implementation = function (k) {
            var v = propVal(k);
            return v !== null ? v : sp1.call(this, k);
        };
        var sp2 = SP.get.overload('java.lang.String', 'java.lang.String');
        sp2.implementation = function (k, def) {
            var v = propVal(k);
            return v !== null ? v : sp2.call(this, k, def);
        };
    } catch (e) {}
    try {
        var WifiInfo = Java.use('android.net.wifi.WifiInfo');
        WifiInfo.getMacAddress.implementation = function () { return IDENT.wifiMac; };
        try { WifiInfo.getBSSID.implementation = function () { return IDENT.bssid; }; } catch (e) {}
        try { WifiInfo.getSSID.implementation = function () { return '"' + IDENT.wifiSsid + '"'; }; } catch (e) {}
    } catch (e) {}
    try {
        var BA = Java.use('android.bluetooth.BluetoothAdapter');
        hookAllOverloads(BA, 'getAddress', IDENT.blueMac);
    } catch (e) {}

    function hookAllOverloadsFilter(cls, mname, retVal, filterFn) {
        try {
            var m = cls[mname];
            if (!m) return;
            var ovs = m.overloads;
            for (var i = 0; i < ovs.length; i++) {
                (function (ov) {
                    ov.implementation = function () {
                        try {
                            if (filterFn && !filterFn(arguments)) return ov.apply(this, arguments);
                        } catch (e) { return ov.apply(this, arguments); }
                        return retVal;
                    };
                })(ovs[i]);
            }
        } catch (e) {}
    }

    // Watermelon.jniCommand (dfp namespace)
    try {
        var W = Java.use('com.kuaishou.dfp.envdetect.jni.Watermelon');
        var oJni = W.jniCommand.overload('int', 'java.lang.Object', 'java.lang.Object', 'java.lang.Object');
        oJni.implementation = function (cmd, a1, a2, a3) {
            var c = Number(cmd);
            var ret = oJni.call(this, cmd, a1, a2, a3);
            try {
                if (c === 0x110011) return G_RDI2;
                if (c === 0x110010) return G_RDI1;
                if (c === 0x130002) return IDENT.socSerial;
                if (c === 0x11001a) return K111_VAL;
                if (c === 0x11000d && ret !== null) {
                    var r0d = String(ret);
                    var n0d = cleanDs1Frida(r0d);
                    if (n0d !== r0d) return n0d;
                }
                if (c === 0x120005) {
                    var s05 = String(ret);
                    try {
                        var o05 = JSON.parse(s05);
                        if (o05 && typeof o05 === 'object') {
                            for (var k in o05) {
                                if (o05.hasOwnProperty(k) && typeof o05[k] === 'string' && o05[k].length > 0) {
                                    var pos = o05[k].indexOf(':');
                                    var pre = pos >= 0 ? o05[k].slice(0, pos + 1) : 'fuels:';
                                    var fb = IDENT.fuelsMap[k] || IDENT.fuelsMap['1'];
                                    o05[k] = pre + fb;
                                }
                            }
                            return JSON.stringify(o05);
                        }
                    } catch (je) {}
                }
                if (c === 0x120002) return '';
                if (c === 0x110013) {
                    var s13 = String(ret);
                    var parts = s13.split('|');
                    for (var i = 0; i < parts.length; i++) {
                        if (parts[i] !== 'nnn' && parts[i].length > 0) parts[i] = revStr(IDENT.rilSno);
                    }
                    return parts.join('|');
                }
                if (c === 0x11001c) {
                    var s1c = String(ret);
                    try {
                        var obj = JSON.parse(s1c);
                        function walk(o) {
                            if (!o || typeof o !== 'object') return;
                            if (o['12'] !== undefined) o['12'] = IDENT.rilSno;
                            if (o['13'] !== undefined) o['13'] = IDENT.rilPsno;
                            for (var k in o) if (o.hasOwnProperty(k) && typeof o[k] === 'object') walk(o[k]);
                        }
                        walk(obj);
                        return JSON.stringify(obj);
                    } catch (je) {}
                }
                if (c === 0x11000c) {
                    try {
                        var o0c = JSON.parse(String(ret));
                        if (o0c && o0c['0'] !== undefined) {
                            o0c['0'] = IDENT.mem0;
                            return JSON.stringify(o0c);
                        }
                    } catch (je) {}
                }
            } catch (e) {}
            return ret;
        };
        status.push('ok:Watermelon.jniCommand');
    } catch (e) { status.push('err:Watermelon.jniCommand:' + e); }

    // ssec rewrite + capture
    try {
        var W2 = Java.use('com.kuaishou.dfp.envdetect.jni.Watermelon');
        var oSsec = W2.ssec.overload('[B', '[B', 'java.lang.Object');
        oSsec.implementation = function (b0, b1, o) {
            var useB = b0;
            try {
                if (b0 !== null) {
                    var origB64 = B64.encodeToString(b0, 2);
                    var rr = rewriteSsecJson(b0);
                    useB = rr.data;
                    var newB64 = B64.encodeToString(useB, 2);
                    send({ tag: 'ssec-in', patched: rr.patched, keys: rr.keys || [], len: useB.length, b64: newB64, origB64: origB64 });
                }
            } catch (e) {
                send({ tag: 'ssec-err', err: String(e) });
            }
            return oSsec.call(this, useB, b1, o);
        };
        status.push('ok:Watermelon.ssec');
    } catch (e) { status.push('err:Watermelon.ssec:' + e); }

    // --- Plugin (secenv_classes.dex) hooks: env Watermelon.jniCommand, ut0.s_f.j0, bu0.d_f.a ---
    // Multi-ClassLoader idempotent hooking via Java.enumerateClassLoaders(callbacks) + Java.ClassFactory.get(loader).
    // Never hooks ClassLoader.loadClass. Bounded scans (max 5, >=15s apart, stop shortly after env Watermelon found).
    var pluginHookedLoaders = {};
    var pluginHookedClasses = {};
    var envWmHookedCount = 0;
    var pluginScanCount = 0;
    var lastPluginScanTs = 0;
    var scansAfterFound = 0;

    function makeEnvJniHandler(oJni) {
        return function (cmd, a1, a2, a3) {
            var c = Number(cmd);
            var ret = oJni.call(this, cmd, a1, a2, a3);
            try {
                if (c === 0x110011) return G_RDI2;
                if (c === 0x110010) return G_RDI1;
                // NOTE: env getReSg uses 0x130002 and expects JSON or '' (empty -> App native writes 'KWE_PE').
                // Different from dfp 0x130002 (socSerial) - keep strictly separated!
                if (c === 0x130002) return '';
                if (c === 0x11001a) return K111_VAL;
                if (c === 0x120003) return 'KWE_N'; // ttv env/root label: starts with KWE -> App skips risk key
                if (c === 0x11000e) return '';       // ksdgt listening ports: empty -> App native writes 'KWE_N'
                if (c === 0x120002) return '';       // su path probe
                if (c === 0x11000d && ret !== null) {
                    var s0d = String(ret);
                    var n0d = cleanDs1Frida(s0d);
                    return n0d;
                }
                if (c === 0x120005) {
                    var s05 = String(ret);
                    try {
                        var o05 = JSON.parse(s05);
                        if (o05 && typeof o05 === 'object') {
                            for (var k in o05) {
                                if (o05.hasOwnProperty(k) && typeof o05[k] === 'string' && o05[k].length > 0) {
                                    var pos = o05[k].indexOf(':');
                                    var pre = pos >= 0 ? o05[k].slice(0, pos + 1) : 'fuels:';
                                    var fb = IDENT.fuelsMap[k] || IDENT.fuelsMap['1'];
                                    o05[k] = pre + fb;
                                }
                            }
                            return JSON.stringify(o05);
                        }
                    } catch (je) {}
                }
                if (c === 0x110013 && ret !== null) {
                    var parts = String(ret).split('|');
                    for (var i = 0; i < parts.length; i++) {
                        if (parts[i] !== 'nnn' && parts[i].length > 0) parts[i] = revStr(IDENT.rilSno);
                    }
                    return parts.join('|');
                }
                if (c === 0x11001c && ret !== null) {
                    try {
                        var obj = JSON.parse(String(ret));
                        function walkEnv(o) {
                            if (!o || typeof o !== 'object') return;
                            if (o['12'] !== undefined) o['12'] = IDENT.rilSno;
                            if (o['13'] !== undefined) o['13'] = IDENT.rilPsno;
                            for (var k in o) if (Object.prototype.hasOwnProperty.call(o, k) && typeof o[k] === 'object') walkEnv(o[k]);
                        }
                        walkEnv(obj);
                        return JSON.stringify(obj);
                    } catch (je) {}
                }
                if (c === 0x11000c && ret !== null) {
                    try {
                        var o0c = JSON.parse(String(ret));
                        if (o0c && o0c['0'] !== undefined) { o0c['0'] = IDENT.mem0; return JSON.stringify(o0c); }
                    } catch (je) {}
                }
            } catch (e) {}
            return ret;
        };
    }

    function hookClassesInFactory(factory, tag) {
        // env Watermelon.jniCommand
        try {
            var W = factory.use('com.kuaishou.env.envdetect.jni.Watermelon');
            var cid = String(JSystem.identityHashCode(W.class));
            if (!pluginHookedClasses[cid]) {
                var oJni = W.jniCommand.overload('int', 'java.lang.Object', 'java.lang.Object', 'java.lang.Object');
                oJni.implementation = makeEnvJniHandler(oJni);
                pluginHookedClasses[cid] = true;
                envWmHookedCount++;
                status.push('ok:envWm.jniCommand@' + tag);
                send({ tag: 'plugin-hook', msg: 'ok:envWm.jniCommand@' + tag });
            }
        } catch (e) {}
        // env Watermelon.ksdgt(String) direct native overload
        try {
            var W2 = factory.use('com.kuaishou.env.envdetect.jni.Watermelon');
            var cid2 = String(JSystem.identityHashCode(W2.class)) + ':ksdgt';
            if (!pluginHookedClasses[cid2]) {
                try {
                    var oK = W2.ksdgt.overload('java.lang.String');
                    oK.implementation = function (s) {
                        var ret = oK.call(this, s);
                        if (ret !== null && String(ret).indexOf('KWE') === 0) return ret;
                        return 'KWE_N';
                    };
                    pluginHookedClasses[cid2] = true;
                    status.push('ok:envWm.ksdgt@' + tag);
                } catch (e2) {}
            }
        } catch (e) {}
        // ut0.s_f.j0() -> cached OAID getter returning 'oai_ll_sn_d' value
        try {
            var S = factory.use('ut0.s_f');
            var sid = String(JSystem.identityHashCode(S.class));
            if (!pluginHookedClasses[sid]) {
                try {
                    var oJ0 = S.j0.overload();
                    oJ0.implementation = function () { return IDENT.oaid; };
                    pluginHookedClasses[sid] = true;
                    status.push('ok:ut0.s_f.j0@' + tag);
                    send({ tag: 'plugin-hook', msg: 'ok:ut0.s_f.j0@' + tag });
                } catch (e3) {}
            }
        } catch (e) {}
        // bu0.d_f.a(Context) -> accessibility enabled check; clean branch '0'
        try {
            var D = factory.use('bu0.d_f');
            var did = String(JSystem.identityHashCode(D.class));
            if (!pluginHookedClasses[did]) {
                try {
                    var oA = D.a.overload('android.content.Context');
                    oA.implementation = function (ctx) { return false; };
                    pluginHookedClasses[did] = true;
                    status.push('ok:bu0.d_f.a@' + tag);
                    send({ tag: 'plugin-hook', msg: 'ok:bu0.d_f.a@' + tag });
                } catch (e4) {}
            }
        } catch (e) {}
    }

    var JSystem = Java.use('java.lang.System');
    var lastPluginScanThrottledTs = 0;

    function scanPluginLoadersOnce(forceReason) {
        var now = Date.now();
        if (pluginHookedClasses['doneAll'] && !forceReason) return;
        if (now - lastPluginScanTs < 15000 && !forceReason) return;
        if (pluginScanCount >= 5 && !forceReason) return;
        if (envWmHookedCount > 0) {
            scansAfterFound++;
            if (scansAfterFound > 1 && !forceReason) { pluginHookedClasses['doneAll'] = true; return; }
        }
        lastPluginScanTs = now;
        pluginScanCount++;
        var seenLocal = 0;
        try {
            // Default factory first (classes already visible to app main loader)
            hookClassesInFactory(Java.classFactory || Java.ClassFactory.get(null), 'def');
        } catch (e0) {}
        try {
            Java.enumerateClassLoaders({
                onMatch: function (loader) {
                    try {
                        var lid = String(JSystem.identityHashCode(loader));
                        if (pluginHookedLoaders[lid]) return;
                        var fac = Java.ClassFactory.get(loader);
                        // Only inspect loaders that can actually load plugin Watermelon without throwing
                        hookClassesInFactory(fac, 'L' + lid);
                        pluginHookedLoaders[lid] = true;
                        seenLocal++;
                    } catch (e1) {}
                },
                onComplete: function () {}
            });
            send({ tag: 'plugin-hook', msg: 'scan#' + pluginScanCount + ' reason=' + String(forceReason || 'auto') + ' envWm=' + envWmHookedCount + ' newLoaders=' + seenLocal });
        } catch (e) {
            send({ tag: 'plugin-hook', msg: 'scanErr=' + String(e).slice(0, 120) });
        }
    }

    function maybeScanPluginsThrottled() {
        var now = Date.now();
        if (now - lastPluginScanThrottledTs < 20000) return;
        lastPluginScanThrottledTs = now;
        scanPluginLoadersOnce('');
    }

    try {
        scanPluginLoadersOnce('startup');
        if (typeof setTimeout === 'function') {
            setTimeout(function () { try { scanPluginLoadersOnce('t4s'); } catch (e) {} }, 4000);
        }
    } catch (e) { status.push('err:pluginInit:' + String(e).slice(0, 80)); }

    // hca.l0.a(byte[]) -> XXTEA pre-encryption step for privacykit MessageNano (z=true).
    // Input is raw uncompressed protobuf bytes BEFORE XXTEA; clean exact real values/MACs here so
    // opaque post-encryption privacykit payloads never carry real hardware identifiers.
    try {
        var L0 = Java.use('hca.l0');
        var oL0a = L0.a.overload('[B');
        oL0a.implementation = function (b0) {
            try {
                if (b0 !== null && b0 !== undefined && b0.length >= 4 && b0.length <= 1048576) {
                    var dr = scrubPbDeepJb(b0);
                    if (dr.fields && dr.fields.length) {
                        send({ tag: 'l0-scrub', fields: dr.fields.slice(0, 16), len: b0.length });
                        return oL0a.call(this, dr.data);
                    }
                }
            } catch (e) {}
            return oL0a.call(this, b0);
        };
        status.push('ok:hca.l0.a');
    } catch (e) { status.push('miss:hca.l0.a:' + String(e).slice(0, 60)); }

    // atlasEncrypt rewrite + capture (ztdfp JSON & PB, privacykit gzip JSON & PB; capture retB64 for closure proof)
    try {
        var impls = [
            'com.kuaishou.android.security.bridge.middleware.a',
            'com.middleware.security.wrapper.IKSecurityBase'
        ];
        for (var i = 0; i < impls.length; i++) {
            try {
                var C = Java.use(impls[i]);
                var ov = C.atlasEncrypt.overload('java.lang.String', 'java.lang.String', 'int', '[B');
                (function (cn, ova) {
                    ova.implementation = function (ns, uuid, idx, data) {
                        var nsStr = String(ns);
                        var useD = data;
                        try {
                            if (data !== null && data !== undefined) {
                                if (nsStr === 'ztdfp' && data.length >= 2 && data.length <= 524288) {
                                    var origB64 = B64.encodeToString(data, 2);
                                    var tstr = jbytesToStrUtf8(data).replace(/^\s+/, '');
                                    var patched = false, fieldsOut = [], tagsOut = [], risks = [];
                                    if (tstr.length > 0 && (tstr.charAt(0) === '{' || tstr.charAt(0) === '[')) {
                                        var rj = rewriteZtdfpJson(data);
                                        useD = rj.data;
                                        patched = !!rj.patched;
                                        tagsOut = rj.tags || [];
                                        risks = checkRiskFlagsOnText(jbytesToStrUtf8(useD));
                                    } else {
                                        var sc = scrubPbDeepJb(data);
                                        var rr = rewriteDeviceInfoProto(sc.data);
                                        useD = rr.data;
                                        patched = !!(rr.patched || (sc.fields && sc.fields.length));
                                        fieldsOut = (rr.fields || []).concat((sc.fields || []).map(function (x) { return 'rv:' + x; }));
                                        risks = checkRiskFlagsOnText(jbytesToStrUtf8(useD));
                                    }
                                    try { maybeScanPluginsThrottled(); } catch (ep) {}
                                    var retB1 = ova.call(this, ns, uuid, idx, useD);
                                    try {
                                        send({
                                            tag: 'atlas-in', cls: cn, ns: nsStr, idx: Number(idx), patched: patched,
                                            fields: fieldsOut, tags: tagsOut, risks: risks, len: useD.length,
                                            b64: B64.encodeToString(useD, 2), origB64: origB64,
                                            retB64: (retB1 ? B64.encodeToString(retB1, 2) : '')
                                        });
                                    } catch (se1) {}
                                    return retB1;
                                }
                                if (nsStr === 'privacykit' && data.length >= 2 && data.length <= 1048576) {
                                    var origB64p = B64.encodeToString(data, 2);
                                    var pkR = rewritePrivacykitJb(data);
                                    useD = pkR.data;
                                    var retB2 = ova.call(this, ns, uuid, idx, useD);
                                    try {
                                        send({
                                            tag: 'atlas-in', cls: cn, ns: nsStr, idx: Number(idx), patched: !!pkR.patched,
                                            fields: [], tags: pkR.tags || [], risks: pkR.risks || [], len: useD.length,
                                            b64: B64.encodeToString(useD, 2), origB64: origB64p,
                                            retB64: (retB2 ? B64.encodeToString(retB2, 2) : '')
                                        });
                                    } catch (se2) {}
                                    return retB2;
                                }
                            }
                        } catch (e) {
                            try { send({ tag: 'atlas-err', err: String(e).slice(0, 180) }); } catch (se3) {}
                        }
                        return ova.call(this, ns, uuid, idx, useD);
                    };
                    status.push('ok:atlasEncrypt:' + cn);
                })(impls[i], ov);
            } catch (e) {
                status.push('miss:atlas:' + impls[i]);
            }
        }
    } catch (e) { status.push('err:atlas:' + e); }

    send({ tag: 'java-ready', pid: Process.id, java: status });

    // ---- In-process UI automation & self-test RPC (NO registerClass, NO Handler, NO native hooks) ----
    try {
        var ActivityThread = Java.use('android.app.ActivityThread');
        var SystemClock = Java.use('android.os.SystemClock');
        var MotionEvent = Java.use('android.view.MotionEvent');
        var View = Java.use('android.view.View');
        var ViewGroup = Java.use('android.view.ViewGroup');
        var TextView = Java.use('android.widget.TextView');
        var EditText = Java.use('android.widget.EditText');
        var ViewCls = View.class;
        var ViewGroupCls = ViewGroup.class;
        var TextViewCls = TextView.class;
        var EditTextCls = EditText.class;
        var CompBtnCls = Java.use('android.widget.CompoundButton').class;
        var WMG = Java.use('android.view.WindowManagerGlobal');
        var JStr = Java.use('java.lang.String');

        function safeStr(x) { return x === null || x === undefined ? '' : String(x); }

        function getRoots() {
            var roots = [];
            try {
                var inst = WMG.getInstance();
                var arr = null;
                try { arr = inst.mViews.value; } catch (e1) {
                    var f = inst.getClass().getDeclaredField('mViews');
                    f.setAccessible(true);
                    arr = f.get(inst);
                }
                if (arr !== null) {
                    var n = arr.size();
                    for (var i = 0; i < n; i++) {
                        try {
                            var v = Java.cast(arr.get(i), View);
                            if (v === null) continue;
                            if (!v.isAttachedToWindow()) continue;
                            if (v.getVisibility() !== 0) continue;
                            if (v.getWidth() <= 0 || v.getHeight() <= 0) continue;
                            roots.push(v);
                        } catch (e2) {}
                    }
                }
            } catch (e) {}
            return roots;
        }

        function getText(v) {
            try {
                if (TextViewCls.isInstance(v)) {
                    var tv = Java.cast(v, TextView);
                    return safeStr(tv.getText());
                }
            } catch (e) {}
            return '';
        }

        function getResName(v) {
            try {
                var id = v.getId();
                if (id !== -1 && id !== 0) {
                    return safeStr(v.getResources().getResourceEntryName(id));
                }
            } catch (e) {}
            return '';
        }

        function walk(v, rootIdx, depth, out, viewList, cap) {
            if (out.length >= cap || depth > 40) return;
            try {
                if (v.getVisibility() !== 0) return;
                var w = v.getWidth(), h = v.getHeight();
                if (w <= 0 || h <= 0) return;
                var loc = Java.array('int', [0, 0]);
                v.getLocationOnScreen(loc);
                var x = loc[0], y = loc[1];
                var t = getText(v);
                var isEdit = EditTextCls.isInstance(v);
                var checked = null;
                if (CompBtnCls.isInstance(v)) {
                    try { checked = Boolean(v.isChecked()); } catch (e) {}
                }
                var clickable = false, enabled = true;
                try { clickable = v.isClickable(); } catch (e) {}
                try { enabled = v.isEnabled(); } catch (e) {}
                var rn = getResName(v);
                var cls = '';
                try { cls = safeStr(v.getClass().getSimpleName()) || String(v.$className); } catch (e) { cls = String(v.$className); }
                var interesting = t.length > 0 || clickable || isEdit || checked !== null ||
                    (rn && (rn.indexOf('check') >= 0 || rn.indexOf('btn') >= 0 || rn.indexOf('agree') >= 0 || rn.indexOf('phone') >= 0 || rn.indexOf('input') >= 0));
                if (interesting) {
                    out.push({
                        i: out.length, root: rootIdx, cls: cls, text: t, id: rn,
                        rect: [x, y, x + w, y + h], clickable: clickable, enabled: enabled,
                        checked: checked, edit: isEdit, depth: depth
                    });
                    viewList.push(v);
                }
                if (ViewGroupCls.isInstance(v)) {
                    var vg = Java.cast(v, ViewGroup);
                    var cn = vg.getChildCount();
                    for (var j = 0; j < cn; j++) {
                        walk(vg.getChildAt(j), rootIdx, depth + 1, out, viewList, cap);
                        if (out.length >= cap) break;
                    }
                }
            } catch (e) {}
        }

        function collectAll(cap) {
            var out = [], viewList = [];
            var roots = getRoots();
            var rootRects = [];
            for (var r = 0; r < roots.length; r++) {
                var loc = Java.array('int', [0, 0]);
                roots[r].getLocationOnScreen(loc);
                rootRects.push([loc[0], loc[1], loc[0] + roots[r].getWidth(), loc[1] + roots[r].getHeight()]);
                walk(roots[r], r, 0, out, viewList, cap || 800);
            }
            return { out: out, views: viewList, roots: roots, rootRects: rootRects };
        }

        function touchAtLocal(v, lx, ly) {
            var downTime = SystemClock.uptimeMillis();
            var evDown = MotionEvent.obtain(downTime, downTime, 0, lx, ly, 0);
            var hd = false, hu = false;
            try { hd = v.dispatchTouchEvent(evDown); } catch (e) {}
            try { evDown.recycle(); } catch (e) {}
            var evUp = MotionEvent.obtain(downTime, downTime + 80, 1, lx, ly, 0);
            try { hu = v.dispatchTouchEvent(evUp); } catch (e) {}
            try { evUp.recycle(); } catch (e) {}
            return [hd, hu];
        }

        var __uiImpls = {};
        __uiImpls.ui_dump = function () {
            return Java.performNow(function () {
                var c = collectAll(800);
                var winInfo = [];
                for (var r = 0; r < c.roots.length; r++) {
                    var lp = null, wtype = null;
                    try {
                        lp = c.roots[r].getLayoutParams();
                        if (lp) wtype = lp.type;
                    } catch (e) {}
                    winInfo.push({ root: r, rect: c.rootRects[r], type: wtype, cls: String(c.roots[r].$className) });
                }
                return { pid: Process.id, nodes: c.out, windows: winInfo, time: Date.now() };
            });
        };

        __uiImpls.ui_click = function (opts) {
            opts = opts || {};
            return Java.performNow(function () {
                var c = collectAll(1200);
                var target = null, matched = null;
                if (opts.idx !== undefined && opts.idx !== null && Number(opts.idx) >= 0) {
                    for (var i = 0; i < c.out.length; i++) {
                        if (c.out[i].i === Number(opts.idx)) { target = c.views[i]; matched = c.out[i]; break; }
                    }
                } else {
                    var cands = [];
                    for (var i = 0; i < c.out.length; i++) {
                        var nd = c.out[i];
                        var ok = true;
                        if (opts.id) {
                            ok = nd.id && nd.id.indexOf(String(opts.id)) >= 0;
                        } else if (opts.text !== undefined && opts.text !== null) {
                            var t = nd.text || '';
                            ok = opts.exact ? (t === String(opts.text)) : (t.indexOf(String(opts.text)) >= 0);
                        } else { ok = false; }
                        if (ok) cands.push(nd);
                    }
                    cands.sort(function (a, b) {
                        if (a.clickable !== b.clickable) return a.clickable ? -1 : 1;
                        if (a.depth !== b.depth) return b.depth - a.depth;
                        var aa = (a.rect[2] - a.rect[0]) * (a.rect[3] - a.rect[1]);
                        var bb = (b.rect[2] - b.rect[0]) * (b.rect[3] - b.rect[1]);
                        return aa - bb;
                    });
                    if (cands.length > 0) {
                        matched = cands[0];
                        target = c.views[matched.i];
                    }
                }
                if (!target) {
                    return { ok: false, error: 'no match', count: c.out.length };
                }
                if (!opts.raw_touch) {
                    var cur = target, hops = 0;
                    while (cur !== null && hops < 6) {
                        try {
                            if (cur.isClickable() && cur.isEnabled()) {
                                var okC = cur.performClick();
                                if (okC) {
                                    return { ok: true, method: 'performClick', hops: hops, targetText: matched.text, clickedText: getText(cur), clickedId: getResName(cur) };
                                }
                            }
                            var p = cur.getParent();
                            if (p === null || !ViewCls.isInstance(p)) break;
                            cur = Java.cast(p, View);
                            hops++;
                        } catch (e) {
                            return { ok: false, method: 'performClick_exc', err: String(e), targetText: matched.text, hops: hops };
                        }
                    }
                }
                var handled = touchAtLocal(target, target.getWidth() / 2.0, target.getHeight() / 2.0);
                return { ok: true, method: 'touchLocal', handled: handled, targetText: matched.text, clickedId: matched.id, rect: matched.rect };
            });
        };

        __uiImpls.ui_tap = function (x, y) {
            x = Number(x); y = Number(y);
            return Java.performNow(function () {
                var roots = getRoots();
                var chosen = null, cr = null, chType = -1;
                for (var i = 0; i < roots.length; i++) {
                    var r = roots[i];
                    var loc = Java.array('int', [0, 0]);
                    r.getLocationOnScreen(loc);
                    var w = r.getWidth(), h = r.getHeight();
                    var t = -1;
                    try { if (r.getLayoutParams()) t = r.getLayoutParams().type; } catch (e) {}
                    if (x >= loc[0] && x <= loc[0] + w && y >= loc[1] && y <= loc[1] + h) {
                        if (chosen === null || (t >= 1000 && chType < 1000) || (t >= 1000 && chType >= 1000)) {
                            chosen = r; cr = [loc[0], loc[1]]; chType = t;
                        }
                    }
                }
                if (!chosen && roots.length > 0) {
                    chosen = roots[roots.length - 1];
                    var loc2 = Java.array('int', [0, 0]);
                    chosen.getLocationOnScreen(loc2);
                    cr = [loc2[0], loc2[1]];
                }
                if (!chosen) return { ok: false, error: 'no roots' };
                var lx = x - cr[0], ly = y - cr[1];
                var handled = touchAtLocal(chosen, lx, ly);
                return { ok: true, method: 'rootTouch', screen: [x, y], local: [lx, ly], handled: handled, winType: chType };
            });
        };

        __uiImpls.ui_set_text = function (opts) {
            opts = opts || {};
            return Java.performNow(function () {
                var c = collectAll(1200);
                var target = null;
                for (var i = 0; i < c.out.length; i++) {
                    var nd = c.out[i];
                    if (!nd.edit) continue;
                    var v = c.views[i];
                    if (opts.id) {
                        if (nd.id.indexOf(String(opts.id)) >= 0) { target = v; break; }
                    } else if (opts.hint !== undefined && opts.hint !== null) {
                        var ht = '';
                        try { ht = safeStr(Java.cast(v, EditText).getHint()); } catch (e) {}
                        if (ht.indexOf(String(opts.hint)) >= 0) { target = v; break; }
                    } else {
                        target = v; break;
                    }
                }
                if (!target) return { ok: false, error: 'no EditText match' };
                var s = JStr.$new(String(opts.value || ''));
                var et = Java.cast(target, EditText);
                try { target.requestFocus(); } catch (e) {}
                try {
                    et.setText.overload('java.lang.CharSequence').call(et, s);
                    try { et.setSelection(et.getText().length()); } catch (e) {}
                    return { ok: true, method: 'setText', text: safeStr(et.getText()), id: getResName(target) };
                } catch (e1) {
                    try {
                        var ed = et.getText();
                        ed.clear();
                        ed.append(s);
                        return { ok: true, method: 'editable', text: safeStr(et.getText()), id: getResName(target), firstErr: String(e1).slice(0, 200) };
                    } catch (e2) {
                        return { ok: false, error: 'both setText and editable failed', e1: String(e1).slice(0, 300), e2: String(e2).slice(0, 300) };
                    }
                }
            });
        };

        __uiImpls.self_test = function () {
            return Java.performNow(function () {
                var res = {};
                var ctx = null;
                try { ctx = ActivityThread.currentApplication(); } catch (e) {}
                if (!ctx) {
                    try {
                        Java.choose('android.app.Application', {
                            onMatch: function (inst) { ctx = inst; return 'stop'; },
                            onComplete: function () {}
                        });
                    } catch (e) {}
                }
                try {
                    var Sec = Java.use('android.provider.Settings$Secure');
                    res.secure_android_id = ctx ? String(Sec.getString(ctx.getContentResolver(), 'android_id')) : 'no-ctx';
                } catch (e) { res.secure_android_id_err = String(e); }
                try {
                    var Build = Java.use('android.os.Build');
                    res.build_serial = String(Build.getSerial());
                    res.serial_field = String(Build.SERIAL.value);
                } catch (e) { res.build_serial_err = String(e); }
                try {
                    var SP = Java.use('android.os.SystemProperties');
                    res.prop_sno = String(SP.get('ro.ril.oem.sno', ''));
                    res.prop_psno = String(SP.get('ro.ril.oem.psno', ''));
                    res.prop_ro_serialno = String(SP.get('ro.serialno', ''));
                } catch (e) { res.prop_err = String(e); }
                if (ctx) {
                    try {
                        var tm = ctx.getSystemService('phone');
                        var tmObj = Java.cast(tm, Java.use('android.telephony.TelephonyManager'));
                        try { res.tm_imei = safeStr(tmObj.getImei()); } catch (e) { res.tm_imei_err = String(e); }
                        try { res.tm_meid = safeStr(tmObj.getMeid()); } catch (e) { res.tm_meid_err = String(e); }
                        try { res.tm_imsi = safeStr(tmObj.getSubscriberId()); } catch (e) { res.tm_imsi_err = String(e); }
                        try { res.tm_iccid = safeStr(tmObj.getSimSerialNumber()); } catch (e) { res.tm_iccid_err = String(e); }
                    } catch (e) { res.tm_err = String(e); }
                    try {
                        var wm = ctx.getSystemService('wifi');
                        var wmObj = Java.cast(wm, Java.use('android.net.wifi.WifiManager'));
                        var wi = wmObj.getConnectionInfo();
                        res.wifi_mac = safeStr(wi.getMacAddress());
                        res.wifi_bssid = safeStr(wi.getBSSID());
                        res.wifi_ssid = safeStr(wi.getSSID());
                    } catch (e) { res.wifi_err = String(e); }
                }
                return res;
            });
        };
        var __mainOps = {};
        var __mainSeq = 1;
        // Run on Frida RPC thread: PURE JS ONLY (zero JNI calls on RPC thread).
        rpc.exports.ui_start = function (op, args) {
            if (!Object.prototype.hasOwnProperty.call(__uiImpls, op)) {
                return { ok: false, error: 'unknown op ' + op };
            }
            var key = String(__mainSeq++);
            __mainOps[key] = { done: false, ok: false, val: null };
            try {
                Java.scheduleOnMainThread(function () {
                    var ok = true, val = null;
                    try {
                        var fn = __uiImpls[op];
                        val = fn.apply(null, args || []);
                    } catch (e) {
                        ok = false;
                        val = { error: String(e), stack: (e && e.stack) ? String(e.stack).slice(0, 800) : '' };
                    }
                    var slot = __mainOps[key];
                    if (slot) { slot.done = true; slot.ok = ok; slot.val = val; }
                    // Drop any Java wrappers held by result objects promptly
                    val = null;
                });
            } catch (e) {
                __mainOps[key] = { done: true, ok: false, val: { error: 'schedule err: ' + String(e) } };
            }
            return { ok: true, key: key };
        };
        rpc.exports.ui_poll = function (key) {
            var k = String(key);
            var slot = __mainOps[k];
            if (!slot) return { done: true, ok: false, val: { error: 'no such key' } };
            if (!slot.done) return { done: false };
            delete __mainOps[k];
            return { done: true, ok: slot.ok, val: slot.val };
        };
        send({ tag: 'rpc-ui-ready', pid: Process.id });
    } catch (e) {
        send({ tag: 'rpc-ui-err', err: String(e) });
    }
});

"""
""


SASTACK_JS = r"""
(function () {
  try {
    // Pure native leaf sigaltstack(ss, old_ss) replacement:
    // - direct svc #0 for mmap(2MB) and sigaltstack (no JS callback, no FFI closure, no ART checkpoint re-entry)
    // - per-call private stack_t placed at m + 0x100000 (outside the 1MB signal stack itself)
    const codeHex = '__SAS_CODE_HEX__';
    const libc = Process.getModuleByName('libc.so');
    const target = libc.getExportByName('sigaltstack');
    const codeMem = Memory.alloc(4096);
    const raw = new Uint8Array(codeHex.match(/../g).map(function (h) { return parseInt(h, 16); }));
    codeMem.writeByteArray(raw.buffer);
    Memory.protect(codeMem, 4096, 'rwx');
    globalThis.__sastackKeep = [codeMem, target];
    Interceptor.replace(target, codeMem);
    send({ tag: 'sastack-hooked', pid: Process.id, native: true, addr: target.toString() });
  } catch (e) {
    try { send({ tag: 'sastack-err', err: String(e) }); } catch (_) {}
  }
})();
"""


FR_STUB_JS = r"""
(function () {
  try {
    const LIT_OFF = __LIT_OFF__;
    const codeHex = '__CODE_HEX__';
    const libc = Process.getModuleByName('libc.so');
    const fOpen = new NativeFunction(libc.getExportByName('open'), 'int', ['pointer', 'int']);
    const fRead = new NativeFunction(libc.getExportByName('read'), 'long', ['int', 'pointer', 'ulong']);
    const fClose = new NativeFunction(libc.getExportByName('close'), 'int', ['int']);
    const mapsPath = Memory.allocUtf8String('/proc/self/maps');
    const mapsBuf = Memory.alloc(2 * 1024 * 1024);

    function readMapsText() {
      const fd = fOpen(mapsPath, 0);
      if (fd < 0) return '';
      let total = 0;
      while (total < 2 * 1024 * 1024 - 8192) {
        const n = fRead(fd, mapsBuf.add(total), 8192);
        if (n <= 0) break;
        total += n;
      }
      fClose(fd);
      return mapsBuf.readUtf8String(total) || '';
    }

    function findGumQueryAddr() {
      const lines = readMapsText().split('\n');
      for (let i = 0; i < lines.length; i++) {
        const ln = lines[i];
        if (ln.indexOf('frida-agent-64.so') === -1) continue;
        const parts = ln.split(/\s+/);
        if (parts.length < 5) continue;
        if (parts[1] !== 'r-xp' || parts[2] !== '00000000') continue;
        const ab = parts[0].split('-');
        const base = ptr('0x' + ab[0]);
        if (base.readU32() !== 0x464c457f) continue;
        const cand = base.add(0xe9f178);
        const hex = Array.from(new Uint8Array(cand.readByteArray(16))).map(function (x) {
          return ('0' + x.toString(16)).slice(-2);
        }).join('');
        if (hex === 'fd7bbca9fc5f01a9fd030091f65702a9') {
          return cand;
        }
      }
      return null;
    }

    const target = findGumQueryAddr();
    if (target === null) {
      send({ tag: 'fr-stub-err', err: 'gum_memory_query_region entry not found' });
      return;
    }

    const codeMem = Memory.alloc(8192);
    const raw = new Uint8Array(codeHex.match(/../g).map(function (h) { return parseInt(h, 16); }));
    codeMem.writeByteArray(raw.buffer);
    Memory.protect(codeMem, 8192, 'rwx');

    const meta = Memory.alloc(64);
    meta.writeByteArray(new ArrayBuffer(64));
    const ring = Memory.alloc(512 * 128);
    ring.writeByteArray(new ArrayBuffer(512 * 128));
    codeMem.add(LIT_OFF).writePointer(meta);
    meta.add(32).writePointer(ring);
    meta.add(16).writePointer(Memory.alloc(24 * 8192));

    // Double-buffer style fresh-table publishing: write entries first, then publish tbl ptr, then count.
    function refreshRanges() {
      const txt = readMapsText();
      if (!txt) return 0;
      const lines = txt.split('\n');
      const entries = [];
      for (let i = 0; i < lines.length; i++) {
        const ln = lines[i];
        const sp1 = ln.indexOf(' ');
        if (sp1 <= 0 || sp1 > 32) continue;
        const dash = ln.indexOf('-');
        if (dash <= 0 || dash > sp1) continue;
        const p0 = ln.charCodeAt(sp1 + 1), p1 = ln.charCodeAt(sp1 + 2), p2 = ln.charCodeAt(sp1 + 3);
        const pr = (p0 === 114 ? 1 : 0) | (p1 === 119 ? 2 : 0) | (p2 === 120 ? 4 : 0);
        entries.push([ln.substring(0, dash), ln.substring(dash + 1, sp1), pr]);
      }
      const n = Math.min(entries.length, 8000);
      const newTbl = Memory.alloc(24 * 8192); // zero-initialized
      for (let i = 0; i < n; i++) {
        const row = newTbl.add(i * 24);
        row.writePointer(ptr('0x' + entries[i][0]));
        row.add(8).writePointer(ptr('0x' + entries[i][1]));
        row.add(16).writeU32(entries[i][2]);
        row.add(20).writeU32(0);
      }
      if (!globalThis.__frStubKeep) globalThis.__frStubKeep = [];
      globalThis.__frStubKeep.push(newTbl);
      if (globalThis.__frStubKeep.length > 64) globalThis.__frStubKeep.splice(0, 32);
      meta.add(16).writePointer(newTbl); // atomic 64-bit aligned store on arm64
      meta.writePointer(ptr(n));
      return n;
    }

    const nRanges = refreshRanges();
    Interceptor.replace(target, codeMem);
    globalThis.__frStubMeta = meta;
    send({ tag: 'fr-stub-installed', pid: Process.id, addr: target.toString(), ranges: nRanges });
    setInterval(function () {
      try {
        refreshRanges();
        const total = meta.add(24).readPointer().toNumber();
        send({ tag: 'fr-stub-stats', pid: Process.id, total_calls: total });
      } catch (e) {}
    }, 5000);
  } catch (e) {
    try { send({ tag: 'fr-stub-err', err: String(e) }); } catch (_) {}
  }
})();
"""


_REAL_MAC_CACHE = {}


def collect_real_macs():
    """Collect real device & neighbor MACs in memory only (never printed)."""
    if 'macs' in _REAL_MAC_CACHE:
        return _REAL_MAC_CACHE['macs']
    macs = set()
    try:
        out = sh_root("for p in /sys/class/net/*; do cat $p/address 2>/dev/null; done; ip neigh 2>/dev/null", timeout=15)
        for tok in re.findall(r'[0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5}', out or ''):
            tl = tok.lower()
            if tl == '00:00:00:00:00:00' or tl.startswith('01:00:5e') or tl.startswith('33:33'):
                continue
            macs.add(tl)
    except Exception:
        pass
    _REAL_MAC_CACHE['macs'] = sorted(macs)
    return _REAL_MAC_CACHE['macs']


def build_real_mac_map(ident):
    """Map lowercase real MAC -> synthetic MAC (gateway MAC -> IDENT.bssid for arp consistency)."""
    gw_sha8 = '4ca64f2f'
    m = {}
    # Recover exact gateway MAC string from local captured sample if available (memory only)
    gw_local = None
    try:
        with open(os.path.join(WORK, 'v4_plain_atlas_privacykit_16.bin.orig'), 'rb') as f:
            raw16 = f.read()
        mm = re.search(rb'[0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5}', raw16)
        if mm:
            gw_local = mm.group(0).decode('ascii').lower()
            if hashlib.sha256(gw_local.encode('ascii')).hexdigest()[:8] == gw_sha8:
                m[gw_local] = ident.get('bssid')
    except Exception:
        pass
    for mac in collect_real_macs():
        sha = hashlib.sha256(mac.encode('ascii')).hexdigest()[:8]
        if sha == gw_sha8:
            m[mac] = ident.get('bssid')
        elif mac not in m:
            m[mac] = ident.get('wifiMac')
    return m


def build_real_value_map(ident):
    """Map exact real hardware identifier strings -> synthetic values.
    Values are only embedded in-memory into the Frida script source and are never printed to logs.
    """
    m = {}
    try:
        with open(LEAK_PATH, 'r', encoding='utf-8') as f:
            rl = json.load(f)
    except Exception:
        rl = {}

    def add(key, synth):
        v = rl.get(key)
        if v and synth and str(v) != str(synth):
            m[str(v)] = str(synth)

    for k in ('ssaid', 'u0_aid', 'u999_aid', 'sec999'):
        add(k, ident.get('androidId'))
    for k in ('serial', 'bootserial'):
        add(k, ident.get('serial'))
    add('sno', ident.get('rilSno'))
    add('psno', ident.get('rilPsno'))
    add('duHash_real', ident.get('duHash'))
    # Also include MAC exact matches (lowercase + uppercase variants) in value map
    for mk, mv in build_real_mac_map(ident).items():
        m[mk] = mv
        m[mk.upper()] = mv
        m[mk.upper().lower()] = mv
    return m


SASTACK_ATTACH_JS = r"""
(function () {
  try {
    const libc = Process.getModuleByName('libc.so');
    const fSigaltstack = new NativeFunction(libc.getExportByName('sigaltstack'), 'int', ['pointer', 'pointer']);
    const fMmap = new NativeFunction(libc.getExportByName('mmap'), 'pointer', ['pointer', 'ulong', 'int', 'int', 'int', 'long']);
    // Verified bionic arm64 layout on this device (and main-sastack readback): ss_sp@0, ss_flags@8, ss_size@16.
    const offSp = 0, offSize = 16, offFlags = 8;
    let enlarged = 0, passThru = 0, failed = 0;
    const keepAlive = [];
    const NEW_SZ = 0x100000; // 1 MB
    Interceptor.attach(libc.getExportByName('sigaltstack'), {
      onEnter: function (args) {
        try {
          const ss = args[0];
          if (ss.isNull()) return;
          const fl = ss.add(offFlags).readU32();
          if (fl & 2) { passThru++; return; } // SS_DISABLE
          const oldSz = ss.add(offSize).readU64().toNumber();
          if (oldSz >= NEW_SZ) return;
          const m = fMmap(ptr(0), NEW_SZ, 3, 0x22, -1, 0);
          if (m.isNull() || m.toString().length > 14) { failed++; return; }
          const buf = Memory.alloc(32);
          buf.writeByteArray(new ArrayBuffer(32));
          buf.add(offSp).writePointer(m);
          buf.add(offSize).writeU64(NEW_SZ);
          buf.add(offFlags).writeU32(fl & ~2);
          keepAlive.push(buf);
          if (keepAlive.length > 4096) keepAlive.splice(0, 2048);
          args[0] = buf;
          enlarged++;
        } catch (e) {
          failed++;
        }
      }
    });
    globalThis.__sastackAttachKeep = [fSigaltstack, fMmap, keepAlive];
    send({ tag: 'sastack-hooked', pid: Process.id, native: false, addr: 'js-attach-1MB' });
    setInterval(function () {
      try { send({ tag: 'sastack-stats', pid: Process.id, enlarged: enlarged, passThru: passThru, failed: failed }); } catch (_) {}
    }, 5000);
  } catch (e) {
    try { send({ tag: 'sastack-err', err: String(e) }); } catch (_) {}
  }
})();
"""


def build_js(ident):
    with open(BRIDGE_BUNDLE, 'r', encoding='utf-8') as f:
        bridge = f.read()
    hook_js = (HOOK_JS
               .replace('__IDENT_JSON__', json.dumps(ident))
               .replace('__REAL_VALUE_MAP_JSON__', json.dumps(build_real_value_map(ident)))
               .replace('__REAL_MAC_MAP_JSON__', json.dumps(build_real_mac_map(ident))))
    # Prepend pure-JS Interceptor.attach sigaltstack enlargement (proven 21:40 window: 8 hooked, 0 detach crashes;
    # does NOT use Interceptor.replace or raw machine-code stubs, avoiding kwai PLT hook collision).
    # Worker threads get 16KB altstack from Kuaishou; Frida GumExceptor find_range -> sscanf needs >16KB on
    # altstack -> 1MB altstack prevents __svfscanf stack guard page overflow. Main thread keeps main-sastack.
    return SASTACK_ATTACH_JS + '\n;\n' + bridge + '\n;\n' + hook_js


LEAK_PATH = os.path.join(WORK, 'real_leaks.json')
HTTP_PORT = 18991


def load_leaks():
    try:
        with open(LEAK_PATH, 'r', encoding='utf-8') as f:
            d = json.load(f)
        out = []
        for k, v in d.items():
            if v and len(str(v)) >= 8:
                out.append((k, str(v).encode('utf-8')), )
        return out
    except Exception:
        return []


def _load_extra_foreign_dids():
    """Optional protected/baseline dids from env KS_FOREIGN_DIDS (comma-separated)."""
    out = {}
    for i, d in enumerate(x.strip() for x in os.environ.get('KS_FOREIGN_DIDS', '').split(',') if x.strip()):
        out['foreign_did_%d' % i] = d
    return out


EXTRA_FOREIGN_DIDS = _load_extra_foreign_dids()

RISK_BYTE_RES = [
    ('kw:frida', re.compile(rb'frida', re.I)),
    ('kw:27042', re.compile(rb'(?<![0-9])27042(?![0-9])')),
    ('kw:sbin-su', re.compile(rb'/sbin/su')),
    ('kw:xiaozhi', re.compile(rb'xiaozhi', re.I)),
    ('kw:orange', re.compile(rb'(?<![A-Za-z])orange(?![A-Za-z])')),
    ('pkg:magisk', re.compile(rb'com\.topjohnwu\.magisk')),
    ('pkg:yztc', re.compile(rb'com\.yztc\.studio\.plugin')),
    ('pkg:edxposed', re.compile(rb'org\.meowcat\.edxposed\.manager')),
    ('pkg:xzapp', re.compile(rb'com\.xiaozhi\.assistant')),
]


def scan_leaks(raw):
    if not raw:
        return []
    needles = list(load_leaks())
    for lbl, s in EXTRA_FOREIGN_DIDS.items():
        needles.append((lbl, s.encode('utf-8')))
    for mac in collect_real_macs():
        lbl = 'real_mac:' + hashlib.sha256(mac.encode('ascii')).hexdigest()[:8]
        needles.append((lbl, mac.encode('ascii')))
        needles.append((lbl, mac.upper().encode('ascii')))
    bufs = [raw]
    if len(raw) >= 4 and raw[:2] == b'\x1f\x8b':
        try:
            bufs.append(gzip.decompress(raw))
        except Exception:
            pass
    hits = []
    for label, needle in needles:
        for b in bufs:
            if needle in b:
                if label not in hits:
                    hits.append(label)
                break
    for lbl, rx in RISK_BYTE_RES:
        for b in bufs:
            if rx.search(b):
                if lbl not in hits:
                    hits.append(lbl)
                break
    return hits


def check_main_stopped():
    for _attempt in range(4):
        txt = sh_root("grep 'pkg name=\"com.kuaishou.nebula\"' /data/system/users/0/package-restrictions.xml 2>/dev/null")
        if 'stopped="true"' in txt:
            return True
        time.sleep(0.4)
    return False


def snapshot_procs():
    """Single-su snapshot -> (procs4=[(pid,ppid,uid,name)], zygote_pids:set, pkg_stopped:bool, md5_txt:str)."""
    out = sh_root(
        'ps -A -o PID,PPID,UID,STAT,NAME 2>/dev/null; '
        + 'echo "===FS==="; '
        + 'grep \'pkg name="com.kuaishou.nebula"\' /data/system/users/0/package-restrictions.xml 2>/dev/null; '
        + 'echo "===MD5==="; '
        + ('md5sum %s 2>/dev/null' % _u0_md5_targets()),
        timeout=15,
    )
    ps_part, fs_part, md5_part = out, '', ''
    if '===FS===' in out:
        ps_part, rest = out.split('===FS===', 1)
        if '===MD5===' in rest:
            fs_part, md5_part = rest.split('===MD5===', 1)
        else:
            fs_part = rest
    procs4 = []
    zygote_pids = set()
    for line in ps_part.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[0].isdigit() and parts[1].isdigit() and parts[2].isdigit():
            pid, ppid, uid = int(parts[0]), int(parts[1]), int(parts[2])
            stat = parts[3]
            nm = ' '.join(parts[4:])
            if stat.startswith('Z') or nm.startswith('['):
                continue
            if nm in ('zygote64', 'zygote'):
                zygote_pids.add(pid)
            if nm.startswith(PKG):
                procs4.append((pid, ppid, uid, nm))
    pkg_stopped = 'stopped="true"' in fs_part
    return procs4, zygote_pids, pkg_stopped, md5_part.strip()


def list_nebula_procs():
    """Return list of (pid:int, uid:int, name:str) for non-zombie processes, numeric UID."""
    procs4, _, _, _ = snapshot_procs()
    return [(pid, uid, nm) for (pid, ppid, uid, nm) in procs4]


def u0_file_hashes():
    return sh_root('md5sum %s 2>/dev/null' % _u0_md5_targets()).strip()


def clear_user999_data():
    if not check_main_stopped():
        raise RuntimeError('user 0 nebula is NOT stopped! abort clear999')
    sh_root('am force-stop --user 999 com.kuaishou.nebula')
    time.sleep(1.5)
    procs = [p for p in list_nebula_procs() if p[1] // 100000 == 999]
    if procs:
        sh_root("kill -9 %s 2>/dev/null" % ' '.join(str(p[0]) for p in procs))
        time.sleep(0.8)
        procs = [p for p in list_nebula_procs() if p[1] // 100000 == 999]
        if procs:
            raise RuntimeError('u999 nebula process still running: %r' % procs)
    for d in ['/data/user/999/com.kuaishou.nebula', '/data/user_de/999/com.kuaishou.nebula']:
        su_script(
            "if [ -d %s ]; then find %s -mindepth 1 -maxdepth 1 ! -name app_lib ! -name lib -exec rm -rf {} +; fi\n" % (d, d)
        )
        log_line('clear999 %s done' % d)
    # Also clear user 999 external app dir (NEVER touch user 0 /sdcard)
    su_script(
        "if [ -d /storage/emulated/999/Android/data/com.kuaishou.nebula ]; then "
        "find /storage/emulated/999/Android/data/com.kuaishou.nebula -mindepth 1 -maxdepth 3 -exec rm -rf {} +; fi\n"
    )
    log_line('clear999 external 999 Android/data done')
    log_line('u0 files md5 after clear999: ' + u0_file_hashes())


FREEZER_SH = r"""
{
seen=" "
zpids=" "
n=0
echo "FREEZER-READY pid=$$"
while true; do
  if [ -f __DEV_STOP__ ]; then
    echo "FREEZER-STOP-FILE"
    break
  fi
  n=$((n+1))
  if [ $((n % 25)) -eq 0 ]; then
    seen=" "
  fi
  if [ $n -gt 500000 ]; then
    echo "FREEZER-MAX-LOOP"
    break
  fi
  if [ $((n % 200)) -eq 1 ]; then
    zp=""
    for zd in /proc/[0-9]*/cmdline; do
      zc=""
      IFS= read -r zc < "$zd" 2>/dev/null
      case "$zc" in
        zygote64|zygote) zpdir=${zd#/proc/}; zp="$zp ${zpdir%/cmdline}" ;;
      esac
    done
    zpids=" $zp "
  fi
  for d in /proc/[0-9]*; do
    p=${d#/proc/}
    case "$seen" in *" $p "*) continue;; esac
    c=""
    IFS= read -r c < "$d/cmdline" 2>/dev/null
    [ -z "$c" ] && continue
    case "$c" in
      com.kuaishou.nebula)
        u=""
        pp=""
        while read k v r; do
          if [ "$k" = "Uid:" ]; then u=$v; fi
          if [ "$k" = "PPid:" ]; then pp=$v; fi
        done < "$d/status" 2>/dev/null
        case "$zpids" in *" $pp "*) ;; *) continue;; esac
        if [ -n "$u" ] && [ "$u" -ge 99900000 ] && [ "$u" -lt 100000000 ]; then
          seen="$seen$p "
          echo "FOUND $p $u"
        fi
        ;;
    esac
  done
  sleep 0.2
done
} 2>/dev/null
""".replace('__DEV_STOP__', DEV_STOP_PATH)


class HarnessV4:
    def __init__(self, do_launch=True, force_new_ident=True, do_clear=True):
        self.ident = make_identity(force_new=force_new_ident)
        self.js = build_js(self.ident)
        self.sessions = {}
        self.lock = threading.Lock()
        self.rpc_lock = threading.Lock()
        self.do_launch = do_launch
        self.dev = None
        self.ok_pids = set()
        self.attaching = {}  # pid -> epoch first seen (frozen)
        self.stop_ev = threading.Event()
        self.u0_md5 = u0_file_hashes()
        self.dead = False
        self.save_idx = 0
        self.freezer_proc = None
        self.seen_pids = {}  # pid -> last attach attempt epoch (cooldown + pid-reuse safe)
        self.last_launch_ts = 0.0
        self.hooked_main_pids = []
        self.relaunch_cnt = 0
        self.do_clear = do_clear

    def on_detached(self, reason, crash=None):
        log_line('DEVICE DETACHED! reason=%s crash=%s' % (reason, crash))

    def start_freezer(self):
        b64 = base64.b64encode(FREEZER_SH.encode('utf-8')).decode('ascii')
        _require_serial()
        args = ['adb', '-s', SERIAL, 'shell', 'su -c "echo %s | base64 -d | exec sh"' % b64]
        self.freezer_proc = subprocess.Popen(
            args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1,
            encoding='utf-8', errors='replace',
        )

        def rd_err():
            try:
                for line in self.freezer_proc.stderr:
                    s = line.strip()
                    if s:
                        log_line('FREEZER-ERR: ' + s[:200])
            except Exception:
                pass

        threading.Thread(target=rd_err, daemon=True).start()

        def rd_out():
            try:
                for line in self.freezer_proc.stdout:
                    s = line.strip()
                    if not s:
                        continue
                    if s.startswith('FOUND '):
                        parts = s.split()
                        if len(parts) >= 3:
                            pid = int(parts[1])
                            uid = int(parts[2])
                            if uid // 100000 != TARGET_USER:
                                log_line('SAFETY: poller reported non-999 uid! pid=%s uid=%s -> ignore' % (pid, uid))
                                continue
                            self.on_found(pid, uid)
                    elif s.startswith('FREEZER-'):
                        log_line(s)
            except Exception as e:
                log_line('freezer rd_out exc: %r' % e)

        threading.Thread(target=rd_out, daemon=True).start()
        # Wait until freezer loop is active (up to 8s)
        t0 = time.time()
        while time.time() - t0 < 8:
            # check via marker: FREEZER-READY arrives fast; give it a moment
            time.sleep(0.5)
            break
        time.sleep(0.8)

    def on_found(self, pid, uid):
        now = time.time()
        if uid // 100000 != TARGET_USER:
            return
        with self.lock:
            if pid in self.ok_pids or pid in self.attaching:
                return
            if now - self.seen_pids.get(pid, 0) < 15.0:
                return
            self.seen_pids[pid] = now
            self.attaching[pid] = now
        log_line('FOUND U999 pid=%s uid=%s -> starting attach (no pre-stop)' % (pid, uid))
        t = threading.Thread(target=self.handle_target, args=(pid,), daemon=True)
        t.start()

    def kill_specific_unhooked_pid(self, pid):
        # Kill ONLY this exact pid if it is still alive, belongs to user 999, and is not known-hooked.
        # Never package-force-stop here (would set stopped=true and kill healthy hooked sibling mains).
        with self.lock:
            if pid in self.ok_pids:
                return
        cmd = (
            'u=""; while read k v r; do if [ "$k" = "Uid:" ]; then u=$v; break; fi; done < /proc/%d/status 2>/dev/null; '
            'case "$u" in ""|*[!0-9]*) ;; *) if [ "$u" -ge 99900000 ] && [ "$u" -lt 100000000 ]; then kill -9 %d 2>/dev/null; fi;; esac'
        ) % (pid, pid)
        try:
            sh_root(cmd, timeout=8)
        except Exception as e:
            log_line('kill_specific_unhooked_pid pid=%s warn: %r' % (pid, e))

    def handle_target(self, pid):
        try:
            self._handle_target_inner(pid)
        finally:
            with self.lock:
                self.attaching.pop(pid, None)

    def _handle_target_inner(self, pid):
        try:
            out = sh_root("grep -E '^(Uid|State):' /proc/%d/status 2>/dev/null" % pid, timeout=8)
            if not out:
                log_line('pid %s vanished before attach' % pid)
                return
            m_uid = re.search(r'Uid:\s*(\d+)', out)
            uid = int(m_uid.group(1)) if m_uid else -1
            if uid // 100000 != TARGET_USER:
                log_line('SAFETY SKIP non-999 pid=%s uid=%s' % (pid, uid))
                return
            if 'Z (' in out or 'X (' in out:
                log_line('SKIP zombie/exiting pid=%s' % pid)
                return

            session = self.dev.attach(pid)

            def on_sess_detached(reason, crash=None, _pid=pid):
                log_line('SESSION DETACHED pid=%s reason=%s crash=%s' % (_pid, reason, crash))
                with self.lock:
                    self.ok_pids.discard(_pid)
                    self.sessions.pop(_pid, None)
                    self.attaching.pop(_pid, None)

            try:
                session.on('detached', on_sess_detached)
            except Exception:
                pass
            script = session.create_script(self.js)
            with self.lock:
                self.sessions[pid] = (session, script)
            java_ev = threading.Event()

            def on_msg(m, data):
                if m.get('type') == 'send':
                    p = m.get('payload') or {}
                    if not isinstance(p, dict):
                        return
                    tg = p.get('tag')
                    if tg == 'java-ready':
                        java_ev.set()
                        log_line('JAVA-HOOKED pid=%s %s' % (pid, json.dumps(p.get('java'), ensure_ascii=False)))
                        with self.lock:
                            self.ok_pids.add(pid)
                            self.hooked_main_pids.append(pid)
                            self.relaunch_cnt = 0
                    elif tg == 'sastack-hooked':
                        log_line('SASTACK-HOOKED pid=%s native=%s addr=%s (1MB native sigaltstack installed before java-bridge)' % (pid, p.get('native'), p.get('addr')))
                    elif tg == 'sastack-err':
                        log_line('SASTACK-ERR pid=%s %s' % (pid, p.get('err')))
                    elif tg == 'sastack-stats':
                        log_line('SASTACK-STATS pid=%s enlarged=%s passThru=%s failed=%s' % (pid, p.get('enlarged'), p.get('passThru'), p.get('failed')))
                    elif tg == 'main-sastack':
                        log_line('MAIN-SASTACK pid=%s tid=%s before=%s after=%s' % (pid, p.get('tid'), p.get('before'), p.get('after')))
                    elif tg == 'main-sastack-err':
                        log_line('MAIN-SASTACK-ERR pid=%s %s' % (pid, p.get('err')))
                    elif tg == 'fr-stub-installed':
                        log_line('FR-STUB-INSTALLED pid=%s addr=%s ranges=%s' % (pid, p.get('addr'), p.get('ranges')))
                    elif tg == 'fr-stub-err':
                        log_line('FR-STUB-ERR pid=%s %s' % (pid, p.get('err')))
                    elif tg == 'fr-stub-stats':
                        if p.get('total_calls'):
                            log_line('FR-STUB-STATS pid=%s total_calls=%s' % (pid, p.get('total_calls')))
                    elif tg in ('jni-spoof', 'jni-log', 'jni-err'):
                        log_line('%s pid=%s %s' % (tg.upper(), pid, json.dumps(p, ensure_ascii=False)[:600]))
                    elif tg in ('atlas-in', 'ssec-in'):
                        with self.lock:
                            self.save_idx += 1
                            idx = self.save_idx
                        raw = base64.b64decode(p.get('b64') or '')
                        orig_raw = base64.b64decode(p.get('origB64') or p.get('b64') or '')
                        ret_raw = base64.b64decode(p.get('retB64') or '') if p.get('retB64') else b''
                        suffix = 'atlas_%s_%s' % (p.get('ns', 'ns'), idx) if tg == 'atlas-in' else 'ssec_%d' % idx
                        fn = os.path.join(WORK, 'v4_plain_%s.bin' % suffix)
                        try:
                            with open(fn, 'wb') as bf:
                                bf.write(raw)
                            with open(fn + '.orig', 'wb') as bf:
                                bf.write(orig_raw)
                            if tg == 'atlas-in' and ret_raw:
                                with open(os.path.join(WORK, 'v4_ret_atlas_%d.bin' % idx), 'wb') as rf:
                                    rf.write(ret_raw)
                        except Exception:
                            pass
                        summary = '%s pid=%s ns=%s patched=%s fields=%s tags=%s risks=%s len=%s saved=%s' % (
                            tg.upper(), pid, p.get('ns', '-'), p.get('patched'), p.get('fields') or p.get('keys', []),
                            p.get('tags', []), p.get('risks', []), len(raw), os.path.basename(fn))
                        # If JSON (starts with [ or {), extract fetch decision info + deviceInfo closure proof
                        s_text = raw.decode('utf-8', errors='replace')
                        if s_text.startswith('[') or s_text.startswith('{'):
                            try:
                                import urllib.parse as _urlparse
                                jd = json.loads(s_text)
                                items = jd if isinstance(jd, list) else [jd]
                                for it in items:
                                    if isinstance(it, dict) and isinstance(it.get('data_section'), list):
                                        for row in it['data_section']:
                                            if not isinstance(row, dict):
                                                continue
                                            info = {k: row[k] for k in ('finalDidTag', 'finalNetType') if k in row}
                                            if info:
                                                summary += ' | ' + json.dumps(info, ensure_ascii=False)
                                            if 'deviceInfo' in row and isinstance(row.get('deviceInfo'), str):
                                                di_str = row['deviceInfo']
                                                di_bytes = b''
                                                for cand in (di_str, _urlparse.unquote(di_str)):
                                                    try:
                                                        pad = cand + '=' * ((4 - len(cand) % 4) % 4)
                                                        di_bytes = base64.b64decode(pad)
                                                        if di_bytes:
                                                            break
                                                    except Exception:
                                                        continue
                                                matched = None
                                                if di_bytes:
                                                    if ret_raw and di_bytes == ret_raw:
                                                        matched = 'self'
                                                    else:
                                                        import glob as _glob
                                                        for rfp in sorted(_glob.glob(os.path.join(WORK, 'v4_ret_atlas_*.bin'))):
                                                            try:
                                                                with open(rfp, 'rb') as rf:
                                                                    if rf.read() == di_bytes:
                                                                        matched = os.path.basename(rfp)
                                                                        break
                                                            except Exception:
                                                                pass
                                                summary += ' | deviceInfoRetMatch=%s' % (matched or 'NO')
                                            for e in (row.get('logs') or []):
                                                evn = str(e.get('event', '')) if isinstance(e, dict) else ''
                                                if 'res_succ' in evn or 'res_fail' in evn or 'decision' in evn or evn in ('fetch_start', 'repair_start') or 'onGetDid' in evn:
                                                    summary += ' | EV=' + json.dumps({k: e.get(k) for k in ('event', 'didTag', 'responseHttpCode', 'didTagAfter') if k in e}, ensure_ascii=False)
                            except Exception as je:
                                summary += ' [json parse warn: %s]' % type(je).__name__
                        else:
                            summary += ' sha8=' + hashlib.sha256(raw).hexdigest()[:8]
                        try:
                            lo = scan_leaks(orig_raw)
                            ln = scan_leaks(raw)
                            summary += ' | leak-orig=%s leak-new=%s' % (lo, ln)
                            if ln:
                                log_line('LEAK-ALERT %s pid=%s leak-new=%s file=%s' % (tg, pid, ln, os.path.basename(fn)))
                        except Exception as le:
                            summary += ' | leak-scan-err=%s' % type(le).__name__
                        log_line(summary)
                    else:
                        log_line('JS[%s] %s' % (pid, json.dumps(p, ensure_ascii=False)[:400]))
                elif m.get('type') == 'error':
                    log_line('JS[%s] ERROR: %s stack=%s' % (pid, m.get('description'), m.get('stack')))

            script.on('message', on_msg)
            t0 = time.time()
            script.load()
            log_line('script.load done in %.3fs pid=%s' % (time.time() - t0, pid))
            java_ev.wait(30.0)
            with self.lock:
                self.sessions[pid] = (session, script)
                att_t0 = self.attaching.pop(pid, t0)
            log_line('ATTACHED v4 pid=%s java_ready=%s total=%.2fs' % (pid, java_ev.is_set(), time.time() - att_t0))
            if not java_ev.is_set() and not self.stop_ev.is_set():
                log_line('JAVA-READY TIMEOUT pid=%s -> kill only this unhooked pid' % pid)
                self.kill_specific_unhooked_pid(pid)
        except Exception as e:
            log_line('handle_target EXC pid=%s: %r' % (pid, e))
            with self.lock:
                self.attaching.pop(pid, None)
            if not self.stop_ev.is_set():
                # Process either died on its own (early attach race) or is unhooked -> ensure it is not left unhooked.
                self.kill_specific_unhooked_pid(pid)

    def guard_loop(self):
        last_heartbeat = 0
        last_kill_fs = 0
        last_md5_warn = 0
        last_nonzyg_note = 0
        unhooked_since = {}  # pid -> first continuous unhooked epoch (zygote-spawned PKG only)
        expected_md5s = set(re.findall(r'[0-9a-f]{32}', self.u0_md5))
        while not self.stop_ev.is_set():
            try:
                now = time.time()
                procs4, zygote_pids, pkg_stopped, md5_txt = snapshot_procs()
                if not pkg_stopped:
                    log_line('CRITICAL: user 0 nebula not marked stopped -> force-stop user 0')
                    sh_root('am force-stop --user 0 com.kuaishou.nebula')
                cur_md5s = set(re.findall(r'[0-9a-f]{32}', md5_txt))
                if expected_md5s and cur_md5s != expected_md5s and now - last_md5_warn > 30:
                    last_md5_warn = now
                    log_line('WARN: user 0 md5 mismatch: %s' % md5_txt.replace('\n', ' | ')[:200])

                live_pids = set(p[0] for p in procs4)
                for old_pid in list(unhooked_since.keys()):
                    if old_pid not in live_pids:
                        unhooked_since.pop(old_pid, None)

                ok_alive = any(op[0] in self.ok_pids and op[2] // 100000 == TARGET_USER for op in procs4)

                for pid, ppid, uid, name in procs4:
                    if uid // 100000 == 0:
                        log_line('CRITICAL: user 0 nebula RUNNING pid=%s uid=%s -> force-stop user 0' % (pid, uid))
                        sh_root('am force-stop --user 0 com.kuaishou.nebula; kill -9 %d 2>/dev/null' % pid)
                        continue
                    if uid // 100000 != TARGET_USER:
                        continue
                    if name != PKG:
                        # Leave named sub-processes (e.g. :push_v3) alone
                        continue
                    with self.lock:
                        ok = pid in self.ok_pids
                        att = self.attaching.get(pid)
                    if ok:
                        unhooked_since.pop(pid, None)
                        continue
                    if ppid not in zygote_pids:
                        # Transient child forked by the app itself (not AMS main process)
                        if now - last_nonzyg_note > 30:
                            last_nonzyg_note = now
                            log_line('guard note: non-zygote fork child pid=%s ppid=%s name=%s (ignored)' % (pid, ppid, name))
                        continue
                    # Actively (re)try hooking unhooked zygote-spawned main pids (on_found has 15s cooldown)
                    self.on_found(pid, uid)
                    with self.lock:
                        att = self.attaching.get(pid)
                    if att is not None and (now - att) < 45.0:
                        continue
                    if pid not in unhooked_since:
                        unhooked_since[pid] = now
                        log_line('guard: zygote-spawned unhooked main candidate pid=%s ppid=%s -> start 60s grace timer' % (pid, ppid))
                        continue
                    if now - unhooked_since[pid] < 60.0:
                        continue

                    if ok_alive:
                        # Never package-force-stop while a hooked main process is alive
                        log_line('UNHOOKED EXTRA ZYGOTE MAIN pid=%s (hooked main alive) -> kill -9 only this pid' % pid)
                        sh_root('kill -9 %d 2>/dev/null' % pid)
                        unhooked_since.pop(pid, None)
                        continue

                    if now - last_kill_fs <= 30.0:
                        continue
                    last_kill_fs = now
                    log_line('UNHOOKED U999 MAIN GUARD: no hooked main alive; force-stop user 999 (pid=%s ppid=%s att=%s)' % (pid, ppid, att))
                    sh_root('am force-stop --user 999 com.kuaishou.nebula')
                    unhooked_since.clear()
                    time.sleep(1.5)
                    procs2 = list_nebula_procs()
                    with self.lock:
                        ok_alive2 = any(op[0] in self.ok_pids for op in procs2 if op[2] == PKG)
                    if not ok_alive2 and self.relaunch_cnt < 20 and self.do_launch and not self.dead and not self.stop_ev.is_set():
                        self.relaunch_cnt += 1
                        self.last_launch_ts = now
                        o = sh_root('am start --user 999 -n com.kuaishou.nebula/com.yxcorp.gifshow.HomeActivity')
                        log_line('relaunch u999 (#%d) -> %s' % (self.relaunch_cnt, o.strip()[:120]))

                # Safety net: never leave user 999 with zero main process while harness is supposed to run
                has_any_main = any(op[2] // 100000 == TARGET_USER and op[3] == PKG for op in procs4)
                with self.lock:
                    ok_alive_net = any(op[0] in self.ok_pids for op in procs4 if op[2] // 100000 == TARGET_USER)
                if (self.do_launch and not self.dead and not self.stop_ev.is_set()
                        and not ok_alive_net and not has_any_main
                        and now - self.last_launch_ts > 20.0 and self.relaunch_cnt < 20):
                    self.last_launch_ts = now
                    self.relaunch_cnt += 1
                    o = sh_root('am start --user 999 -n com.kuaishou.nebula/com.yxcorp.gifshow.HomeActivity')
                    log_line('relaunch u999 (no-main safety net, #%d) -> %s' % (self.relaunch_cnt, o.strip()[:120]))
                if now - last_heartbeat > 10:
                    last_heartbeat = now
                    try:
                        self.dev.query_system_parameters()
                    except Exception as e:
                        log_line('FRIDA DEV HEARTBEAT FAILED: %r -> aborting harness' % e)
                        self.dead = True
                        return
            except Exception as e:
                log_line('guard_loop warn: %r' % e)
            self.stop_ev.wait(4.0)

    def pick_main_session(self):
        procs = list_nebula_procs()
        live_main = set(p for (p, u, n) in procs if u // 100000 == TARGET_USER and n == PKG)
        with self.lock:
            cands = [pid for pid in self.sessions.keys() if pid in self.ok_pids and pid in live_main]
            cands.sort(reverse=True)
            info = {'ok_pids': sorted(self.ok_pids), 'live_main': sorted(live_main), 'attached': sorted(self.sessions.keys())}
            if not cands:
                return None, info, None
            pid = cands[0]
            return pid, info, self.sessions[pid][1]

    def start_http_server(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                pass

            def _send(self, code, obj):
                try:
                    body = json.dumps(obj, ensure_ascii=False).encode('utf-8')
                    self.send_response(code)
                    self.send_header('Content-Type', 'application/json; charset=utf-8')
                    self.send_header('Content-Length', str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except Exception:
                    pass

            def do_GET(self):
                try:
                    if self.path.startswith('/status'):
                        pid, info, _sc = outer.pick_main_session()
                        self._send(200, {
                            'ok': pid is not None, 'main_pid': pid,
                            'info': info, 'dead': outer.dead,
                            'hooked_main_pids': outer.hooked_main_pids,
                            'relaunch_cnt': outer.relaunch_cnt,
                        })
                    else:
                        self._send(404, {'error': 'unknown path'})
                except Exception as e:
                    self._send(500, {'ok': False, 'error': repr(e)})

            def do_POST(self):
                if not self.path.startswith('/rpc'):
                    self._send(404, {'error': 'unknown path'})
                    return
                try:
                    ln = int(self.headers.get('Content-Length') or 0)
                    req = json.loads(self.rfile.read(ln).decode('utf-8') or '{}')
                except Exception as e:
                    self._send(400, {'error': 'bad json: %r' % e})
                    return
                pid, info, script = outer.pick_main_session()
                if pid is None:
                    self._send(503, {'ok': False, 'error': 'no hooked main session alive', 'info': info})
                    return
                method = req.get('method')
                allowed = {'ui_dump', 'ui_click', 'ui_tap', 'ui_set_text', 'self_test'}
                if method not in allowed:
                    self._send(400, {'ok': False, 'error': 'method not allowed'})
                    return
                args = req.get('args') or []
                timeout_s = float(req.get('timeout') or 45.0)
                try:
                    with outer.rpc_lock:
                        t0 = time.time()
                        start_res = script._rpc_request(['call', 'ui_start', [method, list(args)]], None)
                        if not isinstance(start_res, dict) or not start_res.get('ok'):
                            raise RuntimeError('ui_start failed: %r' % (start_res,))
                        key = start_res['key']
                        while True:
                            poll = script._rpc_request(['call', 'ui_poll', [key]], None)
                            if isinstance(poll, dict) and poll.get('done'):
                                if not poll.get('ok'):
                                    raise RuntimeError('main op failed: %r' % (poll.get('val'),))
                                res = poll.get('val')
                                break
                            if time.time() - t0 > timeout_s:
                                raise TimeoutError('ui op %s timed out after %.1fs' % (method, timeout_s))
                            time.sleep(0.1)
                        dt = time.time() - t0
                    leaks = scan_leaks(json.dumps(res, ensure_ascii=False).encode('utf-8'))
                    log_line('RPC %s pid=%s dt=%.3fs ok_leaks=%s' % (method, pid, dt, leaks))
                    self._send(200, {'ok': True, 'pid': pid, 'dt': round(dt, 3), 'leaks': leaks, 'result': res})
                except Exception as e:
                    log_line('RPC %s EXC pid=%s: %r' % (method, pid, e))
                    self._send(500, {'ok': False, 'pid': pid, 'error': repr(e)})

        try:
            srv = ThreadingHTTPServer(('127.0.0.1', HTTP_PORT), H)
            srv.daemon_threads = True
            self.http_srv = srv
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            log_line('HTTP control server listening on 127.0.0.1:%d' % HTTP_PORT)
        except Exception as e:
            log_line('HTTP server start failed: %r' % e)

    def stop_freezer(self):
        try:
            sh_root('touch %s' % DEV_STOP_PATH, timeout=8)
        except Exception:
            pass
        time.sleep(0.8)
        try:
            if self.freezer_proc and self.freezer_proc.poll() is None:
                self.freezer_proc.terminate()
                try:
                    self.freezer_proc.wait(3)
                except Exception:
                    self.freezer_proc.kill()
        except Exception:
            pass
        try:
            sh_root('rm -f %s' % DEV_STOP_PATH, timeout=8)
        except Exception:
            pass

    def run(self):
        log_line('=== harness v4 start ===')
        log_line('identity: ' + json.dumps({k: v for k, v in self.ident.items() if k != 'fuelsMap'}, ensure_ascii=False))
        if not check_main_stopped():
            raise RuntimeError('user 0 nebula is NOT stopped before harness start!')
        log_line('u0 initial md5: ' + self.u0_md5)
        if self.do_clear:
            clear_user999_data()
        else:
            log_line('NO-CLEAR warm start: preserving existing user 999 data')
            sh_root('am force-stop --user 999 com.kuaishou.nebula')
            time.sleep(1.5)

        import frida
        self.dev = frida.get_device_manager().add_remote_device('127.0.0.1:27042')
        try:
            self.dev.on('detached', self.on_detached)
        except Exception:
            pass
        try:
            self.dev.disable_spawn_gating()
            log_line('verified spawn gating disabled')
        except Exception as e:
            log_line('disable_spawn_gating warn: %r' % e)

        self.start_freezer()
        threading.Thread(target=self.guard_loop, daemon=True).start()

        if self.do_launch:
            self.last_launch_ts = time.time()
            out = sh_root('am start --user 999 -n com.kuaishou.nebula/com.yxcorp.gifshow.HomeActivity')
            log_line('am start user 999 -> ' + out.strip()[:200])

        self.start_http_server()

        t0 = time.time()
        try:
            while not self.stop_ev.is_set():
                if os.path.exists(STOP_PATH):
                    log_line('STOP_V4 file detected, exiting cleanly')
                    break
                if self.dead:
                    log_line('dead flag set, exiting')
                    break
                if time.time() - t0 > 14400:
                    log_line('4h timeout reached, exiting cleanly')
                    break
                time.sleep(1)
        finally:
            self.stop_ev.set()
            try:
                sh_root('am force-stop --user 999 com.kuaishou.nebula', timeout=10)
                log_line('user 999 nebula force-stopped on harness exit (no unhooked DFP left running)')
            except Exception:
                pass
            self.stop_freezer()
            log_line('u0 final md5: ' + u0_file_hashes())
            log_line('u0 stopped at end: %s' % check_main_stopped())
            log_line('=== harness v4 exiting via os._exit ===')
            os._exit(0)


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'start'
    if cmd == 'clear999':
        clear_user999_data()
    elif cmd == 'start':
        if os.path.exists(STOP_PATH):
            os.remove(STOP_PATH)
        do_launch = '--no-launch' not in sys.argv
        force_new = '--reuse-ident' not in sys.argv
        do_clear = '--no-clear' not in sys.argv
        HarnessV4(do_launch=do_launch, force_new_ident=force_new, do_clear=do_clear).run()
    elif cmd == 'stop':
        open(STOP_PATH, 'w').write('1')
        time.sleep(2)
