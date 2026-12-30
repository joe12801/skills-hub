# -*- coding: utf-8 -*-
"""快手极速版独立设备指纹生成与免短信 quickLogin 凭证绑定（v1.5.0）。

核心原则：
  1. 绝不在旧 api_st 上硬改 did —— 每个虚拟设备生成全新自洽的 did/oDid/rdid/egid/mod 与
     Android Build / 系统属性，并通过 quickLogin（历史账号快捷登录）让服务端在该新指纹上
     签发绑定的 api_st / api_client_salt / h5_st。
  2. 本模块【绝不包含任何短信发送或短信验证码登录接口】。硬编码白名单仅放行：
       - /rest/n/user/login/refreshQuickLoginToken （可选刷新，失败自动回退原 token）
       - /rest/n/user/login/quickLogin              （单次请求，绝不自动重试）
     遇到滑块 / 400023 / error_url 等风控验证立即停止并如实返回，绝不绕过。
  3. 不复用也不覆盖原登录项目的任何文件：全部凭证由调用方显式传入，绑定成功后由调用方决定
     是否原子落盘；绑定失败零落盘，不碰主号，不覆盖任何已有目录。
  4. RSA-2048（X.509 SubjectPublicKeyInfo 公钥 DER + PKCS#1 v1.5 SHA-256 签名）使用纯标准库实现，
     NAS venv 无需安装 cryptography 等第三方包。

与真机 APK（14.11.40.12202）对齐的关键细节（静态反汇编核实）：
  - did / oDid / rdid 格式为 ANDROID_ + 16 位小写 hex；egid 为 DFP + 61 位大写 hex（共 64 字符）。
  - kaw 取 WeaponHI.g(ctx) 官方硬编码兜底值（SP z_y_x_a 未写入时的默认值），避免所有子号共用
    旧手机缓存的个体 kaw；kas 由 libw.so 按 path+sig3+kaw 离线计算，对该 kaw 正常签名。
  - passport_account_image 取 WeaponHI.img 初始默认值 "R_I_N_I"（WeaponHI.dd 在本地尚无 VIMG_
    缓存时的官方返回），绝不共用旧设备的 VIMG_ 加密指纹串（VIMG_ 内含旧机特征且跨号同串即强关联）。
  - common_form 移除 pUid：pUid 实为 QCurrentUser.getPreUserId()（本机上一次登录的账号 ID），
    新虚拟设备无历史登录用户，真机逻辑 Laea/c.b 在为空时也是直接 remove("pUid")。
  - query_raw 重建使用 quote(v, safe='')（与真机括号编码 %28/%29、空格 %20 完全一致）；
    解析使用手写 split('&') / unquote（禁用 parse_qsl / unquote_plus，保留空值与 '+'）。
  - quickLogin 生产 Map（Lqlm/y / Lqlm/z -> LoginHelper.c）字段为：
       userId, quickloginToken（注意小写 l）, raw（毫秒时间戳字符串）, secret（SHA256withRSA(raw) Base64）
     可选 prefetchPhoneNumber（仅非空时附带）。refreshQuickLoginToken（Lklm/a;->Q）字段为：
       quickLoginToken（注意大写 L）, uid。
"""
import base64
import hashlib
import json
import math
import os
import random
import re
import secrets
import shutil
import sys
import tempfile
import time
import urllib.parse
from contextlib import contextmanager

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

# ---------------------------------------------------------------------------
# 常量与白名单
# ---------------------------------------------------------------------------

ALLOWED_LOGIN_PATHS = frozenset({
    '/rest/n/user/login/quickLogin',
    '/rest/n/user/login/refreshQuickLoginToken',
})
PATH_QUICK_LOGIN = '/rest/n/user/login/quickLogin'
PATH_REFRESH_QUICK = '/rest/n/user/login/refreshQuickLoginToken'

# WeaponHI.g(Context) 在 SP "z_y_x_a" 无缓存时返回的官方硬编码默认 kaw（公开常量，非用户凭据）
WEAPON_DEFAULT_KAW = 'MDAgOGjoRLeHCT6xRdsOAngNH4RQOdDTY7WVEbnxKJqLVJUDnvV26jVwacDZJjYLO8UzN8PYNaiJslgA'
# WeaponHI <clinit> 中 img 静态字段初始值（尚无 VIMG_ 缓存时 WeaponHI.dd 返回该占位）
WEAPON_FRESH_IMAGE = 'R_I_N_I'

# 明确的风控 / 二次验证结果码（命中立即停止，绝不继续后续登录或重试）
RISK_STOP_RESULTS = frozenset({400016, 400021, 400022, 400023, 46003})

FP_ID_KEYS = ('did', 'oDid', 'rdid', 'egid')
SC_RISK_MSG_KEYS = ('error_url', 'errorUrl', 'captchaUrl', 'captcha_url', 'verifyUrl', 'verify_url')

_TOKEN_SAVE_KEYS = (
    'passToken', 'kuaishou.api_st', 'kuaishou.h5_st', 'quickloginToken',
    'quickloginTokenExpireTime', 'kuaishou.api_client_salt', 'sid', 'user', 'result',
)

# ---------------------------------------------------------------------------
# 真实 Xiaomi / Redmi 机型模板（Android 11~13，Build 指纹与 MIUI 增量版本字母、SDK 严格自洽）
# ---------------------------------------------------------------------------

