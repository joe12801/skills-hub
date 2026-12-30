"""纯 Python Unicorn ARM64 运行环境：加载 Android .so，stub libc/syscall，供离线调用 native 算法。

不依赖 Android 设备、APP 进程或 frida。所有外部函数由 Python 实现。
"""
import math
import os
import struct
import time
import zlib

from elftools.elf.elffile import ELFFile
from unicorn import (
    Uc, UC_ARCH_ARM64, UC_MODE_LITTLE_ENDIAN, UC_HOOK_CODE, UC_HOOK_INTR,
    UC_HOOK_MEM_INVALID, UC_PROT_ALL,
)
from unicorn.arm64_const import (
    UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2, UC_ARM64_REG_X3, UC_ARM64_REG_X4,
    UC_ARM64_REG_X5, UC_ARM64_REG_X6, UC_ARM64_REG_X7, UC_ARM64_REG_X8, UC_ARM64_REG_X30,
    UC_ARM64_REG_SP, UC_ARM64_REG_PC, UC_ARM64_REG_TPIDR_EL0, UC_ARM64_REG_D0, UC_ARM64_REG_D1,
    UC_ARM64_REG_D2, UC_ARM64_REG_D3, UC_ARM64_REG_D4, UC_ARM64_REG_D5, UC_ARM64_REG_D6, UC_ARM64_REG_D7,
)

RET = bytes.fromhex('c0035fd6')  # arm64 ret

class EmuExit(Exception):
    pass


R_ABS64 = 257
R_GLOB_DAT = 1025
R_JUMP_SLOT = 1026
R_RELATIVE = 1027


