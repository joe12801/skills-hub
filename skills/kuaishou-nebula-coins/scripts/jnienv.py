"""最小但完整的 JNI 运行时桥：在 UnicornEnv 上提供 JavaVM/JNIEnv 与 Java 对象模型。

native 代码通过 JNIEnv 函数表调用，全部路由到 Python handler。
"""
import struct

from unicorn.arm64_const import UC_ARM64_REG_D0

# JNIEnv 函数索引（标准 JNINativeInterface 顺序，前 4 项为 NULL 保留）
JNI_SLOTS = [
    'reserved0', 'reserved1', 'reserved2', 'reserved3',
    'GetVersion', 'DefineClass', 'FindClass', 'FromReflectedMethod', 'FromReflectedField',
    'ToReflectedMethod', 'GetSuperclass', 'IsAssignableFrom', 'ToReflectedField', 'Throw',
    'ThrowNew', 'ExceptionOccurred', 'ExceptionDescribe', 'ExceptionClear', 'FatalError',
    'PushLocalFrame', 'PopLocalFrame', 'NewGlobalRef', 'DeleteGlobalRef', 'DeleteLocalRef',
    'IsSameObject', 'NewLocalRef', 'EnsureLocalCapacity', 'AllocObject', 'NewObject', 'NewObjectV',
    'NewObjectA', 'GetObjectClass', 'IsInstanceOf', 'GetMethodID',
    'CallObjectMethod', 'CallObjectMethodV', 'CallObjectMethodA',
    'CallBooleanMethod', 'CallBooleanMethodV', 'CallBooleanMethodA',
    'CallByteMethod', 'CallByteMethodV', 'CallByteMethodA',
    'CallCharMethod', 'CallCharMethodV', 'CallCharMethodA',
    'CallShortMethod', 'CallShortMethodV', 'CallShortMethodA',
    'CallIntMethod', 'CallIntMethodV', 'CallIntMethodA',
    'CallLongMethod', 'CallLongMethodV', 'CallLongMethodA',
    'CallFloatMethod', 'CallFloatMethodV', 'CallFloatMethodA',
    'CallDoubleMethod', 'CallDoubleMethodV', 'CallDoubleMethodA',
    'CallVoidMethod', 'CallVoidMethodV', 'CallVoidMethodA',
    'CallNonvirtualObjectMethod', 'CallNonvirtualObjectMethodV', 'CallNonvirtualObjectMethodA',
    'CallNonvirtualBooleanMethod', 'CallNonvirtualBooleanMethodV', 'CallNonvirtualBooleanMethodA',
    'CallNonvirtualByteMethod', 'CallNonvirtualByteMethodV', 'CallNonvirtualByteMethodA',
    'CallNonvirtualCharMethod', 'CallNonvirtualCharMethodV', 'CallNonvirtualCharMethodA',
    'CallNonvirtualShortMethod', 'CallNonvirtualShortMethodV', 'CallNonvirtualShortMethodA',
    'CallNonvirtualIntMethod', 'CallNonvirtualIntMethodV', 'CallNonvirtualIntMethodA',
    'CallNonvirtualLongMethod', 'CallNonvirtualLongMethodV', 'CallNonvirtualLongMethodA',
    'CallNonvirtualFloatMethod', 'CallNonvirtualFloatMethodV', 'CallNonvirtualFloatMethodA',
    'CallNonvirtualDoubleMethod', 'CallNonvirtualDoubleMethodV', 'CallNonvirtualDoubleMethodA',
    'CallNonvirtualVoidMethod', 'CallNonvirtualVoidMethodV', 'CallNonvirtualVoidMethodA',
    'GetFieldID', 'GetObjectField', 'GetBooleanField', 'GetByteField', 'GetCharField', 'GetShortField',
    'GetIntField', 'GetLongField', 'GetFloatField', 'GetDoubleField',
    'SetObjectField', 'SetBooleanField', 'SetByteField', 'SetCharField', 'SetShortField',
    'SetIntField', 'SetLongField', 'SetFloatField', 'SetDoubleField',
    'GetStaticMethodID',
    'CallStaticObjectMethod', 'CallStaticObjectMethodV', 'CallStaticObjectMethodA',
    'CallStaticBooleanMethod', 'CallStaticBooleanMethodV', 'CallStaticBooleanMethodA',
    'CallStaticByteMethod', 'CallStaticByteMethodV', 'CallStaticByteMethodA',
    'CallStaticCharMethod', 'CallStaticCharMethodV', 'CallStaticCharMethodA',
    'CallStaticShortMethod', 'CallStaticShortMethodV', 'CallStaticShortMethodA',
    'CallStaticIntMethod', 'CallStaticIntMethodV', 'CallStaticIntMethodA',
    'CallStaticLongMethod', 'CallStaticLongMethodV', 'CallStaticLongMethodA',
    'CallStaticFloatMethod', 'CallStaticFloatMethodV', 'CallStaticFloatMethodA',
    'CallStaticDoubleMethod', 'CallStaticDoubleMethodV', 'CallStaticDoubleMethodA',
    'CallStaticVoidMethod', 'CallStaticVoidMethodV', 'CallStaticVoidMethodA',
    'GetStaticFieldID', 'GetStaticObjectField', 'GetStaticBooleanField', 'GetStaticByteField',
    'GetStaticCharField', 'GetStaticShortField', 'GetStaticIntField', 'GetStaticLongField',
    'GetStaticFloatField', 'GetStaticDoubleField',
    'SetStaticObjectField', 'SetStaticBooleanField', 'SetStaticByteField', 'SetStaticCharField',
    'SetStaticShortField', 'SetStaticIntField', 'SetStaticLongField', 'SetStaticFloatField', 'SetStaticDoubleField',
    'NewString', 'GetStringLength', 'GetStringChars', 'ReleaseStringChars', 'NewStringUTF',
    'GetStringUTFLength', 'GetStringUTFChars', 'ReleaseStringUTFChars', 'GetArrayLength',
    'NewObjectArray', 'GetObjectArrayElement', 'SetObjectArrayElement',
    'NewBooleanArray', 'NewByteArray', 'NewCharArray', 'NewShortArray', 'NewIntArray',
    'NewLongArray', 'NewFloatArray', 'NewDoubleArray',
    'GetBooleanArrayElements', 'GetByteArrayElements', 'GetCharArrayElements', 'GetShortArrayElements',
    'GetIntArrayElements', 'GetLongArrayElements', 'GetFloatArrayElements', 'GetDoubleArrayElements',
    'ReleaseBooleanArrayElements', 'ReleaseByteArrayElements', 'ReleaseCharArrayElements',
    'ReleaseShortArrayElements', 'ReleaseIntArrayElements', 'ReleaseLongArrayElements',
    'ReleaseFloatArrayElements', 'ReleaseDoubleArrayElements',
    'GetBooleanArrayRegion', 'GetByteArrayRegion', 'GetCharArrayRegion', 'GetShortArrayRegion',
    'GetIntArrayRegion', 'GetLongArrayRegion', 'GetFloatArrayRegion', 'GetDoubleArrayRegion',
    'SetBooleanArrayRegion', 'SetByteArrayRegion', 'SetCharArrayRegion', 'SetShortArrayRegion',
    'SetIntArrayRegion', 'SetLongArrayRegion', 'SetFloatArrayRegion', 'SetDoubleArrayRegion',
    'RegisterNatives', 'UnregisterNatives', 'MonitorEnter', 'MonitorExit', 'GetJavaVM',
    'GetStringRegion', 'GetStringUTFRegion', 'GetPrimitiveArrayCritical', 'ReleasePrimitiveArrayCritical',
    'GetStringCritical', 'ReleaseStringCritical', 'NewWeakGlobalRef', 'DeleteWeakGlobalRef',
    'ExceptionCheck', 'NewDirectByteBuffer', 'GetDirectBufferAddress', 'GetDirectBufferCapacity',
    'GetObjectRefType',
]