DEVICE_TEMPLATES = {
    'fuxi': {
        'brand': 'Xiaomi', 'manufacturer': 'Xiaomi', 'model': '2211133C',
        'device': 'fuxi', 'boardPlatform': 'kalama', 'hardware': 'qcom',
        'soc': 'Qualcomm Snapdragon 8 Gen 2', 'release': '13', 'sdk': '33',
        'buildId': 'TKQ1.220905.001', 'incremental': 'V14.0.31.0.TMCCNXM',
        'sw': 1080, 'sh': 2400, 'ddpi': 440, 'totalMemory': 11432,
        'note': '小米 13',
    },
    'cupid': {
        'brand': 'Xiaomi', 'manufacturer': 'Xiaomi', 'model': '2201123C',
        'device': 'cupid', 'boardPlatform': 'taro', 'hardware': 'qcom',
        'soc': 'Qualcomm Snapdragon 8 Gen 1', 'release': '12', 'sdk': '31',
        'buildId': 'SKQ1.211006.001', 'incremental': 'V13.0.42.0.SLCCNXM',
        'sw': 1080, 'sh': 2400, 'ddpi': 440, 'totalMemory': 7528,
        'note': '小米 12',
    },
    'mayfly': {
        'brand': 'Xiaomi', 'manufacturer': 'Xiaomi', 'model': '2206123SC',
        'device': 'mayfly', 'boardPlatform': 'taro', 'hardware': 'qcom',
        'soc': 'Qualcomm Snapdragon 8+ Gen 1', 'release': '12', 'sdk': '31',
        'buildId': 'SKQ1.211006.001', 'incremental': 'V13.0.12.0.SLTCNXM',
        'sw': 1080, 'sh': 2400, 'ddpi': 440, 'totalMemory': 11276,
        'note': '小米 12S',
    },
    'thyme': {
        'brand': 'Xiaomi', 'manufacturer': 'Xiaomi', 'model': 'M2102J2SC',
        'device': 'thyme', 'boardPlatform': 'kona', 'hardware': 'qcom',
        'soc': 'Qualcomm Snapdragon 870', 'release': '11', 'sdk': '30',
        'buildId': 'RKQ1.200826.002', 'incremental': 'V12.5.16.0.RGACNXM',
        'sw': 1080, 'sh': 2340, 'ddpi': 440, 'totalMemory': 7482,
        'note': '小米 10S',
    },
    'lisa': {
        'brand': 'Xiaomi', 'manufacturer': 'Xiaomi', 'model': '2107119BC',
        'device': 'lisa', 'boardPlatform': 'lito', 'hardware': 'qcom',
        'soc': 'Qualcomm Snapdragon 778G', 'release': '11', 'sdk': '30',
        'buildId': 'RKQ1.200826.002', 'incremental': 'V12.5.8.0.RKVCNXM',
        'sw': 1080, 'sh': 2400, 'ddpi': 440, 'totalMemory': 7524,
        'note': '小米 Civi',
    },
    'matisse': {
        'brand': 'Redmi', 'manufacturer': 'Xiaomi', 'model': '22041211C',
        'device': 'matisse', 'boardPlatform': 'mt6895', 'hardware': 'mt6895',
        'soc': 'MediaTek Dimensity 8100', 'release': '12', 'sdk': '31',
        'buildId': 'SP1A.210812.016', 'incremental': 'V13.0.21.0.SLNCNXM',
        'sw': 1080, 'sh': 2400, 'ddpi': 440, 'totalMemory': 7486,
        'note': 'Redmi K50',
    },
    'xaga': {
        'brand': 'Redmi', 'manufacturer': 'Xiaomi', 'model': '22041216C',
        'device': 'xaga', 'boardPlatform': 'mt6895', 'hardware': 'mt6895',
        'soc': 'MediaTek Dimensity 8100', 'release': '12', 'sdk': '31',
        'buildId': 'SP1A.210812.016', 'incremental': 'V13.0.13.0.SLOCNXM',
        'sw': 1080, 'sh': 2460, 'ddpi': 440, 'totalMemory': 7468,
        'note': 'Redmi Note 11T Pro',
    },
    'mondrian': {
        'brand': 'Redmi', 'manufacturer': 'Xiaomi', 'model': '23013RK75C',
        'device': 'mondrian', 'boardPlatform': 'taro', 'hardware': 'qcom',
        'soc': 'Qualcomm Snapdragon 8+ Gen 1', 'release': '13', 'sdk': '33',
        'buildId': 'TKQ1.220905.001', 'incremental': 'V14.0.27.0.TMNCNXM',
        'sw': 1440, 'sh': 3200, 'ddpi': 526, 'totalMemory': 11428,
        'note': 'Redmi K60',
    },
}

# 生成新 profile 时绝不改动的版本绑定键（与 salt / client_key / SO 版本一致）
IMMUTABLE_QUERY_KEYS = ('appver', 'ver', 'kcv', 'kpn')


# ---------------------------------------------------------------------------
# 基础工具与脱敏
# ---------------------------------------------------------------------------

def parse_query_pairs(qstr):
    """手写按 & 与首个 = 拆分并 unquote，保留空值与 '+'，返回 [(k, v), ...] 有序列表。"""
    out = []
    for part in str(qstr or '').split('&'):
        if not part:
            continue
        k, sep, v = part.partition('=')
        ku = urllib.parse.unquote(k)
        vu = urllib.parse.unquote(v) if sep else ''
        out.append((ku, vu))
    return out


def build_query_pairs(pairs):
    """与真机一致：quote(v, safe='')（括号 -> %28/%29，空格 -> %20）。"""
    return '&'.join(
        '%s=%s' % (urllib.parse.quote(str(k), safe=''), urllib.parse.quote(str(v), safe=''))
        for k, v in pairs
    )


def common_form_to_pairs(common_form):
    if isinstance(common_form, dict):
        return [(str(k), str(v)) for k, v in common_form.items()]
    out = []
    for item in common_form or []:
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            out.append((str(item[0]), str(item[1])))
    return out


def short_hash(value, salt=''):
    if value is None or value == '':
        return None
    return hashlib.sha256(('%s|%s' % (salt, value)).encode('utf-8')).hexdigest()[:12]


def mask_proxy_url(proxy):
    if not proxy:
        return ''
    p = str(proxy).strip()
    if p.lower() in ('direct', 'none'):
        return 'direct'
    try:
        sp = urllib.parse.urlsplit(p)
        if not sp.scheme or not sp.hostname:
            return '***'
        host = sp.hostname
        if ':' in host and not host.startswith('['):
            host = '[%s]' % host
        port = ':%d' % sp.port if sp.port else ''
        return '%s://%s%s' % (sp.scheme.lower(), host, port)
    except Exception:
        return '***'


