"""纯离线 Weapon kas 生成器（libw.so W.pr(99999, 2, len*2, oriString)）。

运行时不依赖手机、快手 APP 进程或 Frida。
前置条件：work/sos/libw_fixed.so 为从手机 libw.so 还原 CRLF（\\r\\n -> \\n）后的完整 ELF。
已在 24/24 组真机抓包 (path, __NS_sig3, kaw) -> kas 上逐字节对拍通过。
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import ks_paths
from uninative import UnicornEnv
from jnienv import JNIRuntime


class KasSigner:
    """离线 kas 计算器（单实例初始化一次后可连续多次计算）。"""

    def __init__(self, so_path=None, sys_props=None):
        so_path = so_path or ks_paths.so_path('libw_fixed.so')
        self.e = UnicornEnv(verbose=False)
        if sys_props:
            self.e.sys_props = dict(sys_props)
        self.jni = JNIRuntime(self.e)
        self.e.jni = self.jni
        self.e.load_library(so_path, 'libw.so')
        self.e.run_init_arrays()
        self.base = self.e.libs['libw.so']['base']
        r = self.e.call_function(self.base + 0xba20, (self.jni.vm_ptr, 0), max_insn=200_000_000)
        if r != 0x10004:
            raise RuntimeError(f'libw JNI_OnLoad failed: {hex(r)}')
        self.fn_pr = self.jni.registered[('com/kuaishou/weapon/jni/W', 'pr', '(IIILjava/lang/String;)Ljava/lang/String;')]
        self.cls_h = self.jni.make_class('com/kuaishou/weapon/jni/W')

    def pr(self, cmd, mode, third, text):
        js = self.jni.make_string(text)
        ret = self.e.call_function(self.fn_pr, (self.jni.env_ptr, self.cls_h, cmd, mode, third, js), max_insn=100_000_000)
        o = self.jni.objects.get(ret)
        if not o:
            return ''
        if 'value' in o and o['value'] is not None:
            return o['value']
        if 'init_args' in o:
            raw = self.jni.get_bytes_of(o['init_args'][0])
            return raw.decode('utf-8', 'replace')
        return ''

    def kas(self, ori_string):
        """输入 oriString = encodedPath + sig3 + kaw，输出 34 位 kas 字符串。"""
        return self.pr(99999, 2, len(ori_string) * 2, ori_string)


if __name__ == '__main__':
    k = KasSigner()
    print('hello ->', k.kas('hello_kas_123'))
