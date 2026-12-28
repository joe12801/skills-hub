# -*- coding: utf-8 -*-
"""Baidu Netdisk app login client (pure Python, no browser, no APK needed).

Implements the netdisk 13.40.4 / sapi 9.16.1.9 wappass login chain recovered
from captured app traffic:

  GET  wappass.baidu.com/wp/api/security/antireplaytoken   -> server time
  POST passport.baidu.com/cap/init                         -> tk, ds (or captcha)
  POST wappass.baidu.com/wp/api/security/getphonestatus    -> is phone registered
  POST wappass.baidu.com/wp/api/login/sms                  -> send SMS code
  POST wappass.baidu.com/wp/api/login                      -> password / sms login

  sig = md5( "".join(sorted "k=" + java_urlencode(v) + "&" for non-empty v)
             + "sign_key=" + SIGN_KEY )
  username / password = PwdRSAEncryptor(510-byte LE chunks, e=65537)

Everything the script writes lives in $BD_LOGIN_HOME (default ~/.bd_login):
  devices/bd_device_<account>.json     per-account device fingerprint (cuid/zid)
  sessions/bd_session_<account>.json   BDUSS / STOKEN / bdstoken after a login
  login_state.json                     last sms-send timestamps (pacing)

Usage:
  bd_login_client.py pwd <account> <password>
  bd_login_client.py sms-send <account> [--force]
  bd_login_client.py sms-verify <account> <code>
  bd_login_client.py verify <account>
  bd_login_client.py list <account> [dir]
  bd_login_client.py device <account>
  bd_login_client.py device-list
"""
import base64
import hashlib
import json
import os
import re
import sys
import time
import uuid
import urllib.parse

import requests

# --- app constants (public client values, not credentials) -------------------
SIGN_KEY = '0c2d71b9d3aee3947c59a7480df05e85'
AK = 'kcFop1OiDQNWskHbWl12os94kCt2Ogsa'
RSA_N = int(
    "B3C61EBBA4659C4CE3639287EE871F1F48F7930EA977991C7AFE3CC442FEA496"
    "43212E7D570C853F368065CC57A2014666DA8AE7D493FD47D171C0D894EEE3ED7"
    "F99F6798B7FFD7B5873227038AD23E3197631A8CB642213B9F27D4901AB0D92BF"
    "A27542AE890855396ED92775255C977F5C302F1E7ED4B1E369C12CB6B1822F", 16)
RSA_E = 65537
RSA_CHUNK = 510

APP_VERSION = '13.40.4'
SDK_VERSION = '9.16.1.9'
WAPPASS_UA = 'tpl:netdisk;android_sapi_v%s' % SDK_VERSION
DALVIK_UA = 'Dalvik/2.1.0 (Linux; U; Android 8.0.0; MI 5s Plus MIUI/V11.0.2.0.OBGCNXM)'

COMMON = dict(logLoginType='sdk_login', clientfrom='native', enableExternalWeb='0', nalogin='1',
              sdkversion=SDK_VERSION, sdk_version=SDK_VERSION, isEncrypted='1', client='android',
              supFaceLogin='1', alg='v3', adapter='3', scanface='1', tpl='netdisk', cv='170601',
              appid='1', liveAbility='1', support_photo='1', app_version=APP_VERSION)

PWD_LOGIN = dict(COMMON, isphone='0', needNaNextUrl='1', loginmerge='1')
PHONE_STATUS = dict(COMMON)
SMS_SEND = dict(COMMON, vstrswitch='1')
SMS_LOGIN = dict(COMMON, sms='1', needNaNextUrl='1')

# --- where state lives --------------------------------------------------------
DATA_DIR = os.environ.get('BD_LOGIN_HOME') or os.path.join(os.path.expanduser('~'), '.bd_login')
DEVICES_DIR = os.path.join(DATA_DIR, 'devices')
SESSIONS_DIR = os.path.join(DATA_DIR, 'sessions')
STATE_PATH = os.path.join(DATA_DIR, 'login_state.json')

SMS_PER_ACCOUNT_WAIT = 60      # min seconds between two sms-send for the same account
SMS_GLOBAL_WAIT = 180          # min seconds between any two sms-send (all accounts)