def sanitize_text(text, extra_secrets=(), proxy=None, max_len=300):
    """清理任意异常/错误文本：去除所有敏感 token、kaw、代理密码与 URL query。"""
    s = str(text or '')
    for sec in extra_secrets:
        if sec and len(str(sec)) >= 4:
            s = s.replace(str(sec), '***')
    if proxy and proxy not in ('direct', 'none'):
        s = s.replace(str(proxy), mask_proxy_url(proxy))
        try:
            sp = urllib.parse.urlsplit(str(proxy))
            if sp.password:
                for pw in (sp.password, urllib.parse.unquote(sp.password),
                           urllib.parse.quote(urllib.parse.unquote(sp.password), safe='')):
                    if pw and len(pw) >= 2:
                        s = s.replace(pw, '***')
        except Exception:
            pass
    # 折叠空白并截断，防止携带换行日志或超长 payload
    s = re.sub(r'\s+', ' ', s).strip()
    return s[:max_len]


def sanitize_url_no_query(url):
    if not url or not isinstance(url, str):
        return None
    try:
        sp = urllib.parse.urlsplit(url)
        return '%s://%s%s' % (sp.scheme or 'https', sp.hostname or '', sp.path or '')
    except Exception:
        return None


def _find_nonempty_key(obj, keys, depth=0):
    if depth > 5:
        return None
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in keys and isinstance(v, str) and v.strip():
                return (k, v)
        for v in obj.values():
            if isinstance(v, (dict, list)):
                r = _find_nonempty_key(v, keys, depth + 1)
                if r:
                    return r
    elif isinstance(obj, list):
        for v in obj[:10]:
            r = _find_nonempty_key(v, keys, depth + 1)
            if r:
                return r
    return None


def is_risk_challenge(j):
    """判断响应是否触发滑块 / 二次安全验证 / 人脸等风控挑战（命中必须立即停止）。"""
    if not isinstance(j, dict):
        return False
    try:
        r = int(j.get('result'))
    except (TypeError, ValueError):
        r = None
    if r in RISK_STOP_RESULTS:
        return True
    hit = _find_nonempty_key(j, SC_RISK_MSG_KEYS)
    if hit:
        return True
    return False


@contextmanager
def _isolated_env(proxy=None):
    """隔离环境变量：防止外部 KS_API_ST / KS_API_SALT / KS_DATA_DIR / 代理等串号污染。"""
    keys = (
        'KS_API_ST', 'KS_API_SALT', 'KS_DATA_DIR', 'KS_PROFILE_PATH', 'KS_TOKENS_PATH',
        'KS_PROXY', 'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'http_proxy', 'https_proxy', 'all_proxy',
    )
    saved = {k: os.environ.get(k) for k in keys}
    try:
        for k in keys:
            os.environ.pop(k, None)
        p = (str(proxy).strip() if proxy else 'direct')
        os.environ['KS_PROXY'] = p if p.lower() not in ('none',) else 'direct'
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


# ---------------------------------------------------------------------------
# 纯标准库 RSA-2048（Miller-Rabin 素数生成 + PKCS#1 v1.5 SHA-256 + X.509 SPKI DER）
# ---------------------------------------------------------------------------

_SMALL_PRIMES = (
    3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41, 43, 47, 53, 59, 61, 67, 71, 73,
    79, 83, 89, 97, 101, 103, 107, 109, 113, 127, 131, 137, 139, 149, 151, 157, 163,
    167, 173, 179, 181, 191, 193, 197, 199, 211, 223, 227, 229, 233, 239, 241, 251,
    257, 263, 269, 271, 277, 281, 283, 293, 307, 311, 313, 317, 331, 337, 347, 349,
)

_SHA256_DER_PREFIX = bytes.fromhex('3031300d060960864801650304020105000420')


def _is_probable_prime(n, rounds=32):
    if n < 2:
        return False
    for p in _SMALL_PRIMES:
        if n == p:
            return True
        if n % p == 0:
            return False
    d = n - 1
    r = 0
    while d % 2 == 0:
        d //= 2
        r += 1
    # 固定小素数基 + 随机基混合，防止伪素数
    bases = [2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41, 43, 47, 53]
    for _ in range(max(0, rounds - len(bases))):
        bases.append(secrets.randbelow(n - 3) + 2)
    for a in bases:
        if a >= n - 1:
            continue
        x = pow(a, d, n)
        if x == 1 or x == n - 1:
            continue
        for _ in range(r - 1):
            x = pow(x, 2, n)
            if x == n - 1:
                break
        else:
            return False
    return True


def _gen_prime(bits):
    while True:
        cand = secrets.randbits(bits) | (1 << (bits - 1)) | (1 << (bits - 2)) | 1
        if _is_probable_prime(cand):
            return cand


def generate_rsa_keypair(bits=2048, e=65537):
    if bits < 1024 or bits % 2 != 0:
        raise ValueError('RSA bits 必须为不小于 1024 的偶数')
    half = bits // 2
    while True:
        p = _gen_prime(half)
        q = _gen_prime(half)
        if p == q:
            continue
        n = p * q
        if n.bit_length() != bits:
            continue
        phi = (p - 1) * (q - 1)
        if math.gcd(e, phi) != 1:
            continue
        d = pow(e, -1, phi)
        return {'n': n, 'e': e, 'd': d, 'bits': bits}


