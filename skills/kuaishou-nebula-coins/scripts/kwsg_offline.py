"""纯离线 __NS_sig3（KSecurity.atlasSign）签名器。

通过 Unicorn ARM64 在本机直接执行快手 libkwsgmain.so：
  - 加载 libc++_shared.so 与 libkwsgmain.so，执行各自 .init_array 与 JNI_OnLoad；
  - 通过 Python JNIEnv / Java 对象模型响应 native 对 String/String[]/Integer/Boolean/
    Context(PackageManager/ApplicationInfo/Signature)/AssetManager/File 等回调；
  - 调用 JNICLibrary.doCommandNative(10418, Object[8]) 生成 __NS_sig3。

运行时不依赖手机、快手 APP 进程或 Frida。仅需本地文件：
  - work/sos/libkwsgmain.so
  - work/sos/libc++_shared.so
  - work/apks/nebula_base.apk
  - work/kwsg_cert.der（APK v2 签名证书 DER，可用 PackageInfo.signatures 或 minizip 提供）
"""
import base64
import os
import struct
import sys
import zipfile
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from unicorn.arm64_const import UC_ARM64_REG_LR, UC_ARM64_REG_SP, UC_ARM64_REG_X0
from uninative import UnicornEnv, EmuExit
from xgs_offline import _XgsJNI

_PKG = 'com.kuaishou.nebula'
_APPKEY = 'd7b7d042-d4f2-4012-be60-d97ff2429c17'
_JNICLS = 'com/kuaishou/android/security/internal/dispatch/JNICLibrary'
_DOCMD_SIG = '(I[Ljava/lang/Object;)Ljava/lang/Object;'


class JavaThrow(Exception):
    pass


def _norm_cls(name):
    if not name:
        return ''
    if name.startswith('['):
        # [Ljava.lang.String; -> [Ljava/lang/String;
        out = []
        in_l = False
        for ch in name:
            if ch == 'L':
                in_l = True
            elif ch == ';':
                in_l = False
            if ch == '.' and in_l:
                out.append('/')
            else:
                out.append(ch)
        return ''.join(out)
    return name.replace('.', '/')


_SUPER_MAP = {
    'com/yxcorp/gifshow/App': ['android/app/Application', 'android/content/ContextWrapper', 'android/content/Context', 'android/view/ContextThemeWrapper', 'java/lang/Object'],
    'android/app/Application': ['android/content/ContextWrapper', 'android/content/Context', 'java/lang/Object'],
    'android/content/ContextWrapper': ['android/content/Context', 'java/lang/Object'],
    'android/content/Context': ['java/lang/Object'],
    'java/lang/Integer': ['java/lang/Number', 'java/lang/Object'],
    'java/lang/Long': ['java/lang/Number', 'java/lang/Object'],
    'java/lang/Short': ['java/lang/Number', 'java/lang/Object'],
    'java/lang/Byte': ['java/lang/Number', 'java/lang/Object'],
    'java/lang/Boolean': ['java/lang/Object'],
    'java/lang/String': ['java/lang/Object', 'java/lang/CharSequence'],
    'java/lang/StringBuilder': ['java/lang/Object', 'java/lang/CharSequence'],
    'java/lang/Class': ['java/lang/Object'],
    'java/io/File': ['java/lang/Object'],
}


