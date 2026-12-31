# -*- coding: utf-8 -*-
"""新独立设备指纹 + 住宅 IP 直连短信登录（全量抓包落盘，每步单次，硬锁防重发）。

安全约束（不可绕过）：
- 通过环境变量 KS_MAIN_MOBILE / KS_MAIN_UID 指定禁止登录的主号手机号 / user_id；子号 UID 绝不写入主号目录。
- precheck 只调 mobile/checker（只查登录方式，不发短信），risk/result!=1 直接停。
- send 在调 requestMobileCode 之前写 SEND_LOCK（O_CREAT|O_EXCL），该号码全程最多发 1 条短信。
- verify 在调 mobileVerifyCode 之前写 VERIFY_LOCK（O_CREAT|O_EXCL），最多提交 1 次验证码，绝不重试。
- 遇到 400016/400021/400022/400023/46003、滑块、error_url / captchaUrl / verifyUrl 等一律立即停手输出，
  不自动跳验证页、不自动二验、不做任何绕过。
- 抓包文件保存在本地 state_dir/capture/（含明文 token，仅限本机留存分析，绝不外发、不打印完整值）；
  控制台输出全部脱敏。
"""
import hashlib
import json
import os
import shutil
import sys
import time
import urllib.parse

sys.dont_write_bytecode = True

SKILL_SCRIPTS = os.path.normpath(os.environ.get(
    'KS_SKILL_SCRIPTS',
    os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'scripts'),
))
if SKILL_SCRIPTS not in sys.path:
    sys.path.insert(0, SKILL_SCRIPTS)

DEPLOY_DIR = os.path.dirname(os.path.abspath(__file__))
STAGING_DIR = os.path.join(DEPLOY_DIR, '_new_fp_staging')
ROOT_STATE = os.path.join(DEPLOY_DIR, '_fp_capture_state')

MAIN_MOBILE = os.environ.get('KS_MAIN_MOBILE', '')  # optional protected main-account mobile
MAIN_UID = os.environ.get('KS_MAIN_UID', '')        # optional protected main-account uid

PATH_CHECK = '/rest/nebula/user/mobile/checker'
PATH_SEND_SMS = '/rest/nebula/user/requestMobileCode'
PATH_VERIFY_SMS = '/rest/nebula/user/login/mobileVerifyCode'

TOKEN_KEYS = (
    'passToken', 'kuaishou.api_st', 'kuaishou.h5_st', 'quickloginToken',
    'quickloginTokenExpireTime', 'kuaishou.api_client_salt', 'sid', 'user', 'result',
)

RISK_RESULTS = (400016, 400021, 400022, 400023, 46003)


def is_risk(j):
    if not isinstance(j, dict):
        return False
    if j.get('result') in RISK_RESULTS:
        return True
    return any(j.get(k) for k in (
        'error_url', 'errorUrl', 'captchaUrl', 'captcha_url', 'verifyUrl', 'verify_url'))


def safe_j(st, j):
    """控制台可安全输出的摘要（绝不打印 token / salt / 完整 url query）。"""
    out = {'http': st}
    if isinstance(j, dict):
        for k in ('result', 'error_msg', 'errorMsg', 'msg', 'message', 'needVerify', 'mCanLogin'):
            v = j.get(k)
            if v is not None and not isinstance(v, (dict, list)):
                out[k] = v
        u = j.get('user') if isinstance(j.get('user'), dict) else {}
        uid = u.get('user_id') or j.get('user_id') or j.get('userId')
        if uid is not None:
            out['user_id'] = uid
        out['result_keys'] = sorted(j.keys())[:40]
        out['risk_like'] = is_risk(j)
        for rk in ('error_url', 'errorUrl', 'captchaUrl', 'verifyUrl'):
            v = j.get(rk)
            if isinstance(v, str) and v:
                p = urllib.parse.urlsplit(v)
                out[rk + '_no_query'] = '%s://%s%s' % (p.scheme, p.netloc, p.path)
                break
    return out


def _write_json(path, obj, mode=0o600):
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    if os.name != 'nt':
        try:
            os.chmod(path, mode)
        except OSError:
            pass