class JNIRuntime:
    def __init__(self, env):
        self.e = env
        self.env_ptr = 0x72040000
        self.vm_ptr = 0x72041000
        self.jni_vtable = 0x72042000
        self.vm_vtable = 0x72044000
        self.objects = {}      # handle -> dict
        self.classes = {}      # name -> handle
        self.registered = {}   # (cls_name, method_name, sig) -> fn_addr
        self.java_fields = {}  # fid handle -> (cls_name, name, sig)
        self.static_field_defaults = {
            'android/content/pm/PackageManager': {
                'GET_ACTIVITIES': 1, 'GET_RECEIVERS': 2, 'GET_SERVICES': 4, 'GET_PROVIDERS': 8,
                'GET_INTENT_FILTERS': 32, 'GET_SIGNATURES': 64, 'GET_META_DATA': 128,
                'GET_SHARED_LIBRARY_FILES': 256, 'GET_URI_PERMISSION_PATTERNS': 512,
                'GET_PERMISSIONS': 4096, 'GET_UNINSTALLED_PACKAGES': 8192, 'GET_CONFIGURATIONS': 16384,
                'GET_GIDS': 65536, 'MATCH_DEFAULT_ONLY': 65536, 'MATCH_ALL': 131072,
                'GET_SIGNING_CERTIFICATES': 0x08000000, 'MATCH_APK_SIGNATURE': 0x00080000,
                'COMPONENT_ENABLED_STATE_DEFAULT': 0, 'COMPONENT_ENABLED_STATE_ENABLED': 1,
                'COMPONENT_ENABLED_STATE_DISABLED': 2,
            },
            'android/content/Context': {
                'MODE_PRIVATE': 0, 'MODE_WORLD_READABLE': 1, 'MODE_WORLD_WRITEABLE': 2,
                'MODE_APPEND': 32768, 'CONTEXT_INCLUDE_CODE': 1, 'CONTEXT_IGNORE_SECURITY': 2,
            },
        }
        self.java_methods = {} # mid handle -> (cls_name, name, sig, is_static)
        self.trace_java_calls = []

        env.uc.mem_write(self.jni_vtable, b'\x00' * (len(JNI_SLOTS) * 8))
        for i, name in enumerate(JNI_SLOTS):
            if i < 4:
                continue
            addr = env.add_handler('JNI_' + name, self._make_slot(name))
            env.w64(self.jni_vtable + i * 8, addr)
        # JNIEnvExt 布局：真实环境里 env 指针指向 JNIEnvExt（首字段为函数表指针），与 JNIEnv* 兼容
        env.w64(self.env_ptr, self.jni_vtable)
        # JavaVM
        for i in range(8):
            nm = {4: 'AttachCurrentThread', 5: 'DetachCurrentThread', 6: 'GetEnv', 7: 'AttachCurrentThreadAsDaemon'}.get(i, 'vm_res%d' % i)
            a = env.add_handler(nm, self._vm_handler(nm))
            env.w64(self.vm_vtable + i * 8, a)
        env.w64(self.vm_ptr, self.vm_vtable)

    def _vm_handler(self, nm):
        def h(e):
            if nm in ('GetEnv', 'AttachCurrentThread', 'AttachCurrentThreadAsDaemon'):
                penv = e.arg(1)
                if penv:
                    e.w64(penv, self.env_ptr)
                e.ret(0)
            else:
                e.ret(0)
        return h

    # -------- 对象模型工具 --------
    def new_handle(self, info):
        ptr = self.e.map_heap(32, 16)
        self.objects[ptr] = info
        return ptr

    def make_string(self, s):
        if isinstance(s, bytes):
            s = s.decode('utf-8', 'replace')
        return self.new_handle({'kind': 'string', 'value': s})

    def make_bytes(self, data):
        return self.new_handle({'kind': 'bytes', 'value': bytearray(data), 'elem_ptr': 0})

    def make_class(self, name):
        if name in self.classes:
            return self.classes[name]
        fields = dict(self.static_field_defaults.get(name, {})) if hasattr(self, 'static_field_defaults') else {}
        h = self.new_handle({'kind': 'class', 'name': name, 'cls': name, 'fields': fields})
        self.classes[name] = h
        return h

    def get_bytes_of(self, h):
        o = self.objects.get(h)
        if o is None:
            return b''
        if o['kind'] == 'bytes':
            return bytes(o['value'])
        if o['kind'] == 'string':
            return o['value'].encode('utf-8')
        if 'return_value' in o:
            return self.get_bytes_of(o['return_value'])
        return b''

    def obj_str(self, h):
        o = self.objects.get(h)
        if not o:
            return 'NULL'
        if o['kind'] == 'string':
            return repr(o['value'][:80])
        if o['kind'] == 'bytes':
            return f'bytes[{len(o["value"])}]'
        return f"{o.get('kind')}" + (f":{o.get('cls') or o.get('name')}" if (o.get('cls') or o.get('name')) else '')

    # -------- 参数解析 --------
    @staticmethod
    def param_slots(sig):
        """按 JNI 签名解析参数类型列表（如 ['I','L','I']）。L 代表引用类型（包括数组）。"""
        if not sig or '(' not in sig:
            return []
        body = sig.split('(', 1)[1].split(')', 1)[0]
        res = []
        i = 0
        while i < len(body):
            c = body[i]
            if c == 'L':
                j = body.find(';', i)
                i = (j + 1) if j != -1 else len(body)
                res.append('L')
            elif c == '[':
                while i < len(body) and body[i] == '[':
                    i += 1
                if i < len(body) and body[i] == 'L':
                    j = body.find(';', i)
                    i = (j + 1) if j != -1 else len(body)
                else:
                    i += 1
                res.append('L')
            else:
                res.append(c)
                i += 1
        return res

    def varargs_from(self, first_idx, va_ptr=0, arr_ptr=0, sig=None, max_n=16):
        e = self.e
        args = []
        slots = self.param_slots(sig) if sig is not None else ['L'] * 6
        if len(slots) > max_n:
            slots = slots[:max_n]
        n = len(slots)
        if va_ptr:
            # ARM64 va_list：通用参数用 gr_offs/gr_top，浮点参数用 vr_offs/vr_top（每项16字节槽）
            import struct as _st
            for t in slots:
                if t in ('D', 'F'):
                    vr_top = e.r64(va_ptr + 16)
                    vr_offs = _st.unpack('<i', e.uc.mem_read(va_ptr + 28, 4))[0]
                    if vr_offs < 0 and vr_offs + 16 <= 0:
                        raw = e.r64(vr_top + vr_offs)
                        e.w32(va_ptr + 28, vr_offs + 16)
                        if t == 'D':
                            args.append(('double_bits', raw))
                        else:
                            args.append(('float_bits', raw & 0xFFFFFFFF))
                        continue
                args.append(e.va_next_u64(va_ptr))
            return args
        if arr_ptr:
            for i in range(n):
                args.append(e.r64(arr_ptr + i * 8))
            return args
        sp = e.uc.reg_read(__import__('unicorn.arm64_const', fromlist=['UC_ARM64_REG_SP']).UC_ARM64_REG_SP)
        fp_idx = 0
        for i, t in enumerate(slots):
            if t in ('D', 'F'):
                args.append(('double_bits', e.get_d_bits(fp_idx) if hasattr(e, 'get_d_bits') else 0))
                fp_idx += 1
                continue
            reg_i = first_idx + i
            if reg_i < 8:
                args.append(e.arg(reg_i))
            else:
                args.append(e.r64(sp + (reg_i - 8) * 8))
        return args

    # -------- 槽实现 --------
    def _make_slot(self, name):
        if name in ('GetVersion',):
            return lambda e: e.ret(0x10006)
        if name in ('FindClass', 'DefineClass'):
            def find_class(e):
                cls = e.cstr(e.arg(1))
                e.ret(self.make_class(cls))
            return find_class
        if name in ('GetMethodID', 'GetStaticMethodID'):
            is_static = (name == 'GetStaticMethodID')
            def get_mid(e):
                cls_h = e.arg(1)
                cname = self.objects.get(cls_h, {}).get('name', '?')
                mname = e.cstr(e.arg(2))
                msig = e.cstr(e.arg(3))
                h = self.new_handle({'kind': 'method', 'name': mname, 'sig': msig, 'cls': cname})
                self.java_methods[h] = (cname, mname, msig, is_static)
                e.ret(h)
            return get_mid
        if name in ('GetFieldID', 'GetStaticFieldID'):
            def get_fid(e):
                cls_h = e.arg(1)
                cname = self.objects.get(cls_h, {}).get('name', '?')
                fname = e.cstr(e.arg(2))
                fsig = e.cstr(e.arg(3))
                h = self.new_handle({'kind': 'field', 'name': fname, 'sig': fsig, 'cls': cname})
                self.java_fields[h] = (cname, fname, fsig)
                e.ret(h)
            return get_fid
        if name == 'NewStringUTF':
            return lambda e: e.ret(self.make_string(e.cstr(e.arg(1))))
        if name == 'GetStringUTFChars':
            def gsuc(e):
                o = self.objects.get(e.arg(1))
                if not o or o['kind'] != 'string':
                    e.ret(0)
                    return
                if not o.get('utf_ptr'):
                    o['utf_ptr'] = e.write_cstr(o['value'])
                e.ret(o['utf_ptr'])
            return gsuc
        if name in ('ReleaseStringUTFChars',):
            return lambda e: e.ret(0)
        if name in ('GetStringUTFLength', 'GetStringLength'):
            def gsl(e):
                o = self.objects.get(e.arg(1))
                n = len(o['value'].encode('utf-8')) if o and o['kind'] == 'string' else 0
                e.ret(n)
            return gsl
        if name in ('GetStringChars',):
            def gsc(e):
                o = self.objects.get(e.arg(1))
                s = o['value'] if o and o['kind'] == 'string' else ''
                b = s.encode('utf-16-le')
                p = e.map_heap(len(b) + 4)
                e.uc.mem_write(p, b + b'\x00\x00')
                e.ret(p)
            return gsc
        if name == 'NewByteArray':
            return lambda e: e.ret(self.make_bytes(b'\x00' * e.arg(1)))
        if name == 'GetArrayLength':
            def gal(e):
                o = self.objects.get(e.arg(1))
                if o and o['kind'] == 'bytes':
                    e.ret(len(o['value']))
                elif o and o['kind'] == 'array':
                    e.ret(len(o['items']))
                else:
                    e.ret(0)
            return gal
        if name in ('GetByteArrayElements', 'GetPrimitiveArrayCritical'):
            def gbae(e):
                o = self.objects.get(e.arg(1))
                data = o['value'] if o and 'value' in o else bytearray()
                p = e.map_heap(max(len(data), 1), 8)
                e.uc.mem_write(p, bytes(data))
                if o:
                    o['elem_ptr'] = p
                e.ret(p)
            return gbae
        if name in ('ReleaseByteArrayElements', 'ReleasePrimitiveArrayCritical'):
            def rbae(e):
                arr, p, mode = e.arg(1), e.arg(2), e.arg(3)
                o = self.objects.get(arr)
                if o and 'value' in o and p and mode != 2:
                    o['value'] = bytearray(e.read_bytes(p, len(o['value'])))
                if o:
                    o['elem_ptr'] = 0
                e.ret(0)
            return rbae
        if name == 'GetByteArrayRegion':
            def gbar(e):
                arr, start, ln, buf = e.arg(1), e.arg(2), e.arg(3), e.arg(4)
                o = self.objects.get(arr)
                if o and 'value' in o:
                    e.uc.mem_write(buf, bytes(o['value'][start:start + ln]))
                e.ret(0)
            return gbar
        if name == 'SetByteArrayRegion':
            def sbar(e):
                arr, start, ln, buf = e.arg(1), e.arg(2), e.arg(3), e.arg(4)
                o = self.objects.get(arr)
                if o and 'value' in o:
                    data = e.read_bytes(buf, ln)
                    o['value'][start:start + ln] = data
                e.ret(0)
            return sbar
        if name == 'NewObjectArray':
            n = 0
            def noa(e):
                n = e.arg(1)
                init = e.arg(3)
                h = self.new_handle({'kind': 'array', 'items': [init] * n})
                e.ret(h)
            return noa
        if name == 'GetObjectArrayElement':
            def goae(e):
                o = self.objects.get(e.arg(1))
                idx = e.arg(2)
                e.ret(o['items'][idx] if o and o['kind'] == 'array' and idx < len(o['items']) else 0)
            return goae
        if name == 'SetObjectArrayElement':
            def soae(e):
                o = self.objects.get(e.arg(1))
                if o and o['kind'] == 'array' and e.arg(2) < len(o['items']):
                    o['items'][e.arg(2)] = e.arg(3)
                e.ret(0)
            return soae
        if name in ('AllocObject', 'NewObject', 'NewObjectA', 'NewObjectV'):
            def new_obj(e):
                cls_h = e.arg(1)
                cname = self.objects.get(cls_h, {}).get('name', '?')
                o = {'kind': 'object', 'cls': cname, 'fields': {}, 'methods_set': {}}
                if name in ('NewObject', 'NewObjectA', 'NewObjectV'):
                    mid = e.arg(2)
                    args = self.varargs_from(3, va_ptr=e.arg(3) if name == 'NewObjectV' else 0,
                                             arr_ptr=e.arg(3) if name == 'NewObjectA' else 0)
                    o['init_args'] = [args[i] for i in range(6)]
                    o['ctor_sig'] = self.java_methods.get(mid, ('', '', ''))[2]
                e.ret(self.new_handle(o))
            return new_obj
        if name in ('GetObjectField', 'SetObjectField'):
            if name == 'GetObjectField':
                def gof(e):
                    o = self.objects.get(e.arg(1))
                    fname = self.java_fields.get(e.arg(2), ('', '?', ''))[1]
                    v = o.get('fields', {}).get(fname, 0) if o else 0
                    e.ret(v if isinstance(v, int) else (v or 0))
                return gof
            def sof(e):
                o = self.objects.get(e.arg(1))
                fname = self.java_fields.get(e.arg(2), ('', '?', ''))[1]
                if o:
                    o.setdefault('fields', {})[fname] = e.arg(3)
                e.ret(0)
            return sof
        if name.startswith('Get') and name.endswith('Field') and name not in ('GetFieldID', 'GetObjectField'):
            def gif(e, name=name):
                o = self.objects.get(e.arg(1))
                fname = self.java_fields.get(e.arg(2), ('', '?', ''))[1]
                if o:
                    v = o.get('fields', {}).get(fname)
                    if v is None and name.startswith('GetStatic'):
                        cname = o.get('name') or o.get('cls') or self.java_fields.get(e.arg(2), ('', '', ''))[0]
                        v = self.static_field_defaults.get(cname, {}).get(fname, 0)
                else:
                    cname = self.java_fields.get(e.arg(2), ('', '', ''))[0]
                    v = self.static_field_defaults.get(cname, {}).get(fname, 0)
                if name in ('GetFloatField', 'GetDoubleField'):
                    e.ret_double(0.0)
                elif isinstance(v, int):
                    e.ret(v & 0xffffffffffffffff)
                else:
                    e.ret(0)
            return gif
        if name.startswith('Set') and name.endswith('Field') and name not in ('SetObjectField',):
            def sif(e, name=name):
                o = self.objects.get(e.arg(1))
                fname = self.java_fields.get(e.arg(2), ('', '?', ''))[1]
                if o:
                    o.setdefault('fields', {})[fname] = e.arg(3)
                e.ret(0)
            return sif
        if name.startswith('GetStatic') and name.endswith('Field'):
            return lambda e: e.ret(0)
        if name.startswith('SetStatic'):
            return lambda e: e.ret(0)
        if name == 'GetObjectClass':
            def goc(e):
                o = self.objects.get(e.arg(1))
                cls = o.get('cls', 'java/lang/Object') if o else 'java/lang/Object'
                e.ret(self.make_class(cls))
            return goc
        if name == 'RegisterNatives':
            def regn(e):
                cls_h = e.arg(1)
                cname = self.objects.get(cls_h, {}).get('name', '?')
                ptr, n = e.arg(2), e.arg(3)
                for i in range(n):
                    namep = e.r64(ptr + i * 24)
                    sigp = e.r64(ptr + i * 24 + 8)
                    fnp = e.r64(ptr + i * 24 + 16)
                    mname = e.cstr(namep)
                    msig = e.cstr(sigp)
                    self.registered[(cname, mname, msig)] = fnp
                    print(f'[RegisterNatives] {cname}.{mname}{msig} -> {hex(fnp)}')
                e.ret(0)
            return regn
        if name == 'GetJavaVM':
            def gvm(e):
                e.w64(e.arg(1), self.vm_ptr)
                e.ret(0)
            return gvm
        if name in ('NewGlobalRef', 'NewLocalRef', 'NewWeakGlobalRef'):
            return lambda e: e.ret(e.arg(1))
        if name in ('DeleteGlobalRef', 'DeleteLocalRef', 'DeleteWeakGlobalRef', 'ExceptionClear', 'MonitorEnter', 'MonitorExit', 'PushLocalFrame'):
            return lambda e: e.ret(0)
        if name in ('ExceptionOccurred', 'ExceptionCheck'):
            return lambda e: e.ret(0)
        if name in ('PopLocalFrame',):
            return lambda e: e.ret(e.arg(1))
        if name == 'IsSameObject':
            return lambda e: e.ret(int(e.arg(1) == e.arg(2)))
        if name.startswith('Call'):
            return self._make_call_handler(name)
        # 兜底
        def fallback(e, name=name):
            e.log_lines.append(f'[JNI unimplemented {name}] args=' + ','.join(hex(e.arg(i)) for i in range(5)))
            e.ret(0)
        return fallback

    def _make_call_handler(self, name):
        # 解析 Call<Type>Method / CallStatic<Type>Method 及 V/A 变体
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
            mname = minfo[1]
            sig = minfo[2]
            va = e.arg(3) if suffix == 'V' else 0
            arr = e.arg(3) if suffix == 'A' else 0
            args = self.varargs_from(arg_start, va_ptr=va, arr_ptr=arr, sig=sig)
            # 处理浮点参数返回值
            clean_args = []
            for a in args:
                if isinstance(a, tuple) and a[0] in ('double_bits', 'float_bits'):
                    clean_args.append(a[1])
                else:
                    clean_args.append(a)
            args = clean_args

            line = f'{cname}.{mname}{sig} recv={self.obj_str(obj)} args0={self.obj_str(args[0]) if args else None}'
            self.trace_java_calls.append(line)
            res = self._exec_java_semantics(e, obj, cname, mname, sig, args, ret_kind)
            if ret_kind in ('Float', 'Double') and not isinstance(res, float):
                if isinstance(res, int) and res != 0 and ret_kind == 'Double':
                    import struct as _s
                    e.ret_double(_s.unpack('<d', res.to_bytes(8, 'little'))[0])
                else:
                    e.ret_double(0.0)
            elif ret_kind == 'Void':
                e.ret(0)
            else:
                if isinstance(res, int):
                    # jint 返回时按符号扩展低 32 位（native 多数按 w0 使用）
                    e.ret(res & 0xFFFFFFFFFFFFFFFF)
                else:
                    e.ret(0)
        return h

    def _exec_java_semantics(self, e, obj, cname, mname, sig, args, ret_kind):
        """尽量还原常见 Java 方法语义，保证 native 拿到正确返回值。"""
        o = self.objects.get(obj) if obj else None
        # 1) 对象字段/返回值语义（如 KXGSResult.a() 取 byte[]）
        if o and o['kind'] == 'object':
            o.setdefault('methods_set', {})
            o.setdefault('fields', {})
            # setter 形式：参数 (Type) 且名字像设置 → 存 fields[mname]
            params = sig.split(')')[0].strip('(') if ')' in sig else ''
            ret_t = sig.split(')')[-1] if ')' in sig else 'V'
            if ret_t == 'V' and args and params:
                # 按位置存到 fields（用 param 名标记）
                o['fields'].setdefault('pos_' + mname, []).append(args[0])
                o['methods_set'][mname] = args[0]
            if mname in o['methods_set'] and not args:
                return o['methods_set'][mname]
            if mname in o['fields'] and not args:
                v = o['fields'][mname]
                return v if isinstance(v, int) else 0
            # 如果构造参数可匹配（如 KXGSResult(byte[], int)）：a() 返回 byte[]、b() 返回 int 由后续补丁精确指定
        # 2) String.getBytes()
        if o and o.get('kind') == 'string' and mname == 'getBytes':
            return self.make_bytes(o['value'].encode('utf-8'))
        # 3) 静态 Base64
        if mname == 'encodeToString' and args:
            import base64
            data = self.get_bytes_of(args[0])
            flags = args[1] if len(args) > 1 else 0
            if flags & 2:  # NO_WRAP
                b64 = base64.b64encode(data).decode()
            else:
                b64 = base64.b64encode(data).decode()
            return self.make_string(b64)
        if mname == 'decode' and args:
            import base64
            data = self.get_bytes_of(args[0])
            try:
                return self.make_bytes(base64.b64decode(data))
            except Exception:
                return self.make_bytes(b'')
        # 默认：记录并返回 0
        if ret_kind in ('Float', 'Double'):
            e.ret_double(0.0)
        return 0