class _KwsgJNI(_XgsJNI):
    def __init__(self, env, build_props=None):
        super().__init__(env)
        self._build_props_override = dict(build_props or {})
        self.static_fields = {}
        self.thrown = None
        self.now_ms = 1767000000000
        self.unknown_java_calls = Counter()
        self.unimpl_jni_calls = Counter()
        self.obj_classes = {}
        self.app_ctx_h = None
        self._cert_bytes = self._load_cert()
        self._cert_sig_h = None
        self._pm_h = None
        self._app_info_h = None
        self._asset_mgr_h = None
        self._prefs = {}

        # 预填常见静态字段
        for k, v in (
            ('MODEL', 'MI 9'), ('BRAND', 'Xiaomi'), ('DEVICE', 'cepheus'),
            ('PRODUCT', 'cepheus'), ('MANUFACTURER', 'Xiaomi'), ('HARDWARE', 'qcom'),
            ('FINGERPRINT', 'Xiaomi/cepheus/cepheus:11/RKQ1.200826.002/V12.5.6.0.RFACNXM:user/release-keys'),
            ('BOARD', 'cepheus'), ('DISPLAY', 'RKQ1.200826.002'), ('ID', 'RKQ1.200826.002'),
            ('TAGS', 'release-keys'), ('TYPE', 'user'), ('HOST', 'builder'), ('USER', 'builder'),
        ):
            self.static_fields[('android/os/Build', k)] = self.make_string(v)
        self.static_fields[('android/os/Build$VERSION', 'RELEASE')] = self.make_string('11')
        self.static_fields[('android/os/Build$VERSION', 'CODENAME')] = self.make_string('REL')
        self.static_fields[('android/os/Build$VERSION', 'SDK')] = self.make_string('30')
        # 多账号独立指纹：若 profile 提供 build_props，则按该机型覆盖 android.os.Build / VERSION 静态字段；
        # 未提供时上面默认值与历史版本完全一致（主号零影响）。
        bp = self._build_props_override
        if bp:
            for k in ('MODEL', 'BRAND', 'DEVICE', 'PRODUCT', 'MANUFACTURER', 'HARDWARE',
                      'FINGERPRINT', 'BOARD', 'DISPLAY', 'ID', 'TAGS', 'TYPE', 'HOST', 'USER'):
                if k in bp and bp[k] is not None:
                    self.static_fields[('android/os/Build', k)] = self.make_string(str(bp[k]))
            if 'RELEASE' in bp and bp['RELEASE'] is not None:
                self.static_fields[('android/os/Build$VERSION', 'RELEASE')] = self.make_string(str(bp['RELEASE']))
            if 'CODENAME' in bp and bp['CODENAME'] is not None:
                self.static_fields[('android/os/Build$VERSION', 'CODENAME')] = self.make_string(str(bp['CODENAME']))
            if 'SDK' in bp and bp['SDK'] is not None:
                self.static_fields[('android/os/Build$VERSION', 'SDK')] = self.make_string(str(bp['SDK']))

    def _load_cert(self):
        p = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'kwsg_cert.der')
        if os.path.exists(p):
            return open(p, 'rb').read()
        return b''

    # ---------- 构造辅助 ----------
    def make_obj(self, cls, fields=None):
        return self.new_handle({'kind': 'object', 'cls': cls, 'fields': dict(fields or {}), 'methods_set': {}})

    def make_boxed(self, cls, val):
        return self.make_obj(cls, {'value': int(val)})

    def make_array(self, items, cls_name='[Ljava/lang/Object;'):
        return self.new_handle({'kind': 'array', 'items': list(items), 'cls_name': _norm_cls(cls_name)})

    def make_parray(self, ptype, items, cls_name=None):
        if cls_name is None:
            cls_name = '[' + ptype
        return self.new_handle({'kind': 'parray', 'ptype': ptype, 'items': list(items), 'cls_name': cls_name, 'elem_ptr': 0})

    def make_string_arr(self, strings):
        return self.make_array([self.make_string(s) for s in strings], '[Ljava/lang/String;')

    def _obj_class_name(self, h):
        o = self.objects.get(h)
        if not o:
            return 'java/lang/Object'
        k = o['kind']
        if k == 'string':
            return 'java/lang/String'
        if k == 'bytes':
            return '[B'
        if k in ('array', 'parray'):
            return o.get('cls_name', '[Ljava/lang/Object;')
        if k == 'class':
            return 'java/lang/Class'
        return o.get('cls', 'java/lang/Object')

    def is_instance_of(self, h, cls_name):
        if h == 0:
            return 1
        cls_name = _norm_cls(cls_name)
        o = self.objects.get(h)
        if o is None:
            return 0
        k = o['kind']
        if k == 'string':
            return int(cls_name in ('java/lang/String', 'java/lang/Object', 'java/lang/CharSequence'))
        if k == 'bytes':
            return int(cls_name in ('[B', 'java/lang/Object', 'java/lang/clone/Cloneable', 'java/io/Serializable') or cls_name == 'java/lang/Cloneable')
        if k == 'parray':
            return int(cls_name in (o['cls_name'], 'java/lang/Object'))
        if k == 'array':
            if cls_name == 'java/lang/Object':
                return 1
            return int(o.get('cls_name') == cls_name or cls_name in ('[Ljava/lang/Object;', '[Ljava/lang/String;') and o.get('cls_name') == '[Ljava/lang/String;')
        if k == 'class':
            return int(cls_name in ('java/lang/Class', 'java/lang/Object'))
        c = o.get('cls', 'java/lang/Object')
        if c == cls_name or cls_name == 'java/lang/Object':
            return 1
        return int(cls_name in _SUPER_MAP.get(c, []))

    def _is_assignable(self, from_cls, to_cls):
        # JNI IsAssignableFrom(env, clazz1, clazz2): 判断 clazz2 是否可赋给 clazz1（clazz1 是目标类型）
        from_cls = _norm_cls(from_cls)
        to_cls = _norm_cls(to_cls)
        if from_cls == to_cls or from_cls == 'java/lang/Object':
            return 1
        return int(from_cls in _SUPER_MAP.get(to_cls, []))

    # ---------- 原始缓冲与 parray 同步 ----------
    def _ptype_fmt(self, pt):
        return {'B': ('<b', 1), 'Z': ('<B', 1), 'C': ('<H', 2), 'S': ('<h', 2), 'I': ('<i', 4), 'J': ('<q', 8), 'F': ('<f', 4), 'D': ('<d', 8)}[pt]

    def _ensure_paray_buf(self, o):
        if o.get('elem_ptr'):
            return o['elem_ptr']
        fmt, sz = self._ptype_fmt(o['ptype'])
        items = o['items']
        buf = bytearray(fmt.join([]).encode() if False else b'')
        raw = bytearray(sz * max(len(items), 1))
        for i, v in enumerate(items):
            if o['ptype'] in ('F', 'D'):
                struct.pack_into(fmt, raw, i * sz, float(v))
            else:
                struct.pack_into(fmt, raw, i * sz, int(v))
        p = self.e.map_heap(len(raw), 8)
        self.e.uc.mem_write(p, bytes(raw))
        o['elem_ptr'] = p
        return p

    def _sync_paray_from_mem(self, o):
        if not o.get('elem_ptr'):
            return
        fmt, sz = self._ptype_fmt(o['ptype'])
        n = len(o['items'])
        raw = self.e.read_bytes(o['elem_ptr'], n * sz)
        for i in range(n):
            o['items'][i] = struct.unpack_from(fmt, raw, i * sz)[0]

    # ---------- JNI 槽覆盖 ----------
    def _make_slot(self, name):
        e_env = self.e

        if name == 'IsInstanceOf':
            return lambda e: e.ret(self.is_instance_of(e.arg(1), self.objects.get(e.arg(2), {}).get('name', '')))
        if name == 'IsAssignableFrom':
            def iaf(e):
                c1 = self.objects.get(e.arg(1), {}).get('name', '')
                c2 = self.objects.get(e.arg(2), {}).get('name', '')
                e.ret(self._is_assignable(c1, c2))
            return iaf
        if name == 'GetSuperclass':
            def gsc(e):
                cn = self.objects.get(e.arg(1), {}).get('name', '')
                sups = _SUPER_MAP.get(cn, ['java/lang/Object'])
                e.ret(self.make_class(sups[0] if sups else 'java/lang/Object'))
            return gsc
        if name == 'GetObjectClass':
            return lambda e: e.ret(self.make_class(self._obj_class_name(e.arg(1))))
        if name == 'GetObjectRefType':
            return lambda e: e.ret(2 if e.arg(1) else 0)  # JNILocalRefType=1 / JNIWeakGlobalRefType... 用 2 常见

        if name in ('Throw', 'ThrowNew'):
            def thr(e):
                oh = e.arg(1)
                o = self.objects.get(oh, {})
                cn = o.get('cls', 'java/lang/Throwable')
                msg = ''
                if name == 'ThrowNew':
                    msg = e.cstr(e.arg(2))
                else:
                    mh = o.get('fields', {}).get('message')
                    if mh in self.objects and self.objects[mh].get('kind') == 'string':
                        msg = self.objects[mh]['value']
                lr = e.uc.reg_read(UC_ARM64_REG_LR)
                self.thrown = (cn, msg, lr)
                raise JavaThrow(f'{cn}: {msg} (native lr={hex(lr)})')
            return thr
        if name == 'ExceptionOccurred':
            return lambda e: e.ret(0)
        if name == 'ExceptionCheck':
            return lambda e: e.ret(0)
        if name in ('ExceptionDescribe', 'ExceptionClear'):
            return lambda e: e.ret(0)
        if name == 'FatalError':
            return lambda e: (_ for _ in ()).throw(JavaThrow('JNI FatalError: ' + e.cstr(e.arg(1))))

        if name in ('NewObject', 'NewObjectA', 'NewObjectV', 'AllocObject'):
            def new_obj(e):
                cls_h = e.arg(1)
                cn = self.objects.get(cls_h, {}).get('name', '?')
                mid = e.arg(2) if name != 'AllocObject' else 0
                ctor_sig = self.java_methods.get(mid, ('', '', ''))[2] if mid else ''
                if name == 'AllocObject':
                    args = []
                else:
                    args = self.varargs_from(3, va_ptr=e.arg(3) if name == 'NewObjectV' else 0,
                                             arr_ptr=e.arg(3) if name == 'NewObjectA' else 0, sig=ctor_sig)
                    clean = []
                    for a in args:
                        clean.append(a[1] if isinstance(a, tuple) else a)
                    args = clean
                if cn == 'java/lang/String':
                    if args:
                        if isinstance(args[0], int) and args[0] in self.objects and self.objects[args[0]].get('kind') == 'string':
                            h = self.make_string(self.objects[args[0]]['value'])
                            e.ret(h)
                            return
                        # byte[] -> String
                        b0 = self.get_bytes_of(args[0]) if args else b''
                        e.ret(self.make_string(b0.decode('utf-8', 'replace')))
                        return
                    e.ret(self.make_string(''))
                    return
                fields = {}
                if cn in ('java/lang/Integer', 'java/lang/Long', 'java/lang/Short', 'java/lang/Byte', 'java/lang/Boolean') and args:
                    fields['value'] = int(args[0])
                elif cn in ('java/lang/StringBuilder', 'java/lang/StringBuffer'):
                    s0 = ''
                    if args and isinstance(args[0], int) and args[0] in self.objects and self.objects[args[0]].get('kind') == 'string':
                        s0 = self.objects[args[0]]['value']
                    fields['sb'] = s0
                elif 'fields' in fields:
                    pass
                elif args:
                    fields['init_args'] = args
                h = self.make_obj(cn, fields)
                e.ret(h)
            return new_obj

        if name == 'NewObjectArray':
            def noa(e):
                n = e.arg(1)
                ec_cls = self.objects.get(e.arg(2), {}).get('name', 'java/lang/Object')
                init = e.arg(3)
                ecn = _norm_cls(ec_cls)
                arr_cls = ecn if ecn.startswith('[') else '[L' + ecn + ';'
                e.ret(self.make_array([init] * max(n, 0), arr_cls))
            return noa

        if name == 'NewString':
            def ns(e):
                p, n = e.arg(1), e.arg(2)
                raw = e.read_bytes(p, n * 2)
                e.ret(self.make_string(raw.decode('utf-16-le', 'replace')))
            return ns
        if name == 'GetStringRegion':
            def gsr(e):
                s = self.objects.get(e.arg(1), {}).get('value', '')
                st, ln, buf = e.arg(2), e.arg(3), e.arg(4)
                raw = s[st:st + ln].encode('utf-16-le')
                e.uc.mem_write(buf, raw)
                e.ret(0)
            return gsr
        if name == 'GetStringUTFRegion':
            def gsur(e):
                s = self.objects.get(e.arg(1), {}).get('value', '')
                st, ln, buf = e.arg(2), e.arg(3), e.arg(4)
                raw = s[st:st + ln].encode('utf-8')
                e.uc.mem_write(buf, raw)
                e.ret(0)
            return gsur
        if name in ('GetStringCritical',):
            def gscrit(e):
                o = self.objects.get(e.arg(1))
                if not o or o.get('kind') != 'string':
                    e.ret(0)
                    return
                if not o.get('utf16_ptr'):
                    b = o['value'].encode('utf-16-le') + b'\x00\x00'
                    p = e.map_heap(len(b), 4)
                    e.uc.mem_write(p, b)
                    o['utf16_ptr'] = p
                e.ret(o['utf16_ptr'])
            return gscrit
        if name == 'ReleaseStringCritical':
            return lambda e: e.ret(0)

        # 静态字段
        if name.startswith('GetStatic') and name.endswith('Field'):
            kind = name[len('GetStatic'):-len('Field')]
            def gsfield(e, kind=kind):
                cname = self.objects.get(e.arg(1), {}).get('name', '?')
                finfo = self.java_fields.get(e.arg(2), (cname, '?', ''))
                fname = finfo[1]
                if (cname, fname) == ('java/lang/Boolean', 'FALSE'):
                    e.ret(self.make_boxed('java/lang/Boolean', 0) if kind == 'Object' else 0)
                    return
                if (cname, fname) == ('java/lang/Boolean', 'TRUE'):
                    e.ret(self.make_boxed('java/lang/Boolean', 1) if kind == 'Object' else 1)
                    return
                v = self.static_fields.get((cname, fname))
                if v is None:
                    v = getattr(self, 'static_field_defaults', {}).get(cname, {}).get(fname, 0)
                e.ret(int(v) if isinstance(v, int) else 0)
            return gsfield
        if name.startswith('SetStatic') and name.endswith('Field'):
            def ssfield(e):
                cname = self.objects.get(e.arg(1), {}).get('name', '?')
                fname = self.java_fields.get(e.arg(2), (cname, '?', ''))[1]
                self.static_fields[(cname, fname)] = e.arg(3)
                e.ret(0)
            return ssfield

        # 原始数组（除 byte[] 外）
        if name in ('NewBooleanArray', 'NewCharArray', 'NewShortArray', 'NewIntArray', 'NewLongArray', 'NewFloatArray', 'NewDoubleArray'):
            pt = {'NewBooleanArray': 'Z', 'NewCharArray': 'C', 'NewShortArray': 'S', 'NewIntArray': 'I',
                  'NewLongArray': 'J', 'NewFloatArray': 'F', 'NewDoubleArray': 'D'}[name]
            return lambda e: e.ret(self.make_parray(pt, [0] * e.arg(1)))
        if name in ('GetPrimitiveArrayCritical', 'ReleasePrimitiveArrayCritical'):
            def gpac(e):
                o = self.objects.get(e.arg(1))
                if o and o.get('kind') == 'parray':
                    e.ret(self._ensure_paray_buf(o))
                elif o and 'value' in o:
                    p = e.map_heap(max(len(o['value']), 1), 8)
                    e.uc.mem_write(p, bytes(o['value']))
                    o['elem_ptr'] = p
                    e.ret(p)
                else:
                    e.ret(0)
            return gpac

        for pt_name, pt in (('Boolean', 'Z'), ('Char', 'C'), ('Short', 'S'), ('Int', 'I'),
                            ('Long', 'J'), ('Float', 'F'), ('Double', 'D')):
            if name == 'Get' + pt_name + 'ArrayElements':
                def gpa(e):
                    o = self.objects.get(e.arg(1))
                    if o and o.get('kind') == 'parray':
                        e.ret(self._ensure_paray_buf(o))
                    else:
                        e.ret(0)
                return gpa
            if name == 'Release' + pt_name + 'ArrayElements':
                def rpa(e):
                    arr, p, mode = e.arg(1), e.arg(2), e.arg(3)
                    o = self.objects.get(arr)
                    if o and o.get('kind') == 'parray' and p and mode != 2:
                        self._sync_paray_from_mem(o)
                    e.ret(0)
                return rpa
            if name == 'Get' + pt_name + 'ArrayRegion':
                def gpar(e, pt=pt):
                    arr, st, ln, buf = e.arg(1), e.arg(2), e.arg(3), e.arg(4)
                    o = self.objects.get(arr)
                    if o and o.get('kind') == 'parray':
                        if o.get('elem_ptr'):
                            self._sync_paray_from_mem(o)
                        fmt, sz = self._ptype_fmt(pt)
                        out = bytearray()
                        for v in o['items'][st:st + ln]:
                            out.extend(struct.pack(fmt, float(v) if pt in ('F', 'D') else int(v)))
                        e.uc.mem_write(buf, bytes(out))
                    e.ret(0)
                return gpar
            if name == 'Set' + pt_name + 'ArrayRegion':
                def spar(e, pt=pt):
                    arr, st, ln, buf = e.arg(1), e.arg(2), e.arg(3), e.arg(4)
                    o = self.objects.get(arr)
                    if o and o.get('kind') == 'parray':
                        fmt, sz = self._ptype_fmt(pt)
                        for i in range(ln):
                            v = struct.unpack_from(fmt, e.read_bytes(buf + i * sz, sz), 0)[0]
                            if st + i < len(o['items']):
                                o['items'][st + i] = v
                        if o.get('elem_ptr'):
                            fmt_b, sz_b = self._ptype_fmt(pt)
                            for i in range(st, st + ln):
                                e.uc.mem_write(o['elem_ptr'] + i * sz_b, struct.pack(fmt_b, float(o['items'][i]) if pt in ('F', 'D') else int(o['items'][i])))
                    e.ret(0)
                return spar

        if name == 'NewDirectByteBuffer':
            def ndbb(e):
                addr, cap = e.arg(1), e.arg(2)
                e.ret(self.new_handle({'kind': 'directbuf', 'addr': addr, 'cap': cap, 'cls': 'java/nio/ByteBuffer', 'fields': {}}))
            return ndbb
        if name == 'GetDirectBufferAddress':
            def gdba(e):
                o = self.objects.get(e.arg(1), {})
                e.ret(o.get('addr', 0))
            return gdba
        if name == 'GetDirectBufferCapacity':
            def gdbcp(e):
                o = self.objects.get(e.arg(1), {})
                e.ret(o.get('cap', 0))
            return gdbcp
        if name == 'EnsureLocalCapacity':
            return lambda e: e.ret(0)
        if name in ('FromReflectedMethod',):
            return lambda e: e.ret(0)
        if name in ('ToReflectedMethod',):
            return lambda e: e.ret(0)
        if name == 'GetFieldID':
            return super()._make_slot(name)
        if name == 'GetStaticFieldID':
            return super()._make_slot(name)
        if name == 'FromReflectedField' or name == 'ToReflectedField':
            return lambda e: e.ret(0)
        if name == 'PushLocalFrame':
            return lambda e: e.ret(0)
        if name == 'PopLocalFrame':
            return lambda e: e.ret(e.arg(1))

        # 兜底包装：记录未实现 JNI
        base_h = super()._make_slot(name)

        if name in ('GetMethodID', 'GetStaticMethodID'):
            def gm_wrap(e, base_h=base_h):
                base_h(e)
                r = e.uc.reg_read(UC_ARM64_REG_X0)
                cls_n = self.objects.get(e.arg(1), {}).get('name', '?')
                self.trace_java_calls.append(f'[MID] {cls_n}.{e.cstr(e.arg(2))}{e.cstr(e.arg(3))}')
                e.ret(r)
            return gm_wrap
        if name in ('GetFieldID', 'GetStaticFieldID'):
            def gf_wrap(e, base_h=base_h):
                base_h(e)
                r = e.uc.reg_read(UC_ARM64_REG_X0)
                cls_n = self.objects.get(e.arg(1), {}).get('name', '?')
                self.trace_java_calls.append(f'[FID] {cls_n}.{e.cstr(e.arg(2))}{e.cstr(e.arg(3))}')
                e.ret(r)
            return gf_wrap

        def wrapped(e, base_h=base_h, name=name):
            return base_h(e)
        if self._is_base_fallback(name):
            def fb(e, name=name):
                self.unimpl_jni_calls[name] += 1
                e.log_lines.append(f'[JNI UNIMPL] {name} args=' + ','.join(hex(e.arg(i)) for i in range(6)))
                e.ret(0)
            return fb
        return base_h

    def _make_call_handler(self, name):
        is_static = name.startswith('CallStatic')
        suffix = name[-1] if name[-1] in ('V', 'A') else ''
        body = name[len('CallStatic') if is_static else len('Call'):len(name) - (1 if suffix else 0)]
        ret_kind = body.replace('Method', '')

        def h(e):
            if is_static:
                obj = 0
                cls_h = e.arg(1)
                mid = e.arg(2)
                arg_start = 3
                cname = self.objects.get(cls_h, {}).get('name', '?')
            else:
                obj = e.arg(1)
                mid = e.arg(2)
                arg_start = 3
                cname = self.objects.get(obj, {}).get('cls', '?')
            minfo = self.java_methods.get(mid, (cname, '?', '', is_static))
            mname, sig = minfo[1], minfo[2]
            va = e.arg(3) if suffix == 'V' else 0
            arr = e.arg(3) if suffix == 'A' else 0
            raw_args = self.varargs_from(arg_start, va_ptr=va, arr_ptr=arr, sig=sig)
            args = [(a[1] if isinstance(a, tuple) else a) for a in raw_args]
            shown = []
            for idx, a in enumerate(args):
                t = sig.split(')')[0]  # rough type hint
                o = self.objects.get(a)
                if o is not None:
                    shown.append(self.obj_str(a))
                else:
                    shown.append(hex(a))
            line = f'{cname}.{mname}{sig} recv={self.obj_str(obj)} args=[{", ".join(shown)}]'
            self.trace_java_calls.append(line)
            res = self._exec_java_semantics(e, obj, cname, mname, sig, args, ret_kind)
            if ret_kind in ('Float', 'Double'):
                if isinstance(res, float):
                    e.ret_double(res)
                elif isinstance(res, int) and res != 0 and ret_kind == 'Double':
                    e.ret_double(struct.unpack('<d', res.to_bytes(8, 'little'))[0])
                else:
                    e.ret_double(0.0)
            elif ret_kind == 'Void':
                e.ret(0)
            else:
                e.ret(res if isinstance(res, int) else 0)
        return h

    _BASE_HANDLED = None

    def _is_base_fallback(self, name):
        # 基类 _make_slot 中有专门分支处理的 name 集合之外 -> 走基类 fallback
        handled = (
            'GetVersion', 'FindClass', 'DefineClass', 'GetMethodID', 'GetStaticMethodID', 'GetFieldID', 'GetStaticFieldID',
            'NewStringUTF', 'GetStringUTFChars', 'ReleaseStringUTFChars', 'GetStringUTFLength', 'GetStringLength', 'GetStringChars',
            'NewByteArray', 'GetArrayLength', 'GetByteArrayElements', 'ReleaseByteArrayElements', 'GetByteArrayRegion', 'SetByteArrayRegion',
            'NewObjectArray', 'GetObjectArrayElement', 'SetObjectArrayElement', 'AllocObject', 'NewObject', 'NewObjectA', 'NewObjectV',
            'GetObjectField', 'SetObjectField', 'GetObjectClass', 'RegisterNatives', 'GetJavaVM',
            'NewGlobalRef', 'NewLocalRef', 'NewWeakGlobalRef', 'DeleteGlobalRef', 'DeleteLocalRef', 'DeleteWeakGlobalRef',
            'ExceptionClear', 'MonitorEnter', 'MonitorExit', 'ExceptionOccurred', 'ExceptionCheck', 'PopLocalFrame', 'PushLocalFrame',
            'IsSameObject',
        )
        if name in handled or (name.startswith('Call') and 'Nonvirtual' not in name):
            return False
        if name.startswith('Get') and name.endswith('Field'):
            return False
        if name.startswith('Set') and name.endswith('Field'):
            return False
        return True

    # ---------- Java 方法语义 ----------
    @staticmethod
    def _java_hash(s):
        h = 0
        for ch in s:
            h = (31 * h + ord(ch)) & 0xFFFFFFFF
        return h

    def _arg_str(self, args, i, default=''):
        if i < len(args) and isinstance(args[i], int):
            o = self.objects.get(args[i])
            if o and o.get('kind') == 'string':
                return o['value']
        return default

    def _exec_java_semantics(self, e, obj, cname, mname, sig, args, ret_kind):
        o = self.objects.get(obj) if obj else None
        ok = o['kind'] if o else None

        # Object.getClass()
        if mname == 'getClass' and not args:
            cn = self._obj_class_name(obj) if obj else 'java/lang/Object'
            return self.make_class(cn)
        if mname == 'equals' and args and ret_kind == 'Boolean' and (ok != 'string' or True):
            # 泛化 equals（下面 string 会覆盖）
            pass
        if mname == 'equals' and args and ret_kind == 'Boolean':
            a0 = args[0]
            if ok == 'string':
                a = self.objects.get(a0)
                return int(bool(a and a.get('kind') == 'string' and a['value'] == o['value']))
            if o and 'value' in o.get('fields', {}):
                a = self.objects.get(a0)
                return int(bool(a and a.get('fields', {}).get('value') == o['fields']['value']))
            return int(a0 == obj)

        # Class 对象方法
        if ok == 'class' or (mname in ('getName', 'isInstance', 'isAssignableFrom') and o and o.get('kind') == 'class'):
            cname_val = o.get('name', '') if ok == 'class' else ''
            if mname == 'getName':
                return self.make_string(cname_val.replace('/', '.'))
            if mname == 'getSimpleName':
                base = cname_val.split('/')[-1]
                return self.make_string(base)
            if mname in ('getCanonicalName',):
                return self.make_string(cname_val.replace('/', '.'))
            if mname == 'forName' and args:
                s = self._arg_str(args, 0)
                return self.make_class(_norm_cls(s))
            if mname == 'isInstance' and args:
                return self.is_instance_of(args[0], cname_val)
            if mname == 'isAssignableFrom' and args:
                c2 = self.objects.get(args[0], {}).get('name', '')
                return self._is_assignable(cname_val, c2)
            if mname in ('getClassLoader',):
                return self.make_obj('java/lang/ClassLoader')
            if mname == 'getComponentType':
                if cname_val.startswith('['):
                    comp = cname_val[1:]
                    if comp.startswith('L') and comp.endswith(';'):
                        comp = comp[1:-1]
                    return self.make_class(comp)
                return 0
            if mname in ('isArray',):
                return int(cname_val.startswith('['))
            if mname in ('isInstance',):
                return 0

        # 静态 Class.forName 经 GetStaticMethodID 调用时 cname 为类名、obj=0
        if mname == 'forName' and not obj and args:
            return self.make_class(_norm_cls(self._arg_str(args, 0)))

        # 装箱类型
        if cname in ('java/lang/Integer', 'java/lang/Boolean', 'java/lang/Long', 'java/lang/Short', 'java/lang/Byte'):
            if mname in ('intValue', 'shortValue', 'byteValue', 'booleanValue', 'longValue'):
                v = (o or {}).get('fields', {}).get('value', 0)
                return v & 0xFFFFFFFF if mname != 'longValue' else v
            if mname == 'valueOf' and args:
                cls_for = cname
                return self.make_boxed(cls_for, args[0])
            if mname == 'parseInt' and args:
                s = self._arg_str(args, 0).strip()
                radix = args[1] if len(args) > 1 and isinstance(args[1], int) else 10
                try:
                    v = int(s, radix)
                except Exception:
                    v = 0
                return v & 0xFFFFFFFF
            if mname == 'parseLong' and args:
                s = self._arg_str(args, 0).strip()
                try:
                    return int(s)
                except Exception:
                    return 0
            if mname == 'toString':
                v = (o or {}).get('fields', {}).get('value', 0)
                if cname == 'java/lang/Boolean':
                    return self.make_string('true' if v else 'false')
                return self.make_string(str(v))

        # String 方法
        if ok == 'string' or cname == 'java/lang/String':
            s = o['value'] if ok == 'string' else ''
            if mname == 'length':
                return len(s)
            if mname == 'isEmpty':
                return int(len(s) == 0)
            if mname == 'getBytes':
                enc = 'utf-8'
                if args:
                    enc_s = self._arg_str(args, 0, '')
                    if not enc_s and isinstance(args[0], int):
                        co = self.objects.get(args[0], {})
                        enc_s = co.get('fields', {}).get('charset', '') or co.get('name', '')
                        if co.get('kind') == 'string' and co.get('value', '').upper() in ('UTF-8', 'ASCII', 'UTF-16', 'ISO-8859-1'):
                            enc_s = co['value']
                    eu = enc_s.upper().replace('_', '-')
                    if '8859' in eu or 'ASCII' in eu or 'LATIN' in eu:
                        enc = 'latin-1'
                    elif '16' in eu:
                        enc = 'utf-16-le' if 'BE' not in eu else 'utf-16-be'
                    else:
                        enc = 'utf-8'
                return self.make_bytes(s.encode(enc, 'replace'))
            if mname in ('trim', 'strip'):
                return self.make_string(s.strip())
            if mname in ('substring', 'subSequence') and args:
                b = args[0]
                en = args[1] if len(args) > 1 else len(s)
                return self.make_string(s[b:en])
            if mname == 'charAt' and args:
                return ord(s[args[0]]) if 0 <= args[0] < len(s) else 0
            if mname == 'startsWith' and args:
                p = self._arg_str(args, 0)
                off = args[1] if len(args) > 1 and isinstance(args[1], int) else 0
                return int(s.startswith(p, off))
            if mname == 'endsWith' and args:
                return int(s.endswith(self._arg_str(args, 0)))
            if mname == 'contains' and args:
                if isinstance(args[0], int):
                    a0 = self.objects.get(args[0], {})
                    p = a0.get('value', '') if a0.get('kind') == 'string' else ''
                    return int(p in s)
                return 0
            if mname == 'equalsIgnoreCase' and args:
                return int(s.lower() == self._arg_str(args, 0).lower())
            if mname == 'hashCode':
                return self._java_hash(s)
            if mname == 'toString':
                return obj
            if mname == 'concat' and args:
                return self.make_string(s + self._arg_str(args, 0))
            if mname == 'toLowerCase':
                return self.make_string(s.lower())
            if mname == 'toUpperCase':
                return self.make_string(s.upper())
            if mname == 'replace' and len(args) >= 2:
                a = self._arg_str(args, 0, chr(args[0] & 0xFFFF) if isinstance(args[0], int) and args[0] < 0x110000 else '')
                b = self._arg_str(args, 1, chr(args[1] & 0xFFFF) if isinstance(args[1], int) and args[1] < 0x110000 else '')
                return self.make_string(s.replace(a, b))
            if mname in ('indexOf', 'lastIndexOf') and args:
                sub = self._arg_str(args, 0)
                if not sub and isinstance(args[0], int) and args[0] < 0x110000:
                    sub = chr(args[0])
                idx = s.rfind(sub) if mname == 'lastIndexOf' else s.find(sub)
                return idx & 0xFFFFFFFF
            if mname == 'split' and args:
                import re as _re
                sep = self._arg_str(args, 0)
                try:
                    parts = _re.split(sep, s)
                except Exception:
                    parts = [s]
                return self.make_string_arr(parts)
            if mname == 'toCharArray':
                return self.make_parray('C', [ord(ch) for ch in s], '[C')
            if mname == 'getChars' and len(args) >= 4:
                st, en, dst, dst_start = args[0], args[1], args[2], args[3]
                do = self.objects.get(dst)
                if do and do.get('kind') == 'parray':
                    for i, ch in enumerate(s[st:en]):
                        if dst_start + i < len(do['items']):
                            do['items'][dst_start + i] = ord(ch)
                return 0
            if mname == 'compareTo' and args:
                a = self._arg_str(args, 0)
                return (s > a) - (s < a)

        # StringBuilder / StringBuffer
        if cname in ('java/lang/StringBuilder', 'java/lang/StringBuffer') and o:
            sb = o['fields'].get('sb', '')
            if mname == 'append' and args:
                add = ''
                ret_t = sig.split(')')[-1]
                if ret_t in ('C', 'I') and 'C' == ret_t:
                    add = chr(args[0] & 0xFFFF)
                elif args[0] in self.objects and self.objects[args[0]].get('kind') == 'string':
                    add = self.objects[args[0]]['value']
                elif ret_t == 'Z':
                    add = 'true' if args[0] else 'false'
                else:
                    add = str(args[0])
                o['fields']['sb'] = sb + add
                return obj
            if mname == 'toString':
                return self.make_string(sb)
            if mname == 'length':
                return len(sb)
            if mname == 'setLength':
                o['fields']['sb'] = sb[:args[0]]
                return 0

        # Context / App 相关
        ctx_cls = (o or {}).get('cls', '') or cname
        if ctx_cls in ('com/yxcorp/gifshow/App', 'android/content/Context', 'android/content/ContextWrapper', 'android/app/Application') or \
                cname in ('android/content/Context', 'android/content/ContextWrapper', 'com/yxcorp/gifshow/App'):
            if mname == 'getApplicationInfo':
                if not self._app_info_h:
                    self._app_info_h = self.make_obj('android/content/pm/ApplicationInfo', {
                        'dataDir': self.make_string(f'/data/data/{_PKG}'),
                        'sourceDir': self.make_string(f'/data/app/{_PKG}-1/base.apk'),
                        'publicSourceDir': self.make_string(f'/data/app/{_PKG}-1/base.apk'),
                        'nativeLibraryDir': self.make_string(f'/data/app/{_PKG}-1/lib/arm64'),
                        'packageName': self.make_string(_PKG),
                        'flags': 0,  # 非 FLAG_DEBUGGABLE
                        'targetSdkVersion': 30,
                        'minSdkVersion': 21,
                        'uid': 10250,
                    })
                return self._app_info_h
            if mname == 'getPackageManager':
                if not self._pm_h:
                    self._pm_h = self.make_obj('android/content/pm/PackageManager')
                return self._pm_h
            if mname == 'getAssets':
                if not self._asset_mgr_h:
                    self._asset_mgr_h = self.make_obj('android/content/res/AssetManager')
                return self._asset_mgr_h
            if mname in ('getApplicationContext', 'getBaseContext'):
                return self.app_ctx_h or obj
            if mname == 'getContentResolver':
                return self.make_obj('android/content/ContentResolver')
            if mname == 'getSystemService':
                nm = self._arg_str(args, 0)
                cmap = {
                    'phone': 'android/telephony/TelephonyManager',
                    'connectivity': 'android/net/ConnectivityManager',
                    'wifi': 'android/net/wifi/WifiManager',
                    'window': 'android/view/WindowManager',
                    'activity': 'android/app/ActivityManager',
                    'input_method': 'android/view/inputmethod/InputMethodManager',
                    'sensor': 'android/hardware/SensorManager',
                    'power': 'android/os/PowerManager',
                    'storage': 'android/os/storage/StorageManager',
                }
                cls_s = cmap.get(nm, 'java/lang/Object')
                return self.make_obj(cls_s)
            if mname == 'getSharedPreferences':
                pn = self._arg_str(args, 0)
                return self._get_prefs(pn)
            if mname == 'getDir':
                return self.make_obj('java/io/File', {'path': f'/data/data/{_PKG}/app_{self._arg_str(args, 0)}'})
            if mname in ('getFilesDir', 'getCacheDir', 'getExternalCacheDir', 'getExternalFilesDir', 'getDataDir', 'getNoBackupFilesDir'):
                sub = 'cache' if 'Cache' in mname else 'files'
                return self.make_obj('java/io/File', {'path': f'/data/data/{_PKG}/{sub}'})
            if mname in ('getPackageCodePath', 'getPackageResourcePath'):
                return self.make_string(f'/data/app/{_PKG}-1/base.apk')

        # PackageManager / ApplicationInfo / PackageInfo / Signature
        if cname in ('android/content/pm/PackageManager',) or ctx_cls == 'android/content/pm/PackageManager':
            if mname in ('getPackageInfo', 'getPackageArchiveInfo'):
                pkg_h = self._arg_str(args, 0)
                pi_cls = 'android/content/pm/PackageInfo'
                return self._get_package_info(pi_cls)
            if mname == 'getApplicationInfo':
                return self._app_info_h or self.make_obj('android/content/pm/ApplicationInfo', {'sourceDir': self.make_string(f'/data/app/{_PKG}-1/base.apk'), 'dataDir': self.make_string(f'/data/data/{_PKG}')})
            if mname in ('getInstallerPackageName', 'getInstallSourceInfo'):
                return self.make_string('com.android.vending') if mname == 'getInstallerPackageName' else 0
            if mname in ('checkPermission',):
                return 0
            if mname in ('hasSystemFeature',):
                return 1

        if cname in ('android/content/pm/Signature',) or ctx_cls == 'android/content/pm/Signature':
            if mname == 'toByteArray':
                return self.make_bytes(self._cert_bytes)
            if mname == 'toCharsString' or mname == 'toCharsStringArray':
                return self.make_string(base64.b64encode(self._cert_bytes).decode())
            if mname == 'hashCode':
                h = 1
                for b in self._cert_bytes:
                    sb = b - 256 if b > 127 else b
                    h = (31 * h + sb) & 0xFFFFFFFF
                return h

        # SharedPreferences
        if 'SharedPreferences' in cname:
            if mname == 'edit':
                ed = self.make_obj('android/content/SharedPreferences$Editor')
                ed['fields']['data'] = o.setdefault('prefs_data', {})
                return ed
            if mname in ('getString', 'getStringSet'):
                k = self._arg_str(args, 0)
                d = o.get('prefs_data', {})
                if k in d and isinstance(d[k], str):
                    return self.make_string(d[k])
                if len(args) > 1:
                    return args[1]
                return self.make_string('')
            if mname in ('getInt', 'getLong'):
                k = self._arg_str(args, 0)
                return o.get('prefs_data', {}).get(k, args[1] if len(args) > 1 else 0)
            if mname == 'getBoolean':
                k = self._arg_str(args, 0)
                return int(o.get('prefs_data', {}).get(k, args[1] if len(args) > 1 else 0))
            if mname == 'contains':
                return int(self._arg_str(args, 0) in o.get('prefs_data', {}))
            if mname == 'getAll':
                return 0
        if 'SharedPreferences$Editor' in cname or (o and o.get('cls') == 'android/content/SharedPreferences$Editor'):
            d = (o or {}).get('fields', {}).get('data', {})
            if mname.startswith('put') and len(args) >= 2:
                k = self._arg_str(args, 0)
                v = self._arg_str(args, 1) if sig.split(')')[0].endswith('Ljava/lang/String;') else args[1]
                d[k] = v
                return obj
            if mname == 'commit':
                return 1
            if mname == 'apply':
                return 0

        # java/io/File
        if ctx_cls == 'java/io/File' or cname == 'java/io/File':
            p = self._arg_str([o['fields'].get('path', 0)], 0) if o and isinstance(o['fields'].get('path'), int) else (o.get('fields', {}).get('path', '') if o else '')
            if isinstance(p, int):
                p = ''
            if mname in ('getAbsolutePath', 'getPath', 'getCanonicalPath'):
                return self.make_string(p)
            if mname == 'getName':
                return self.make_string(os.path.basename(p))
            if mname == 'getParent':
                return self.make_string(os.path.dirname(p))
            if mname == 'exists':
                return int(e._vfile_exists(p) or os.path.isdir(p))
            if mname in ('isDirectory',):
                return int(os.path.isdir(p))
            if mname in ('isFile',):
                return int(e._vfile_exists(p))
            if mname in ('canRead', 'canWrite', 'mkdirs', 'mkdir'):
                return 1
            if mname == 'length':
                return e._vfile_size(p) or 0

        # ByteBuffer 基础支持
        if 'ByteBuffer' in cname or (o and o.get('cls', '').endswith('ByteBuffer')):
            if mname == 'wrap' and args:
                arr_h = args[0]
                return self.make_obj('java/nio/ByteBuffer', {'array': arr_h, 'pos': 0})
            if mname == 'allocate' and args:
                arr_h = self.make_bytes(b'\x00' * args[0])
                return self.make_obj('java/nio/ByteBuffer', {'array': arr_h, 'pos': 0})
            if mname == 'array' and o:
                return o['fields'].get('array', 0)
            if mname == 'arrayOffset':
                return 0
            if mname == 'position' and o:
                if args:
                    o['fields']['pos'] = args[0]
                    return obj
                return o['fields'].get('pos', 0)
            if mname == 'remaining' and o:
                arr_o = self.objects.get(o['fields'].get('array', 0), {})
                return max(0, len(arr_o.get('value', [])) - o['fields'].get('pos', 0))

        # ActivityThread
        if 'ActivityThread' in cname:
            if mname == 'currentApplication':
                return self.app_ctx_h or 0
            if mname == 'currentActivityThread':
                return self.make_obj('android/app/ActivityThread')
            if mname == 'getSystemContext':
                return self.app_ctx_h or 0

        # System / 通用
        if mname == 'getProperty' and args:
            k = self._arg_str(args, 0)
            props = {
                'os.arch': 'aarch64', 'os.name': 'Linux', 'os.version': '4.19.0',
                'file.encoding': 'UTF-8', 'sun.jnu.encoding': 'UTF-8',
                'line.separator': '\n', 'file.separator': '/', 'path.separator': ':',
                'java.io.tmpdir': f'/data/data/{_PKG}/cache',
                'user.dir': f'/data/data/{_PKG}',
            }
            return self.make_string(props.get(k, ''))
        if mname == 'currentTimeMillis':
            return self.now_ms
        if mname == 'nanoTime':
            return self.now_ms * 1000000
        if mname == 'identityHashCode' and args:
            return (args[0] >> 4) & 0x7fffffff
        if mname == 'hashCode' and not args and o:
            return (obj >> 4) & 0x7fffffff
        if mname == 'toString' and o:
            return self.make_string(self._obj_class_name(obj).replace('/', '.') + '@' + format(obj & 0xffffff, 'x'))

        # Telephony / Wifi / Connectivity（弱环境信息，返回合理空值/正常态）
        if 'TelephonyManager' in cname or 'TelephonyManager' in ctx_cls:
            if mname in ('getDeviceId', 'getImei', 'getSubscriberId', 'getSimSerialNumber'):
                return self.make_string('')
            if mname in ('getNetworkOperatorName', 'getSimOperatorName', 'getLine1Number'):
                return self.make_string('')
            if mname in ('getSimState',):
                return 5  # SIM_STATE_READY
            if mname in ('getPhoneType',):
                return 1
            if mname in ('getNetworkType',):
                return 13  # LTE
            if mname in ('getNetworkOperator', 'getSimOperator'):
                return self.make_string('46000')
            if mname in ('getMcc',):
                return 460

        if mname == 'size' and ok in ('array', 'parray'):
            return len(o['items'])
        if mname == 'get' and ok in ('array', 'parray') and args:
            return o['items'][args[0]] if 0 <= args[0] < len(o['items']) else 0

        # 交给父类 _XgsJNI 处理的方法直接透传，不计入 unknown
        if mname in ('getPackageName', 'getPackageCodePath', 'getPackageResourcePath', 'getApplicationContext',
                     'getFilesDir', 'getCacheDir', 'getDir', 'getExternalFilesDir', 'getAbsolutePath',
                     'getPath', 'getCanonicalPath', 'getAssets', 'getApplicationInfo', 'getString',
                     'length', 'equals', 'isEmpty', 'toString', 'charAt', 'getProperty'):
            return super()._exec_java_semantics(e, obj, cname, mname, sig, args, ret_kind)
        if mname == 'getProcessName':
            return self.make_string(_PKG)

        # 默认：统计未命中语义的方法
        key = f'{cname}.{mname}{sig} recv={self.obj_str(obj)}'
        self.unknown_java_calls[key] += 1
        if ret_kind in ('Float', 'Double'):
            return 0
        return super()._exec_java_semantics(e, obj, cname, mname, sig, args, ret_kind)

    def _get_prefs(self, name):
        if name not in self._prefs:
            h = self.make_obj('android/content/SharedPreferences')
            h['prefs_data'] = {}
            self._prefs[name] = h
        return self._prefs[name]

    def _get_package_info(self, pi_cls):
        if not hasattr(self, '_pkg_info_h'):
            cert_h = self.make_obj('android/content/pm/Signature')
            sigs = self.make_array([cert_h], '[Landroid/content/pm/Signature;')
            app_info = self._app_info_h
            if app_info is None:
                self._app_info_h = app_info = self.make_obj('android/content/pm/ApplicationInfo', {
                    'dataDir': self.make_string(f'/data/data/{_PKG}'),
                    'sourceDir': self.make_string(f'/data/app/{_PKG}-1/base.apk'),
                    'nativeLibraryDir': self.make_string(f'/data/app/{_PKG}-1/lib/arm64'),
                    'packageName': self.make_string(_PKG),
                    'flags': 0, 'targetSdkVersion': 30,
                })
            self._pkg_info_h = self.make_obj(pi_cls, {
                'packageName': self.make_string(_PKG),
                'versionName': self.make_string('14.11.40.12202'),
                'versionCode': 3118,
                'longVersionCode': 3118,
                'applicationInfo': app_info,
                'signatures': sigs,
            })
        return self._pkg_info_h


