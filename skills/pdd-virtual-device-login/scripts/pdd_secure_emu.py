#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""纯 Python（Unicorn）加载 libpdd_secure.so 并离线生成 anti-token。

原理：
  - libpdd_secure.so 的 DeviceNative.info4(env, jclass, Context, jlong ts, jstring host)
    经控制流平坦化后调用 0x202a4(w5=0)，使用 SO .data 中的静态密钥对
    (ts, host, 随机 nonce) 做分组加密 + 自定义 base64（前缀 "2ai"）。
  - 同一 ts/host 下前 18 字节（base64 前 24 字符）与真机逐字节一致，
    末 16 字节为真机每次调用生成的随机 nonce，无法也无需复刻。
  - 不运行 .init_array（否则破坏静态种子状态），直接以 .data 初值运行。
  - 仅依赖 unicorn + pyelftools，无需手机 / Frida / 登录态。

依赖安装:
    python -m pip install unicorn pyelftools

SO 来源:
    从拼多多 App 8.35.0 (arm64) 的 lib/arm64-v8a/libpdd_secure.so 提取，
    放到 ~/.pdd-virtual-device/libpdd_secure.so，或设置 PDD_SECURE_SO 指向该文件。
"""
import os
import struct
import sys
import time

import unicorn as uc
import unicorn.arm64_const as ucc
from elftools.elf.elffile import ELFFile
from elftools.elf.relocation import RelocationSection

BASE = 0x40000000
STACK = 0x7FFF0000
STACK_SIZE = 0x100000
HEAP = 0x50000000
HEAP_SIZE = 0x04000000
INFO4 = 0x23BB8
INFO3 = 0x20030

BASE_JNI_TABLE = 0x81000000
BASE_JNI_ENV = 0x82000000
# 与 SO 内嵌设备指纹一致的 Android 系统属性（UA / x-pdd-queries 须配套）
PROPS = {
    "ro.serialno": "AB63BF8B",
    "ro.boot.serialno": "AB63BF8B",
    "ro.build.fingerprint": "samsung/starlte/starlte:9.0/PPR1.180610.011/G9750XXU1:user/release-keys",
    "ro.product.model": "SM-G9750",
    "ro.product.brand": "samsung",
    "ro.product.manufacturer": "samsung",
    "ro.build.display.id": "PPR1.180610.011",
    "net.hostname": "android-6ba78591e4c52ace",
}


def default_so_path():
    return os.environ.get("PDD_SECURE_SO") or os.path.join(
        os.path.expanduser("~"), ".pdd-virtual-device", "libpdd_secure.so")


class Emulator:
    """加载 ET_DYN 段、处理 RELATIVE/GLOB_DAT/JUMP_SLOT 重定位并提供 libc/JNI 桩。"""

    def __init__(self, so_path=None, verbose=False):
        self.so_path = so_path or default_so_path()
        if not os.path.isfile(self.so_path):
            raise FileNotFoundError(
                "未找到 libpdd_secure.so: %s（请从拼多多 App 8.35.0 arm64 提取，"
                "或设置环境变量 PDD_SECURE_SO）" % self.so_path)
        self.verbose = verbose
        self.mu = uc.Uc(uc.UC_ARCH_ARM64, uc.UC_MODE_ARM)
        with open(self.so_path, "rb") as fh:
            self.data = fh.read()
        self.elf = ELFFile(open(self.so_path, "rb"))
        self.syms = {}
        self.imports = {}
        self.hooks = {}
        self._default_stubs = {}
        self._heap = HEAP
        self._jobjects = {}
        self._jobj_id = 1
        self._load()
        self._relocate()

    def _load(self):
        page = 0x1000
        segs, regions = [], []
        for seg in self.elf.iter_segments():
            if seg.header["p_type"] != "PT_LOAD":
                continue
            vaddr = seg.header["p_vaddr"]
            size = seg.header["p_memsz"]
            data = seg.data()
            segs.append((vaddr, size, data))
            regions.append(((vaddr // page) * page,
                            ((vaddr + size + page - 1) // page) * page))
        regions.sort()
        merged = []
        for s, e in regions:
            if merged and s <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], e))
            else:
                merged.append((s, e))
        for s, e in merged:
            self.mu.mem_map(BASE + s, e - s, uc.UC_PROT_ALL)

        def _auto_map(mu, access, addr, size, value, user_data):
            try:
                p = addr & ~0xFFF
                mu.mem_map(p, ((size + 0xFFF) // 0x1000 + 2) * 0x1000, uc.UC_PROT_ALL)
                return True
            except Exception:
                return False
        self.mu.hook_add(
            uc.UC_HOOK_MEM_READ_UNMAPPED | uc.UC_HOOK_MEM_WRITE_UNMAPPED |
            uc.UC_HOOK_MEM_FETCH_UNMAPPED, _auto_map)
        for vaddr, size, data in segs:
            addr = BASE + vaddr
            if data:
                self.mu.mem_write(addr, data)
            if size > len(data):
                self.mu.mem_write(addr + len(data), b"\0" * (size - len(data)))
        self.mu.mem_map(STACK - STACK_SIZE, STACK_SIZE)
        self.mu.reg_write(ucc.UC_ARM64_REG_SP, STACK - 0x1000)
        self.mu.reg_write(ucc.UC_ARM64_REG_FP, STACK - 0x1000)
        self.mu.mem_map(HEAP, HEAP_SIZE)
        dyn = self.elf.get_section_by_name(".dynsym")
        for s in dyn.iter_symbols():
            if not s.name:
                continue
            if s["st_shndx"] == "SHN_UNDEF":
                self.imports[s.name] = s["st_value"]
            else:
                self.syms[s.name] = BASE + s["st_value"]

    def hook_symbol(self, name, cb):
        if name not in self.imports:
            raise KeyError(name)
        addr = self._stub_addr(name)
        if name in self.hooks:
            self.mu.hook_del(self.hooks[name])

        def _stub(mu, *extra):
            args = [mu.reg_read(getattr(ucc, "UC_ARM64_REG_X%d" % i)) for i in range(8)]
            ret = cb(self, args)
            if ret is not None:
                mu.reg_write(ucc.UC_ARM64_REG_X0, ret & 0xFFFFFFFFFFFFFFFF)
        self.hooks[name] = self.mu.hook_add(uc.UC_HOOK_CODE, _stub, begin=addr, end=addr)
        return addr

    def _stub_addr(self, name):
        if name not in self._default_stubs:
            addr = 0x80000000 + len(self._default_stubs) * 0x1000
            self.mu.mem_map(addr, 0x1000)
            self.mu.mem_write(addr, b"\xc0\x03\x5f\xd6")  # RET
            self._default_stubs[name] = addr
        return self._default_stubs[name]

    def _relocate(self):
        dyn = self.elf.get_section_by_name(".dynsym")
        for sec in self.elf.iter_sections():
            if not isinstance(sec, RelocationSection):
                continue
            for r in sec.iter_relocations():
                typ = r["r_info_type"]
                off = BASE + r["r_offset"]
                add = r["r_addend"] or 0
                name = dyn.get_symbol(r["r_info_sym"]).name
                if typ in (1027, 1024):  # RELATIVE / ABS64
                    self.mu.mem_write(off, struct.pack("<Q", (BASE + add) & 0xFFFFFFFFFFFFFFFF))
                elif typ in (1025, 1026):  # GLOB_DAT / JUMP_SLOT
                    target = self.syms.get(name) or self._stub_addr(name)
                    self.mu.mem_write(off, struct.pack("<Q", target))

    def alloc(self, size):
        p = self._heap
        self._heap += (size + 15) & ~15
        return p

    def write_str(self, s):
        b = s.encode("utf-8") + b"\0"
        p = self.alloc(len(b))
        self.mu.mem_write(p, b)
        return p

    def read_str(self, p, maxlen=4096):
        if not p:
            return ""
        b = bytearray()
        for i in range(maxlen):
            try:
                c = self.mu.mem_read(p + i, 1)[0]
            except Exception:
                break
            if c == 0:
                break
            b.append(c)
        return b.decode("utf-8", "replace")

    def call(self, addr, args=(), stop=0x70010000):
        for i, a in enumerate(args):
            self.mu.reg_write(getattr(ucc, "UC_ARM64_REG_X%d" % i), a & 0xFFFFFFFFFFFFFFFF)
        if not hasattr(self, "_sentinel"):
            self.mu.mem_map(0x70000000, 0x20000)
            self._sentinel = 0x70010000
        self.mu.mem_write(self._sentinel, b"\xc0\x03\x5f\xd6")
        self.mu.reg_write(ucc.UC_ARM64_REG_LR, self._sentinel)
        try:
            self.mu.emu_start(addr, self._sentinel, count=20000000)
        except uc.UcError as e:
            if self.verbose:
                print("[uc err]", e, "pc=", hex(self.mu.reg_read(ucc.UC_ARM64_REG_PC)))
        return self.mu.reg_read(ucc.UC_ARM64_REG_X0)


def build(so_path=None, verbose=False):
    """构建带 libc + JNIEnv 桩的 Unicorn 实例。"""
    e = Emulator(so_path, verbose=verbose)

    def ret0(emu, a): return 0
    def ret1(emu, a): return 1
    def _malloc(emu, a): return emu.alloc(max(16, min(a[0] or 16, 0x400000)))
    def _safe_len(n): return 0 if n > 0x40000000 else max(0, min(n, 0x400000))
    def _memcpy(emu, a):
        n = _safe_len(a[2])
        if a[0] and a[1] and n:
            emu.mu.mem_write(a[0], bytes(emu.mu.mem_read(a[1], n)))
        return a[0]
    def _memset(emu, a):
        n = _safe_len(a[2])
        if a[0] and n:
            emu.mu.mem_write(a[0], bytes([a[1] & 0xFF]) * n)
        return a[0]
    def _strlen(emu, a): return len(emu.read_str(a[0]))
    def _strcmp(emu, a):
        x, y = emu.read_str(a[0]), emu.read_str(a[1])
        return (x > y) - (x < y)
    def _snprintf(emu, a):
        s = ("%s" % emu.read_str(a[2]))[:max(0, a[1] - 1)]
        if a[0]:
            emu.mu.mem_write(a[0], s.encode() + b"\0")
        return len(s)
    def _prop_get(emu, a):
        name = emu.read_str(a[0])
        val = PROPS.get(name, "")
        if a[1] and val:
            emu.mu.mem_write(a[1], val.encode() + b"\0")
        if verbose:
            print("  [prop]", name, "=", repr(val))
        return len(val)
    def _gettimeofday(emu, a):
        t = int(time.time())
        if a[0]:
            emu.mu.mem_write(a[0], struct.pack("<QQ", t, 0))
        return 0
    def _arc4random(emu, a):
        import random
        return random.getrandbits(32)
    def _pthread_once(emu, a):
        ctrl, fn = a[0], a[1]
        if ctrl and fn and emu.mu.mem_read(ctrl, 1)[0] == 0:
            emu.mu.mem_write(ctrl, b"\x01")
            saved_lr = emu.mu.reg_read(ucc.UC_ARM64_REG_LR)
            saved_pc = emu.mu.reg_read(ucc.UC_ARM64_REG_PC)
            emu.call(fn)
            emu.mu.reg_write(ucc.UC_ARM64_REG_LR, saved_lr)
            emu.mu.reg_write(ucc.UC_ARM64_REG_PC, saved_pc)
        return 0

    stubs = {
        "malloc": _malloc, "calloc": lambda emu, a: emu.alloc(max(16, a[0] * a[1])),
        "realloc": _malloc, "free": ret0, "memcpy": _memcpy, "memmove": _memcpy,
        "memset": _memset, "memcmp": lambda emu, a: (a[0] > 0) - (a[0] < 0),
        "strlen": _strlen, "strnlen": lambda emu, a: len(emu.read_str(a[0], a[1])),
        "strcmp": _strcmp, "strncmp": _strcmp, "strstr": lambda emu, a: 0,
        "strcpy": _memcpy, "strncpy": _memcpy, "strcat": ret0, "strdup": lambda emu, a: a[0],
        "snprintf": _snprintf, "sprintf": _snprintf, "vsprintf": ret0,
        "atoi": ret0, "atoll": ret0, "strtod": ret0,
        "__system_property_get": _prop_get, "__system_property_find": ret0,
        "__system_property_read_callback": ret0,
        "gettimeofday": _gettimeofday, "time": lambda emu, a: int(time.time()),
        "arc4random": _arc4random, "getpid": lambda emu, a: 12345,
        "gettid": lambda emu, a: 12345, "getuid": lambda emu, a: 10157,
        "sysconf": ret0, "access": lambda emu, a: -1, "open": lambda emu, a: -1,
        "read": ret0, "close": ret0, "ioctl": ret0, "fopen": ret0, "popen": ret0,
        "pthread_once": _pthread_once, "pthread_mutex_lock": ret0,
        "pthread_mutex_unlock": ret0, "pthread_mutex_init": ret0,
        "pthread_mutex_destroy": ret0, "__cxa_atexit": ret0,
        "__cxa_guard_acquire": ret1, "__cxa_guard_release": ret0,
        "srand48": ret0, "lrand48": _arc4random,
        "syscall": ret0, "prctl": ret0, "ptrace": lambda emu, a: -1,
        "__android_log_print": ret0, "abort": ret0,
    }
    for name, cb in stubs.items():
        if name in e.imports:
            e.hook_symbol(name, cb)

    e.mu.mem_map(BASE_JNI_TABLE, 0x4000)
    e.mu.mem_write(BASE_JNI_TABLE, struct.pack("<Q", 0x90000000) * 256)
    e.mu.mem_map(0x90000000, 0x1000)
    e.mu.mem_write(0x90000000, b"\xc0\x03\x5f\xd6")
    e.mu.mem_map(BASE_JNI_ENV, 0x1000)
    e.mu.mem_write(BASE_JNI_ENV, struct.pack("<Q", BASE_JNI_TABLE))

    def _new_string_utf(emu, a):
        key = emu._jobj_id
        emu._jobj_id += 1
        emu._jobjects[key] = emu.read_str(a[1])
        return key
    def _get_string_utf_chars(emu, a):
        p = emu.write_str(emu._jobjects.get(a[1], ""))
        emu._tmp_cstr = p
        return p
    def _find_class(emu, a):
        key = emu._jobj_id
        emu._jobj_id += 1
        emu._jobjects[key] = ("class", emu.read_str(a[1]))
        return key
    def _get_method_id(emu, a):
        key = emu._jobj_id
        emu._jobj_id += 1
        emu._jobjects[key] = ("method", emu.read_str(a[2]), emu.read_str(a[3]))
        return key
    jni = {167: _new_string_utf, 169: _get_string_utf_chars,
           6: _find_class, 33: _get_method_id, 170: lambda emu, a: 0}
    for idx, cb in jni.items():
        addr = 0x91000000 + idx * 0x1000
        e.mu.mem_map(addr, 0x1000)
        e.mu.mem_write(addr, b"\xc0\x03\x5f\xd6")

        def _mk(cb):
            def _stub(mu, *extra):
                args = [mu.reg_read(getattr(ucc, "UC_ARM64_REG_X%d" % i)) for i in range(8)]
                r = cb(e, args)
                if r is not None:
                    mu.reg_write(ucc.UC_ARM64_REG_X0, r & 0xFFFFFFFFFFFFFFFF)
            return _stub
        e.mu.hook_add(uc.UC_HOOK_CODE, _mk(cb), begin=addr, end=addr)
        e.mu.mem_write(BASE_JNI_TABLE + idx * 8, struct.pack("<Q", addr))
    return e


class Mint:
    """进程内单例：build() 依赖一次性初始化，重复构建会导致第二次 anti-token 为 None。"""

    _instance = None

    def __new__(cls, so_path=None):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance.e = build(so_path)
        return cls._instance

    def _call(self, off, ts, host, ctx=0):
        p = self.e.write_str(host)
        r = self.e.call(0x40000000 + off,
                        [BASE_JNI_ENV, 0, ctx, ts & 0xFFFFFFFFFFFFFFFF, p])
        return self.e._jobjects.get(r)

    def info4(self, ts=None, host="api.pinduoduo.com", ctx=0):
        """短 anti-token（2ai...，47 字符），用于所有业务接口请求头。"""
        return self._call(INFO4, ts or int(time.time() * 1000), host, ctx)

    def info3(self, ts=None, host="api.pinduoduo.com", ctx=0):
        """长 anti-token（2ai...，88 字符），用于部分登录/风控接口。"""
        return self._call(INFO3, ts or int(time.time() * 1000), host, ctx)


if __name__ == "__main__":
    mint = Mint()
    print("anti-token:", mint.info4(host=sys.argv[1] if len(sys.argv) > 1 else "api.pinduoduo.com"))