def java_urlencode(s):
    """Java URLEncoder.encode(s, 'UTF-8'): space -> '+', keeps '*', encodes '~'."""
    return urllib.parse.quote_plus(s, safe='*').replace('~', '%7E')


def calculate_sig(params, sign_key=SIGN_KEY):
    sb = []
    for k in sorted(params):
        if k == 'sig':
            continue
        v = params[k]
        if v is None or v == '':
            continue
        sb.append('%s=%s&' % (k, java_urlencode(str(v))))
    sb.append('sign_key=' + sign_key)
    return hashlib.md5(''.join(sb).encode('utf-8')).hexdigest()


def rsa_encrypt(text, b64=False):
    """PwdRSAEncryptor.encryptString(flag, s): b64=True base64's the text first."""
    if b64:
        text = base64.b64encode(text.encode('utf-8')).decode('ascii')
    data = text.encode('utf-8')
    if len(data) % RSA_CHUNK:
        data += b'\x00' * (RSA_CHUNK - len(data) % RSA_CHUNK)
    out = []
    for i in range(0, len(data), RSA_CHUNK):
        block = int.from_bytes(data[i:i + RSA_CHUNK], 'little')
        h = format(pow(block, RSA_E, RSA_N), 'X')
        if len(h) % 2:
            h = '0' + h
        out.append(h)
    return ' '.join(out)


def parse_stoken(xml):
    """Extract netdisk# STOKEN from login response data.xml (stoken_list)."""
    m = re.search(r'netdisk#([0-9a-fA-F]+)', xml or '')
    return m.group(1) if m else None


class NeedCaptcha(RuntimeError):
    """cap/init handed out no usable tk/ds -> server wants slider / image verification."""

    def __init__(self, data):
        self.data = data or {}
        RuntimeError.__init__(self, 'server requires verification (cap/init keys: %s)'
                              % sorted(self.data.keys()))


def _safe(account):
    return re.sub(r'[^0-9A-Za-z_.@+-]', '_', str(account))


def _read_json(path):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {}


def _write_json(path, obj):
    d = os.path.dirname(os.path.abspath(path))
    if d and not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    return path


def device_path_for(account):
    return os.path.join(DEVICES_DIR, 'bd_device_%s.json' % _safe(account))


def session_path_for(account):
    return os.path.join(SESSIONS_DIR, 'bd_session_%s.json' % _safe(account))


def ensure_device(account):
    """One account -> one device file. First use creates a fresh cuid + zid."""
    path = device_path_for(account)
    if os.path.exists(path):
        return path, False
    cuid = uuid.uuid4().hex.upper()
    dev = {'account': str(account), 'cuid': cuid, 'clientid': cuid,
           # zid: 65 random bytes -> 87-char urlsafe base64, same shape as the app's
           'zid': base64.urlsafe_b64encode(os.urandom(65)).decode().rstrip('='),
           'app_version': APP_VERSION, 'sdk_version': SDK_VERSION,
           'ua_dalvik': DALVIK_UA, 'ua_wappass': WAPPASS_UA,
           'note': 'per-account device fingerprint, generated on first use',
           'saved_at': int(time.time())}
    _write_json(path, dev)
    return path, True


def _load_state():
    return _read_json(STATE_PATH)


def pace_before_sms(account, force=False):
    """Keep a human-ish pace: 60s per account, 180s globally between sms-send calls."""
    st = _load_state()
    now = time.time()
    last_acc = (st.get('last_sms') or {}).get(str(account)) or 0
    last_any = st.get('last_sms_any') or 0
    wait = max(SMS_PER_ACCOUNT_WAIT - (now - last_acc), SMS_GLOBAL_WAIT - (now - last_any), 0)
    if wait > 0 and not force:
        print('pacing: waiting %.0fs before next sms-send (--force skips)' % wait)
        time.sleep(min(wait, 600))


def record_sms_sent(account):
    st = _load_state()
    now = int(time.time())
    st.setdefault('last_sms', {})[str(account)] = now
    st['last_sms_any'] = now
    _write_json(STATE_PATH, st)


