"""纯离线 KXGS（__NS_xfalcon）签名器。

通过 Unicorn ARM64 模拟器在本机直接执行快手 libksxgs.so 及其自带 bitcode VM：
  - 加载本地 .so，执行 JNI_OnLoad 注册 native 方法；
  - 通过 Python 实现的 JNIEnv / AssetManager 读取本地 APK 中内置的 bitcode 文件；
  - 调用 GNative.a 初始化内置 bitcode 实例，再调用 GNative.b 生成完整 259 字节 xfalcon。

运行时不依赖 Android 手机、快手 APP 进程或 Frida。仅需本地保留：
  - work/sos/libksxgs.so
  - work/apks/nebula_base.apk （提供 assets/seg_res/<uuid> 两个内置 bitcode 文件）
"""
import json
import os
import zipfile

from uninative import UnicornEnv
from jnienv import JNIRuntime

_PKG = 'com.kuaishou.nebula'

# KXGSConst 中内置的两个 bitcode uuid（F0 / G0）
DEFAULT_VM_BIZ_ID = '7c4a8d3f-b9e2-4f1a-8c7d-9e5b3a2f6d18'
BUILTIN_BCS = [
    {
        'uuid': '2f3e68b0-9a52-4f53-9109-7ea8e9dbe89a',
        'version': 0,
        'bits': 32,
        'cdn_url': '',
        'file_md5': '',
        'vm_bc_path': '',
    },
    {
        'uuid': DEFAULT_VM_BIZ_ID,
        'version': 0,
        'bits': 32,
        'cdn_url': '',
        'file_md5': '',
        'vm_bc_path': '',
    },
]


class _XgsJNI(JNIRuntime):
    """针对 libksxgs.so 所需 JNI 语义的最小 Android 运行时。"""

    def _exec_java_semantics(self, e, obj, cname, mname, sig, args, ret_kind):
        o = self.objects.get(obj) if obj else None
        if mname == 'getPackageName':
            return self.make_string(_PKG)
        if mname == 'getAssets':
            return self.new_handle({'kind': 'object', 'cls': 'android/content/res/AssetManager', 'fields': {}})
        if mname in ('getPackageCodePath', 'getPackageResourcePath'):
            return self.make_string(f'/data/app/{_PKG}-1/base.apk')
        if mname in ('getFilesDir', 'getCacheDir', 'getDir', 'getExternalFilesDir'):
            sub = 'cache' if mname == 'getCacheDir' else 'files'
            return self.new_handle({'kind': 'object', 'cls': 'java/io/File', 'fields': {'path': f'/data/data/{_PKG}/{sub}'}})
        if mname in ('getAbsolutePath', 'getPath', 'getCanonicalPath') and o and o.get('cls') == 'java/io/File':
            return self.make_string(o['fields'].get('path', f'/data/data/{_PKG}/files'))
        if mname == 'getApplicationInfo':
            return self.new_handle({'kind': 'object', 'cls': 'android/content/pm/ApplicationInfo', 'fields': {
                'dataDir': self.make_string(f'/data/data/{_PKG}'),
                'sourceDir': self.make_string(f'/data/app/{_PKG}-1/base.apk'),
                'nativeLibraryDir': self.make_string(f'/data/app/{_PKG}-1/lib/arm64'),
            }})
        if mname == 'getApplicationContext':
            return obj
        if mname == 'getString' and args:
            a0 = self.objects.get(args[0])
            if a0 and a0.get('kind') == 'string':
                return args[0]
            return self.make_string('')
        if o and o.get('kind') == 'string':
            s = o['value']
            if mname == 'length':
                return len(s)
            if mname == 'equals' and args:
                a0 = self.objects.get(args[0])
                return int(bool(a0 and a0.get('kind') == 'string' and a0['value'] == s))
            if mname == 'isEmpty':
                return int(len(s) == 0)
            if mname == 'toString':
                return obj
            if mname == 'charAt' and args:
                return ord(s[args[0]]) if args[0] < len(s) else 0
        if mname == 'getProperty' and args:
            a0 = self.objects.get(args[0])
            k = a0.get('value') if a0 and a0.get('kind') == 'string' else ''
            return self.make_string({'os.arch': 'aarch64'}.get(k, ''))
        if mname == 'currentTimeMillis':
            return 1767000000000
        return super()._exec_java_semantics(e, obj, cname, mname, sig, args, ret_kind)