def _lock_once(path, payload):
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    try:
        os.write(fd, json.dumps(payload, ensure_ascii=False).encode('utf-8'))
    finally:
        os.close(fd)


class CaptureSession:
    """包装 requests.Session：原样透传，同时把每次请求/响应完整落盘到 capture/ 目录。"""

    def __init__(self, real_session, cap_dir):
        self._real = real_session
        self._cap_dir = cap_dir
        self._seq = 0

    def __getattr__(self, name):
        return getattr(self._real, name)

    def request(self, method, url, data=None, headers=None, timeout=None, **kw):
        self._seq += 1
        seq = self._seq
        ts = time.time()
        req_headers = dict(headers or {})
        body_text = ''
        if isinstance(data, bytes):
            body_text = data.decode('utf-8', errors='replace')
        elif data is not None:
            body_text = str(data)

        # 请求侧文件（本地留存）
        req_path = os.path.join(self._cap_dir, '%03d_request.json' % seq)
        _write_json(req_path, {
            'ts': ts, 'time': time.strftime('%H:%M:%S', time.localtime(ts)),
            'method': method.upper(), 'url': url, 'headers': req_headers, 'body': body_text,
        })

        resp = self._real.request(method, url, data=data, headers=headers, timeout=timeout, **kw)
        set_cookies = []
        try:
            set_cookies = resp.raw.headers.get_all('Set-Cookie') or []
        except Exception:
            sc = resp.headers.get('Set-Cookie')
            if sc:
                set_cookies = [sc]
        raw_text = resp.text
        resp_headers = {k: v for k, v in resp.headers.items() if k.lower() != 'set-cookie'}
        _write_json(os.path.join(self._cap_dir, '%03d_response.json' % seq), {
            'ts': time.time(), 'status': resp.status_code, 'url': resp.url,
            'headers': resp_headers, 'set_cookies': set_cookies, 'body': raw_text,
            'request_file': os.path.basename(req_path),
        })
        return resp


def state_dir_for(mobile):
    return os.path.join(ROOT_STATE, mobile)