class NetdiskLogin:
    def __init__(self, account, device_path=None):
        self.account = str(account)
        self.device_created = False
        if device_path is None:
            device_path, self.device_created = ensure_device(self.account)
        self.device_path = device_path
        dev = _read_json(device_path)
        self.cuid = dev.get('cuid') or uuid.uuid4().hex.upper()
        self.zid = dev.get('zid') or base64.urlsafe_b64encode(os.urandom(65)).decode().rstrip('=')
        if not dev.get('cuid') or not dev.get('zid'):
            dev.update(account=self.account, cuid=self.cuid, clientid=self.cuid, zid=self.zid,
                       app_version=APP_VERSION, sdk_version=SDK_VERSION,
                       ua_dalvik=DALVIK_UA, ua_wappass=WAPPASS_UA, saved_at=int(time.time()))
            _write_json(device_path, dev)
        self.device = dev
        self.server_time = ''
        self.s = requests.Session()

    @staticmethod
    def _session_id(ms):
        return hashlib.md5((str(uuid.uuid4()) + str(ms)).encode()).hexdigest()

    def _post(self, url, params, ua, referer=None):
        params = dict(params)
        params['sig'] = calculate_sig(params)
        headers = {'User-Agent': ua, 'Content-Type': 'application/x-www-form-urlencoded'}
        if referer:
            headers['Referer'] = referer
        return self.s.post(url, data=params, headers=headers, timeout=15)

    # ---------- steps ----------
    def antireplaytoken(self):
        ts = int(time.time())
        url = ('https://wappass.baidu.com/wp/api/security/antireplaytoken'
               '?appid=1&clientfrom=native&tpl=netdisk&time=%d&tt=%d' % (ts, ts * 1000))
        r = self.s.get(url, headers={'User-Agent': DALVIK_UA}, timeout=15)
        # response: {"errno":110000,"errmsg":"","time":"daec9127de"}
        # "time" is serverTime; password login encrypts (password + serverTime).
        try:
            self.server_time = r.json().get('time', '')
        except Exception:
            self.server_time = ''
        return r

    def cap_init(self):
        ms = int(time.time() * 1000)
        refer = ('https://wappass.baidu.com/static/activity/pass-machine.html'
                 '?clientfrom=native&client=android&ak=%s&type=null&scene=test&timestamp=%d' % (AK, ms))
        p = dict(ver='2', cuid=self.cuid, clientid=self.cuid, app_version=APP_VERSION, ak=AK,
                 clientfrom='native', scene='test', tpl='netdisk', sdkversion=SDK_VERSION,
                 zid=self.zid, refer=refer, appid='1', sdk_version=SDK_VERSION, client='android',
                 _=str(ms))
        r = self._post('https://passport.baidu.com/cap/init', p, DALVIK_UA, referer=refer)
        j = r.json()
        if j.get('code') != 0:
            raise RuntimeError('cap/init failed: %s' % j)
        data = j.get('data') or {}
        self.last_cap = data
        # normal pass: {tk, as, ds, ls, conf}; captcha/verify: tk/ds missing
        if not data.get('tk') or not data.get('ds'):
            raise NeedCaptcha(data)
        return data

    def login_password(self, password, k, s):
        ms = int(time.time() * 1000)
        p = dict(PWD_LOGIN)
        # username -> encryptString(true, account): base64 first
        # password -> encryptString(false, password + serverTime)
        p.update(cuid=self.cuid, clientid=self.cuid, zid=self.zid,
                 username=rsa_encrypt(self.account, b64=True),
                 password=rsa_encrypt(password + self.server_time),
                 k=k, s=s, session_id=self._session_id(ms),
                 time=str(int(time.time())), t=str(ms))
        return self._post('https://wappass.baidu.com/wp/api/login', p, WAPPASS_UA)

    def get_phone_status(self):
        ms = int(time.time() * 1000)
        p = dict(PHONE_STATUS)
        p.update(cuid=self.cuid, clientid=self.cuid, zid=self.zid,
                 username=rsa_encrypt(self.account), session_id=self._session_id(ms),
                 time=str(int(time.time())), t=str(ms))
        return self._post('https://wappass.baidu.com/wp/api/security/getphonestatus', p, WAPPASS_UA)

    def send_sms(self, k, s):
        ms = int(time.time() * 1000)
        p = dict(SMS_SEND)
        p.update(cuid=self.cuid, clientid=self.cuid, zid=self.zid,
                 username=rsa_encrypt(self.account), k=k, s=s, session_id=self._session_id(ms),
                 time=str(int(time.time())), t=str(ms))
        return self._post('https://wappass.baidu.com/wp/api/login/sms', p, WAPPASS_UA)

    def login_sms(self, code):
        ms = int(time.time() * 1000)
        p = dict(SMS_LOGIN)
        p.update(cuid=self.cuid, clientid=self.cuid, zid=self.zid,
                 username=rsa_encrypt(self.account, b64=True), smsvc=str(code),
                 session_id=self._session_id(ms),
                 time=str(int(time.time())), t=str(ms))
        return self._post('https://wappass.baidu.com/wp/api/login', p, WAPPASS_UA)