class XgsSigner:
    """可复用的离线 __NS_xfalcon 签名器（单实例初始化一次后可连续多次签名）。"""

    def __init__(self, so_path=None, apk_path=None, sys_props=None):
        import ks_paths
        so_path = so_path or ks_paths.so_path('libksxgs.so')
        apk_path = apk_path or ks_paths.mini_apk_path()

        # 将两个内置 bitcode 直接预提取为虚拟文件，避免外部 zip 依赖顺序问题
        self.e = UnicornEnv(verbose=False)
        if sys_props:
            self.e.sys_props = dict(sys_props)
        self.e.apk_path = apk_path
        self.jni = _XgsJNI(self.e)
        self.e.jni = self.jni
        self.e.load_library(so_path, 'libksxgs.so')
        self.e.run_init_arrays()
        self.base = self.e.libs['libksxgs.so']['base']

        r = self.e.call_function(self.base + 0x29048, (self.jni.vm_ptr, 0), max_insn=200_000_000)
        if r != 0x10004:
            raise RuntimeError(f'libksxgs JNI_OnLoad failed: {hex(r)}')

        cls_name = 'com/kuaishou/security/xgs/logic/base/GNative'
        self.cls_h = self.jni.make_class(cls_name)
        self.ctx_h = self.jni.new_handle({'kind': 'object', 'cls': 'android/content/Context', 'fields': {}})
        self.fn_a = self.jni.registered[(cls_name, 'a', '(Landroid/content/Context;Ljava/lang/String;)[Ljava/lang/String;')]
        self.fn_b = self.jni.registered[(cls_name, 'b', '(Ljava/lang/String;[BI)[B')]

        # 执行 GNative.a 初始化内置 bitcode VM
        json_str = json.dumps(BUILTIN_BCS, separators=(',', ':'))
        jstr = self.jni.make_string(json_str)
        ra = self.e.call_function(self.fn_a, (self.jni.env_ptr, self.cls_h, self.ctx_h, jstr), max_insn=500_000_000)
        oa = self.jni.objects.get(ra)
        if not oa or oa.get('kind') != 'array':
            raise RuntimeError('GNative.a returned non-array')
        self.init_results = []
        for it in oa['items']:
            io = self.jni.objects.get(it)
            s = io.get('value', '') if io else ''
            self.init_results.append(s)
        # 确保返回形如 "<uuid>|1"
        for s in self.init_results:
            if not s.endswith('|1'):
                raise RuntimeError(f'GNative.a bitcode init failed: {self.init_results}')

    def xfalcon_bytes(self, data, vm_biz_id=DEFAULT_VM_BIZ_ID, max_out_len=2096):
        """计算 __NS_xfalcon，返回 259 字节 ASCII（形如 b'HUDR_...$TE_...'）。"""
        if isinstance(data, str):
            data = data.encode('utf-8')
        ks = self.jni.make_string(vm_biz_id)
        ib = self.jni.make_bytes(data)
        rb = self.e.call_function(self.fn_b, (self.jni.env_ptr, self.cls_h, ks, ib, max_out_len), max_insn=500_000_000)
        return self.jni.get_bytes_of(rb)

    def xfalcon(self, data, vm_biz_id=DEFAULT_VM_BIZ_ID):
        return self.xfalcon_bytes(data, vm_biz_id).decode('ascii')


if __name__ == '__main__':
    s = XgsSigner()
    print('init_results:', s.init_results)
    print('xfalcon(a):', s.xfalcon(b'a'))