def open_client(state_dir):
    from ks_coins import NebulaApiClient

    cap_dir = os.path.join(state_dir, 'capture')
    os.makedirs(cap_dir, exist_ok=True)

    prof_path = os.path.join(state_dir, 'login_device_profile.json')
    tok_path = os.path.join(state_dir, 'login_tokens.json')
    ck_path = os.path.join(state_dir, 'login_cookies.json')
    for p in (prof_path, ck_path):
        assert os.path.dirname(os.path.abspath(p)) == os.path.abspath(state_dir)

    os.environ['KS_PROXY'] = 'direct'
    for k in ('HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'http_proxy', 'https_proxy', 'all_proxy'):
        os.environ.pop(k, None)
    nc = NebulaApiClient(data_dir=state_dir, profile_path=prof_path, tokens_path=tok_path)
    nc.http.trust_env = False
    nc.http = CaptureSession(nc.http, cap_dir)
    return nc


def save_cookies(nc, state_dir, extra_tokens=None):
    ck = {}
    for k in ('region_ticket', '__NSWJ'):
        if k in nc.cookies and nc.cookies[k] is not None:
            ck[k] = str(nc.cookies[k])
    if '__NSWJ' not in ck:
        ck['__NSWJ'] = ''
    if extra_tokens and extra_tokens.get('kuaishou.api_st'):
        ck['kuaishou.api_st'] = extra_tokens['kuaishou.api_st']
    _write_json(os.path.join(state_dir, 'login_cookies.json'), ck)
    return ck


def init_state_dir(mobile, from_dir=None):
    if not (mobile.isdigit() and len(mobile) == 11 and mobile.startswith('1')):
        raise SystemExit('手机号格式不正确')
    if mobile == MAIN_MOBILE:
        raise SystemExit('禁止对主号手机号执行任何操作')
    src = from_dir or STAGING_DIR
    sdir = state_dir_for(mobile)
    os.makedirs(sdir, exist_ok=True)
    for fn in ('login_device_profile.json', 'rsa_keypair.json'):
        dst = os.path.join(sdir, fn)
        if not os.path.exists(dst):
            shutil.copy2(os.path.join(src, fn), dst)
            if os.name != 'nt':
                os.chmod(dst, 0o600)
    ck_dst = os.path.join(sdir, 'login_cookies.json')
    if not os.path.exists(ck_dst):
        _write_json(ck_dst, {'__NSWJ': ''})
    return sdir


def load_kp(state_dir):
    return json.load(open(os.path.join(state_dir, 'rsa_keypair.json'), encoding='utf-8'))


def pub_b64(kp):
    import ks_fingerprint as fp
    return fp.public_key_spki_b64(kp)


def sign_b64(kp, msg):
    import ks_fingerprint as fp
    return fp.rsa_sha256_sign_b64(kp, msg)


def cmd_precheck(mobile, from_dir=None):
    import ks_fingerprint as fp

    sdir = init_state_dir(mobile, from_dir)
    prof = json.load(open(os.path.join(sdir, 'login_device_profile.json'), encoding='utf-8'))
    nc = open_client(sdir)
    try:
        assert nc.api_st == '' and nc.api_client_salt == ''
        with fp._isolated_env('direct'):
            st, j = nc.api('POST', PATH_CHECK, form=[('mobileCountryCode', '86'), ('mobile', mobile)])
        ck = save_cookies(nc, sdir)
        r = safe_j(st, j)
        _write_json(os.path.join(sdir, 'precheck_result.json'), r)
        r['region_ticket_present'] = bool(ck.get('region_ticket'))
        r['proxy'] = 'direct'
        print('[precheck]', json.dumps(r, ensure_ascii=False))
        ok = st == 200 and isinstance(j, dict) and j.get('result') == 1 and not is_risk(j)
        return 0 if ok else 2
    finally:
        nc.http.close()


def cmd_send(mobile, from_dir=None):
    import ks_fingerprint as fp

    sdir = init_state_dir(mobile, from_dir)
    if os.path.exists(os.path.join(sdir, 'SEND_LOCK')):
        raise SystemExit('SEND_LOCK 已存在：该号码已发过短信，拒绝重复发送')
    prof = json.load(open(os.path.join(sdir, 'login_device_profile.json'), encoding='utf-8'))
    kp_path = os.path.join(sdir, 'rsa_keypair.json')
    if not os.path.exists(kp_path):
        _write_json(kp_path, __import__('ks_fingerprint').generate_rsa_keypair(2048))

    nc = open_client(sdir)
    try:
        assert nc.api_st == '' and nc.api_client_salt == ''
        # 1) 预检（不发短信）
        with fp._isolated_env('direct'):
            st1, j1 = nc.api('POST', PATH_CHECK, form=[('mobileCountryCode', '86'), ('mobile', mobile)])
        ck1 = save_cookies(nc, sdir)
        r1 = safe_j(st1, j1)
        print('[check_mobile]', json.dumps(r1, ensure_ascii=False))
        if st1 != 200 or not isinstance(j1, dict) or j1.get('result') != 1 or r1['risk_like']:
            print('[stop] mobile/checker 未通过，未发送短信。')
            return 2

        # 2) 发码前写死锁，只发 1 次
        _lock_once(os.path.join(sdir, 'SEND_LOCK'),
                   {'mobile': mobile, 'ts': int(time.time()), 'did': prof['query_raw'].split('did=')[1].split('&')[0]})
        form = [
            ('mobileCountryCode', '86'),
            ('mobile', mobile),
            ('type', '27'),
            ('useVoice', 'false'),
            ('needCheck', 'false'),
            ('prefetchPhoneNumber', ''),
            ('requestSource', '1'),
        ]
        with fp._isolated_env('direct'):
            st2, j2 = nc.api('POST', PATH_SEND_SMS, form=form)
        save_cookies(nc, sdir)
        r2 = safe_j(st2, j2)
        r2['region_ticket_present'] = bool(ck1.get('region_ticket'))
        _write_json(os.path.join(sdir, 'send_result.json'), r2)
        print('[send_sms]', json.dumps(r2, ensure_ascii=False))
        return 0 if (st2 == 200 and isinstance(j2, dict) and j2.get('result') == 1 and not is_risk(j2)) else 3
    finally:
        nc.http.close()


def cmd_verify(mobile, code):
    import ks_fingerprint as fp

    code = str(code).strip()
    if not code.isdigit():
        raise SystemExit('验证码必须为数字')
    sdir = state_dir_for(mobile)
    if not os.path.isdir(sdir):
        raise SystemExit('状态目录不存在，请先 send: %s' % sdir)
    if not os.path.exists(os.path.join(sdir, 'SEND_LOCK')):
        raise SystemExit('缺少 SEND_LOCK，尚未发码')
    if os.path.exists(os.path.join(sdir, 'login_tokens.json')):
        raise SystemExit('login_tokens.json 已存在，拒绝重复登录')

    prof = json.load(open(os.path.join(sdir, 'login_device_profile.json'), encoding='utf-8'))
    kp = load_kp(sdir)

    # 写锁后再提交，最多 1 次
    _lock_once(os.path.join(sdir, 'VERIFY_LOCK'), {'ts': int(time.time())})

    nc = open_client(sdir)
    try:
        assert nc.api_st == '' and 'kuaishou.api_st' not in nc.cookies
        region_ticket_before = nc.cookies.get('region_ticket')
        raw_ms = str(int(time.time() * 1000))
        form = [
            ('code', code),
            ('mobileCountryCode', '86'),
            ('mobile', mobile),
            ('type', '27'),
            ('isDegraded', 'false'),
            ('deviceName', prof.get('device_name') or ''),
            ('deviceMode', prof.get('device_name') or ''),
            ('publicKey', pub_b64(kp)),
            ('raw', raw_ms),
            ('secret', sign_b64(kp, raw_ms)),
        ]
        with fp._isolated_env('direct'):
            st, j = nc.api('POST', PATH_VERIFY_SMS, form=form)

        if st == 200 and isinstance(j, dict) and j.get('result') == 1:
            toks = {k: j[k] for k in TOKEN_KEYS if k in j}
            toks['ts'] = int(time.time())
            uid = str((toks.get('user') or {}).get('user_id') or '')
            if not uid or uid == MAIN_UID:
                _write_json(os.path.join(sdir, 'verify_abort_uid.json'), {'uidHash': hashlib.sha256(uid.encode()).hexdigest()[:12]})
                raise SystemExit('安全中止：返回 uid 为空或等于主号，凭证不落盘为可用态')
            tok_path = os.path.join(sdir, 'login_tokens.json')
            _write_json(tok_path, toks)
            save_cookies(nc, sdir, extra_tokens=toks)
            r = safe_j(st, j)
            r['uid'] = uid
            r['has_api_st'] = bool(toks.get('kuaishou.api_st'))
            r['has_salt'] = bool(toks.get('kuaishou.api_client_salt'))
            r['has_quickloginToken'] = bool(toks.get('quickloginToken'))
            r['has_passToken'] = bool(toks.get('passToken'))
            _write_json(os.path.join(sdir, 'verify_ok.json'), r)
            print('[verify_ok]', json.dumps(r, ensure_ascii=False))
            return 0

        r = safe_j(st, j)
        _write_json(os.path.join(sdir, 'verify_fail.json'), r)
        print('[verify_fail_STOP]', json.dumps(r, ensure_ascii=False))
        print('[stop] 已按红线停手：不重试、不自动二验、不绕过。抓包文件在 %s' % os.path.join(sdir, 'capture'))
        return 4
    finally:
        nc.http.close()


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) >= 2 and argv[0] == 'precheck':
        return cmd_precheck(argv[1], argv[2] if len(argv) > 2 else None)
    if len(argv) >= 2 and argv[0] == 'send':
        return cmd_send(argv[1], argv[2] if len(argv) > 2 else None)
    if len(argv) >= 3 and argv[0] == 'verify':
        return cmd_verify(argv[1], argv[2])
    print('用法: python fp_login_capture.py precheck <mobile> | send <mobile> | verify <mobile> <code>')
    return 1


if __name__ == '__main__':
    sys.exit(main())