class KwsgSigner:
    """离线 KSecurity.atlasSign（__NS_sig3）签名器。"""

    def __init__(self, root=None, verbose=False, fake_random=b'K' * 64, rooted=False,
                 build_props=None, sys_props=None):
        import ks_paths
        if root and os.path.isfile(os.path.join(root, 'work', 'sos', 'libkwsgmain.so')):
            sdir = os.path.join(root, 'work', 'sos')
        else:
            sdir = ks_paths.so_dir()
        self.e = UnicornEnv(verbose=verbose, fake_random=fake_random)
        if sys_props:
            self.e.sys_props = dict(sys_props)
        apk_cand = os.path.join(root, 'work', 'apks', 'nebula_base.apk') if root else ''
        self.e.apk_path = apk_cand if (apk_cand and os.path.isfile(apk_cand)) else ks_paths.mini_apk_path()
        # 模拟设备 Root 文件特征：libkwsgmain 的 env-check 线程会 fopen 这些 su 路径并据此设置全局状态位 bit61。
        if rooted:
            for su_p in ('/system/xbin/su', '/system/bin/su', '/sbin/su', '/su/bin/su', '/bin/su'):
                self.e.vfiles[su_p] = b'#!/system/bin/sh\nexit 0\n'
        self.jni = _KwsgJNI(self.e, build_props=build_props)
        self.e.jni = self.jni

        self.jni.app_ctx_h = self.jni.make_obj('com/yxcorp/gifshow/App', {'packageName': self.jni.make_string(_PKG)})

        cxx_path = os.path.join(sdir, 'libc++_shared.so')
        kwsg_path = os.path.join(sdir, 'libkwsgmain.so')

        self.e.load_library(cxx_path, 'libc++_shared.so')
        self.e.load_library(kwsg_path, 'libkwsgmain.so')

        seen = set()
        for libname in ('libc++_shared.so', 'libkwsgmain.so'):
            for ptr in self.e.libs[libname]['init_array']:
                if ptr in seen:
                    continue
                seen.add(ptr)
                self.e.call_function(ptr, (), max_insn=50_000_000)
                if not self.e.last_call_hit_stop:
                    raise RuntimeError(f'init_array timeout @ {hex(ptr)} pc={hex(self.e.last_call_pc)}')

        from elftools.elf.elffile import ELFFile
        with open(kwsg_path, 'rb') as f:
            ef = ELFFile(f)
            jniload_off = None
            for s in ef.get_section_by_name('.dynsym').iter_symbols():
                if s.name == 'JNI_OnLoad':
                    jniload_off = s['st_value']
                    break
        base = self.e.libs['libkwsgmain.so']['base']
        self.base = base
        r = self.e.call_function(base + jniload_off, (self.jni.vm_ptr, 0), max_insn=200_000_000)
        if r != 0x10004:
            raise RuntimeError(f'libkwsgmain JNI_OnLoad failed: {hex(r)} hit_stop={self.e.last_call_hit_stop}')

        self.cls_h = self.jni.make_class(_JNICLS)
        self.fn_docmd = self.jni.registered[(_JNICLS, 'doCommandNative', _DOCMD_SIG)]
        self.appkey_h = self.jni.make_string(_APPKEY)
        self.int_m1_h = self.jni.make_boxed('java/lang/Integer', -1)
        self.bool_false_h = self.jni.make_boxed('java/lang/Boolean', 0)
        self.bool_true_h = self.jni.make_boxed('java/lang/Boolean', 1)
        self.empty_h = self.jni.make_string('')

        # 对应 b$c.run(): JNICLibrary.gEV(isAgreePrivacy)
        self.fn_gev = self.jni.registered.get((_JNICLS, 'gEV', '(Z)V'))
        if self.fn_gev:
            self.e.call_function(self.fn_gev, (self.jni.env_ptr, self.cls_h, 1), max_insn=50_000_000)
        # 对应 init/f.b(Context): doCommandNative(10412, [null, appkey, null, null, context, null, null])
        self.init_10412_ret = self.do_cmd(10412, [
            0, self.appkey_h, 0, 0, self.jni.app_ctx_h, 0, 0,
        ], max_insn=500_000_000)
        oi = self.jni.objects.get(self.init_10412_ret)
        print('[init 10412] ret=', hex(self.init_10412_ret), 'obj=', self.jni.obj_str(self.init_10412_ret),
              'hit_stop=', self.e.last_call_hit_stop, 'pc_off=', hex(self.e.last_call_pc - base))
        if not self.e.last_call_hit_stop or self.init_10412_ret == 0:
            print('[init 10412] JNI unimpl:', dict(self.jni.unimpl_jni_calls))
            print('[init 10412] unknown java:', self.jni.unknown_java_calls.most_common(15))
            for line in self.jni.trace_java_calls[-40:]:
                print('   J:', line)
            for line in self.e.log_lines[-40:]:
                print('   E:', line)
        self._run_bg_init_threads()

    def _run_bg_init_threads(self):
        """还原真机 10412 之后由 pthread_create 启动的安全 SDK 后台线程对全局状态的副作用。

        真机对拍验证（小米 9）：
          - 线程入口 0x4dd48：遍历 5 个环境检测器对象（su 文件检测等），调用 set_flag(0x4da40)
            更新 base+0x72940 状态字；该函数跑完一遍后正常 ret 退出（离线完整执行即可）。
          - 线程入口 0x3cb5c：先将 base+0x72948 |= (1<<61)（监控线程存活标志），随后进入 sleep 死循环。
            离线只需执行其初始化部分，在 0x3cb80（置位刚完成）处 emu_stop 截停，不进入死循环。
        """
        from unicorn import UC_HOOK_CODE
        e, base = self.e, self.base
        ctx_ptr = e.map_heap(512, 16)
        e.uc.mem_write(ctx_ptr, b'\x00' * 512)
        e.call_function(base + 0x4dd48, (ctx_ptr,), max_insn=50_000_000)
        if not e.last_call_hit_stop:
            raise RuntimeError(f'bg env-check 0x4dd48 did not return cleanly, pc={hex(e.last_call_pc - base)}')

        def _stop_at_loop(u, a, s, d):
            u.emu_stop()
        hk = e.uc.hook_add(UC_HOOK_CODE, _stop_at_loop, begin=base + 0x3cb80, end=base + 0x3cb80)
        try:
            e.call_function(base + 0x3cb5c, (0,), max_insn=5_000_000)
        finally:
            try:
                e.uc.hook_del(hk)
            except Exception:
                pass

    def do_cmd(self, cmd, args_list, max_insn=1_000_000_000):
        arr = self.jni.make_array(args_list, '[Ljava/lang/Object;')
        self.jni.trace_java_calls.clear()
        self.jni.unknown_java_calls.clear()
        self.jni.unimpl_jni_calls.clear()
        self.e.log_lines.clear()
        r = self.e.call_function(self.fn_docmd, (self.jni.env_ptr, self.cls_h, cmd, arr), max_insn=max_insn)
        return r

    def atlas_sign(self, text, flag6=False, extra_str='', max_insn=1_000_000_000):
        if isinstance(text, bytes):
            text = text.decode('utf-8')
        s0 = self.jni.make_array([self.jni.make_string(text.strip())], '[Ljava/lang/String;')
        b6 = self.bool_true_h if flag6 else self.bool_false_h
        s7 = self.jni.make_string(extra_str) if extra_str else self.empty_h
        args = [
            s0, self.appkey_h, self.int_m1_h, self.bool_false_h,
            self.jni.app_ctx_h, 0, b6, s7,
        ]
        r = self.do_cmd(10418, args, max_insn=max_insn)
        o = self.jni.objects.get(r)
        val = o.get('value') if o and o.get('kind') == 'string' else None
        if val is None:
            print(f'[atlas_sign] non-string ret={hex(r)} obj={self.jni.obj_str(r)} hit_stop={self.e.last_call_hit_stop} pc={hex(self.e.last_call_pc)}')
            print('[atlas_sign] JNI unimpl:', dict(self.jni.unimpl_jni_calls))
            print('[atlas_sign] unknown java calls top:')
            for k, c in self.jni.unknown_java_calls.most_common(25):
                print(f'   {c}x {k}')
            print('[atlas_sign] last 60 java calls:')
            for line in self.jni.trace_java_calls[-60:]:
                print('   ', line)
            print('[atlas_sign] emu log tail:')
            for line in self.e.log_lines[-60:]:
                print('   ', line)
        return val


if __name__ == '__main__':
    s = KwsgSigner(verbose=False)
    print('KwsgSigner loaded OK, base=', hex(s.base))
    print('atlas(a) =', s.atlas_sign('a'))