def _der_len(length):
    if length < 0x80:
        return bytes([length])
    b = length.to_bytes((length.bit_length() + 7) // 8, 'big')
    return bytes([0x80 | len(b)]) + b


def _der_tlv(tag, body):
    return bytes([tag]) + _der_len(len(body)) + body


def _der_int(val):
    b = int(val).to_bytes(max(1, (int(val).bit_length() + 7) // 8), 'big')
    if b[0] & 0x80:
        b = b'\x00' + b
    return _der_tlv(0x02, b)


def _der_seq(*items):
    return _der_tlv(0x30, b''.join(items))


def public_key_spki_der(n, e):
    rsa_pub = _der_seq(_der_int(n), _der_int(e))
    alg_id = bytes.fromhex('300d06092a864886f70d0101010500')  # rsaEncryption OID + NULL
    bit_string = _der_tlv(0x03, b'\x00' + rsa_pub)
    return _der_seq(alg_id, bit_string)


def public_key_spki_b64(keypair):
    return base64.b64encode(public_key_spki_der(keypair['n'], keypair['e'])).decode('ascii')


def rsa_sha256_sign_b64(keypair, message_str):
    """PKCS#1 v1.5 + SHA-256 签名，返回标准 Base64。"""
    k = (keypair['bits'] + 7) // 8
    t = _SHA256_DER_PREFIX + hashlib.sha256(message_str.encode('utf-8')).digest()
    ps_len = k - len(t) - 3
    if ps_len < 8:
        raise ValueError('RSA 密钥长度不足以签名')
    em = b'\x00\x01' + b'\xff' * ps_len + b'\x00' + t
    m = int.from_bytes(em, 'big')
    sig = pow(m, keypair['d'], keypair['n']).to_bytes(k, 'big')
    return base64.b64encode(sig).decode('ascii')


# ---------------------------------------------------------------------------
# 指纹 profile 生成
# ---------------------------------------------------------------------------

def _build_props_for(t):
    fp = '%s/%s/%s:%s/%s/%s:user/release-keys' % (
        t['brand'], t['device'], t['device'], t['release'], t['buildId'], t['incremental'])
    return fp, {
        'MODEL': t['model'],
        'BRAND': t['brand'],
        'DEVICE': t['device'],
        'PRODUCT': t['device'],
        'MANUFACTURER': t['manufacturer'],
        'HARDWARE': t['hardware'],
        'FINGERPRINT': fp,
        'BOARD': t['device'],
        'DISPLAY': t['buildId'],
        'ID': t['buildId'],
        'TAGS': 'release-keys',
        'TYPE': 'user',
        'HOST': 'builder',
        'USER': 'builder',
        'RELEASE': t['release'],
        'CODENAME': 'REL',
        'SDK': str(t['sdk']),
    }


def _sys_props_for(t, fp):
    return {
        'ro.build.version.sdk': str(t['sdk']),
        'ro.build.version.release': t['release'],
        'ro.product.model': t['model'],
        'ro.product.brand': t['brand'],
        'ro.product.manufacturer': t['manufacturer'],
        'ro.product.device': t['device'],
        'ro.product.name': t['device'],
        'ro.hardware': t['hardware'],
        'ro.board.platform': t['boardPlatform'],
        'ro.build.fingerprint': fp,
        'ro.build.id': t['buildId'],
        'ro.build.display.id': t['buildId'],
        'ro.build.tags': 'release-keys',
        'ro.build.type': 'user',
    }


def list_templates():
    out = []
    for name, t in DEVICE_TEMPLATES.items():
        mod = '%s(%s)' % (t['brand'], t['model'])
        out.append({
            'template': name, 'note': t.get('note', ''), 'mod': mod,
            'release': t['release'], 'sdk': int(t['sdk']),
            'boardPlatform': t['boardPlatform'], 'soc': t['soc'],
            'sw': t['sw'], 'sh': t['sh'], 'ddpi': t['ddpi'],
        })
    return out


def _rand_hex_upper(n):
    alphabet = '0123456789ABCDEF'
    return ''.join(secrets.choice(alphabet) for _ in range(n))


def _rand_android_id():
    return 'ANDROID_' + secrets.token_hex(8)


def extract_fp_values(profile):
    """提取 profile 中的指纹标识（供撞车检查或内部比对；调用方输出前需哈希脱敏）。"""
    q = dict(parse_query_pairs((profile or {}).get('query_raw') or ''))
    return {
        'did': q.get('did', ''),
        'oDid': q.get('oDid', ''),
        'rdid': q.get('rdid', ''),
        'egid': q.get('egid', ''),
        'mod': q.get('mod', ''),
        'kaw': (profile or {}).get('kaw', ''),
    }


def generate_profile(base_profile, template='auto', now_ms=None):
    """基于已验证 base_profile 生成全新独立设备 profile（纯本地，零网络，不改 base_profile）。"""
    if not isinstance(base_profile, dict):
        raise ValueError('base_profile 必须是 dict')
    for k in ('host', 'query_raw', 'common_form'):
        if k not in base_profile:
            raise ValueError('base_profile 缺少必需字段: %s' % k)

    if template in (None, '', 'auto'):
        tpl_name = sorted(DEVICE_TEMPLATES.keys())[secrets.randbelow(len(DEVICE_TEMPLATES))]
    else:
        tpl_name = str(template).strip()
    if tpl_name not in DEVICE_TEMPLATES:
        raise ValueError('未知机型模板 %r，可选: %s' % (tpl_name, ', '.join(sorted(DEVICE_TEMPLATES.keys()))))

    t = DEVICE_TEMPLATES[tpl_name]
    now_ms = int(now_ms or int(time.time() * 1000))
    mod = '%s(%s)' % (t['brand'], t['model'])
    fp, build_props = _build_props_for(t)
    sys_props = _sys_props_for(t, fp)

    updates = {
        'did': _rand_android_id(),
        'oDid': _rand_android_id(),
        'rdid': _rand_android_id(),
        'egid': 'DFP' + _rand_hex_upper(61),
        'mod': mod,
        'boardPlatform': t['boardPlatform'],
        'socName': t['soc'],
        'androidApiLevel': str(t['sdk']),
        'sys': 'ANDROID_' + t['release'],
        'sh': str(t['sh']),
        'sw': str(t['sw']),
        'ddpi': str(t['ddpi']),
        'sbh': str(int(round(24 * t['ddpi'] / 160.0))),
        'totalMemory': str(t['totalMemory']),
        # did_gt（did 生成时间）取 2~20 天前的合理过去时刻，避免整批同刻生成
        'did_gt': str(now_ms - secrets.randbelow(19 * 86400000) - 2 * 86400000),
        'cold_launch_time_ms': str(now_ms - secrets.randbelow(90000) - 2000),
    }

    orig_pairs = parse_query_pairs(base_profile['query_raw'])
    orig_map = dict(orig_pairs)
    new_pairs = []
    seen = set()
    for k, v in orig_pairs:
        if k in updates:
            new_pairs.append((k, updates[k]))
            seen.add(k)
        else:
            new_pairs.append((k, v))
            seen.add(k)
    for k, v in updates.items():
        if k not in seen:
            new_pairs.append((k, v))

    new_q_raw = build_query_pairs(new_pairs)
    new_q_map = dict(parse_query_pairs(new_q_raw))
    for k in IMMUTABLE_QUERY_KEYS:
        if k in orig_map:
            assert new_q_map.get(k) == orig_map[k], '不可变版本键被意外修改: %s' % k

    # common_form：移除 pUid（历史 preUserId）与任何 token 类字段，passport_account_image 设为官方新设备初始值
    cf_pairs = common_form_to_pairs(base_profile['common_form'])
    drop_keys = {'pUid', 'token', 'kuaishou.api_st'}
    new_cf = []
    has_img = False
    for k, v in cf_pairs:
        if k in drop_keys:
            continue
        if k == 'passport_account_image':
            new_cf.append(['passport_account_image', WEAPON_FRESH_IMAGE])
            has_img = True
        else:
            new_cf.append([k, v])
    if not has_img:
        new_cf.append(['passport_account_image', WEAPON_FRESH_IMAGE])

    prof = {
        'host': base_profile['host'],
        'query_raw': new_q_raw,
        'common_form': new_cf,
        'kaw': WEAPON_DEFAULT_KAW,
        'base_headers': dict(base_profile.get('base_headers') or {}),
        'device_name': mod,
        'build_props': build_props,
        'sys_props': sys_props,
        'fingerprint_meta': {
            'generator': 'ks_fingerprint.py',
            'version': 1,
            'template': tpl_name,
            'note': t.get('note', ''),
            'createdAtMs': now_ms,
            'kawMode': 'weapon_default',
            'passportImageMode': 'fresh_R_I_N_I',
        },
    }
    if base_profile.get('init_cookies') is not None:
        # 初始 Cookie 仅保留空 __NSWJ（避免带入 base 的旧 region_ticket），由登录会话响应自动补齐
        prof['init_cookies'] = '__NSWJ='
    return prof


# ---------------------------------------------------------------------------
# 本地受限客户端：只允许 quickLogin / refreshQuickLoginToken 两个 POST 路径
# ---------------------------------------------------------------------------

class _RestrictedLoginClient:
    """包装 NebulaApiClient，强制：
      - 仅允许白名单两个登录路径的 POST form 请求；
      - 绝不携带 api_client_salt / __NStokensig 或 kuaishou.api_st Cookie（未登录态）；
      - Cookie 仅维护 region_ticket / __NSWJ（__NSWJ 空值键始终保留）；
      - 独立临时目录隔离，关闭后自动清理临时目录与 Session。
    """

    def __init__(self, profile, cookies=None, proxy=None):
        self._proxy = (str(proxy).strip() if proxy else 'direct')
        if self._proxy.lower() in ('none',):
            self._proxy = 'direct'
        self.cookies = {'__NSWJ': ''}
        for k, v in (cookies or {}).items():
            if k == 'region_ticket' and v:
                self.cookies[k] = str(v)
            elif k == '__NSWJ' and v is not None:
                self.cookies['__NSWJ'] = str(v)
        self._tmp_dir = tempfile.mkdtemp(prefix='ks_fp_login_')
        try:
            if os.name != 'nt':
                os.chmod(self._tmp_dir, 0o700)
        except OSError:
            pass
        self._prof_path = os.path.join(self._tmp_dir, 'login_device_profile.json')
        self._client = None
        try:
            with open(self._prof_path, 'w', encoding='utf-8') as f:
                json.dump(profile, f, ensure_ascii=False)
            with _isolated_env(self._proxy):
                from ks_coins import NebulaApiClient
                self._client = NebulaApiClient(
                    data_dir=self._tmp_dir,
                    profile_path=self._prof_path,
                    tokens_path=os.path.join(self._tmp_dir, '_no_tokens_.json'),
                )
            self._client.api_st = ''
            self._client.api_client_salt = ''
            self._sync_cookies()
            # trust_env=False 在 ks_coins 内对 direct 或显式 proxy 已设置；兜底强制关闭环境代理读取
            self._client.http.trust_env = False
        except Exception:
            self.close()
            raise

    def _sync_cookies(self):
        c = {'__NSWJ': self.cookies.get('__NSWJ', '')}
        if self.cookies.get('region_ticket'):
            c['region_ticket'] = self.cookies['region_ticket']
        self._client.cookies = c

    def post_form(self, path, form):
        if path not in ALLOWED_LOGIN_PATHS:
            raise RuntimeError('安全白名单拒绝非 quickLogin 接口: %s' % path)
        form_pairs = [(str(k), str(v)) for k, v in (form or [])]
        secrets_to_mask = [v for _k, v in form_pairs if v and len(str(v)) >= 12]
        with _isolated_env(self._proxy):
            # 每次调用前再次清零 salt/api_st，确保绝不附加 __NStokensig 或 api_st Cookie
            self._client.api_st = ''
            self._client.api_client_salt = ''
            self._sync_cookies()
            sc, j = self._client.api('POST', path, form=form_pairs)
        for k, v in list(self._client.cookies.items()):
            if k in ('region_ticket', '__NSWJ') and v is not None:
                self.cookies[k] = str(v)
        self.cookies['__NSWJ'] = self.cookies.get('__NSWJ', '')
        # 仅返回脱敏可用结果给上层；上层绝不直接序列化原始 j 中的敏感字段
        return sc, j, secrets_to_mask

    def close(self):
        try:
            if self._client is not None:
                self._client.http.close()
        except Exception:
            pass
        try:
            shutil.rmtree(self._tmp_dir, ignore_errors=True)
        except Exception:
            pass

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False


# ---------------------------------------------------------------------------
# 免短信 quickLogin 绑定 / 重绑定
# ---------------------------------------------------------------------------

def load_source_tokens(from_dir=None, tokens_path=None):
    p = tokens_path or (os.path.join(from_dir, 'login_tokens.json') if from_dir else None)
    if not p or not os.path.isfile(p):
        return None, p
    try:
        with open(p, encoding='utf-8') as f:
            obj = json.load(f)
        return (obj if isinstance(obj, dict) else {}), p
    except Exception:
        return None, p


def load_source_cookies(from_dir=None, cookies_path=None):
    p = cookies_path or (os.path.join(from_dir, 'login_cookies.json') if from_dir else None)
    if p and os.path.isfile(p):
        try:
            with open(p, encoding='utf-8') as f:
                obj = json.load(f)
            if isinstance(obj, dict):
                return {str(k): str(v) for k, v in obj.items()
                        if k in ('region_ticket', '__NSWJ') and v is not None}
        except Exception:
            pass
    return {}


def bind_with_quicklogin(profile, tokens, cookies=None, proxy=None, refresh=True,
                         prefetch_phone=None, include_public_key=False, client_factory=None):
    """用新指纹 profile 执行免短信 quickLogin，换取服务端在该指纹上签发的 token。

    返回值均为脱敏可 JSON 序列化 dict；成功时额外包含内部键 '_artifacts'（含明文 profile/tokens/cookies，
    仅供调用方原子落盘使用，打印前必须剔除！）。失败绝不返回 _artifacts。
    """
    tokens = tokens if isinstance(tokens, dict) else {}
    quick_token = str(tokens.get('quickloginToken') or '').strip()
    user_obj = tokens.get('user') if isinstance(tokens.get('user'), dict) else {}
    uid = str(user_obj.get('user_id') or tokens.get('uid') or '').strip()
    source_user_name = str(user_obj.get('user_name') or '').strip()[:32] or None

    result_base = {
        'method': 'quickLogin',
        'smsSent': False,
        'smsApisIncluded': False,
        'refreshEnabled': bool(refresh),
        'proxy': mask_proxy_url(proxy) if proxy else 'direct',
        'profileFpHash': {k: short_hash(v, 'fp:' + k) for k, v in extract_fp_values(profile).items()},
    }

    if not quick_token or not uid:
        return dict(result_base, ok=False, stage='precheck', networkRequestsSent=0,
                    error='源凭证缺少 quickloginToken 或 user.user_id（不发短信，无法免短信快捷登录）')

    # 防止把已登录的 api_st 误塞进登录请求公共表单或 Cookie
    for k, v in common_form_to_pairs(profile.get('common_form')):
        if k in ('token', 'kuaishou.api_st') and v:
            return dict(result_base, ok=False, stage='precheck', networkRequestsSent=0,
                        error='profile.common_form 含登录态字段 %s，拒绝用于未登录绑定' % k)

    factory = client_factory or _RestrictedLoginClient
    network_sent = 0
    refresh_attempted = False
    refresh_ok = False
    refresh_result_code = None

    try:
        with factory(profile, cookies=cookies or {}, proxy=proxy) as cli:
            # 1) 可选 refreshQuickLoginToken（复刻 Lqlm/z + onErrorReturn：普通失败回退原 token）
            if refresh:
                refresh_attempted = True
                try:
                    sc, j, secs = cli.post_form(PATH_REFRESH_QUICK, [
                        ('quickLoginToken', quick_token),
                        ('uid', uid),
                    ])
                    network_sent += 1
                    refresh_result_code = j.get('result') if isinstance(j, dict) else None
                    if is_risk_challenge(j):
                        return dict(
                            result_base, ok=False, stage='refreshQuickLoginToken', networkRequestsSent=network_sent,
                            refreshAttempted=True, refreshOk=False, refreshResult=refresh_result_code,
                            riskChallenge=True, stoppedForRisk=True,
                            error='刷新 quickLoginToken 触发风控验证，已按红线立即停止（未继续 quickLogin）',
                            httpStatus=sc,
                        )
                    if isinstance(j, dict) and j.get('result') == 1 and j.get('quickLoginToken'):
                        quick_token = str(j['quickLoginToken'])
                        refresh_ok = True
                except Exception as e:
                    # 与真机 onErrorReturn 一致：网络异常/超时回退原始 quickLoginToken 继续 quickLogin
                    network_sent += 1
                    refresh_ok = False
                    refresh_result_code = None

            # 2) 单次 quickLogin（绝不重试）
            keypair = generate_rsa_keypair(2048)
            raw_ms = str(int(time.time() * 1000))
            secret_b64 = rsa_sha256_sign_b64(keypair, raw_ms)
            form = [
                ('userId', uid),
                ('quickloginToken', quick_token),
                ('raw', raw_ms),
                ('secret', secret_b64),
            ]
            if prefetch_phone:
                form.append(('prefetchPhoneNumber', str(prefetch_phone)))
            if include_public_key:
                form.append(('publicKey', public_key_spki_b64(keypair)))

            try:
                sc, j, form_secrets = cli.post_form(PATH_QUICK_LOGIN, form)
            except Exception as e:
                network_sent += 1
                return dict(
                    result_base, ok=False, stage='quickLogin', networkRequestsSent=network_sent,
                    refreshAttempted=refresh_attempted, refreshOk=refresh_ok, refreshResult=refresh_result_code,
                    error='quickLogin 网络异常已停止（未重试）: %s' % sanitize_text(
                        '%s: %s' % (type(e).__name__, e), extra_secrets=(quick_token,), proxy=proxy),
                )
            network_sent += 1

            if not isinstance(j, dict):
                return dict(
                    result_base, ok=False, stage='quickLogin', networkRequestsSent=network_sent,
                    refreshAttempted=refresh_attempted, refreshOk=refresh_ok, refreshResult=refresh_result_code,
                    httpStatus=sc, error='quickLogin 返回非 JSON 响应（http=%s），未写入任何凭证' % sc,
                )

            r_code = j.get('result')
            api_st = j.get('kuaishou.api_st') or ''
            api_salt = j.get('kuaishou.api_client_salt') or ''

            if r_code == 1 and api_st and api_salt:
                resp_user = j.get('user') if isinstance(j.get('user'), dict) else {}
                resp_uid = str(resp_user.get('user_id') or uid)
                if resp_uid != str(uid):
                    return dict(
                        result_base, ok=False, stage='quickLogin_verify_uid', networkRequestsSent=network_sent,
                        refreshAttempted=refresh_attempted, refreshOk=refresh_ok,
                        httpStatus=sc, error='返回 user_id 与预期不一致，拒绝落盘',
                        expectedUidHash=short_hash(str(uid), 'uid'),
                        gotUidHash=short_hash(resp_uid, 'uid'),
                    )
                out_tokens = {k: j[k] for k in _TOKEN_SAVE_KEYS if k in j and j[k] is not None}
                out_tokens['quickloginToken'] = j.get('quickloginToken') or quick_token
                out_tokens['kuaishou.api_st'] = api_st
                out_tokens['kuaishou.api_client_salt'] = api_salt
                out_tokens['ts'] = int(time.time())

                out_cookies = {'__NSWJ': str(cli.cookies.get('__NSWJ', '') or '')}
                if cli.cookies.get('region_ticket'):
                    out_cookies['region_ticket'] = str(cli.cookies['region_ticket'])
                out_cookies['kuaishou.api_st'] = api_st

                return dict(
                    result_base, ok=True, stage='done', networkRequestsSent=network_sent,
                    httpStatus=sc, refreshAttempted=refresh_attempted, refreshOk=refresh_ok,
                    refreshResult=refresh_result_code, result=1,
                    uidHash=short_hash(resp_uid, 'uid'),
                    userName=(str(resp_user.get('user_name') or '').strip()[:32] or source_user_name),
                    hasH5St=bool(out_tokens.get('kuaishou.h5_st')),
                    hasApiSt=True, hasApiSalt=True,
                    _artifacts={'profile': profile, 'tokens': out_tokens, 'cookies': out_cookies},
                )

            err_msg = sanitize_text(j.get('error_msg') or j.get('message') or '', extra_secrets=form_secrets)
            risk = is_risk_challenge(j)
            err_url = None
            for k in SC_RISK_MSG_KEYS:
                found = _find_nonempty_key(j, (k,))
                if found:
                    err_url = sanitize_url_no_query(found[1])
                    break
            return dict(
                result_base, ok=False, stage='quickLogin', networkRequestsSent=network_sent,
                refreshAttempted=refresh_attempted, refreshOk=refresh_ok, refreshResult=refresh_result_code,
                httpStatus=sc, result=r_code, error_msg=err_msg,
                riskChallenge=risk, hasErrorUrl=bool(err_url), errorUrlNoQuery=err_url,
                retrySuppressed=True,
                error='quickLogin 未成功（result=%s），已停止且未重试、未写入任何凭证' % r_code,
            )
    except Exception as e:
        # 兜底异常：绝不打印可能包含 token 的堆栈
        return dict(
            result_base, ok=False, stage='internal', networkRequestsSent=network_sent,
            error='指纹绑定内部异常: %s' % sanitize_text('%s' % type(e).__name__, proxy=proxy),
        )


# ---------------------------------------------------------------------------
# 安全原子落盘（只在成功后由调用方显式调用）
# ---------------------------------------------------------------------------

def _chmod_safe(path, mode):
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def _atomic_write_json(path, obj, mode=0o600):
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    tmp = os.path.join(d, '.tmp_%s_%s_%s' % (os.getpid(), secrets.token_hex(4), os.path.basename(path)))
    try:
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(obj, f, ensure_ascii=False, indent=2)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        _chmod_safe(tmp, mode)
        os.replace(tmp, path)
        _chmod_safe(path, mode)
    finally:
        if os.path.isfile(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def save_bound_artifacts(target_data_dir, bind_result, overwrite=False, backup=True, target_root_dir=None,
                         include_profile=True):
    """把 bind_with_quicklogin 成功的 _artifacts 原子写入 target_data_dir（0600）。

    - bind_result['ok'] 不为 True 或缺少 _artifacts 时直接抛 ValueError，绝不触碰任何文件。
    - 目标已有凭证且 overwrite=False 时抛 FileExistsError，绝不覆盖。
    - 覆盖前把旧三件套备份到 <target_root>/backup_fp_<时间戳>/（0600）。
    - include_profile=False 时只更新 login_tokens.json 与 login_cookies.json（用于同设备 rebind-token，
      保持原 login_device_profile.json 逐字节不变）。
    """
    if not isinstance(bind_result, dict) or not bind_result.get('ok') or not bind_result.get('_artifacts'):
        raise ValueError('拒绝保存未成功的绑定结果（ok 必须为 True 且包含 _artifacts）')
    art = bind_result['_artifacts']
    prof, tok, ck = art.get('profile'), art.get('tokens'), art.get('cookies')
    if not (isinstance(prof, dict) and isinstance(tok, dict) and isinstance(ck, dict)):
        raise ValueError('_artifacts 结构不完整')
    for req in ('kuaishou.api_st', 'kuaishou.api_client_salt'):
        if not tok.get(req):
            raise ValueError('tokens 缺少 %s，拒绝保存' % req)
    if not isinstance(ck.get('__NSWJ'), str):
        ck = dict(ck)
        ck['__NSWJ'] = str(ck.get('__NSWJ') or '')

    target_data_dir = os.path.abspath(target_data_dir)
    root_dir = os.path.abspath(target_root_dir) if target_root_dir else os.path.dirname(target_data_dir)
    fns = ('login_device_profile.json', 'login_tokens.json', 'login_cookies.json') if include_profile else (
        'login_tokens.json', 'login_cookies.json')
    target_files = [os.path.join(target_data_dir, fn) for fn in fns]
    existing = [p for p in target_files if os.path.isfile(p)]
    if existing and not overwrite:
        raise FileExistsError('目标已存在凭证文件（如需覆盖请加 overwrite/--force）: %s' % existing[0])

    backed_up = []
    if os.path.isdir(target_data_dir) and backup and (overwrite or not include_profile):
        ts = time.strftime('%Y%m%d_%H%M%S')
        bdir = os.path.join(root_dir, 'backup_fp_' + ts)
        wrote_bak = False
        for fn in ('login_device_profile.json', 'login_tokens.json', 'login_cookies.json'):
            src = os.path.join(target_data_dir, fn)
            if os.path.isfile(src):
                if not wrote_bak:
                    os.makedirs(bdir, exist_ok=True)
                    _chmod_safe(bdir, 0o700)
                    wrote_bak = True
                dst = os.path.join(bdir, fn)
                shutil.copy2(src, dst)
                _chmod_safe(dst, 0o600)
                backed_up.append(dst)

    os.makedirs(target_data_dir, exist_ok=True)
    _chmod_safe(target_data_dir, 0o700)
    if include_profile:
        _atomic_write_json(os.path.join(target_data_dir, 'login_device_profile.json'), prof, 0o600)
    _atomic_write_json(os.path.join(target_data_dir, 'login_tokens.json'), tok, 0o600)
    _atomic_write_json(os.path.join(target_data_dir, 'login_cookies.json'), ck, 0o600)
    return {
        'written': [fn for fn in fns],
        'backedUpDir': os.path.dirname(backed_up[0]) if backed_up else None,
        'dataDir': target_data_dir,
    }


def public_view(bind_result):
    """返回可安全打印/JSON 输出的视图（剥除 _artifacts 等一切明文敏感内容）。"""
    return {k: v for k, v in (bind_result or {}).items() if not k.startswith('_')}


# ---------------------------------------------------------------------------
# CLI（独立运行入口；runner.py 也直接 import 上述函数）
# ---------------------------------------------------------------------------

def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(description='快手极速版独立设备指纹生成与免短信 quickLogin 绑定（绝不含短信接口）')
    sub = parser.add_subparsers(dest='cmd')

    sub.add_parser('templates', help='列出支持的机型模板')

    p_gen = sub.add_parser('gen', help='离线生成独立设备 profile（零网络）')
    p_gen.add_argument('--base-profile', required=True, help='作为 appver/kcv/公共参数基准的 login_device_profile.json')
    p_gen.add_argument('--out', required=True, help='输出 profile 路径')
    p_gen.add_argument('--model', default='auto', help='机型模板名或 auto（默认）')

    p_bind = sub.add_parser('bind', help='用新指纹通过 quickLogin 绑定凭证并写入 --out-dir（免短信）')
    p_bind.add_argument('--profile', required=True, help='已生成的新设备 profile JSON 路径')
    p_bind.add_argument('--from-dir', required=True, help='含源 login_tokens.json（须含 quickloginToken）的目录')
    p_bind.add_argument('--out-dir', required=True, help='输出三件套的目标 data 目录')
    p_bind.add_argument('--proxy', default=None, help='代理地址（默认 direct 直连并忽略系统代理）')
    p_bind.add_argument('--no-refresh', action='store_true', help='跳过 refreshQuickLoginToken')
    p_bind.add_argument('--force', action='store_true', help='允许覆盖 out-dir 已有凭证（自动备份）')

    args = parser.parse_args(argv)
    if not args.cmd:
        parser.print_help()
        return 2

    if args.cmd == 'templates':
        print(json.dumps({'ok': True, 'templates': list_templates()}, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == 'gen':
        with open(args.base_profile, encoding='utf-8') as f:
            base = json.load(f)
        prof = generate_profile(base, template=args.model)
        _atomic_write_json(os.path.abspath(args.out), prof, 0o600)
        fpv = extract_fp_values(prof)
        print(json.dumps({
            'ok': True, 'out': os.path.abspath(args.out), 'networkRequestsSent': 0,
            'template': prof['fingerprint_meta']['template'], 'mod': fpv['mod'],
            'fingerprintsHash': {k: short_hash(v, 'fp:' + k) for k, v in fpv.items() if k != 'mod'},
        }, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == 'bind':
        with open(args.profile, encoding='utf-8') as f:
            prof = json.load(f)
        toks, tok_path = load_source_tokens(from_dir=args.from_dir)
        cks = load_source_cookies(from_dir=args.from_dir)
        if not toks:
            print(json.dumps({'ok': False, 'error': '源凭证不存在或不可读: %s' % tok_path,
                              'networkRequestsSent': 0, 'smsSent': False}, ensure_ascii=False, indent=2))
            return 2
        res = bind_with_quicklogin(prof, toks, cookies=cks, proxy=args.proxy, refresh=not args.no_refresh)
        out = public_view(res)
        if res.get('ok'):
            try:
                save_info = save_bound_artifacts(
                    args.out_dir, res, overwrite=args.force, backup=True,
                    target_root_dir=os.path.dirname(os.path.abspath(args.out_dir)),
                )
                out['saved'] = save_info
            except Exception as e:
                out['ok'] = False
                out['saveError'] = sanitize_text('%s: %s' % (type(e).__name__, e))
                print(json.dumps(out, ensure_ascii=False, indent=2))
                return 2
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0 if out.get('ok') else 2

    return 2


if __name__ == '__main__':
    sys.exit(main())