class UnicornEnv:
    def __init__(self, verbose=True, fake_random=b'K' * 64):
        self.verbose = verbose
        self.fake_random = fake_random
        self.uc = Uc(UC_ARCH_ARM64, UC_MODE_LITTLE_ENDIAN)
        self.stub_lo = 0x70000000
        self.stub_hi = 0x71000000
        self.stub_next = self.stub_lo
        self.handlers = {}          # addr -> fn(env) -> None (写返回值寄存器)
        self.handler_names = {}     # addr -> name（调试用）
        self.mapped = []            # (start, end)
        self.libs = {}              # name -> {'base':..,'path':..,'handles':ptr}
        self.exports = {}           # symbol -> runtime addr
        self.heap_base = 0x74000000
        self.heap_cur = self.heap_base
        self.heap_limit = self.heap_base + 0x8000000
        self.file_reads = {}        # path -> bytes (虚拟文件内容)
        self.fd_files = {}          # fd -> (path, offset)
        self.next_fd = 100
        self.tls = {}               # pthread_getspecific 存储
        self.next_tls_key = 1
        self.log_lines = []
        self.exit_code = None
        self.max_calls = 20000000
        self.call_count = 0
        self.in_emu = False
        self.deferred = []
        self.asset_table = {}       # handle -> dict(data, pos, label)
        self.asset_dirs = {}        # handle -> dict(names, idx, buf)
        self.next_asset_h = 0x73100000
        self.zip_cache = None
        self.zip_names = []
        self.rand_state = 1
        self.alloc_sizes = {}       # ptr -> allocated size (for exact realloc copy)
        self.zlib_streams = {}      # z_stream ptr -> {'d': decompressobj, 'pending': bytes, ...}
        self.regex_table = {}       # preg ptr -> compiled re pattern
        self.stdio = {}             # fake FILE* -> {'path':..,'data':bytes,'pos':int}
        self.next_stdio = 0x73200000
        self.vfiles = {}            # virtual filesystem: path -> bytes (lazy loader allowed)

        # 基础区域
        self._map(self.stub_lo, self.stub_hi - self.stub_lo)  # stub 区
        self._map(0x72000000, 0x1000000)   # JNIEnv/JavaVM/vtable 区
        self._map(self.heap_base, 0x8000000)  # 堆
        self._map(0x80000000, 0x800000)    # 栈
        self.stack_top = 0x80800000 - 0x1000
        self.tls_base = 0x72080000
        self.errno_ptr = 0x72081000
        self.uc.reg_write(UC_ARM64_REG_TPIDR_EL0, self.tls_base)
        # TLS stack guard
        self.w64(self.tls_base + 0x28, 0x5A5A5A5A11223344)
        self.uc.mem_write(self.errno_ptr, b'\x00' * 4)

        # 预填充 stub 区为 ret，确保取指合法
        self.uc.mem_write(self.stub_lo, RET * ((self.stub_hi - self.stub_lo) // 4))

        self._register_libc()

        self.uc.hook_add(UC_HOOK_CODE, self._on_code, begin=self.stub_lo, end=self.stub_hi)
        self.uc.hook_add(UC_HOOK_INTR, self._on_intr)
        self.uc.hook_add(UC_HOOK_MEM_INVALID, self._on_invalid)
        self.uc.reg_write(UC_ARM64_REG_SP, self.stack_top)

    # ---------------- 内存基础 ----------------
    def _map(self, start, size):
        s = start & ~0xFFF
        e = (start + size + 0xFFF) & ~0xFFF
        if s < e:
            try:
                self.uc.mem_map(s, e - s, UC_PROT_ALL)
            except Exception:
                pass

    def calloc(self, n):
        n = max(n, 1)
        p = self.map_heap(n, 16)
        self.uc.mem_write(p, b'\x00' * n)
        return p

    def map_heap(self, size, align=16):
        if align > 1:
            self.heap_cur = (self.heap_cur + align - 1) & ~(align - 1)
        p = self.heap_cur
        self.heap_cur += (size + 15) & ~15
        if self.heap_cur >= self.heap_limit:
            raise MemoryError('emu heap exhausted')
        return p

    def r64(self, a):
        return struct.unpack('<Q', self.uc.mem_read(a, 8))[0]

    def r32(self, a):
        return struct.unpack('<I', self.uc.mem_read(a, 4))[0]

    def r16(self, a):
        return struct.unpack('<H', self.uc.mem_read(a, 2))[0]

    def r8(self, a):
        return self.uc.mem_read(a, 1)[0]

    def w64(self, a, v):
        self.uc.mem_write(a, struct.pack('<Q', v & 0xFFFFFFFFFFFFFFFF))

    def w32(self, a, v):
        self.uc.mem_write(a, struct.pack('<I', v & 0xFFFFFFFF))

    def w8(self, a, v):
        self.uc.mem_write(a, bytes([v & 0xFF]))

    def read_bytes(self, a, n):
        return bytes(self.uc.mem_read(a, n))

    def cstr(self, a, maxlen=16 << 20):
        return self.cbytes(a, maxlen).decode('utf-8', 'replace')

    def cbytes(self, a, maxlen=16 << 20):
        if not a:
            return b''
        maxlen = min(maxlen, 64 << 20)
        out = bytearray()
        pos = 0
        chunk = 4096
        while pos < maxlen:
            n = min(chunk, maxlen - pos)
            try:
                b = bytes(self.uc.mem_read(a + pos, n))
            except Exception:
                # 跨到未映射页时退化为逐字节读，尽量多收已映射部分
                for i in range(n):
                    try:
                        v = self.r8(a + pos + i)
                    except Exception:
                        return bytes(out)
                    if v == 0:
                        return bytes(out)
                    out.append(v)
                pos += n
                continue
            idx = b.find(b'\x00')
            if idx >= 0:
                out.extend(b[:idx])
                return bytes(out)
            out.extend(b)
            pos += n
        return bytes(out)

    def write_cstr(self, s, addr=None):
        b = s.encode('utf-8') + b'\x00' if isinstance(s, str) else s + b'\x00'
        if addr is None:
            addr = self.map_heap(len(b))
        self.uc.mem_write(addr, b)
        return addr

    def arg(self, i):
        regs = (UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2, UC_ARM64_REG_X3,
                UC_ARM64_REG_X4, UC_ARM64_REG_X5, UC_ARM64_REG_X6, UC_ARM64_REG_X7)
        if i < 8:
            return self.uc.reg_read(regs[i])
        sp = self.uc.reg_read(UC_ARM64_REG_SP)
        return self.r64(sp + (i - 8) * 8)

    def ret(self, val):
        self.uc.reg_write(UC_ARM64_REG_X0, val & 0xFFFFFFFFFFFFFFFF)

    def ret_double(self, v):
        self.uc.reg_write(UC_ARM64_REG_D0, int.from_bytes(struct.pack('<d', v), 'little'))

    def ret_float(self, v):
        self.uc.reg_write(UC_ARM64_REG_D0, int.from_bytes(struct.pack('<f', v), 'little'))

    def get_d(self, idx=0):
        reg = (UC_ARM64_REG_D0, UC_ARM64_REG_D1, UC_ARM64_REG_D2, UC_ARM64_REG_D3,
               UC_ARM64_REG_D4, UC_ARM64_REG_D5, UC_ARM64_REG_D6, UC_ARM64_REG_D7)[idx]
        return struct.unpack('<d', self.uc.reg_read(reg).to_bytes(8, 'little'))[0]

    def get_f(self, idx=0):
        reg = (UC_ARM64_REG_D0, UC_ARM64_REG_D1, UC_ARM64_REG_D2, UC_ARM64_REG_D3,
               UC_ARM64_REG_D4, UC_ARM64_REG_D5, UC_ARM64_REG_D6, UC_ARM64_REG_D7)[idx]
        raw = self.uc.reg_read(reg) & 0xFFFFFFFF
        return struct.unpack('<f', raw.to_bytes(4, 'little'))[0]

    # ---------------- 外部函数 stub 管理 ----------------
    def add_handler(self, name, fn):
        if self.stub_next % 16 != 0:
            self.stub_next = (self.stub_next + 15) & ~15
        addr = self.stub_next
        self.stub_next += 16
        self.handlers[addr] = fn
        self.handler_names[addr] = name
        return addr

    def _on_code(self, uc, address, size, ud):
        fn = self.handlers.get(address)
        if fn is None:
            return
        self.call_count += 1
        try:
            fn(self)
        except EmuExit:
            raise
        except Exception as e:
            lr = uc.reg_read(UC_ARM64_REG_X30)
            print(f'[stub error] {self.handler_names.get(address)} at {hex(address)} lr={hex(lr)}: {e!r}')
            raise

    def _on_invalid(self, uc, access, address, size, value, ud):
        lr = uc.reg_read(UC_ARM64_REG_X30)
        pc = uc.reg_read(UC_ARM64_REG_PC)
        print(f'[INVALID MEM] access={access} addr={hex(address)} size={size} pc={hex(pc)} lr={hex(lr)}')
        uc.emu_stop()
        return False

    # ---------------- 加载 ELF ----------------
    def load_library(self, path, name=None):
        name = name or os.path.basename(path)
        with open(path, 'rb') as f:
            elf = ELFFile(f)
            data = open(path, 'rb').read()
            loads = [(s['p_vaddr'], s['p_filesz'], s['p_memsz'], s['p_offset']) for s in elf.iter_segments() if s['p_type'] == 'PT_LOAD']
            min_v = min(v for v, _, _, _ in loads) & ~0xFFFF
            max_v = max(v + msz for v, _, msz, _ in loads)
            size = (max_v - min_v + 0xFFFF) & ~0xFFFF
            base = 0x40000000
            while True:
                clash = any(not (base + size <= s0 or base >= e0) for s0, e0 in self.mapped)
                if not clash:
                    break
                base += size + 0x100000
            self.mapped.append((base, base + size))
            self._map(base, size)
            # 先全部填 0（BSS），再写文件内容
            for v, fsz, msz, off in loads:
                self.uc.mem_write(base + v, b'\x00' * (msz))
                self.uc.mem_write(base + v, data[off:off + fsz])

            # dynamic
            dyn = elf.get_section_by_name('.dynamic')
            tags = {}
            if dyn:
                for t in dyn.iter_tags():
                    tags[t.entry.d_tag] = t['d_val']

            strtab_addr = base + tags['DT_STRTAB']
            symtab_addr = base + tags['DT_SYMTAB']

            def sym_name(idx):
                if idx == 0:
                    return ''
                st_name = self.r32(symtab_addr + idx * 24)
                return self.cstr(strtab_addr + st_name)

            def sym_value(idx):
                if idx == 0:
                    return 0
                st_value = self.r64(symtab_addr + idx * 24 + 8)
                st_shndx = self.r16(symtab_addr + idx * 24 + 6)
                if st_shndx == 0:
                    return None  # 未定义
                return base + st_value

            # 记录导出符号
            dynsym = elf.get_section_by_name('.dynsym')
            for s in dynsym.iter_symbols():
                if s.name and s['st_shndx'] != 'SHN_UNDEF' and s['st_value']:
                    self.exports[s.name] = base + s['st_value']

            # 重定位
            relocs = []
            if 'DT_RELA' in tags and 'DT_RELASZ' in tags:
                start = tags['DT_RELA']
                sz = tags['DT_RELASZ']
                relocs.extend((start + i, 'rela') for i in range(0, sz, 24))
            if 'DT_JMPREL' in tags and 'DT_PLTRELSZ' in tags:
                start = tags['DT_JMPREL']
                sz = tags['DT_PLTRELSZ']
                relocs.extend((start + i, 'jmp') for i in range(0, sz, 24))
            for addr_off, kind in relocs:
                # addr_off 是相对 vaddr（DT_RELA 为 vaddr）
                entry = base + addr_off if addr_off < 0x40000000 else addr_off
                try:
                    r_offset, r_info, r_addend = struct.unpack('<QQq', self.uc.mem_read(entry, 24))
                except Exception:
                    continue
                r_type = r_info & 0xFFFFFFFF
                r_sym = r_info >> 32
                where = base + r_offset
                if r_type == R_RELATIVE:
                    self.w64(where, (base + r_addend) & 0xFFFFFFFFFFFFFFFF)
                elif r_type in (R_GLOB_DAT, R_JUMP_SLOT, R_ABS64):
                    sname = sym_name(r_sym)
                    val = sym_value(r_sym)
                    if val is not None and sname not in self.extern_overrides:
                        self.w64(where, (val + (r_addend if r_type != R_JUMP_SLOT else 0)) & 0xFFFFFFFFFFFFFFFF)
                    else:
                        target = self.resolve_external(sname)
                        self.w64(where, target)
                else:
                    if self.verbose:
                        print(f'[reloc] unsupported type {r_type} at {hex(where)} ({name})')

            init_arr = []
            if 'DT_INIT_ARRAY' in tags and 'DT_INIT_ARRAYSZ' in tags:
                ia = tags['DT_INIT_ARRAY']
                for i in range(0, tags['DT_INIT_ARRAYSZ'], 8):
                    ptr = self.r64(base + ia + i)
                    if ptr:
                        init_arr.append(ptr)
            self.libs[name] = {'base': base, 'path': path, 'init_array': init_arr, 'handle': base | 0x1}
            return self.libs[name]['handle']

    extern_overrides = set()

    def resolve_external(self, sname):
        if sname in self.exports and sname not in self.extern_overrides:
            return self.exports[sname]
        return self.get_or_create_named_stub(sname)

    def get_or_create_named_stub(self, name):
        if not hasattr(self, 'named_stubs'):
            self.named_stubs = {}
        if name in self.named_stubs:
            return self.named_stubs[name]
        fn = self.make_libc_handler(name)
        addr = self.add_handler(name, fn)
        self.named_stubs[name] = addr
        return addr

    # ---------------- 执行辅助 ----------------
    def call_function(self, addr, args=(), max_insn=200_000_000):
        old_sp = self.uc.reg_read(UC_ARM64_REG_SP)
        import unicorn.arm64_const as _ac
        xregs = [getattr(_ac, f'UC_ARM64_REG_X{i}') for i in range(31)]
        saved_x = [self.uc.reg_read(r) for r in xregs]
        saved_sp = old_sp
        saved_nzcv = self.uc.reg_read(_ac.UC_ARM64_REG_NZCV) if hasattr(_ac, 'UC_ARM64_REG_NZCV') else 0
        sp = (old_sp - 0x2000) & ~0xF
        self.uc.reg_write(UC_ARM64_REG_SP, sp)
        for i, a in enumerate(args):
            if i < 8:
                self.uc.reg_write((UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2, UC_ARM64_REG_X3,
                                   UC_ARM64_REG_X4, UC_ARM64_REG_X5, UC_ARM64_REG_X6, UC_ARM64_REG_X7)[i], a & 0xFFFFFFFFFFFFFFFF)
            else:
                self.w64(sp + (i - 8) * 8, a)
        lr = 0x7FFFF000
        self.uc.reg_write(UC_ARM64_REG_X30, lr)
        try:
            self.uc.mem_map(0x7FFFF000, 0x1000)
        except Exception:
            pass
        stop_addr = lr
        hit_box = {'hit': False}
        def _stop_cb(u, a, s, d):
            hit_box['hit'] = True
            u.emu_stop()
        hook = self.uc.hook_add(UC_HOOK_CODE, _stop_cb,
                                begin=stop_addr, end=stop_addr + 4)
        self.in_emu = True
        self.last_call_hit_stop = False
        try:
            self.uc.emu_start(addr, stop_addr, count=max_insn)
            self.last_call_pc = self.uc.reg_read(UC_ARM64_REG_PC)
            self.last_call_hit_stop = (self.last_call_pc == stop_addr)
        finally:
            self.in_emu = False
            try:
                self.uc.hook_del(hook)
            except Exception:
                pass
        res = self.uc.reg_read(UC_ARM64_REG_X0)
        # 排空被延迟的初始化函数（此时不在模拟回调内，可安全执行）
        guard = 0
        while self.deferred and guard < 200:
            guard += 1
            fn_addr, fargs = self.deferred.pop(0)
            self.call_function(fn_addr, fargs)
            res = self.uc.reg_read(UC_ARM64_REG_X0) if False else res
        # 恢复调用现场（除返回值 X0 外）
        for r, v in zip(xregs[1:], saved_x[1:]):
            self.uc.reg_write(r, v)
        self.uc.reg_write(UC_ARM64_REG_SP, saved_sp)
        if hasattr(_ac, 'UC_ARM64_REG_NZCV'):
            self.uc.reg_write(_ac.UC_ARM64_REG_NZCV, saved_nzcv)
        self.uc.reg_write(UC_ARM64_REG_X0, res)
        return res

    def run_init_arrays(self):
        for name, info in self.libs.items():
            for ptr in info['init_array']:
                if self.verbose:
                    print(f'[init_array] {name}: {hex(ptr)}')
                try:
                    self.call_function(ptr, (), max_insn=50_000_000)
                except Exception as e:
                    print(f'[init_array error] {name} {hex(ptr)}: {e!r}')
            # 兼容 ARM64 专用 preinit/DT_INIT 不处理（init_array 已足够常见）

    # ---------------- syscall 处理 ----------------
    def _on_intr(self, uc, intno, ud):
        pc = uc.reg_read(UC_ARM64_REG_PC)
        svc_addr = pc - 4
        try:
            insn = struct.unpack('<I', bytes(uc.mem_read(svc_addr, 4)))[0]
        except Exception:
            uc.emu_stop()
            return
        if (insn & 0xFFE0001F) != 0xD4000001:
            # 非 svc 的异常（非法指令等）
            print(f'[intr] non-svc exception intno={intno} at {hex(svc_addr)} insn={hex(insn)}')
            uc.emu_stop()
            return
        nr = uc.reg_read(UC_ARM64_REG_X8)
        args = [uc.reg_read(r) for r in (UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2, UC_ARM64_REG_X3, UC_ARM64_REG_X4, UC_ARM64_REG_X5)]
        ret = self.do_syscall(nr, args)
        uc.reg_write(UC_ARM64_REG_X0, ret & 0xFFFFFFFFFFFFFFFF)

    def do_syscall(self, nr, a):
        # ARM64 syscall 号
        if nr == 63:  # read
            return self.sys_read(a[0], a[1], a[2])
        if nr == 64:  # write
            return a[2]
        if nr == 56:  # openat
            p = self.cstr(a[1])
            return self.sys_open(p)
        if nr == 57:  # close
            self.fd_files.pop(a[0], None)
            return 0
        if nr == 48:  # faccessat
            p = self.cstr(a[1])
            return 0 if self._vfile_exists(p) else -2
        if nr == 78:  # readlinkat
            p = self.cstr(a[1])
            link = self.vlinks.get(p) if hasattr(self, 'vlinks') else None
            if link:
                b = link.encode()
                n = min(len(b), a[3])
                self.uc.mem_write(a[2], b[:n])
                return n
            return -2
        if nr == 79:  # newfstatat
            p = self.cstr(a[1])
            sz = self._vfile_size(p)
            if sz is not None:
                self._stat_into(a[2], sz)
                return 0
            return -2
        if nr == 80:  # fstat
            sz = self._vfile_size_by_fd(a[0])
            if sz is not None:
                self._stat_into(a[1], sz)
                return 0
            self.uc.mem_write(a[1], b'\x00' * 128)
            return 0
        if nr == 62:  # lseek
            fd, off, wh = a[0], a[1], a[2]
            if fd in self.fd_files:
                path, pos = self.fd_files[fd]
                content = self.file_reads.get(path, b'')
                if wh == 0:
                    pos = off
                elif wh == 1:
                    pos += off
                else:
                    pos = len(content) + off
                pos = max(0, pos)
                self.fd_files[fd][1] = pos
                return pos
            return 0
        if nr == 222:  # mmap
            length = (a[1] + 0xFFF) & ~0xFFF
            p = self.map_heap(length, 0x1000)
            if a[3] == 0 or a[0] != 0:  # 非匿名 MAP_FIXED 时尝试使用建议地址
                pass
            return p
        if nr in (215, 226, 227):
            return 0
        if nr == 214:  # brk
            return self.heap_cur
        if nr == 29:  # ioctl
            return 0
        if nr in (172, 178, 173):
            return 12345
        if nr in (174, 175, 176, 177):
            return 10250
        if nr == 113:  # clock_gettime
            self.w64(a[1], 1767000000)
            self.w64(a[1] + 8, 0)
            return 0
        if nr in (93, 94):  # exit / exit_group
            raise EmuExit(f'syscall exit({a[0]})')
        if nr == 167:  # prctl
            return 0
        if nr == 117:  # ptrace
            return 0
        if nr == 278:  # getrandom
            n = a[1]
            self.uc.mem_write(a[0], (self.fake_random * (n // len(self.fake_random) + 1))[:n])
            return n
        if nr == 160:  # uname
            vals = [b'Linux', b'localhost', b'4.19.0', b'#1', b'aarch64', b'(none)']
            for i, v in enumerate(vals):
                self.uc.mem_write(a[0] + i * 65, v.ljust(65, b'\x00')[:65])
            return 0
        if nr == 101:
            return 0
        if nr == 39:  # getpid? (arm64 无 39，兼容)
            return 12345
        if self.verbose:
            print(f'[syscall] unhandled nr={nr} args={[hex(x) for x in a[:4]]}')
        return 0

    def _stat_into(self, ptr, size):
        # ARM64 struct stat: st_mode @16 (u32), st_size @48 (s64), st_blksize @56
        self.uc.mem_write(ptr, b'\x00' * 128)
        self.w32(ptr + 16, 0o100644)
        self.uc.mem_write(ptr + 48, struct.pack('<q', size))
        self.uc.mem_write(ptr + 56, struct.pack('<q', 4096))

    def _vfile_data(self, path):
        if path in self.vfiles:
            v = self.vfiles[path]
            return v() if callable(v) else v
        if path in self.file_reads:
            v = self.file_reads[path]
            return v() if callable(v) else v
        # APK 路径映射到本地 base.apk（用于 native 读取 META-INF 签名等）
        apk = getattr(self, 'apk_path', None)
        if apk and os.path.exists(apk) and path.endswith('.apk') and ('/data/app/' in path or '/data/user/0/' in path):
            return open(apk, 'rb').read()
        # 已加载的 .so 映射
        for nm, info in self.libs.items():
            if path.endswith('/' + nm) and os.path.exists(info['path']):
                return open(info['path'], 'rb').read()
        return None

    def _vfile_exists(self, path):
        return self._vfile_data(path) is not None or os.path.isdir(path)

    def _vfile_size(self, path):
        d = self._vfile_data(path)
        if d is not None:
            return len(d)
        if os.path.isfile(path):
            return os.path.getsize(path)
        return None

    def _vfile_size_by_fd(self, fd):
        if fd in self.fd_files:
            d = self._vfile_data(self.fd_files[fd][0])
            return len(d) if d is not None else 0
        return None

    def sys_open(self, path):
        if os.path.basename(path) == 'urandom' or path == '/dev/urandom':
            fd = self.next_fd
            self.next_fd += 1
            self.fd_files[fd] = [path, 0]
            return fd
        d = self._vfile_data(path)
        if d is not None:
            self.file_reads[path] = d
            fd = self.next_fd
            self.next_fd += 1
            self.fd_files[fd] = [path, 0]
            return fd
        return -2  # ENOENT

    def sys_read(self, fd, buf, count):
        if fd in self.fd_files:
            path, off = self.fd_files[fd]
            content = self.file_reads.get(path)
            if content is None:
                if 'urandom' in path:
                    content = (self.fake_random * (count * 4 // len(self.fake_random) + 10))
                    out = content[off:off + count]
                    self.fd_files[fd][1] = off + len(out)
                    self.uc.mem_write(buf, out)
                    return len(out)
                return 0
            out = content[off:off + count]
            self.fd_files[fd][1] = off + len(out)
            self.uc.mem_write(buf, out)
            return len(out)
        return 0

    # ---------------- libc 实现 ----------------
    def _register_libc(self):
        for name in self.LIBC_NAMES:
            self.get_or_create_named_stub(name)

    LIBC_NAMES = [
        'malloc', 'calloc', 'realloc', 'free', 'malloc_info',
        'memcpy', 'memmove', 'memset', 'memchr', 'memcmp',
        'strlen', 'strnlen', 'strcmp', 'strncmp', 'strcasecmp', 'strncasecmp',
        'strcpy', 'strncpy', 'strcat', 'strncat', 'strchr', 'strrchr', 'strstr',
        'strspn', 'strcspn', 'strdup', 'strndup', 'strtok', 'strtok_r',
        'tolower', 'toupper', 'isspace', 'isalnum', 'islower', 'isdigit', 'isalpha',
        'atoi', 'atol', 'strtol', 'strtoll', 'strtoul', 'strtoull',
        'snprintf', 'vsnprintf', 'sprintf', 'vsprintf', 'sscanf',
        '__strcpy_chk', '__memcpy_chk', '__memmove_chk', '__memset_chk',
        '__sprintf_chk', '__vsprintf_chk', '__snprintf_chk', '__vsnprintf_chk',
        '__stack_chk_fail', '__errno', '__cxa_atexit', '__cxa_finalize',
        '__cxa_guard_acquire', '__cxa_guard_release', '__cxa_guard_abort',
        '__cxa_allocate_exception', '__cxa_free_exception', '__cxa_throw', '__cxa_begin_catch', '__cxa_end_catch',
        '__gxx_personality_v0', '__dynamic_cast', '_ZSt9terminatev', '_ZSt18uncaught_exceptionv',
        '_Znwm', '_ZnwmRKSt9nothrow_t', '_Znam', '_ZdaPv', '_ZdlPv', '_ZdlPvRKSt9nothrow_t', '_ZdlPvm',
        'abort', 'exit', '_exit',
        'pthread_mutex_init', 'pthread_mutex_lock', 'pthread_mutex_unlock', 'pthread_mutex_destroy',
        'pthread_mutex_trylock', 'pthread_mutexattr_init', 'pthread_mutexattr_settype', 'pthread_mutexattr_destroy',
        'pthread_cond_init', 'pthread_cond_signal', 'pthread_cond_broadcast', 'pthread_cond_wait', 'pthread_cond_destroy',
        'pthread_once', 'pthread_create', 'pthread_join', 'pthread_self', 'pthread_exit',
        'pthread_key_create', 'pthread_setspecific', 'pthread_getspecific',
        '__android_log_print', '__android_log_write', '__system_property_get',
        'clock_gettime', 'gettimeofday', 'time', 'sleep', 'usleep', 'nanosleep', 'getpagesize',
        'getuid', 'geteuid', 'getgid', 'getegid', 'getpid', 'gettid', 'getppid',
        'open', 'openat', 'close', 'read', 'write', 'lseek', 'lseek64', 'readlink', 'fstat', 'stat', 'lstat', 'access',
        'fopen', 'fclose', 'fread', 'fwrite', 'fgets', 'fseek', 'fseeko', 'ftell', 'ftello', 'feof', 'fflush',
        'fputc', 'fputs', 'setlinebuf', 'fdopen', 'popen', 'pclose', 'fork', 'kill', 'prctl', 'ptrace',
        'dlopen', 'dlsym', 'dlclose', 'dlerror', 'dladdr', 'dl_iterate_phdr',
        'mmap', 'munmap', 'mprotect', 'sysconf', 'qsort', 'bsearch',
        'regcomp', 'regexec', 'regfree', 'setjmp', 'longjmp',
        'sin', 'cos', 'atan', 'atan2', 'exp', 'log', 'log10', 'pow', 'sqrt', 'fmod', 'ldexp',
        'sinf', 'cosf', 'expf', 'logf', 'log10f', 'powf', 'sqrtf', 'fmodf',
        'inflate', 'inflateEnd', 'inflateInit_', 'inflateInit2_', 'uncompress', 'inflateReset', 'inflateReset2', 'printf',
        'AAssetManager_fromJava', 'AAssetManager_open', 'AAssetManager_openDir',
        'AAsset_open', 'AAsset_close', 'AAsset_read', 'AAsset_getLength', 'AAssetDir_getNextFileName', 'AAssetDir_close',
        'AAsset_getLength64', 'AAsset_getRemainingLength', 'AAsset_getRemainingLength64',
        'AAsset_seek', 'AAsset_seek64', 'rand', 'srand', 'opendir', 'readdir', 'closedir',
        'getrandom', 'arc4random', 'getauxval',
    ]

    def make_libc_handler(self, name):
        env = self

        def generic(e, args=()):
            pass

        if name in ('malloc', '_Znwm', '_Znam', '_ZnwmRKSt9nothrow_t'):
            def _mal(e):
                n = max(e.arg(0), 1)
                p = e.map_heap(n, 16)
                e.alloc_sizes[p] = n
                e.ret(p)
            return _mal
        if name == 'calloc':
            def _cal(e):
                n = e.arg(0) * max(e.arg(1), 1)
                p = e.calloc(n)
                e.alloc_sizes[p] = max(n, 1)
                e.ret(p)
            return _cal
        if name == 'realloc':
            def realloc(e):
                p, n = e.arg(0), max(e.arg(1), 1)
                np = e.map_heap(n, 16)
                e.alloc_sizes[np] = n
                if p:
                    old_sz = e.alloc_sizes.get(p)
                    if old_sz is None:
                        old_sz = n
                    cp = min(old_sz, n)
                    old = e.read_bytes(p, cp)
                    e.uc.mem_write(np, old)
                e.ret(np)
            return realloc
        if name in ('free', '_ZdaPv', '_ZdlPv', '_ZdlPvRKSt9nothrow_t', '_ZdlPvm'):
            return lambda e: e.ret(0)
        if name in ('memcpy', 'memmove', '_memcpy', '__memcpy_chk', '__memmove_chk'):
            def mcp(e):
                dst, src, n = e.arg(0), e.arg(1), e.arg(2)
                if name.endswith('_chk') and e.arg(3) and n > e.arg(3):
                    n = e.arg(3)
                if n and n < 0x1000000:
                    e.uc.mem_write(dst, e.read_bytes(src, n))
                e.ret(dst)
            return mcp
        if name in ('memset', '__memset_chk'):
            def mst(e):
                dst, c, n = e.arg(0), e.arg(1), e.arg(2)
                if name.endswith('_chk') and e.arg(3) and n > e.arg(3):
                    n = e.arg(3)
                if n and n < 0x1000000:
                    e.uc.mem_write(dst, bytes([c & 0xFF]) * n)
                e.ret(dst)
            return mst
        if name == 'memchr':
            def mc(e):
                p, c, n = e.arg(0), e.arg(1) & 0xFF, e.arg(2)
                data = e.read_bytes(p, n) if n < 0x1000000 else b''
                i = data.find(bytes([c]))
                e.ret(p + i if i >= 0 else 0)
            return mc
        if name == 'memcmp':
            def mcmp(e):
                a, b, n = e.arg(0), e.arg(1), min(e.arg(2), 1 << 20)
                da, db = e.read_bytes(a, n), e.read_bytes(b, n)
                e.ret(0 if da == db else (1 if da > db else -1))
            return mcmp
        if name == 'strlen':
            return lambda e: e.ret(len(e.cbytes(e.arg(0))))
        if name == 'strnlen':
            return lambda e: e.ret(len(e.cbytes(e.arg(0), min(e.arg(1), 64 << 20))))
        if name in ('strcmp', 'strcasecmp'):
            def scmp(e):
                a, b = e.cbytes(e.arg(0)), e.cbytes(e.arg(1))
                if name == 'strcasecmp':
                    a, b = a.lower(), b.lower()
                e.ret(0 if a == b else (1 if a > b else -1))
            return scmp
        if name in ('strncmp', 'strncasecmp'):
            def sncmp(e):
                n = min(e.arg(2), 1 << 20)
                a, b = e.read_bytes(e.arg(0), n), e.read_bytes(e.arg(1), n)
                a = a.split(b'\x00')[0]
                b = b.split(b'\x00')[0]
                if name == 'strncasecmp':
                    a, b = a.lower(), b.lower()
                e.ret(0 if a == b else (1 if a > b else -1))
            return sncmp
        if name in ('strtok', 'strtok_r'):
            st = {'p': 0}

            def is_delim(ch, delims):
                return ch != 0 and ch in delims

            def do_strtok(e):
                s = e.arg(0)
                dp = e.arg(1)
                savep = e.arg(2) if name == 'strtok_r' else 0
                delims = e.read_bytes(dp, 64).split(b'\x00')[0] if dp else b' '
                if s:
                    cur = s
                else:
                    cur = e.r64(savep) if savep else st['p']
                if not cur:
                    if savep:
                        e.w64(savep, 0)
                    else:
                        st['p'] = 0
                    return e.ret(0)
                # skip leading delims
                while True:
                    ch = e.r8(cur)
                    if ch == 0:
                        if savep:
                            e.w64(savep, cur)
                        else:
                            st['p'] = cur
                        return e.ret(0)
                    if ch not in delims:
                        break
                    cur += 1
                tok_start = cur
                while True:
                    ch = e.r8(cur)
                    if ch == 0:
                        nxt = cur
                        break
                    if ch in delims:
                        e.w8(cur, 0)
                        nxt = cur + 1
                        break
                    cur += 1
                if savep:
                    e.w64(savep, nxt)
                else:
                    st['p'] = nxt
                e.ret(tok_start)
            return do_strtok
        if name in ('strcpy', '__strcpy_chk'):
            def scpy(e):
                dst, src = e.arg(0), e.arg(1)
                b = e.cbytes(src) + b'\x00'
                e.uc.mem_write(dst, b)
                e.ret(dst)
            return scpy
        if name == 'strncpy':
            def sncpy(e):
                dst, src, n = e.arg(0), e.arg(1), min(e.arg(2), 1 << 20)
                b = e.cbytes(src, n)
                b = b + b'\x00' * (n - len(b))
                e.uc.mem_write(dst, b)
                e.ret(dst)
            return sncpy
        if name in ('strcat',):
            def scat(e):
                dst = e.arg(0)
                b = e.cbytes(dst) + e.cbytes(e.arg(1)) + b'\x00'
                e.uc.mem_write(dst, b)
                e.ret(dst)
            return scat
        if name in ('strchr', 'strrchr'):
            def schr(e):
                s, c = e.cbytes(e.arg(0)), e.arg(1) & 0xFF
                cb = bytes([c]) if c else b'\x00'
                i = s.rfind(cb) if name == 'strrchr' else s.find(cb)
                e.ret(e.arg(0) + i if i >= 0 else 0)
            return schr
        if name == 'strstr':
            def sstr(e):
                h, n = e.cbytes(e.arg(0)), e.cbytes(e.arg(1))
                i = h.find(n)
                e.ret(e.arg(0) + i if i >= 0 else 0)
            return sstr
        if name == 'strdup':
            return lambda e: e.ret(e.write_cstr(e.cbytes(e.arg(0))))
        if name == 'strndup':
            return lambda e: e.ret(e.write_cstr(e.cbytes(e.arg(0), e.arg(1))))
        if name in ('tolower', 'toupper', 'isspace', 'isalnum', 'islower', 'isdigit', 'isalpha'):
            def ctype(e):
                c = e.arg(0) & 0xFF
                ch = chr(c)
                if name == 'tolower':
                    e.ret(ord(ch.lower()))
                elif name == 'toupper':
                    e.ret(ord(ch.upper()))
                elif name == 'isspace':
                    e.ret(int(ch.isspace()))
                elif name == 'isalnum':
                    e.ret(int(ch.isalnum()))
                elif name == 'islower':
                    e.ret(int(ch.islower()))
                elif name == 'isdigit':
                    e.ret(int(ch.isdigit()))
                else:
                    e.ret(int(ch.isalpha()))
            return ctype
        if name == 'sscanf':
            def sscf(e):
                import re as _re
                inp = e.cbytes(e.arg(0)).decode('latin1')
                fmt = e.cbytes(e.arg(1)).decode('latin1')
                # 将常见转换符转换为命名/顺序捕获组正则
                groups = []
                out_pat = []
                i = 0
                arg_i = 0
                while i < len(fmt):
                    if fmt[i] != '%':
                        if fmt[i].isspace():
                            out_pat.append(r'\s+')
                        else:
                            out_pat.append(_re.escape(fmt[i]))
                        i += 1
                        continue
                    j = i + 1
                    suppress = False
                    if j < len(fmt) and fmt[j] == '*':
                        suppress = True
                        j += 1
                    while j < len(fmt) and fmt[j].isdigit():
                        j += 1
                    while j < len(fmt) and fmt[j] in 'hljztL':
                        j += 1
                    if j >= len(fmt):
                        break
                    c = fmt[j]
                    if c == 'x':
                        g = r'([0-9a-fA-F]+)' if not suppress else r'(?:[0-9a-fA-F]+)'
                        if not suppress:
                            groups.append(('x', arg_i)); arg_i += 1
                        out_pat.append(g)
                    elif c in 'dui':
                        g = r'([+-]?\d+)' if not suppress else r'(?:[+-]?\d+)'
                        if not suppress:
                            groups.append(('d', arg_i)); arg_i += 1
                        out_pat.append(g)
                    elif c == 's':
                        g = r'(\S+)' if not suppress else r'(?:\S+)'
                        if not suppress:
                            groups.append(('s', arg_i)); arg_i += 1
                        out_pat.append(g)
                    elif c == 'n':
                        if not suppress:
                            groups.append(('n', arg_i)); arg_i += 1
                        out_pat.append(r'')
                    else:
                        out_pat.append(_re.escape('%' + c))
                    i = j + 1
                m = _re.match(''.join(out_pat), inp)
                if not m:
                    e.ret(-1 if inp == '' else 0)
                    return
                # 简化按顺序遍历分组：groups 记录 (type, param_idx)，capture 顺序与非 'n' 分组一致
                matched = 0
                caps = m.groups()
                # 需要映射每个捕获组对应参数位置：构造时 groups 记录了 (type, param_idx) 且 capture group 顺序与 groups 中 type!=n 的顺序一致
                cap_iter = iter(caps)
                ptr_base = 2
                consumed_ptrs = 0
                pos = 0
                for kind, pidx in groups:
                    # 参数寄存器从 x2 起算
                    target_ptr = e.arg(2 + pidx) if pidx < 6 else e.r64(e.uc.reg_read(UC_ARM64_REG_SP) + (2 + pidx - 8) * 8)
                    if kind == 'n':
                        if target_ptr:
                            e.w64(target_ptr, m.start())
                        continue
                    gval = next(cap_iter)
                    if not target_ptr:
                        continue
                    if kind == 'x':
                        e.w32(target_ptr, int(gval, 16) & 0xFFFFFFFF)
                    elif kind == 'd':
                        e.w32(target_ptr, int(gval) & 0xFFFFFFFF)
                    else:
                        b = gval.encode('latin1') + b'\x00'
                        e.uc.mem_write(target_ptr, b)
                    matched += 1
                e.ret(matched)
            return sscf
        if name in ('atoi', 'atol'):
            def atoi(e):
                s = e.cstr(e.arg(0)).strip()
                import re as _re
                m = _re.match(r'^[+-]?\d+', s)
                v = int(m.group()) if m else 0
                e.ret(v if v >= 0 else v & 0xFFFFFFFFFFFFFFFF)
            return atoi
        if name in ('strtol', 'strtoll', 'strtoul', 'strtoull'):
            def strto(e):
                s = e.cstr(e.arg(0)).strip()
                base = e.arg(2) or 10
                import re as _re
                m = _re.match(r'^[+-]?[0-9a-zA-Z]+', s)
                v = 0
                if m:
                    try:
                        v = int(m.group(), base)
                    except Exception:
                        v = 0
                e.ret(v)
            return strto
        if name in ('snprintf', '__snprintf_chk', 'vsnprintf', '__vsnprintf_chk'):
            def snp(e):
                dst = e.arg(0)
                n = e.arg(1)
                if 'chk' in name:
                    fmt_ptr = e.arg(4)
                else:
                    fmt_ptr = e.arg(2)
                if name.startswith('v'):
                    va = e.arg(5) if 'chk' in name else e.arg(3)
                    # vsnprintf(s, n, fmt, va) -> va 在 x3；__vsnprintf_chk(s, n, flag, slen, fmt, va) -> x5
                    va = e.arg(5) if 'chk' in name else e.arg(3)
                    out = e.format_cstr(None, 0, va_ptr=va, fmt_override=e.cstr(fmt_ptr))
                else:
                    out = e.format_cstr(fmt_ptr, 5 if 'chk' in name else 3)
                if n and dst:
                    data = out[:max(0, n - 1)] + b'\x00'
                    e.uc.mem_write(dst, data)
                e.ret(len(out))
            return snp
        if name in ('sprintf', '__sprintf_chk', 'vsprintf', '__vsprintf_chk'):
            def spf(e):
                dst = e.arg(0)
                if 'chk' in name:
                    fmt_ptr, arg_base, va_ptr = e.arg(3), 4, e.arg(4)
                else:
                    fmt_ptr, arg_base, va_ptr = e.arg(1), 2, (e.arg(2) if name.startswith('v') else None)
                out = e.format_cstr(fmt_ptr, arg_base, va_ptr=va_ptr) or b''
                e.uc.mem_write(dst, out + b'\x00')
                e.ret(len(out))
            return spf
        if name == '__stack_chk_fail':
            def scf(e):
                lr = e.uc.reg_read(UC_ARM64_REG_X30)
                print(f'[stack_chk_fail] lr={hex(lr)}')
                raise EmuExit('__stack_chk_fail')
            return scf
        if name == '__errno':
            return lambda e: e.ret(e.errno_ptr)
        if name == '__cxa_atexit':
            return lambda e: e.ret(0)
        if name == '__cxa_finalize':
            return lambda e: e.ret(0)
        if name == '__cxa_guard_acquire':
            def ga(e):
                g = e.arg(0)
                v = e.r8(g)
                if v == 0:
                    e.w8(g, 1)
                    e.ret(1)
                else:
                    e.ret(0)
            return ga
        if name == '__cxa_guard_release':
            def gr(e):
                e.w8(e.arg(0), 1)
                e.ret(0)
            return gr
        if name in ('__cxa_guard_abort', '__cxa_atexit'):
            return lambda e: e.ret(0)
        if name == '__cxa_allocate_exception':
            return lambda e: e.ret(e.map_heap(max(e.arg(0), 16), 16))
        if name in ('__cxa_throw', '_ZSt9terminatev', 'abort', 'exit', '_exit', '__cxa_begin_catch', '__cxa_end_catch'):
            def die(e):
                raise EmuExit(f'{name} called (arg0={hex(e.arg(0))})')
            return die
        if name in ('__gxx_personality_v0', '__dynamic_cast'):
            return lambda e: e.ret(0)
        if name == '_ZSt18uncaught_exceptionv':
            return lambda e: e.ret(0)
        if name.startswith('pthread_mutex') or name.startswith('pthread_cond'):
            return lambda e: e.ret(0)
        if name == 'pthread_once':
            def ponce(e):
                ctrl, fn = e.arg(0), e.arg(1)
                if e.r32(ctrl) == 0:
                    e.w32(ctrl, 1)
                    if e.in_emu:
                        e.deferred.append((fn, ()))
                    else:
                        e.call_function(fn, ())
                e.ret(0)
            return ponce
        if name == 'pthread_create':
            # 跳过新线程（多为反调试/守护线程），只记录入口
            fn = e_fn = None
            def pc(e):
                fnaddr = e.arg(2)
                e.log_lines.append(f'[pthread_create skipped fn={hex(fnaddr)}]')
                e.ret(0)
            return pc
        if name == 'pthread_self':
            return lambda e: e.ret(0x12340000)
        if name == 'pthread_key_create':
            def pk(e):
                k = e.next_tls_key
                e.next_tls_key += 1
                e.w32(e.arg(0), k)
                e.ret(0)
            return pk
        if name == 'pthread_setspecific':
            def ps(e):
                e.tls[(e.arg(0))] = e.arg(1)
                e.ret(0)
            return ps
        if name == 'pthread_getspecific':
            return lambda e: e.ret(e.tls.get(e.arg(0), 0))
        if name in ('__android_log_print', '__android_log_write'):
            def logp(e):
                # __android_log_print(prio, tag, fmt, ...)
                if name == '__android_log_print':
                    tag, fmt, base_i = e.cstr(e.arg(1)), e.cstr(e.arg(2)), 3
                    msg = e.format_cstr(e.arg(2), base_i) or b''
                    line = f'LOG[{tag}] {msg.decode("utf-8","replace")}'
                else:
                    line = f'LOG[{e.cstr(e.arg(1))}] {e.cstr(e.arg(2))}'
                e.log_lines.append(line)
                if e.verbose:
                    print(line)
                e.ret(0)
            return logp
        if name == '__system_property_get':
            def spg(e):
                key = e.cstr(e.arg(0))
                props = {'ro.build.version.sdk': '30', 'ro.product.model': 'MI 9', 'ro.build.version.release': '11'}
                extra = getattr(e, 'sys_props', None)
                if extra:
                    props.update(extra)
                val = props.get(key, '')
                if e.arg(1):
                    e.uc.mem_write(e.arg(1), val.encode() + b'\x00')
                e.ret(len(val))
            return spg
        if name == 'clock_gettime':
            def cgt(e):
                e.w64(e.arg(1), 1767000000)
                e.w64(e.arg(1) + 8, 0)
                e.ret(0)
            return cgt
        if name == 'gettimeofday':
            def gtod(e):
                if e.arg(0):
                    e.w64(e.arg(0), 1767000000)
                    e.w64(e.arg(0) + 8, 0)
                e.ret(0)
            return gtod
        if name == 'time':
            return lambda e: e.ret(1767000000)
        if name in ('sleep', 'usleep', 'nanosleep'):
            return lambda e: e.ret(0)
        if name == 'getpagesize':
            return lambda e: e.ret(4096)
        if name in ('getuid', 'geteuid', 'getgid', 'getegid'):
            return lambda e: e.ret(10250)
        if name in ('getpid', 'getppid', 'gettid'):
            return lambda e: e.ret(12345)
        if name in ('open', 'openat'):
            def op(e):
                p = e.cstr(e.arg(1 if name == 'openat' else 0))
                fd = e.sys_open(p)
                e.log_lines.append(f'[open{ "at" if name=="openat" else "" }] {p} -> fd={fd if fd>=0 else -2}')
                e.ret(fd if fd >= 0 else (0xFFFFFFFFFFFFFFFF - 1))
            return op
        if name == 'close':
            def cls_(e):
                e.fd_files.pop(e.arg(0), None)
                e.ret(0)
            return cls_
        if name == 'read':
            return lambda e: e.ret(e.sys_read(e.arg(0), e.arg(1), e.arg(2)))
        if name == 'write':
            return lambda e: e.ret(e.arg(2))
        if name in ('lseek', 'lseek64'):
            def lsk(e):
                fd, off, wh = e.arg(0), e.arg(1), e.arg(2)
                if off & (1 << 63):
                    off -= (1 << 64)
                if fd in e.fd_files:
                    path, pos = e.fd_files[fd]
                    d = e._vfile_data(path) or b''
                    if wh == 0:
                        pos = off
                    elif wh == 1:
                        pos += off
                    else:
                        pos = len(d) + off
                    pos = max(0, pos)
                    e.fd_files[fd][1] = pos
                    e.ret(pos)
                else:
                    e.ret(0)
            return lsk
        if name == 'fstat':
            def fst(e):
                sz = e._vfile_size_by_fd(e.arg(0))
                if sz is not None:
                    e._stat_into(e.arg(1), sz)
                    e.ret(0)
                else:
                    e.ret(-1)
            return fst
        if name in ('stat', 'lstat'):
            def stt(e):
                p = e.cstr(e.arg(0))
                sz = e._vfile_size(p)
                if sz is not None:
                    e._stat_into(e.arg(1), sz)
                    e.ret(0)
                else:
                    e.ret(-1)
            return stt
        if name == 'access':
            def acc(e):
                p = e.cstr(e.arg(0))
                e.ret(0 if e._vfile_exists(p) else -1)
            return acc
        if name == 'readlink':
            def rln(e):
                p = e.cstr(e.arg(0))
                link = getattr(e, 'vlinks', {}).get(p)
                if link:
                    b = link.encode()
                    n = min(len(b), e.arg(2))
                    e.uc.mem_write(e.arg(1), b[:n])
                    e.ret(n)
                else:
                    e.ret(-1)
            return rln
        if name == 'fopen':
            def fop(e):
                p = e.cstr(e.arg(0))
                d = e._vfile_data(p)
                if d is None:
                    e.log_lines.append(f'[fopen MISS] {p}')
                    e.ret(0)
                    return
                fp = e.next_stdio
                e.next_stdio += 0x40
                e.stdio[fp] = {'path': p, 'data': d, 'pos': 0}
                e.log_lines.append(f'[fopen OK] {p} len={len(d)}')
                e.ret(fp)
            return fop
        if name in ('fdopen', 'popen'):
            return lambda e: e.ret(0)
        if name in ('fclose', 'pclose'):
            def fcl(e):
                e.stdio.pop(e.arg(0), None)
                e.ret(0)
            return fcl
        if name in ('fseek', 'fseeko'):
            def fsk(e):
                fp, off, wh = e.arg(0), e.arg(1), e.arg(2)
                if off & (1 << 63):
                    off -= (1 << 64)
                s = e.stdio.get(fp)
                if not s:
                    e.ret(-1)
                    return
                if wh == 0:
                    s['pos'] = off
                elif wh == 1:
                    s['pos'] += off
                else:
                    s['pos'] = len(s['data']) + off
                s['pos'] = max(0, min(len(s['data']), s['pos']))
                e.ret(0)
            return fsk
        if name in ('ftell', 'ftello'):
            def ftl(e):
                s = e.stdio.get(e.arg(0))
                e.ret(s['pos'] if s else -1)
            return ftl
        if name == 'feof':
            def feof_(e):
                s = e.stdio.get(e.arg(0))
                e.ret(int(bool(s and s['pos'] >= len(s['data']))))
            return feof_
        if name == 'fflush':
            return lambda e: e.ret(0)
        if name == 'fread':
            def frd(e):
                ptr, sz, nmemb, fp = e.arg(0), e.arg(1), e.arg(2), e.arg(3)
                s = e.stdio.get(fp)
                total = sz * nmemb
                if not s or total == 0:
                    e.ret(0)
                    return
                chunk = s['data'][s['pos']:s['pos'] + total]
                s['pos'] += len(chunk)
                if chunk:
                    e.uc.mem_write(ptr, chunk)
                e.ret((len(chunk) // sz) if sz else 0)
            return frd
        if name == 'fgets':
            def fgt(e):
                buf, n, fp = e.arg(0), e.arg(1), e.arg(2)
                s = e.stdio.get(fp)
                if not s or n <= 1 or s['pos'] >= len(s['data']):
                    e.ret(0)
                    return
                end = s['data'].find(b'\n', s['pos'], s['pos'] + n - 1)
                end = (end + 1) if end != -1 else min(len(s['data']), s['pos'] + n - 1)
                chunk = s['data'][s['pos']:end]
                s['pos'] = end
                e.uc.mem_write(buf, chunk + b'\x00')
                e.ret(buf)
            return fgt
        if name == 'fwrite':
            return lambda e: e.ret(e.arg(1) * e.arg(2))
        if name == 'printf':
            def prt(e):
                out = e.format_cstr(e.arg(0), 1)
                e.log_lines.append('PRINTF: ' + out.decode('utf-8', 'replace'))
                if e.verbose:
                    print(out.decode('utf-8', 'replace'), end='')
                e.ret(len(out))
            return prt
        if name in ('fork', 'kill', 'prctl', 'ptrace', 'sysconf'):
            return lambda e: e.ret(0)
        if name == 'dlopen':
            def dlo(e):
                p = e.cstr(e.arg(0))
                if not hasattr(e, 'dlopen_log'):
                    e.dlopen_log = []
                e.dlopen_log.append(p)
                for nm, info in e.libs.items():
                    if nm in p:
                        e.ret(info['handle'])
                        return
                # 返回伪句柄（dlsym 在 self.exports 全局找）
                e.ret(0xDEAD0001)
            return dlo
        if name == 'dlsym':
            def dls(e):
                s = e.cstr(e.arg(1))
                if not hasattr(e, 'dlsym_log'):
                    e.dlsym_log = []
                e.dlsym_log.append(s)
                addr = e.exports.get(s)
                if addr is None:
                    addr = e.get_or_create_named_stub(s)
                e.ret(addr)
            return dls
        if name in ('dlclose', 'dlerror', 'dladdr'):
            return lambda e: e.ret(0)
        if name == 'dl_iterate_phdr':
            def dlit(e):
                cb, data = e.arg(0), e.arg(1)
                for nm, info in e.libs.items():
                    base = info['base']
                    phdr_addr = base
                    try:
                        with open(info['path'], 'rb') as f:
                            ef = ELFFile(f)
                            # 从内存里读 program headers（PT_LOAD 第一个段已映射 ELF 头）
                            hdr = e.read_bytes(base, 64)
                            e_phoff = struct.unpack_from('<Q', hdr, 32)[0]
                            e_phentsize = struct.unpack_from('<H', hdr, 54)[0]
                            e_phnum = struct.unpack_from('<H', hdr, 56)[0]
                            phdr_addr = base + e_phoff
                            # dl_phdr_info (ARM64): dlpi_addr(8), dlpi_name(8), dlpi_phdr(8), dlpi_phnum(2) + pad
                            di = e.map_heap(64, 16)
                            e.uc.mem_write(di, b'\x00' * 64)
                            e.w64(di, base)
                            e.w64(di + 8, e.write_cstr(nm if not nm.endswith('.so') or '/' in nm else info['path']))
                            e.w64(di + 16, phdr_addr)
                            e.w64(di + 24, e_phnum)
                            r = e.call_function(cb, (di, 56, data), max_insn=2_000_000)
                            if r:
                                e.ret(r)
                                return
                    except Exception:
                        continue
                e.ret(0)
            return dlit
        if name == 'mmap':
            return lambda e: e.ret(e.map_heap(max(e.arg(1), 0x1000), 0x1000))
        if name in ('munmap', 'mprotect'):
            return lambda e: e.ret(0)
        if name in ('qsort', 'bsearch', 'setjmp'):
            return lambda e: e.ret(0)
        if name == 'longjmp':
            def ljmp(e):
                raise EmuExit('longjmp called')
            return ljmp
        if name == 'regcomp':
            def rcmp(e):
                import re as _re
                preg, pat, cflags = e.arg(0), e.cstr(e.arg(1)), e.arg(2)
                # POSIX ERE -> Python re 基础转换（REG_EXTENDED=1, REG_ICASE=2, REG_NOSUB=8, REG_NEWLINE=4）
                fl = _re.IGNORECASE if (cflags & 2) else 0
                try:
                    rx = _re.compile(pat, fl)
                    e.regex_table[preg] = (rx, cflags)
                    e.ret(0)
                except Exception:
                    e.ret(8)  # REG_BADPAT
            return rcmp
        if name == 'regexec':
            def rexec(e):
                import re as _re
                preg, sptr, nmatch, pmatch, eflags = e.arg(0), e.cstr(e.arg(1)), e.arg(2), e.arg(3), e.arg(4)
                ent = e.regex_table.get(preg)
                if not ent:
                    return e.ret(2)  # REG_NOMATCH-ish error
                rx, cflags = ent
                m = rx.search(sptr)
                if not m:
                    return e.ret(1)  # REG_NOMATCH = 1
                if pmatch and nmatch and not (cflags & 8):
                    # bionic regoff_t 为 int（4字节）或 8 字节？bionic regex.h: typedef int regoff_t (旧) / ssize_t?
                    # Android bionic regex.h 使用 ssize_t regoff_t -> 8 字节（arm64 LP64）
                    for i in range(min(nmatch, 16)):
                        if i <= m.lastindex if m.lastindex else False:
                            pass
                    cnt = min(nmatch, (m.lastindex or 0) + 1)
                    for i in range(cnt):
                        s, en = m.span(i)
                        off = pmatch + i * 16
                        e.uc.mem_write(off, struct.pack('<qq', s, en))
                    for i in range(cnt, nmatch):
                        e.uc.mem_write(pmatch + i * 16, struct.pack('<qq', -1, -1))
                e.ret(0)
            return rexec
        if name == 'regfree':
            def rfree(e):
                e.regex_table.pop(e.arg(0), None)
                e.ret(0)
            return rfree
        if name in ('sin', 'atan', 'exp', 'log', 'log10', 'sqrt'):
            f = {'sin': math.sin, 'atan': math.atan, 'exp': math.exp, 'log': math.log, 'log10': math.log10, 'sqrt': math.sqrt}[name]
            def mfun(e, f=f):
                try:
                    v = f(e.get_d(0))
                except Exception:
                    v = 0.0
                e.ret_double(v)
            return mfun
        if name in ('cos',):
            return lambda e: e.ret_double(math.cos(e.get_d(0)))
        if name == 'atan2':
            return lambda e: e.ret_double(math.atan2(e.get_d(0), e.get_d(1)))
        if name in ('pow',):
            def pw(e):
                try:
                    v = math.pow(e.get_d(0), e.get_d(1))
                except Exception:
                    v = 0.0
                e.ret_double(v)
            return pw
        if name in ('fmod', 'ldexp'):
            def fm(e):
                try:
                    if name == 'fmod':
                        v = math.fmod(e.get_d(0), e.get_d(1))
                    else:
                        w0 = e.arg(0) & 0xffffffff
                        exp_i = w0 - 0x100000000 if w0 >= 0x80000000 else w0
                        v = math.ldexp(e.get_d(0), exp_i)
                except Exception:
                    v = 0.0
                e.ret_double(v)
            return fm
        if name in ('sinf', 'cosf', 'expf', 'logf', 'log10f', 'sqrtf', 'powf', 'fmodf'):
            def mf(e, name=name):
                a = e.get_f(0)
                try:
                    if name == 'sinf':
                        v = math.sin(a)
                    elif name == 'cosf':
                        v = math.cos(a)
                    elif name == 'expf':
                        v = math.exp(a)
                    elif name == 'logf':
                        v = math.log(a)
                    elif name == 'log10f':
                        v = math.log10(a)
                    elif name == 'sqrtf':
                        v = math.sqrt(a)
                    elif name == 'powf':
                        v = math.pow(a, e.get_f(1))
                    else:
                        v = math.fmod(a, e.get_f(1))
                except Exception:
                    v = 0.0
                e.ret_float(v)
            return mf
        if name in ('uncompress', 'inflate', 'inflateEnd', 'inflateInit_', 'inflateInit2_', 'inflateReset', 'inflateReset2'):
            if name == 'uncompress':
                def unc(e):
                    dest, dlenp, src, slen = e.arg(0), e.arg(1), e.arg(2), e.arg(3)
                    try:
                        out = zlib.decompress(e.read_bytes(src, slen))
                        e.uc.mem_write(dest, out)
                        e.w64(dlenp, len(out))
                        e.ret(0)
                    except Exception:
                        e.ret(-1)
                return unc
            if name in ('inflateInit_', 'inflateInit2_', 'inflateReset', 'inflateReset2'):
                def iinit(e):
                    strm = e.arg(0)
                    if name in ('inflateInit2_', 'inflateReset2'):
                        wbits = e.arg(1)
                    else:
                        wbits = 15
                    # windowBits: 8..15 zlib, -8..-15 raw, 16+8..16+15 gzip only, 32+8..32+15 auto
                    wb = wbits
                    if wb >= 32:
                        wb = wb - 16  # python 47 = 32+15 -> python 自动识别需 47？其实 python zlib.decompressobj(47) 支持 auto
                        wb = wbits  # python zlib 原生支持 32+15 自动检测 gzip/zlib
                    try:
                        d = zlib.decompressobj(wb)
                        e.zlib_streams[strm] = {'d': d, 'pending': b'', 'wbits': wb}
                        e.w64(strm + 56, e.calloc(128))  # 模拟非空 opaque state 结构
                        e.ret(0)  # Z_OK
                    except Exception:
                        e.ret(-2)  # Z_STREAM_ERROR
                return iinit
            if name == 'inflateEnd':
                def iend(e):
                    e.zlib_streams.pop(e.arg(0), None)
                    e.ret(0)
                return iend
            if name == 'inflate':
                def inf(e):
                    strm, flush = e.arg(0), e.arg(1)
                    st = e.zlib_streams.get(strm)
                    if st is None:
                        return e.ret(-2)
                    d = st['d']
                    next_in = e.r64(strm)
                    avail_in = e.r32(strm + 8)
                    next_out = e.r64(strm + 24)
                    avail_out = e.r32(strm + 32)
                    in_bytes = e.read_bytes(next_in, avail_in) if avail_in else b''
                    combined = st['pending'] + in_bytes
                    prev_pend_len = len(st['pending'])
                    try:
                        out = d.decompress(combined, avail_out) if avail_out > 0 else b''
                    except Exception:
                        e.ret(-3)  # Z_DATA_ERROR
                        return
                    if avail_out == 0:
                        # 输出缓冲为 0，不能消费输入
                        st['pending'] = combined
                        e.ret(-5)  # Z_BUF_ERROR
                        return
                    unconsumed = d.unconsumed_tail
                    consumed_total = len(combined) - len(unconsumed)
                    consumed_caller = max(0, consumed_total - prev_pend_len)
                    st['pending'] = bytes(unconsumed)
                    n_out = len(out)
                    if n_out:
                        e.uc.mem_write(next_out, out)
                    e.uc.mem_write(strm, struct.pack('<Q', next_in + consumed_caller))
                    e.w32(strm + 8, avail_in - consumed_caller)
                    e.uc.mem_write(strm + 16, struct.pack('<Q', (e.r64(strm + 16) or 0) + consumed_caller))
                    e.uc.mem_write(strm + 24, struct.pack('<Q', next_out + n_out))
                    e.w32(strm + 32, avail_out - n_out)
                    e.uc.mem_write(strm + 40, struct.pack('<Q', (e.r64(strm + 40) or 0) + n_out))
                    if d.eof:
                        e.ret(1)  # Z_STREAM_END
                    elif n_out == 0 and consumed_caller == 0:
                        e.ret(-5)  # Z_BUF_ERROR
                    else:
                        e.ret(0)  # Z_OK
                return inf
            return lambda e: e.ret(0)
        if name.startswith('AAsset'):
            import zipfile

            def get_zip(e):
                if e.zip_cache is None:
                    zp = getattr(e, 'apk_path', None)
                    if not os.path.exists(zp):
                        # fallback relative to script
                        import ks_paths
                        cand = ks_paths.mini_apk_path()
                        if os.path.exists(cand):
                            zp = cand
                    e.zip_cache = zipfile.ZipFile(zp)
                    e.zip_names = e.zip_cache.namelist()
                return e.zip_cache

            def alloc_asset(e, data, label):
                h = e.next_asset_h
                e.next_asset_h += 0x100
                e.asset_table[h] = {'data': data, 'pos': 0, 'label': label}
                return h

            if name == 'AAssetManager_fromJava':
                return lambda e: e.ret(0x73000001)
            if name == 'AAssetManager_open':
                def aam_open(e):
                    fn = e.cstr(e.arg(1)).lstrip('/')
                    zf = get_zip(e)
                    cands = [fn] if fn.startswith('assets/') else ['assets/' + fn, fn]
                    for full in cands:
                        try:
                            data = zf.read(full)
                            h = alloc_asset(e, data, full)
                            e.log_lines.append(f'[AAsset] open {full} size={len(data)} mode={e.arg(2)} -> {hex(h)}')
                            return e.ret(h)
                        except KeyError:
                            continue
                    e.log_lines.append(f'[AAsset] MISS {fn}')
                    e.ret(0)
                return aam_open
            if name == 'AAsset_open':
                def a_open(e):
                    fn = e.cstr(e.arg(0)).lstrip('/')
                    # 尝试本地文件
                    if os.path.exists(fn) and os.path.isfile(fn):
                        return e.ret(alloc_asset(e, open(fn, 'rb').read(), fn))
                    return e.ret(0)
                return a_open
            if name in ('AAsset_getLength', 'AAsset_getLength64'):
                def a_len(e):
                    a = e.asset_table.get(e.arg(0))
                    e.ret(len(a['data']) if a else 0)
                return a_len
            if name in ('AAsset_getRemainingLength', 'AAsset_getRemainingLength64'):
                def a_remlen(e):
                    a = e.asset_table.get(e.arg(0))
                    e.ret((len(a['data']) - a['pos']) if a else 0)
                return a_remlen
            if name == 'AAsset_read':
                def a_read(e):
                    a = e.asset_table.get(e.arg(0))
                    buf, cnt = e.arg(1), e.arg(2)
                    if not a or cnt == 0:
                        return e.ret(0)
                    chunk = a['data'][a['pos']:a['pos'] + cnt]
                    if chunk:
                        e.uc.mem_write(buf, chunk)
                    e.log_lines.append(f"[AAsset] read {a['label']} off={a['pos']} want={cnt} got={len(chunk)}")
                    a['pos'] += len(chunk)
                    e.ret(len(chunk))
                return a_read
            if name in ('AAsset_seek', 'AAsset_seek64'):
                def a_seek(e):
                    a = e.asset_table.get(e.arg(0))
                    if not a:
                        return e.ret(-1)
                    off, wh = e.arg(1), e.arg(2)
                    if wh == 0:
                        a['pos'] = off
                    elif wh == 1:
                        a['pos'] += off
                    else:
                        a['pos'] = len(a['data']) + off
                    a['pos'] = max(0, min(len(a['data']), a['pos']))
                    e.ret(a['pos'])
                return a_seek
            if name == 'AAsset_close':
                return lambda e: e.ret(0)
            if name == 'AAssetManager_openDir':
                def aam_od(e):
                    dn = e.cstr(e.arg(1)).strip('/')
                    prefix = ('assets/' + dn + '/') if dn and not dn.startswith('assets/') else (dn + '/' if dn else 'assets/')
                    get_zip(e)
                    names = []
                    seen = set()
                    for n in e.zip_names:
                        if n.startswith(prefix) and n != prefix:
                            rem = n[len(prefix):]
                            child = rem.split('/')[0]
                            if child and child not in seen:
                                seen.add(child)
                                names.append(child)
                    names.sort()
                    h = e.next_asset_h
                    e.next_asset_h += 0x100
                    e.asset_dirs[h] = {'names': names, 'idx': 0, 'buf': e.map_heap(1024, 16)}
                    e.log_lines.append(f'[AAsset] openDir {dn} -> {len(names)} entries')
                    e.ret(h)
                return aam_od
            if name == 'AAssetDir_getNextFileName':
                def a_dir_next(e):
                    d = e.asset_dirs.get(e.arg(0))
                    if not d or d['idx'] >= len(d['names']):
                        return e.ret(0)
                    nm = d['names'][d['idx']]
                    d['idx'] += 1
                    e.uc.mem_write(d['buf'], nm.encode() + b'\x00')
                    e.ret(d['buf'])
                return a_dir_next
            if name == 'AAssetDir_close':
                return lambda e: e.ret(0)
            return lambda e: e.ret(0)
        if name == 'srand':
            def srand_(e):
                if not hasattr(e, 'rand_state'):
                    e.rand_state = 1
                e.rand_state = e.arg(0) & 0x7fffffff or 1
                e.ret(0)
            return srand_
        if name == 'rand':
            def rand_(e):
                if not hasattr(e, 'rand_state'):
                    e.rand_state = 1
                # glibc/bsd 风格确定性伪随机（仅用于非密码用途；若影响输出真机会非确定）
                e.rand_state = (1103515245 * e.rand_state + 12345) & 0x7fffffff
                e.ret((e.rand_state >> 16) & 0x7fff)
            return rand_
        if name in ('opendir', 'closedir'):
            return lambda e: e.ret(0)
        if name == 'readdir':
            return lambda e: e.ret(0)
        if name in ('strspn', 'strcspn'):
            def sspan(e):
                s = e.cbytes(e.arg(0))
                cs = e.cbytes(e.arg(1))
                i = 0
                if name == 'strspn':
                    while i < len(s) and s[i] in cs:
                        i += 1
                else:
                    while i < len(s) and s[i] not in cs:
                        i += 1
                e.ret(i)
            return sspan
        if name in ('getrandom', 'arc4random'):
            def grn(e):
                if name == 'getrandom':
                    n = e.arg(1)
                    e.uc.mem_write(e.arg(0), (e.fake_random * (n // 64 + 1))[:n])
                    e.ret(n)
                else:
                    e.ret(0x11223344)
            return grn
        if name == 'getauxval':
            return lambda e: e.ret(0)

        # 未知外部函数：返回 0，同时记录以便补充
        def unknown(e, name=name):
            if not hasattr(e, 'unknown_imports'):
                from collections import Counter
                e.unknown_imports = Counter()
            e.unknown_imports[name] += 1
            if e.verbose:
                e.log_lines.append(f'[unknown import {name} called, returning 0]')
            e.ret(0)
        return unknown

    # ---------------- C 格式化与 va_list ----------------
    def va_next_u64(self, va_ptr):
        """解析 ARM64 va_list（32 字节结构）下一个通用寄存器参数。"""
        stack = self.r64(va_ptr)
        gr_top = self.r64(va_ptr + 8)
        vr_top = self.r64(va_ptr + 16)
        gr_offs = struct.unpack('<i', self.uc.mem_read(va_ptr + 24, 4))[0]
        vr_offs = struct.unpack('<i', self.uc.mem_read(va_ptr + 28, 4))[0]
        if gr_offs < 0 and gr_offs + 8 <= 0:
            addr = gr_top + gr_offs
            self.w32(va_ptr + 24, gr_offs + 8)
            return self.r64(addr)
        # 栈参数
        self.w64(va_ptr, stack + 8)
        return self.r64(stack)

    def va_next_d(self, va_ptr):
        """从 ARM64 va_list 读取一个 double（优先 vr 区，否则栈）。"""
        vr_top = self.r64(va_ptr + 16)
        vr_offs = struct.unpack('<i', self.uc.mem_read(va_ptr + 28, 4))[0]
        if vr_offs < 0 and vr_offs + 16 <= 0:
            raw = self.r64(vr_top + vr_offs)
            self.w32(va_ptr + 28, vr_offs + 16)
            return struct.unpack('<d', raw.to_bytes(8, 'little'))[0]
        stack = self.r64(va_ptr)
        self.w64(va_ptr, stack + 16)
        raw = self.r64(stack)
        return struct.unpack('<d', raw.to_bytes(8, 'little'))[0]

    def format_from_va(self, va_ptr, max_args=32):
        return self.format_cstr(None, 0, va_ptr=va_ptr, fmt_override=None, max_args=max_args)

    def format_cstr(self, fmt_ptr, arg_base=0, va_ptr=None, fmt_override=None, max_args=128):
        if fmt_ptr is None and fmt_override is None:
            return b''
        raw_fmt = fmt_override if fmt_override is not None else self.cbytes(fmt_ptr)
        fmt = raw_fmt.decode('latin1') if isinstance(raw_fmt, (bytes, bytearray)) else str(raw_fmt)
        out = bytearray()
        gi = 0
        fi = 0  # 浮点寄存器参数索引（非 va_list 直传参数场景）

        def next_arg():
            nonlocal gi
            if va_ptr is not None:
                return self.va_next_u64(va_ptr)
            if arg_base + gi < 8:
                v = self.arg(arg_base + gi)
            else:
                sp = self.uc.reg_read(UC_ARM64_REG_SP)
                v = self.r64(sp + (arg_base + gi - 8) * 8)
            gi += 1
            return v

        i = 0
        while i < len(fmt):
            c = fmt[i]
            if c != '%':
                out.append(ord(c) & 0xFF)
                i += 1
                continue
            if i + 1 < len(fmt) and fmt[i + 1] == '%':
                out.append(ord('%'))
                i += 2
                continue
            j = i + 1
            flags = ''
            while j < len(fmt) and fmt[j] in '-+ #0':
                flags += fmt[j]
                j += 1
            width = ''
            if j < len(fmt) and fmt[j] == '*':
                width = str(next_arg())
                j += 1
            else:
                while j < len(fmt) and fmt[j].isdigit():
                    width += fmt[j]
                    j += 1
            prec = ''
            if j < len(fmt) and fmt[j] == '.':
                j += 1
                if j < len(fmt) and fmt[j] == '*':
                    prec = '.' + str(next_arg())
                    j += 1
                else:
                    ps = ''
                    while j < len(fmt) and fmt[j].isdigit():
                        ps += fmt[j]
                        j += 1
                    prec = '.' + (ps or '0')
            length = ''
            while j < len(fmt) and fmt[j] in 'hljztL':
                length += fmt[j]
                j += 1
            if j >= len(fmt):
                break
            conv = fmt[j]
            is_long = ('l' in length or length in ('j', 'z', 't'))
            pyflags = flags.replace(' ', '')  # 空格 flag 由后续处理或忽略
            pyflags = pyflags.replace('+', '') if conv in 'xXo' else pyflags
            if '#' in pyflags and conv not in 'xXo':
                pyflags = pyflags.replace('#', '')
            spec = pyflags + width + prec
            try:
                if conv in ('d', 'i'):
                    v = next_arg()
                    if is_long:
                        v &= 0xFFFFFFFFFFFFFFFF
                        if v & (1 << 63):
                            v -= (1 << 64)
                    else:
                        v &= 0xFFFFFFFF
                        if v & (1 << 31):
                            v -= (1 << 32)
                    s = format(abs(v), 'd')
                    if prec:
                        s = s.zfill(int(prec[1:]))
                    sign = '-' if v < 0 else ('+' if '+' in flags else (' ' if ' ' in flags else ''))
                    s = sign + s
                    if width and '-' not in flags:
                        w = int(width)
                        if '0' in flags and not prec:
                            s = s.zfill(w)
                        else:
                            s = s.rjust(w)
                    elif width and '-' in flags:
                        s = s.ljust(int(width))
                    out.extend(s.encode('latin1', 'replace'))
                elif conv == 'u':
                    v = next_arg() & (0xFFFFFFFFFFFFFFFF if is_long else 0xFFFFFFFF)
                    out.extend(format(v, spec + 'd' if spec else 'd').encode())
                elif conv in 'xXo':
                    v = next_arg() & (0xFFFFFFFFFFFFFFFF if is_long else 0xFFFFFFFF)
                    ty = conv if conv != 'o' else 'o'
                    pysp = spec if spec else ''
                    s = format(v, pysp + ty) if pysp else format(v, ty)
                    out.extend(s.encode('latin1', 'replace'))
                elif conv == 'c':
                    v = next_arg()
                    s = chr(v & 0xFF)
                    if width:
                        s = s.ljust(int(width)) if '-' in flags else s.rjust(int(width))
                    out.extend(s.encode('latin1', 'replace'))
                elif conv == 's':
                    v = next_arg()
                    raw = b'(null)' if v == 0 else self.cbytes(v)
                    if prec:
                        raw = raw[:int(prec[1:])]
                    s = raw.decode('latin1')
                    if width:
                        s = s.ljust(int(width)) if '-' in flags else s.rjust(int(width))
                    out.extend(s.encode('latin1', 'replace'))
                elif conv in 'fFeEgG':
                    if va_ptr is not None:
                        dv = self.va_next_d(va_ptr)
                    else:
                        dv = self.get_d(fi)
                        fi += 1
                    out.extend((('%' + flags + width + prec + conv) % dv).encode())
                elif conv == 'p':
                    v = next_arg()
                    out.extend(('0x%x' % v).encode())
                else:
                    # 未知说明符原样输出
                    out.extend(('%' + flags + width + prec + length + conv).encode('latin1', 'replace'))
            except Exception:
                pass
            i = j + 1
        return bytes(out)