def summarize(resp):
    try:
        j = resp.json()
    except Exception:
        return {'http': resp.status_code, 'text': resp.text[:300]}
    out = {'http': resp.status_code, 'errInfo': j.get('errInfo')}
    d = j.get('data') or {}
    if d.get('bduss'):
        out['bduss_len'] = len(d['bduss'])
        out['bduss_head'] = d['bduss'][:16] + '...'
        out['ptoken'] = d.get('ptoken', '')[:16] + '...' if d.get('ptoken') else ''
        out['stoken_netdisk'] = parse_stoken(d.get('xml'))
        out['userid'] = d.get('userid') or ''
        out['displayname'] = d.get('displayname') or d.get('username') or ''
    return out


def save_session(resp, account, cuid=None, zid=None):
    """On successful login persist BDUSS/STOKEN/bdstoken under sessions/."""
    try:
        j = resp.json()
    except Exception:
        return None
    d = j.get('data') or {}
    if not d.get('bduss'):
        return None
    bduss = d['bduss']
    sess = {'account': str(account), 'bduss': bduss, 'stoken': parse_stoken(d.get('xml')),
            'bdstoken': hashlib.md5(bduss.encode()).hexdigest(),
            'cuid': cuid, 'zid': zid, 'ts': int(time.time())}
    return _write_json(session_path_for(account), sess)


def _cookie_header(sess):
    return 'BDUSS=%s; STOKEN=%s' % (sess.get('bduss', ''), sess.get('stoken', ''))


def verify_session(account):
    """Call pan.baidu.com/api/loginStatus with the saved cookie."""
    sess = _read_json(session_path_for(account))
    if not sess.get('bduss'):
        return {'errno': -1, 'msg': 'no session for %s (run sms-send / sms-verify first)' % account}
    r = requests.get('https://pan.baidu.com/api/loginStatus?clienttype=0&app_id=250528&web=1',
                     headers={'Cookie': _cookie_header(sess), 'User-Agent': DALVIK_UA}, timeout=20)
    j = r.json()
    li = j.get('login_info') or j.get('data') or {}
    out = {'errno': j.get('errno'), 'bdstoken_server': j.get('bdstoken') or li.get('bdstoken') or '',
           'uk': li.get('uk') or li.get('uid') or '',
           'username': li.get('username') or li.get('display_name') or '',
           'vip_level': li.get('vip_level') or li.get('is_vip') or 0}
    return out


def list_dir(account, path='/'):
    sess = _read_json(session_path_for(account))
    if not sess.get('bduss'):
        raise RuntimeError('no session for %s' % account)
    r = requests.get('https://pan.baidu.com/api/list',
                     params={'dir': path, 'order': 'name', 'desc': 0, 'clienttype': 0,
                             'app_id': 250528, 'web': 1, 'num': 100},
                     headers={'Cookie': _cookie_header(sess), 'User-Agent': DALVIK_UA}, timeout=20)
    return r.json()


def print_session_result(r):
    print(json.dumps(summarize(r), ensure_ascii=False, indent=1))
    info = summarize(r).get('errInfo') or {}
    no = str(info.get('no') or '')
    if no == '400706':
        print('-> account restricted by Baidu (violation of user agreement). '
              'Not a device/script problem: try appealurl from the raw response or another account.')


USAGE = ('usage:\n'
         '  bd_login_client.py pwd <account> <password>\n'
         '  bd_login_client.py sms-send <account> [--force]   (triggers a real SMS!)\n'
         '  bd_login_client.py sms-verify <account> <code>\n'
         '  bd_login_client.py verify <account>              (check saved session)\n'
         '  bd_login_client.py list <account> [dir]          (list a netdisk directory)\n'
         '  bd_login_client.py device <account>              (show / create device file)\n'
         '  bd_login_client.py device-list\n'
         '  bd_login_client.py where                         (print data dir)\n'
         'data dir: $BD_LOGIN_HOME or ~/.bd_login')


def _run_cap(cli):
    """antireplaytoken + cap/init; returns (tk, ds) or None if the server wants a captcha."""
    cli.antireplaytoken()
    try:
        cap = cli.cap_init()
    except NeedCaptcha as e:
        print('NEED_CAPTCHA:', e)
        print('cap/init data:', json.dumps(e.data, ensure_ascii=False)[:600])
        print('-> this account/device needs slider or image verification; script cannot solve it.')
        return None
    return cap['tk'], cap['ds']


def main():
    args = sys.argv[1:]
    force = '--force' in args
    args = [a for a in args if a != '--force']
    if not args:
        print(USAGE)
        return 1
    cmd = args[0]

    if cmd == 'where':
        print(DATA_DIR)
        return 0

    if cmd == 'device' and len(args) == 2:
        path, created = ensure_device(args[1])
        dev = _read_json(path)
        print(json.dumps({'path': path, 'created': created, 'cuid': dev.get('cuid'),
                          'zid_len': len(dev.get('zid') or ''),
                          'zid_head': (dev.get('zid') or '')[:12] + '...'},
                         ensure_ascii=False, indent=1))
        return 0

    if cmd == 'device-list':
        files = sorted(os.listdir(DEVICES_DIR)) if os.path.isdir(DEVICES_DIR) else []
        print('\n'.join(files) or '(none)')
        return 0

    if cmd == 'verify' and len(args) == 2:
        print(json.dumps(verify_session(args[1]), ensure_ascii=False, indent=1))
        return 0

    if cmd == 'list' and len(args) in (2, 3):
        j = list_dir(args[1], args[2] if len(args) == 3 else '/')
        if j.get('errno') != 0:
            print(json.dumps({'errno': j.get('errno'), 'errmsg': j.get('errmsg')}, ensure_ascii=False))
            return 1
        for it in j.get('list') or []:
            print('%-4s %10d  %s' % ('dir' if it.get('isdir') else 'file',
                                     it.get('size', 0), it.get('server_filename')))
        return 0

    if cmd == 'pwd' and len(args) == 3:
        cli = NetdiskLogin(args[1])
        print('device: %s (%s)' % (cli.device_path, 'new' if cli.device_created else 'reused'))
        got = _run_cap(cli)
        if not got:
            return 2
        r = cli.login_password(args[2], got[0], got[1])
        print_session_result(r)
        p = save_session(r, args[1], cuid=cli.cuid, zid=cli.zid)
        if p:
            print('session saved ->', p)
        return 0

    if cmd == 'sms-send' and len(args) == 2:
        cli = NetdiskLogin(args[1])
        print('device: %s (%s)' % (cli.device_path, 'new' if cli.device_created else 'reused'))
        cli.antireplaytoken()
        print('phone status:', json.dumps(summarize(cli.get_phone_status()), ensure_ascii=False))
        pace_before_sms(args[1], force=force)
        got = _run_cap(cli)
        if not got:
            return 2
        r = cli.send_sms(got[0], got[1])
        print('sms send:', json.dumps(summarize(r), ensure_ascii=False))
        record_sms_sent(args[1])
        return 0

    if cmd == 'sms-verify' and len(args) == 3:
        cli = NetdiskLogin(args[1])
        print('device: %s (%s)' % (cli.device_path, 'new' if cli.device_created else 'reused'))
        cli.antireplaytoken()
        r = cli.login_sms(args[2])
        print_session_result(r)
        p = save_session(r, args[1], cuid=cli.cuid, zid=cli.zid)
        if p:
            print('session saved ->', p)
        return 0

    print(USAGE)
    return 1


if __name__ == '__main__':
    sys.exit(main())
