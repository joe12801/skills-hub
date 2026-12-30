# -*- coding: utf-8 -*-
"""快手极速版任务编排器（支持单账号与多账号隔离调度，供 run.sh 调用）。

单号 daily 模式流程（全程只读预判、低频真实等待、不伪造计时、不消耗金币本金）：
  1. 随机抖动（--jitter 指定上限秒数，默认 0）
  2. status 只读快照
  3. signin 签到（今日已签自动跳过写请求）
  4. native-extra 扩展原生任务（当日幂等）
  5. h5-extra 扩展 H5 任务（吃饭补贴、睡觉/起床等）
  6. watch 看视频计时上报 N 轮并自动领取已达可领条件的视频红包
  7. box 宝箱领取（若冷却剩余 <= --box-max-wait 秒，真实等待后再试 1 次）
  8. claim-video 兜底领取一次可领红包（watch 失败或中途掉登录时跳过）
  9. status 只读结算快照

多账号用法（--account / --all 可放在子命令前或后）：
  run.sh daily --rounds 5                          # 默认主号（<BASE_DIR>/data），与旧版完全一致
  run.sh --account acc2 status                     # 指定子账号（accounts/acc2），单号输出原始 JSON
  run.sh status --account acc2                     # 同上，--account 位置灵活
  run.sh --account acc2 --account acc3 daily       # 串行跑指定多个子号，号间随机错峰
  run.sh --all daily --rounds 5 --jitter 600       # 主号 + 所有 enabled 子号串行跑，号间默认随机 60~180s
  run.sh --all daily --no-default                  # 只跑所有 enabled 子号（不含主号）
  run.sh --all daily --exclude acc3                # --all 时排除指定账号（可多次）
  run.sh --all status --account-gap 5,15           # 自定义号间间隔（秒）：'MIN,MAX' 区间随机或单值固定

多账号管理命令（纯本地处理，不透传给 ks_coins.py）：
  run.sh accounts [--pretty]                       # 列出所有账号与脱敏摘要（昵称、代理出口、开关等）
  run.sh accounts-doctor [--pretty] [--fix-permissions]
                                                   # 指纹撞车 / 同号重复导入 / 凭证完整性 / 权限体检（零网络，敏感值只给短哈希）
  run.sh init-account NAME [--from-dir DIR] [--note 备注] [--proxy URL]
                    [--disable-receipt-tasks] [--disabled] [--force]
                                                   # 创建 accounts/NAME 目录与 account.json、导入凭证并收紧权限、本地自检与撞车比对

独立指纹与免短信凭证绑定管理命令（v1.5.0，绝不调用任何短信接口）：
  run.sh gen-fingerprint [--list-models] [--model NAME] [--base-profile PATH] [--out PATH] [--force]
                                                   # 纯离线生成全新自洽设备指纹 profile（新 did/oDid/rdid/egid/mod/build_props/sys_props）
  run.sh bind-fingerprint NAME (--from-dir DIR | --tokens-file FILE) [--profile PATH] [--model NAME]
                    [--proxy URL] [--note 备注] [--enabled] [--disable-receipt-tasks] [--force]
                    [--no-refresh] [--no-verify]
                                                   # 用全新独立指纹通过 quickLogin 免短信换取该子号新 api_st/salt/h5_st；
                                                   # 默认 enabled=false，在线只读 status 验证通过后可配合 --enabled 或 set-enabled 启用
  run.sh rebind-token NAME [--from-dir DIR | --tokens-file FILE] [--proxy URL] [--enabled] [--no-refresh] [--no-verify]
                                                   # 沿用该子号【既有】设备指纹刷新 token（默认读该子号自己 login_tokens.json 里的 quickloginToken），
                                                   # 适合 api_st 过期(10007)但 quickloginToken 未过期时免短信恢复，did 保持不变
  run.sh set-enabled NAME on|off                    # 纯本地修改子账号 account.json 的 enabled 开关

账号目录与隔离约定：
  默认主号：data_dir=<BASE_DIR>/data（或环境 KS_DATA_DIR），logs/state/lock 均在 <BASE_DIR> 下原位保留。
  子账号 acc：<BASE_DIR>/accounts/<acc>/ 下：
    account.json   可选配置：enabled / note / proxy / disable_receipt_tasks / account_jitter / env
    data/          放 login_device_profile.json、login_tokens.json、login_cookies.json（若凭证直接放 acc 根目录也兼容）
    logs/          该号独立的 last_run.json、daily_extra_state.json，并追加写入该号 cron.log
    .run.lock      该号独立 flock 锁（仅写任务互斥；status/doctor 只读不加锁，不互相阻塞，也不跨号阻塞）

安全红线：
  - 绝不打印 api_st / h5_st / api_client_salt / kaw / Cookie / taskToken / 代理密码；
  - 子号子进程环境先清除继承的全局 KS_API_ST/KS_API_SALT/KS_PROXY/KS_DATA_DIR 等覆盖变量再精确注入，杜绝串号串出口；
  - 检测到登录失效（result=10007）立即停止该号本轮后续写任务并继续下一个号，不做任何重登/短信/滑块尝试。
"""
import hashlib
import json
import os
import random
import re
import subprocess
import sys
import time
import urllib.parse
from datetime import datetime

_HERE = os.path.dirname(os.path.abspath(__file__))
BASE_DIR = os.path.abspath(os.environ.get('KS_BASE_DIR') or _HERE)
SCRIPT = os.path.join(BASE_DIR, 'scripts', 'ks_coins.py')
if not os.path.isfile(SCRIPT):
    # 兼容在 Skill 包内原位运行 <skill>/deploy/nas/runner.py 的场景
    _skill_root = os.path.abspath(os.path.join(_HERE, '..', '..'))
    if os.path.isfile(os.path.join(_skill_root, 'scripts', 'ks_coins.py')):
        SCRIPT = os.path.join(_skill_root, 'scripts', 'ks_coins.py')
        if not os.environ.get('KS_DATA_DIR') and os.path.isdir(os.path.join(_skill_root, 'data')):
            os.environ['KS_DATA_DIR'] = os.path.join(_skill_root, 'data')
PY = os.path.join(BASE_DIR, 'venv', 'bin', 'python')
if not os.path.isfile(PY):
    PY = sys.executable
ACCOUNTS_DIR = os.path.abspath(os.environ.get('KS_ACCOUNTS_DIR') or os.path.join(BASE_DIR, 'accounts'))
DEFAULT_ACCOUNT = 'default'

KNOWN_CMDS = ('status', 'signin', 'box', 'watch', 'claim-video', 'doctor', 'daily',
              'native-extra', 'h5-extra', 'extra', 'extra-light')
# 只读命令：不加写互斥锁，daily 跑视频计时期间也能随时手动查看
READONLY_CMDS = ('status', 'doctor')
# 账号级隔离保留环境变量（禁止 account.json 的 env 覆盖）
RESERVED_ENV_KEYS = frozenset({
    'KS_DATA_DIR', 'KS_PROFILE_PATH', 'KS_TOKENS_PATH', 'KS_EXTRA_STATE_FILE',
    'KS_PROXY', 'KS_API_ST', 'KS_API_SALT', 'KS_DISABLE_RECEIPT_TASKS',
})
# 跑子号前先从父进程环境中清除，防止全局变量污染子账号（主号保留兼容）
SUBACCOUNT_SCRUB_KEYS = tuple(sorted(RESERVED_ENV_KEYS))
PROXY_ENV_KEYS = ('HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'http_proxy', 'https_proxy', 'all_proxy')
ACCOUNT_NAME_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$')

# 设备指纹字段（用于跨号查重，绝不输出原文）与展示哈希长度
DEVICE_FP_FIELDS = ('did', 'oDid', 'rdid', 'egid', 'kaw')
HASH_PREFIX_LEN = 12

# WeaponHI.g(ctx) 官方硬编码兜底 kaw（公开常量，非个体密钥）：全新设备在 SP 未缓存前共用该值，
# 多号使用独立指纹生成器时统一带此官方默认值不算设备撞车（kas 按各自 path+sig3+kaw 计算）。
WEAPON_DEFAULT_KAW = 'MDAgOGjoRLeHCT6xRdsOAngNH4RQOdDTY7WVEbnxKJqLVJUDnvV26jVwacDZJjYLO8UzN8PYNaiJslgA'
KAW_COLLISION_WHITELIST = frozenset({WEAPON_DEFAULT_KAW})


# ---------------------------------------------------------------------------
# 通用工具与脱敏
# ---------------------------------------------------------------------------

def short_hash(value, salt=''):
    if value is None or value == '':
        return None
    return hashlib.sha256(('%s|%s' % (salt, value)).encode('utf-8')).hexdigest()[:HASH_PREFIX_LEN]


def mask_proxy_url(proxy):
    """脱敏代理地址：去掉用户名与密码，仅保留 scheme://host:port。"""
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


def mask_proxy_password_in_text(text, proxy):
    """把文本里出现的代理密码（含 URL 编码形态）替换为 ***。"""
    s = str(text)
    if not proxy or str(proxy).strip().lower() in ('direct', 'none'):
        return s
    p = str(proxy).strip()
    if p in s:
        s = s.replace(p, mask_proxy_url(p))
    try:
        pw = urllib.parse.urlsplit(p).password
        if pw:
            raw_pw = urllib.parse.unquote(pw)
            for cand in (pw, raw_pw, urllib.parse.quote(raw_pw, safe='')):
                if cand and len(cand) >= 2:
                    s = s.replace(cand, '***')
    except Exception:
        pass
    return s


def _read_json_safe(path):
    try:
        if path and os.path.isfile(path):
            with open(path, 'r', encoding='utf-8') as f:
                obj = json.load(f)
            return obj if isinstance(obj, (dict, list)) else {}
    except Exception:
        return None
    return {}


def _chmod_safe(path, mode):
    try:
        os.chmod(path, mode)
        return True
    except OSError:
        return False


# ---------------------------------------------------------------------------
# 跨平台账号级非阻塞文件锁（POSIX: flock；Windows: msvcrt.locking）
# ---------------------------------------------------------------------------

class AccountLock:
    def __init__(self, lock_path):
        self.lock_path = lock_path
        self.fd = None
        self.acquired = False

    def acquire(self):
        os.makedirs(os.path.dirname(os.path.abspath(self.lock_path)), exist_ok=True)
        fd = os.open(self.lock_path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            if os.name == 'nt':
                import msvcrt
                if os.fstat(fd).st_size == 0:
                    os.write(fd, b'\0')
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            try:
                os.close(fd)
            except OSError:
                pass
            self.fd = None
            self.acquired = False
            return False
        self.fd = fd
        self.acquired = True
        return True

    def release(self):
        if self.fd is None:
            return
        try:
            if os.name == 'nt':
                import msvcrt
                os.lseek(self.fd, 0, os.SEEK_SET)
                msvcrt.locking(self.fd, msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.fd, fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            os.close(self.fd)
        except OSError:
            pass
        self.fd = None
        self.acquired = False

    def __enter__(self):
        self.acquired = self.acquire()
        return self

    def __exit__(self, exc_type, exc, tb):
        self.release()
        return False


# ---------------------------------------------------------------------------
# 账号模型与路由参数解析
# ---------------------------------------------------------------------------

class Account:
    def __init__(self, name):
        if name == DEFAULT_ACCOUNT:
            self.name = DEFAULT_ACCOUNT
            self.is_default = True
            self.root_dir = BASE_DIR
        else:
            if not ACCOUNT_NAME_RE.match(name or ''):
                raise ValueError('非法账号名 %r（只允许字母/数字开头，字母数字_-，长度 1~32）' % name)
            self.name = name
            self.is_default = False
            self.root_dir = os.path.join(ACCOUNTS_DIR, name)

        self.config_path = os.path.join(self.root_dir, 'account.json')
        self.config = _read_json_safe(self.config_path)
        if not isinstance(self.config, dict):
            self.config = {}
        self.config_error = None
        if os.path.isfile(self.config_path):
            loaded = _read_json_safe(self.config_path)
            if not isinstance(loaded, dict):
                self.config_error = 'account.json 不是合法 JSON 对象'
                self.config = {}

        if self.is_default:
            self.data_dir = os.path.abspath(os.environ.get('KS_DATA_DIR') or os.path.join(BASE_DIR, 'data'))
            self.log_dir = os.path.join(BASE_DIR, 'logs')
            self.lock_file = os.path.join(BASE_DIR, '.run.lock')
            custom_state = os.environ.get('KS_EXTRA_STATE_FILE')
            self.state_file = (os.path.abspath(custom_state) if custom_state
                               else os.path.join(self.log_dir, 'daily_extra_state.json'))
        else:
            # 优先 <root>/data；若用户把三个 json 直接放在 <root>/ 且 <root>/data 不存在，兼容扁平布局
            data_sub = os.path.join(self.root_dir, 'data')
            if os.path.isdir(data_sub) or not os.path.isfile(os.path.join(self.root_dir, 'login_device_profile.json')):
                self.data_dir = data_sub
            else:
                self.data_dir = self.root_dir
            self.log_dir = os.path.join(self.root_dir, 'logs')
            self.lock_file = os.path.join(self.root_dir, '.run.lock')
            # 子号强制使用自己目录下的状态文件，绝不继承全局 KS_EXTRA_STATE_FILE
            self.state_file = os.path.join(self.log_dir, 'daily_extra_state.json')

        self.last_run_json = os.path.join(self.log_dir, 'last_run.json')
        self.cron_log = os.path.join(self.log_dir, 'cron.log')

        self.enabled = bool(self.config.get('enabled', True))
        self.note = str(self.config.get('note') or '')
        self.disable_receipt_tasks = bool(self.config.get('disable_receipt_tasks', False))

    def effective_proxy(self):
        """该号运行时生效的 KS_PROXY 值（子号只看自己的 account.json，不继承全局 KS_PROXY）。"""
        cfg_p = self.config.get('proxy')
        if cfg_p is not None and str(cfg_p).strip() != '':
            return str(cfg_p).strip()
        if self.is_default:
            return (os.environ.get('KS_PROXY') or '').strip()
        return ''

    def build_env(self):
        env = dict(os.environ)
        env['PYTHONIOENCODING'] = 'utf-8'
        env['PYTHONUNBUFFERED'] = '1'
        if self.is_default:
            env['KS_DATA_DIR'] = self.data_dir
            env['KS_EXTRA_STATE_FILE'] = self.state_file
            proxy = self.effective_proxy()
            if proxy:
                env['KS_PROXY'] = proxy
            if self.disable_receipt_tasks:
                env['KS_DISABLE_RECEIPT_TASKS'] = '1'
        else:
            for k in SUBACCOUNT_SCRUB_KEYS:
                env.pop(k, None)
            env['KS_DATA_DIR'] = self.data_dir
            env['KS_EXTRA_STATE_FILE'] = self.state_file
            proxy = self.effective_proxy()
            if proxy:
                env['KS_PROXY'] = proxy
            else:
                # 未显式配置代理的子号：清除继承的系统代理，确保干净直连（不与他人共用隐藏代理）
                for pk in PROXY_ENV_KEYS:
                    env.pop(pk, None)
            env['KS_DISABLE_RECEIPT_TASKS'] = '1' if self.disable_receipt_tasks else '0'

        extra_env = self.config.get('env')
        if isinstance(extra_env, dict):
            for k, v in extra_env.items():
                ks = str(k)
                if ks.startswith('KS_') and ks not in RESERVED_ENV_KEYS and v is not None:
                    env[ks] = str(v)
        return env


def extract_router_args(argv):
    """从任意位置提取 runner 路由参数，剩余参数原样交给子命令（绝不吞 --rounds 等子命令参数）。"""
    opts = {
        'accounts': [], 'all': False, 'no_default': False, 'exclude': [],
        'account_gap': None, 'pretty': False, 'fix_permissions': False,
    }
    rest = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == '--account' and i + 1 < len(argv):
            opts['accounts'].append(argv[i + 1]); i += 2
        elif a.startswith('--account='):
            opts['accounts'].append(a.split('=', 1)[1]); i += 1
        elif a == '--all':
            opts['all'] = True; i += 1
        elif a == '--no-default':
            opts['no_default'] = True; i += 1
        elif a == '--exclude' and i + 1 < len(argv):
            opts['exclude'].append(argv[i + 1]); i += 2
        elif a.startswith('--exclude='):
            opts['exclude'].append(a.split('=', 1)[1]); i += 1
        elif a == '--account-gap' and i + 1 < len(argv):
            opts['account_gap'] = argv[i + 1]; i += 2
        elif a.startswith('--account-gap='):
            opts['account_gap'] = a.split('=', 1)[1]; i += 1
        elif a == '--pretty':
            opts['pretty'] = True; i += 1
        elif a == '--fix-permissions':
            opts['fix_permissions'] = True; i += 1
        else:
            rest.append(a); i += 1
    if opts['all'] and opts['accounts']:
        raise SystemExit('--all 与 --account 请只选一种（多选指定子号可重复传 --account a --account b）')
    return opts, rest


def parse_account_gap(gap_str, is_write):
    if gap_str is None:
        return (60.0, 180.0) if is_write else (2.0, 5.0)
    s = str(gap_str).strip()
    try:
        if ',' in s:
            a, b = s.split(',', 1)
            lo, hi = float(a), float(b)
        else:
            lo = hi = float(s)
    except ValueError:
        raise SystemExit('非法 --account-gap: %s（应为 秒数 或 MIN,MAX）' % gap_str)
    lo, hi = max(0.0, lo), max(0.0, hi)
    if hi < lo:
        lo, hi = hi, lo
    return lo, hi


def list_subaccount_names():
    if not os.path.isdir(ACCOUNTS_DIR):
        return []
    names = []
    for name in sorted(os.listdir(ACCOUNTS_DIR)):
        if ACCOUNT_NAME_RE.match(name) and os.path.isdir(os.path.join(ACCOUNTS_DIR, name)):
            names.append(name)
    return names


def resolve_target_accounts(opts):
    """返回 (目标 Account 列表, 是否多号汇总模式)。"""
    exclude = set(opts['exclude'])
    if opts['all']:
        names = [] if opts['no_default'] else [DEFAULT_ACCOUNT]
        names += [n for n in list_subaccount_names() if n not in exclude]
        return [Account(n) for n in names], True
    if opts['accounts']:
        names = []
        for n in opts['accounts']:
            if n in exclude or n in names:
                continue
            names.append(n)
        accts = [Account(n) for n in names]
        return accts, len(accts) > 1
    if not opts['no_default']:
        return [Account(DEFAULT_ACCOUNT)], False
    return [], True


# ---------------------------------------------------------------------------
# 日志与子进程封装（按账号隔离）
# ---------------------------------------------------------------------------

def _stdout_is_file(path):
    """判断标准输出是否已重定向到 path（避免 crontab >> cron.log 时重复写两份到同一文件）。"""
    if not os.path.exists(path):
        return False
    try:
        st_out = os.fstat(sys.stdout.fileno())
        st_f = os.stat(path)
        if hasattr(st_out, 'st_ino') and st_out.st_ino and st_f.st_ino:
            return (st_out.st_dev, st_out.st_ino) == (st_f.st_dev, st_f.st_ino)
    except Exception:
        pass
    return False


def log_line(msg, acct=None):
    ts = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    if acct is None or getattr(acct, 'is_default', True):
        line = '[%s] %s' % (ts, msg)
    else:
        line = '[%s] [%s] %s' % (ts, acct.name, msg)
    print(line, flush=True)
    if acct is not None:
        try:
            os.makedirs(acct.log_dir, exist_ok=True)
            if not _stdout_is_file(acct.cron_log):
                with open(acct.cron_log, 'a', encoding='utf-8') as f:
                    f.write(line + '\n')
        except OSError:
            pass


def trim_cron_log(path, max_bytes=5 * 1024 * 1024, keep_bytes=2 * 1024 * 1024):
    try:
        if os.path.isfile(path) and os.path.getsize(path) > max_bytes:
            with open(path, 'rb') as f:
                f.seek(-keep_bytes, os.SEEK_END)
                tail = f.read()
            with open(path, 'r+b') as f:
                f.truncate(0)
                f.write(tail)
    except OSError:
        pass


def run_ks(extra_args, acct, env, timeout=900):
    """调用 ks_coins.py；--data-dir 放在子命令后防止被 subparser 默认值覆盖。"""
    cmd = [PY, SCRIPT] + list(extra_args)
    if '--data-dir' not in extra_args and extra_args and not extra_args[0].startswith('-'):
        cmd = [PY, SCRIPT, extra_args[0], '--data-dir', acct.data_dir] + list(extra_args[1:])
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=timeout, universal_newlines=True, env=env, cwd=BASE_DIR)
        rc = p.returncode
        out = (p.stdout or '').strip()
        stderr = (p.stderr or '')[-300:]
    except subprocess.TimeoutExpired:
        return 124, {'ok': False, 'error': 'subprocess_timeout', 'timeout': timeout}
    except Exception as e:
        return 1, {'ok': False, 'error': 'subprocess_exc', 'message': '%s: %s' % (type(e).__name__, e)}

    data = None
    try:
        data = json.loads(out) if out else {}
    except ValueError:
        data = {'ok': False, 'rawOutput': mask_proxy_password_in_text(out[-500:], env.get('KS_PROXY')),
                'stderr': mask_proxy_password_in_text(stderr, env.get('KS_PROXY'))}
    return rc, data


def _walk_result_codes(obj, codes_out):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in ('result', 'resultCode') and isinstance(v, int):
                codes_out.append(v)
            else:
                _walk_result_codes(v, codes_out)
    elif isinstance(obj, list):
        for v in obj:
            _walk_result_codes(v, codes_out)


def is_auth_expired_result(d):
    """检测结果里是否含登录失效码 10007（命中即停止该号本轮后续写任务，绝不重试猛刷）。"""
    if not isinstance(d, dict):
        return False
    codes = []
    _walk_result_codes(d, codes)
    return 10007 in codes


def fmt_summary(cmd, d):
    if not isinstance(d, dict):
        return str(d)[:300]
    if 'error' in d:
        return 'error=%s msg=%s' % (d.get('error'), d.get('message'))
    if cmd == 'doctor':
        cred = d.get('credentials') or {}
        return 'ok=%s offlineSignersWork=%s credentialsReady=%s dataDir=%s' % (
            d.get('ok'), (d.get('checks') or {}).get('offlineSignersWork'),
            d.get('credentialsReady'), cred.get('dataDir'))
    if cmd == 'status':
        acct_info = d.get('account') or {}
        si = d.get('signIn') or {}
        tb = d.get('treasureBox') or {}
        vp = d.get('videoRedPacket') or {}
        return ('totalCoin=%s allCash=%s signedToday=%s boxRemain=%ss boxReward=%s '
                'videoProgress=%s claimableNodes=%s') % (
            acct_info.get('totalCoin'), acct_info.get('allCash'), si.get('signedToday'),
            tb.get('remainSeconds'), tb.get('rewardCount'),
            (vp.get('progressText') or '').replace('#', ''), len(vp.get('claimableNodes') or []))
    if cmd == 'signin':
        return 'ok=%s alreadySigned=%s skipped=%s result=%s award=%s deltaCoin=%s afterCoin=%s err=%s' % (
            d.get('ok'), d.get('alreadySigned'), d.get('skipped'), d.get('result'),
            d.get('awardAmountFromResp'), d.get('deltaCoin'), d.get('afterCoin'), d.get('error_msg'))
    if cmd == 'box':
        return 'ok=%s skipped=%s reason=%s remainSeconds=%s award=%s deltaCoin=%s afterCoin=%s result=%s err=%s' % (
            d.get('ok'), d.get('skipped'), d.get('reason'), d.get('remainSeconds'),
            d.get('awardAmountFromResp'), d.get('deltaCoin'), d.get('afterCoin'),
            d.get('result'), d.get('error_msg'))
    if cmd == 'watch':
        rounds = d.get('rounds') or []
        grants = []
        for r in rounds:
            gi = r.get('grantInfo') or {}
            grants.append(gi.get('amount') if isinstance(gi, dict) else gi)
        cl = d.get('claim') or {}
        return ('ok=%s roundsOk=%s/%s grants=%s claimedCount=%s totalAward=%s '
                'deltaCoin=%s afterCoin=%s') % (
            d.get('ok'), sum(1 for r in rounds if r.get('ok')), len(rounds),
            grants, cl.get('claimedCount'), cl.get('totalAwardAmount'),
            d.get('deltaCoin'), d.get('afterCoin'))
    if cmd == 'claim-video':
        return 'ok=%s claimedCount=%s totalAward=%s deltaCoin=%s afterCoin=%s' % (
            d.get('ok'), d.get('claimedCount'), d.get('totalAwardAmount'),
            d.get('deltaCoin'), d.get('afterCoin'))
    if cmd == 'native-extra':
        ts = []
        for t in (d.get('tasks') or []):
            if t.get('skipped'):
                ts.append('%s:skip(%s)' % (t.get('name'), t.get('reason')))
            elif 'stagesReported' in t:
                ts.append('%s:stages=%s,res=%s,delta=%s,stop=%s' % (
                    t.get('name'), t.get('stagesReported'), t.get('ok'), t.get('deltaCoin'), t.get('reason')))
            else:
                ts.append('%s:res=%s,delta=%s' % (t.get('name'), t.get('result'), t.get('deltaCoin')))
        return 'ok=%s deltaCoin=%s afterCoin=%s tasks=%s' % (d.get('ok'), d.get('deltaCoin'), d.get('afterCoin'), ts)
    if cmd == 'h5-extra':
        ts = ['%s:%s' % (t.get('name'), ('skip(' + str(t.get('reason')) + ')') if t.get('skipped') else 'ok')
              for t in (d.get('tasks') or [])]
        extra = ''
        for t in (d.get('tasks') or []):
            if t.get('name') == 'dishSubsidy' and t.get('claims'):
                extra += ' dishAmt=%s' % [c.get('amount') for c in t['claims']]
            if t.get('name') == 'relaxReward' and not t.get('skipped'):
                extra += ' relaxAmt=%s' % t.get('amount')
            if t.get('name') == 'hugeSignIn':
                if t.get('skipped'):
                    extra += ' hsiSkip=%s' % t.get('reason')
                else:
                    extra += ' hsiDelta=%s(res=%s)' % (t.get('deltaCoin'), t.get('result'))
        return 'ok=%s deltaCoin=%s afterCoin=%s tasks=%s%s' % (
            d.get('ok'), d.get('deltaCoin'), d.get('afterCoin'), ts, extra)
    if cmd == 'extra':
        ne = fmt_summary('native-extra', d.get('nativeExtra') or {})
        he = fmt_summary('h5-extra', d.get('h5Extra') or {})
        return 'ok=%s [native] %s [h5] %s' % (d.get('ok'), ne, he)
    return json.dumps(d, ensure_ascii=False)[:300]


def do_step(label, args, results, acct, env, timeout=900):
    cmd_name = args[0]
    log_line('>>> %s: %s' % (label, ' '.join(args)), acct)
    rc, d = run_ks(args, acct, env, timeout=timeout)
    log_line('<<< %s: rc=%s %s' % (label, rc, fmt_summary(cmd_name, d)), acct)
    results.append({'label': label, 'args': args, 'rc': rc, 'data': d})
    try:
        os.makedirs(acct.log_dir, exist_ok=True)
        with open(acct.last_run_json, 'w', encoding='utf-8') as f:
            json.dump(results, f, ensure_ascii=False, indent=2)
        _chmod_safe(acct.last_run_json, 0o600)
    except OSError:
        pass
    return rc, d


def daily_main(argv, acct):
    rounds = 5
    jitter = 0
    extra_wait = 2.0
    box_max_wait = 60
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == '--rounds' and i + 1 < len(argv):
            rounds = max(0, int(argv[i + 1])); i += 2
        elif a == '--jitter' and i + 1 < len(argv):
            jitter = max(0, int(argv[i + 1])); i += 2
        elif a == '--extra-wait' and i + 1 < len(argv):
            extra_wait = max(0.5, float(argv[i + 1])); i += 2
        elif a == '--box-max-wait' and i + 1 < len(argv):
            box_max_wait = max(0, int(argv[i + 1])); i += 2
        else:
            raise SystemExit('未知 daily 参数: %s' % a)

    os.makedirs(acct.log_dir, exist_ok=True)
    trim_cron_log(acct.cron_log)
    if acct.is_default and os.path.dirname(os.path.abspath(acct.cron_log)) != os.path.join(BASE_DIR, 'logs'):
        trim_cron_log(os.path.join(BASE_DIR, 'logs', 'cron.log'))
    _chmod_safe(acct.last_run_json, 0o600)

    env = acct.build_env()
    t0 = time.time()
    log_line('==== ks-coins daily start (rounds=%d, extra_wait=%.1fs, jitter<=%ds, proxy=%s, receipt=%s) ====' % (
        rounds, extra_wait, jitter, mask_proxy_url(acct.effective_proxy()) or 'default',
        'off' if acct.disable_receipt_tasks else 'on'), acct)
    if jitter > 0:
        delay = random.uniform(0, jitter)
        log_line('随机抖动 sleep %.0fs' % delay, acct)
        time.sleep(delay)

    results = []
    do_step('before_status', ['status'], results, acct, env)
    if is_auth_expired_result(results[-1]['data']):
        log_line('!! 检测到登录失效(10007)，立即停止本号本轮任务（请在原登录环境手动重新登录后更新凭证）', acct)
        return 3
    time.sleep(2)

    do_step('signin', ['signin'], results, acct, env)
    if is_auth_expired_result(results[-1]['data']):
        log_line('!! signin 返回登录失效(10007)，提前终止本号本轮后续写任务', acct)
        do_step('after_status', ['status'], results, acct, env)
        return 3
    time.sleep(3)

    do_step('native_extra', ['native-extra'], results, acct, env)
    time.sleep(3)

    do_step('h5_extra', ['h5-extra'], results, acct, env)
    if is_auth_expired_result(results[-1]['data']):
        log_line('!! h5-extra 返回登录失效(10007)，跳过视频与宝箱写任务', acct)
        do_step('after_status', ['status'], results, acct, env)
        return 3
    time.sleep(3)

    watch_ok = True
    if rounds > 0:
        watch_timeout = max(900, int(rounds * 200 + 300))
        rc, wd = do_step('watch', ['watch', '--rounds', str(rounds), '--extra-wait', str(extra_wait)],
                         results, acct, env, timeout=watch_timeout)
        watch_ok = bool(wd.get('ok'))
        if is_auth_expired_result(wd):
            log_line('!! watch 返回登录失效(10007)，跳过宝箱与后续写任务', acct)
            do_step('after_status', ['status'], results, acct, env)
            return 3
    time.sleep(3)

    rc, bd = do_step('box', ['box'], results, acct, env)
    remain = bd.get('remainSeconds') or 0
    if (bd.get('ok') and bd.get('skipped') and bd.get('reason') == 'cooldown'
            and 0 < int(remain) <= box_max_wait):
        wait_s = int(remain) + 3
        log_line('宝箱冷却剩余 %ss（<=%ss），真实等待 %ss 后重试 1 次' % (remain, box_max_wait, wait_s), acct)
        time.sleep(wait_s)
        do_step('box_retry', ['box'], results, acct, env)
    time.sleep(3)

    if watch_ok:
        do_step('claim_video_final', ['claim-video'], results, acct, env)
        time.sleep(2)
    else:
        log_line('watch 存在失败轮次，跳过额外 claim-video 以避免风控叠加', acct)

    do_step('after_status', ['status'], results, acct, env)
    log_line('==== ks-coins daily done in %.0fs ====' % (time.time() - t0), acct)
    return 0


def extra_light_main(argv, acct):
    """轻量扩展任务模式（不跑视频轮次）：native-extra + h5-extra，支持 --jitter 秒。"""
    jitter = 0
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == '--jitter' and i + 1 < len(argv):
            jitter = max(0, int(argv[i + 1])); i += 2
        else:
            raise SystemExit('未知 extra-light 参数: %s' % a)
    os.makedirs(acct.log_dir, exist_ok=True)
    trim_cron_log(acct.cron_log)
    env = acct.build_env()
    log_line('==== ks-coins extra start (jitter<=%ds, proxy=%s, receipt=%s) ====' % (
        jitter, mask_proxy_url(acct.effective_proxy()) or 'default',
        'off' if acct.disable_receipt_tasks else 'on'), acct)
    if jitter > 0:
        delay = random.uniform(0, jitter)
        log_line('随机抖动 sleep %.0fs' % delay, acct)
        time.sleep(delay)
    results = []
    do_step('extra_all', ['extra'], results, acct, env)
    if is_auth_expired_result(results[-1]['data']):
        log_line('!! extra 返回登录失效(10007)，请更新该号凭证', acct)
        log_line('==== ks-coins extra aborted (auth expired) ====', acct)
        return 3
    log_line('==== ks-coins extra done ====', acct)
    return 0


# ---------------------------------------------------------------------------
# 指纹与凭证体检（纯本地零网络；输出全部脱敏）
# ---------------------------------------------------------------------------

def _extract_profile_values(prof):
    """从 profile 提取 query_raw 与 common_form 的键值（内部使用，绝不直接输出）。"""
    q = {}
    for k, v in urllib.parse.parse_qsl(str((prof or {}).get('query_raw') or ''), keep_blank_values=True):
        q[str(k)] = str(v)
    cf_raw = (prof or {}).get('common_form') or []
    cf = {}
    if isinstance(cf_raw, dict):
        for k, v in cf_raw.items():
            cf[str(k)] = str(v)
    elif isinstance(cf_raw, list):
        for item in cf_raw:
            if isinstance(item, (list, tuple)) and len(item) >= 2:
                cf[str(item[0])] = str(item[1])
    return q, cf


def _inspect_raw(acct):
    """返回内部检查结构（含未哈希的比对值，仅限内存比对使用，严禁直接序列化输出！）。"""
    prof_path = os.path.join(acct.data_dir, 'login_device_profile.json')
    tok_path = os.path.join(acct.data_dir, 'login_tokens.json')
    ck_path = os.path.join(acct.data_dir, 'login_cookies.json')

    prof_exists = os.path.isfile(prof_path)
    tok_exists = os.path.isfile(tok_path)
    ck_exists = os.path.isfile(ck_path)
    prof = _read_json_safe(prof_path) if prof_exists else {}
    tok = _read_json_safe(tok_path) if tok_exists else {}
    ck = _read_json_safe(ck_path) if ck_exists else {}
    prof_bad = prof is None
    tok_bad = tok is None
    ck_bad = ck is None
    prof = prof if isinstance(prof, dict) else {}
    tok = tok if isinstance(tok, dict) else {}
    ck = ck if isinstance(ck, dict) else {}

    q, cf = _extract_profile_values(prof)
    # ks_coins.py 请求构造中 query_raw 优先于 common_form（common_form 补缺）
    merged_dev = dict(cf)
    merged_dev.update(q)
    q_for_internal_mismatch = dict(q)
    for k, v in cf.items():
        if k in DEVICE_FP_FIELDS and k in q_for_internal_mismatch and str(v) != str(q_for_internal_mismatch[k]):
            pass  # 在 warnings 中统一标记

    kaw = str(prof.get('kaw') or '')
    api_st = str(tok.get('kuaishou.api_st') or '')
    api_salt = str(tok.get('kuaishou.api_client_salt') or '')
    h5_st = str(tok.get('kuaishou.h5_st') or ck.get('kuaishou.h5_st') or '')
    user_obj = tok.get('user') if isinstance(tok.get('user'), dict) else {}
    user_id = user_obj.get('user_id')
    user_id_str = str(user_id) if user_id is not None and str(user_id) != '' else ''
    user_name = str(user_obj.get('user_name') or '').strip()[:32] or None

    proxy = acct.effective_proxy()
    errs = []
    warns = []

    if acct.config_error:
        errs.append(acct.config_error)
    if not prof_exists:
        errs.append('缺少 login_device_profile.json（目录: %s）' % acct.data_dir)
    elif prof_bad:
        errs.append('login_device_profile.json JSON 解析失败')
    if not tok_exists:
        errs.append('缺少 login_tokens.json')
    elif tok_bad:
        errs.append('login_tokens.json JSON 解析失败')
    if not ck_exists:
        warns.append('缺少 login_cookies.json（若其中无 region_ticket 可运行，但建议从原环境一并导出）')
    elif ck_bad:
        errs.append('login_cookies.json JSON 解析失败')

    if prof_exists and not prof_bad:
        for k in ('did', 'egid'):
            val = str(merged_dev.get(k) or '')
            if not val or 'REPLACE_WITH' in val:
                errs.append('profile 中 %s 为空或仍是模板占位符' % k)
        if not kaw or 'REPLACE_WITH' in kaw:
            errs.append('profile 中 kaw 为空或仍是模板占位符')
        # query_raw 与 common_form 同设备字段不一致提醒（若两者同时存在且不同）
        mismatch_keys = [k for k in DEVICE_FP_FIELDS if k != 'kaw' and k in q and k in cf and str(q[k]) != str(cf[k])]
        if mismatch_keys:
            warns.append('query_raw 与 common_form 中以下设备字段不一致（请求时 query_raw 优先）: %s' % ','.join(mismatch_keys))

    if tok_exists and not tok_bad:
        if not api_st:
            errs.append('login_tokens.json 缺少 kuaishou.api_st')
        if not api_salt:
            errs.append('login_tokens.json 缺少 kuaishou.api_client_salt')
        if not h5_st:
            warns.append('缺少 kuaishou.h5_st（吃饭补贴/睡觉打卡等 H5 任务可能失败或跳过）')
    if ck_exists and not ck_bad and '__NSWJ' not in ck:
        warns.append('login_cookies.json 缺少 __NSWJ 键（原生接口可能报 result=50，空值键也必须有）')

    # socks5 代理需 PySocks 支持
    if proxy.lower().startswith('socks'):
        try:
            import importlib.util
            has_socks = importlib.util.find_spec('socks') is not None
        except Exception:
            has_socks = False
        if not has_socks:
            errs.append('配置了 socks5 代理但当前 Python 环境缺少 PySocks（请在 venv 中 pip install pysocks）')

    extra_env = acct.config.get('env')
    if isinstance(extra_env, dict):
        bad_keys = [str(k) for k in extra_env.keys() if str(k) in RESERVED_ENV_KEYS]
        if bad_keys:
            warns.append('account.json 的 env 中含隔离保留键已被忽略: %s' % ','.join(bad_keys))

    # 权限检查（仅 POSIX 有意义）
    perm_issues = []
    if os.name != 'nt':
        check_dirs = [acct.data_dir] if acct.is_default else [acct.root_dir, acct.data_dir]
        for d in check_dirs:
            if os.path.isdir(d):
                mode = os.stat(d).st_mode & 0o777
                if mode & 0o077:
                    perm_issues.append('%s 权限 %04o 过宽（建议 0700）' % (d, mode))
        for f in (prof_path, tok_path, ck_path, acct.config_path):
            if os.path.isfile(f):
                mode = os.stat(f).st_mode & 0o777
                if mode & 0o077:
                    perm_issues.append('%s 权限 %04o 过宽（建议 0600）' % (f, mode))
        if perm_issues:
            warns.append('存在文件/目录权限过宽（可执行 accounts-doctor --fix-permissions 一键收紧）')

    raw = {
        'account': acct.name,
        'isDefault': acct.is_default,
        'enabled': acct.enabled,
        'note': acct.note,
        'dataDir': acct.data_dir,
        'accountJsonExists': os.path.isfile(acct.config_path),
        'profileExists': prof_exists,
        'tokensExists': tok_exists,
        'cookiesExists': ck_exists,
        'userName': user_name,
        'hasApiSt': bool(api_st),
        'hasApiSalt': bool(api_salt),
        'hasH5St': bool(h5_st),
        'hasKaw': bool(kaw),
        'hasNswjKey': '__NSWJ' in ck,
        'proxy': mask_proxy_url(proxy) if proxy else ('direct' if proxy == 'direct' else '(未单独配置，走默认网络出口)'),
        'disableReceiptTasks': acct.disable_receipt_tasks,
        'errors': errs,
        'warnings': warns,
        'permissionIssues': perm_issues,
        # 以下为内部比对原值，public 函数绝不拷贝：
        '_fp_raw': {k: str(merged_dev.get(k) or '') for k in ('did', 'oDid', 'rdid', 'egid')},
        '_kaw_raw': kaw,
        '_uid_raw': user_id_str,
        '_st_raw': api_st,
    }
    return raw


def _to_public(raw):
    """把内部检查结构转为全脱敏可安全输出的 dict。"""
    fp_raw = raw['_fp_raw']
    fp_hash = {k: short_hash(v, 'fp:' + k) for k, v in fp_raw.items()}
    fp_hash['kaw'] = short_hash(raw['_kaw_raw'], 'fp:kaw')
    pub = {k: v for k, v in raw.items() if not k.startswith('_')}
    pub['fingerprintsHash'] = fp_hash
    pub['uidHash'] = short_hash(raw['_uid_raw'], 'uid')
    return pub


def fix_account_permissions(acct):
    fixed = []
    if os.name == 'nt':
        return fixed
    dirs = [acct.data_dir] if acct.is_default else [acct.root_dir, acct.data_dir]
    for d in dirs:
        if os.path.isdir(d) and _chmod_safe(d, 0o700):
            fixed.append(d)
    for f in ('login_device_profile.json', 'login_tokens.json', 'login_cookies.json'):
        p = os.path.join(acct.data_dir, f)
        if os.path.isfile(p) and _chmod_safe(p, 0o600):
            fixed.append(p)
    if os.path.isfile(acct.config_path) and _chmod_safe(acct.config_path, 0o600):
        fixed.append(acct.config_path)
    return fixed


def check_fingerprint_collisions(raw_list):
    """跨账号指纹与账号重复检测。返回 (collisions, has_enabled_involved)。"""
    collisions = []
    n = len(raw_list)
    for i in range(n):
        for j in range(i + 1, n):
            a, b = raw_list[i], raw_list[j]
            # 1) 同一快手账号被重复导入
            dup_by = []
            if a['_uid_raw'] and a['_uid_raw'] == b['_uid_raw']:
                dup_by.append('user_id')
            if a['_st_raw'] and a['_st_raw'] == b['_st_raw']:
                dup_by.append('api_st')
            if dup_by:
                collisions.append({
                    'type': 'duplicate_account',
                    'accounts': [a['account'], b['account']],
                    'matchedBy': dup_by,
                    'message': '两个目录疑似同一个快手账号（%s 相同）' % '/'.join(dup_by),
                    'enabledInvolved': bool(a['enabled'] or b['enabled']),
                })
            # 2) 设备指纹撞车（多号共用同一台设备指纹 / 普通分身未隔离 ANDROID_ID）
            same_fields = []
            for k in ('did', 'oDid', 'rdid', 'egid'):
                va, vb = a['_fp_raw'].get(k) or '', b['_fp_raw'].get(k) or ''
                if va and vb and va == vb:
                    same_fields.append(k)
            if (a['_kaw_raw'] and b['_kaw_raw'] and a['_kaw_raw'] == b['_kaw_raw']
                    and a['_kaw_raw'] not in KAW_COLLISION_WHITELIST):
                same_fields.append('kaw')
            if same_fields:
                collisions.append({
                    'type': 'device_fingerprint_collision',
                    'accounts': [a['account'], b['account']],
                    'fields': same_fields,
                    'fieldHashes': {k: short_hash(a['_kaw_raw'] if k == 'kaw' else a['_fp_raw'].get(k), 'fp:' + k)
                                    for k in same_fields},
                    'message': '两个账号共用设备标识（撞车字段: %s）。若非同一台隔离设备导出，存在设备关联风控风险' % ', '.join(same_fields),
                    'enabledInvolved': bool(a['enabled'] or b['enabled']),
                })
    return collisions, any(c.get('enabledInvolved') for c in collisions)


def collect_accounts_report(fix_permissions=False):
    names = [DEFAULT_ACCOUNT] + list_subaccount_names()
    raws = []
    fixed_paths = {}
    for n in names:
        a = Account(n)
        if fix_permissions:
            fixed = fix_account_permissions(a)
            if fixed:
                fixed_paths[n] = fixed
        raws.append(_inspect_raw(a))
    collisions, any_enabled_collision = check_fingerprint_collisions(raws)
    pub_accounts = [_to_public(r) for r in raws]
    # 总 ok 判定：所有 enabled=True 的账号自身无 errors，且无涉及 enabled 账号的撞车/同号重复
    enabled_errors = [r['account'] for r in raws if r['enabled'] and r['errors']]
    ok = (not enabled_errors) and (not any_enabled_collision)
    rep = {
        'ok': ok,
        'networkRequestsSent': 0,
        'accountsDir': ACCOUNTS_DIR,
        'summary': {
            'total': len(raws),
            'enabled': sum(1 for r in raws if r['enabled']),
            'enabledWithErrors': enabled_errors,
            'collisionCount': len(collisions),
        },
        'collisions': collisions,
        'accounts': pub_accounts,
    }
    if fix_permissions:
        rep['fixedPermissions'] = fixed_paths
    return rep


def print_accounts_pretty(rep, doctor_mode=False):
    print('多账号总览：共 %d 个（启用 %d 个），体检结论 ok=%s' % (
        rep['summary']['total'], rep['summary']['enabled'], rep['ok']))
    print('-' * 118)
    print('%-10s %-14s %-4s %-13s %-22s %-6s %s' % (
        '账号', '快手昵称', '启用', 'did短哈希', '代理出口', '纯回执', '问题/备注'))
    print('-' * 118)
    for a in rep['accounts']:
        did_h = (a.get('fingerprintsHash') or {}).get('did') or '-'
        nick = (a.get('userName') or '-')[:12]
        proxy = a.get('proxy') or ''
        proxy_s = proxy if len(proxy) <= 20 else proxy[:19] + '…'
        status_bits = []
        if a['errors']:
            status_bits.append('ERR:%d' % len(a['errors']))
        if a['warnings']:
            status_bits.append('WARN:%d' % len(a['warnings']))
        if a['note']:
            status_bits.append(a['note'][:14])
        print('%-10s %-14s %-4s %-13s %-22s %-6s %s' % (
            a['account'], nick, 'Y' if a['enabled'] else 'N', did_h, proxy_s,
            'OFF' if a['disableReceiptTasks'] else 'ON', ' '.join(status_bits) or 'OK'))
        if doctor_mode:
            for e in a['errors']:
                print('    [ERROR] %s' % e)
            for w in a['warnings']:
                print('    [WARN]  %s' % w)
    if rep.get('collisions'):
        print('-' * 118)
        print('发现指纹/账号撞车告警 %d 条：' % len(rep['collisions']))
        for c in rep['collisions']:
            print('  [%s] %s <-> %s | %s (涉及启用账号=%s)' % (
                c['type'], c['accounts'][0], c['accounts'][1], c['message'], c['enabledInvolved']))
    print('提示：did/kaw/uid 均只显示 SHA-256 短哈希；完整 token、salt、kaw、代理密码永不输出。')


# ---------------------------------------------------------------------------
# init-account：初始化子账号目录、导入凭证、权限与自检
# ---------------------------------------------------------------------------

def cmd_init_account(argv):
    pos = []
    from_dir = None
    note = None
    proxy = None
    disable_receipt = False
    disabled = False
    force = False
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == '--from-dir' and i + 1 < len(argv):
            from_dir = argv[i + 1]; i += 2
        elif a.startswith('--from-dir='):
            from_dir = a.split('=', 1)[1]; i += 1
        elif a == '--note' and i + 1 < len(argv):
            note = argv[i + 1]; i += 2
        elif a.startswith('--note='):
            note = a.split('=', 1)[1]; i += 1
        elif a == '--proxy' and i + 1 < len(argv):
            proxy = argv[i + 1]; i += 2
        elif a.startswith('--proxy='):
            proxy = a.split('=', 1)[1]; i += 1
        elif a == '--disable-receipt-tasks':
            disable_receipt = True; i += 1
        elif a == '--disabled':
            disabled = True; i += 1
        elif a == '--force':
            force = True; i += 1
        elif a.startswith('-'):
            raise SystemExit('未知 init-account 参数: %s' % a)
        else:
            pos.append(a); i += 1

    if len(pos) != 1:
        raise SystemExit('用法: run.sh init-account NAME [--from-dir DIR] [--note 备注] [--proxy URL] [--disable-receipt-tasks] [--disabled] [--force]')
    name = pos[0]
    if name == DEFAULT_ACCOUNT:
        raise SystemExit('default 为内置主号（<BASE_DIR>/data），无需 init-account；子号请起其它名称如 acc2')
    if not ACCOUNT_NAME_RE.match(name):
        raise SystemExit('非法账号名 %r（只允许字母/数字开头，字母数字_-，长度 1~32）' % name)

    acct = Account(name)
    os.makedirs(acct.root_dir, exist_ok=True)
    os.makedirs(os.path.join(acct.root_dir, 'data'), exist_ok=True)
    os.makedirs(acct.log_dir, exist_ok=True)
    if os.name != 'nt':
        _chmod_safe(acct.root_dir, 0o700)
        _chmod_safe(os.path.join(acct.root_dir, 'data'), 0o700)
        _chmod_safe(acct.log_dir, 0o700)

    copied = []
    backed_up = []
    if from_dir:
        from_dir = os.path.abspath(from_dir)
        if not os.path.isdir(from_dir):
            raise SystemExit('--from-dir 目录不存在: %s' % from_dir)
        src_prof = os.path.join(from_dir, 'login_device_profile.json')
        src_tok = os.path.join(from_dir, 'login_tokens.json')
        if not os.path.isfile(src_prof) or not os.path.isfile(src_tok):
            raise SystemExit('--from-dir 必须至少包含 login_device_profile.json 与 login_tokens.json: %s' % from_dir)
        import shutil
        files = ['login_device_profile.json', 'login_tokens.json']
        if os.path.isfile(os.path.join(from_dir, 'login_cookies.json')):
            files.append('login_cookies.json')
        ts = time.strftime('%Y%m%d_%H%M%S')
        for fn in files:
            dst = os.path.join(acct.data_dir, fn)
            if os.path.isfile(dst):
                if not force:
                    raise SystemExit('目标已存在 %s；如需覆盖请加 --force（覆盖前会自动备份）' % dst)
                bdir = os.path.join(acct.root_dir, 'backup_init_' + ts)
                os.makedirs(bdir, exist_ok=True)
                bdst = os.path.join(bdir, fn)
                shutil.copy2(dst, bdst)
                _chmod_safe(bdst, 0o600)
                backed_up.append(bdst)
            shutil.copy2(os.path.join(from_dir, fn), dst)
            _chmod_safe(dst, 0o600)
            copied.append(dst)

    cfg_path = acct.config_path
    cfg = _read_json_safe(cfg_path)
    cfg = dict(cfg) if isinstance(cfg, dict) else {}
    if 'enabled' not in cfg or disabled:
        cfg['enabled'] = False if disabled else True
    if note is not None:
        cfg['note'] = note
    if proxy is not None:
        cfg['proxy'] = proxy
    if disable_receipt or 'disable_receipt_tasks' not in cfg:
        cfg['disable_receipt_tasks'] = bool(disable_receipt)
    with open(cfg_path, 'w', encoding='utf-8') as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    _chmod_safe(cfg_path, 0o600)

    # 重新加载配置并做本地自检（doctor 零网络）+ 全量撞车比对
    fresh_acct = Account(name)
    offline_doctor = None
    prof_p = os.path.join(fresh_acct.data_dir, 'login_device_profile.json')
    tok_p = os.path.join(fresh_acct.data_dir, 'login_tokens.json')
    if os.path.isfile(prof_p) and os.path.isfile(tok_p):
        rc, d = run_ks(['doctor'], fresh_acct, fresh_acct.build_env(), timeout=180)
        offline_doctor = {
            'rc': rc,
            'ok': bool(isinstance(d, dict) and d.get('ok')),
            'offlineSignersWork': bool(isinstance(d, dict) and (d.get('checks') or {}).get('offlineSignersWork')),
            'credentialsReady': bool(isinstance(d, dict) and d.get('credentialsReady')),
            'hasH5St': bool(isinstance(d, dict) and (d.get('credentials') or {}).get('hasH5St')),
            'hasNswjCookie': bool(isinstance(d, dict) and (d.get('credentials') or {}).get('hasNswjCookie')),
            'dataDirReported': (d.get('credentials') or {}).get('dataDir') if isinstance(d, dict) else None,
            'networkRequestsSent': d.get('networkRequestsSent') if isinstance(d, dict) else None,
        }

    full_rep = collect_accounts_report(fix_permissions=True)
    related_collisions = [c for c in full_rep['collisions'] if name in c.get('accounts', [])]
    my_pub = next((a for a in full_rep['accounts'] if a['account'] == name), None)

    out = {
        'ok': bool(my_pub and not my_pub['errors'] and not related_collisions
                   and (offline_doctor is None or (offline_doctor['ok'] and offline_doctor['credentialsReady']))),
        'account': name,
        'accountDir': fresh_acct.root_dir,
        'dataDir': fresh_acct.data_dir,
        'stateFile': fresh_acct.state_file,
        'lockFile': fresh_acct.lock_file,
        'config': {k: (mask_proxy_url(v) if k == 'proxy' and v else v) for k, v in cfg.items()},
        'copiedFiles': copied,
        'backedUpFiles': backed_up,
        'accountInfo': my_pub,
        'offlineDoctor': offline_doctor,
        'fingerprintCollisionsWithOtherAccounts': related_collisions,
        'networkWriteRequestsSent': 0,
        'nextSteps': [
            '先跑只读在线验证（确认该 profile 离线签名被服务端认可、token 未掉登录）：./run.sh status --account %s' % name,
            '若只需单号定时：crontab 加一行 ./run.sh --account %s daily --rounds 5 --jitter 600' % name,
            '若已在用 ./run.sh --all 定时：确认该号指纹无撞车且 enabled=true 后即会自动纳入串行错峰',
        ],
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out['ok'] else 2


# ---------------------------------------------------------------------------
# 独立设备指纹与免短信 quickLogin 绑定（v1.5.0；绝不包含任何短信接口）
# ---------------------------------------------------------------------------

def _get_fp_module():
    scripts_dir = os.path.dirname(os.path.abspath(SCRIPT))
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import ks_fingerprint
    return ks_fingerprint


def _fp_gen_call(base_profile, template):
    """薄封装便于单测离线替换（自身零网络）。"""
    return _get_fp_module().generate_profile(base_profile, template=template)


def _fp_bind_call(profile, tokens, cookies, proxy, refresh):
    """薄封装便于单测离线 mock；真实实现只发 quickLogin / refreshQuickLoginToken，绝不发短信。"""
    return _get_fp_module().bind_with_quicklogin(
        profile, tokens, cookies=cookies, proxy=proxy, refresh=refresh)


def _parse_kv_argv(argv, value_flags, bool_flags):
    opts = {k: None for k in value_flags}
    for b in bool_flags:
        opts[b] = False
    pos = []
    i = 0
    while i < len(argv):
        a = argv[i]
        matched = False
        if a.startswith('--') and '=' in a:
            k, v = a[2:].split('=', 1)
            if k in value_flags:
                opts[k] = v
                matched = True
            elif k in bool_flags:
                opts[k] = v.strip().lower() not in ('0', 'false', 'no', 'off')
                matched = True
        elif a.startswith('--'):
            k = a[2:]
            if k in value_flags:
                if i + 1 >= len(argv):
                    raise SystemExit('参数 --%s 缺少值' % k)
                opts[k] = argv[i + 1]
                i += 1
                matched = True
            elif k in bool_flags:
                opts[k] = True
                matched = True
        if matched:
            i += 1
        elif a.startswith('-'):
            raise SystemExit('未知参数: %s' % a)
        else:
            pos.append(a)
            i += 1
    return pos, opts


def _resolve_positional_account_name(pos, router_accounts):
    names = list(pos or [])
    if not names and len(router_accounts or []) == 1:
        names = list(router_accounts)
    if len(names) != 1:
        raise SystemExit('请指定唯一账号名（如 ./run.sh bind-fingerprint acc2 ...）')
    name = names[0]
    if name == DEFAULT_ACCOUNT:
        raise SystemExit('default 为内置主号（<BASE_DIR>/data），为保护主号任务禁止对其执行该操作')
    if not ACCOUNT_NAME_RE.match(name or ''):
        raise SystemExit('非法账号名 %r（只允许字母/数字开头，字母数字_-，长度 1~32）' % name)
    return name


def _resolve_base_profile(explicit_path=None):
    candidates = []
    if explicit_path:
        candidates.append(os.path.abspath(explicit_path))
    else:
        candidates.append(os.path.join(Account(DEFAULT_ACCOUNT).data_dir, 'login_device_profile.json'))
        candidates.append(os.path.join(BASE_DIR, 'assets', 'login_device_profile.example.json'))
        skill_root = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(SCRIPT)), '..'))
        candidates.append(os.path.join(skill_root, 'assets', 'login_device_profile.example.json'))
    for p in candidates:
        if p and os.path.isfile(p):
            obj = _read_json_safe(p)
            if isinstance(obj, dict) and obj.get('query_raw') and obj.get('common_form'):
                return obj, p
    raise SystemExit('未找到可用基准 login_device_profile.json（可用 --base-profile 显式指定）')


def _collect_existing_identity_index(exclude_name=None):
    """收集已有账号（默认排除 exclude_name 自身）的 uid/api_st/设备指纹，用于防重复导入与撞车预检。"""
    uids = {}
    sts = {}
    fp_vals = {'did': {}, 'oDid': {}, 'rdid': {}, 'egid': {}}
    for n in [DEFAULT_ACCOUNT] + list_subaccount_names():
        if exclude_name is not None and n == exclude_name:
            continue
        try:
            a = Account(n)
        except ValueError:
            continue
        tok = _read_json_safe(os.path.join(a.data_dir, 'login_tokens.json'))
        if isinstance(tok, dict):
            uo = tok.get('user') if isinstance(tok.get('user'), dict) else {}
            uid = uo.get('user_id')
            if uid is not None and str(uid) != '':
                uids[str(uid)] = n
            st = tok.get('kuaishou.api_st')
            if st:
                sts[str(st)] = n
        prof = _read_json_safe(os.path.join(a.data_dir, 'login_device_profile.json'))
        if isinstance(prof, dict):
            q = {}
            for k, v in urllib.parse.parse_qsl(str(prof.get('query_raw') or ''), keep_blank_values=True):
                q[str(k)] = str(v)
            for fk in fp_vals:
                val = q.get(fk)
                if val:
                    fp_vals[fk][val] = n
    return {'uids': uids, 'sts': sts, 'fp': fp_vals}


def _verify_bound_account(acct, verify_online=True):
    env = acct.build_env()
    rc, d = run_ks(['doctor'], acct, env, timeout=180)
    od = {
        'rc': rc,
        'ok': bool(isinstance(d, dict) and d.get('ok')),
        'offlineSignersWork': bool(isinstance(d, dict) and (d.get('checks') or {}).get('offlineSignersWork')),
        'credentialsReady': bool(isinstance(d, dict) and d.get('credentialsReady')),
        'hasH5St': bool(isinstance(d, dict) and (d.get('credentials') or {}).get('hasH5St')),
        'networkRequestsSent': d.get('networkRequestsSent') if isinstance(d, dict) else None,
    }
    offline_ok = bool(od['ok'] and od['offlineSignersWork'] and od['credentialsReady']
                      and od['networkRequestsSent'] == 0)

    online = {'checked': False, 'writeRequestsSent': 0}
    online_ok = True
    if verify_online:
        rc2, d2 = run_ks(['status'], acct, env, timeout=150)
        auth_exp = is_auth_expired_result(d2)
        st_ok = bool(rc2 == 0 and isinstance(d2, dict) and d2.get('ok', True) is not False and not auth_exp)
        online_ok = st_ok
        online = {
            'checked': True,
            'ok': st_ok,
            'rc': rc2,
            'totalCoin': (d2.get('account') or {}).get('totalCoin') if isinstance(d2, dict) else None,
            'allCash': (d2.get('account') or {}).get('allCash') if isinstance(d2, dict) else None,
            'authExpired': auth_exp,
            'error': (d2.get('error') if isinstance(d2, dict) and not st_ok else None),
            'message': (mask_proxy_password_in_text(str(d2.get('message'))[:200], acct.effective_proxy())
                        if isinstance(d2, dict) and d2.get('message') and not st_ok else None),
            'readonlyStatusOnly': True,
            'writeRequestsSent': 0,
        }
    return {
        'offlineOk': offline_ok,
        'onlineOk': online_ok if verify_online else None,
        'overallOk': bool(offline_ok and (online_ok if verify_online else True)),
        'offlineDoctor': od,
        'onlineStatus': online,
    }


def _write_account_json(acct, cfg):
    os.makedirs(os.path.dirname(os.path.abspath(acct.config_path)), exist_ok=True)
    with open(acct.config_path, 'w', encoding='utf-8') as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    _chmod_safe(acct.config_path, 0o600)


def cmd_set_enabled(argv, router_accounts=None):
    pos, _opts = _parse_kv_argv(argv, (), ())
    # pos 形如 [NAME, on|off]
    if len(pos) != 2 and len(router_accounts or []) == 1 and len(pos) == 1:
        pos = [router_accounts[0], pos[0]]
    if len(pos) != 2:
        raise SystemExit('用法: run.sh set-enabled NAME on|off（仅子号）')
    name, state = pos[0], pos[1].strip().lower()
    if name == DEFAULT_ACCOUNT or not ACCOUNT_NAME_RE.match(name):
        raise SystemExit('set-enabled 仅支持合法子账号名（不允许 default）')
    if state not in ('on', 'off', 'true', 'false', '1', '0'):
        raise SystemExit('state 仅支持 on 或 off')
    val = state in ('on', 'true', '1')
    acct = Account(name)
    cfg = _read_json_safe(acct.config_path)
    cfg = dict(cfg) if isinstance(cfg, dict) else {}
    cfg['enabled'] = val
    _write_account_json(acct, cfg)
    print(json.dumps({'ok': True, 'account': name, 'enabled': val, 'configPath': acct.config_path,
                      'note': '立即生效于后续 --all 调度（正在运行中的批次不中断）'}, ensure_ascii=False, indent=2))
    return 0


def cmd_gen_fingerprint(argv):
    pos, opts = _parse_kv_argv(argv, ('model', 'base-profile', 'out'), ('force', 'list-models'))
    if pos:
        raise SystemExit('gen-fingerprint 不接收位置参数，请用 --model / --out / --base-profile 等选项')
    fp_mod = _get_fp_module()
    if opts['list-models']:
        print(json.dumps({'ok': True, 'networkRequestsSent': 0, 'templates': fp_mod.list_templates()},
                         ensure_ascii=False, indent=2))
        return 0
    base, base_path = _resolve_base_profile(opts['base-profile'])
    prof = _fp_gen_call(base, opts['model'] or 'auto')
    fv = fp_mod.extract_fp_values(prof)
    out_path = os.path.abspath(opts['out']) if opts['out'] else None
    if out_path:
        if os.path.isfile(out_path) and not opts['force']:
            raise SystemExit('输出文件已存在（如需覆盖请加 --force）: %s' % out_path)
        fp_mod._atomic_write_json(out_path, prof, 0o600)
    summary = {
        'ok': True,
        'networkRequestsSent': 0,
        'baseProfileUsed': base_path,
        'template': (prof.get('fingerprint_meta') or {}).get('template') or opts['model'],
        'mod': fv['mod'],
        'out': out_path,
        'profileWritten': bool(out_path),
        'fingerprintsHash': {k: short_hash(v, 'fp:' + k) for k, v in fv.items() if k != 'mod'},
        'kawMode': 'weapon_official_default',
    }
    if not out_path:
        summary['profile'] = prof  # 仅含新生成的公开设备参数与官方默认 kaw，无任何账号 token
        summary['hint'] = '未指定 --out，完整新 profile 见 profile 字段；也可指定 --out 直接写入文件（0600）'
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def _target_has_tokens(acct):
    return (os.path.isfile(os.path.join(acct.data_dir, 'login_tokens.json'))
            or os.path.isfile(os.path.join(acct.root_dir, 'login_tokens.json')))


def cmd_bind_fingerprint(argv, router_accounts=None):
    value_flags = ('from-dir', 'tokens-file', 'profile', 'model', 'base-profile', 'proxy', 'note')
    bool_flags = ('enabled', 'disable-receipt-tasks', 'force', 'no-refresh', 'no-verify')
    pos, opts = _parse_kv_argv(argv, value_flags, bool_flags)
    name = _resolve_positional_account_name(pos, router_accounts)
    fp_mod = _get_fp_module()

    from_dir = os.path.abspath(opts['from-dir']) if opts['from-dir'] else None
    tokens_file = os.path.abspath(opts['tokens-file']) if opts['tokens-file'] else None
    toks, tok_path = fp_mod.load_source_tokens(from_dir=from_dir, tokens_path=tokens_file)
    if toks is None:
        print(json.dumps({'ok': False, 'stage': 'precheck', 'networkRequestsSent': 0, 'smsSent': False,
                          'error': '源 login_tokens.json 不存在或不可读: %s' % tok_path}, ensure_ascii=False, indent=2))
        return 2
    source_cookies = fp_mod.load_source_cookies(from_dir=from_dir)

    uo = toks.get('user') if isinstance(toks.get('user'), dict) else {}
    src_uid = str(uo.get('user_id') or toks.get('uid') or '').strip()
    src_st = str(toks.get('kuaishou.api_st') or '').strip()
    acct = Account(name)

    # 预检 1：目标已有凭证时必须显式 --force（在网络请求之前拦截，避免白消耗一次登录请求）
    if _target_has_tokens(acct) and not opts['force']:
        print(json.dumps({
            'ok': False, 'stage': 'precheck', 'networkRequestsSent': 0, 'smsSent': False,
            'error': '子号 %s 已存在 login_tokens.json；确认要绑定全新指纹覆盖请加 --force（覆盖前会自动备份）' % name,
        }, ensure_ascii=False, indent=2))
        return 2

    # 预检 2：源凭证 user_id 归属检查 —— 严禁拿主号或别的子号 token 来绑定
    idx = _collect_existing_identity_index(exclude_name=name)
    if src_uid and src_uid in idx['uids']:
        owner = idx['uids'][src_uid]
        msg = ('该凭证属于内置主号 default（user_id 与主号相同），禁止绑定为子号以免顶掉/重复导入主号；'
               '请提供其它子号本人的 quickloginToken 凭证')
        if owner != DEFAULT_ACCOUNT:
            msg = '该源凭证的 user_id 已属于已有子号 %s，拒绝重复绑定到 %s（同一快手号多目录重复运行会被判撞车）' % (owner, name)
        print(json.dumps({
            'ok': False, 'stage': 'precheck', 'networkRequestsSent': 0, 'smsSent': False,
            'error': msg, 'conflictAccount': owner, 'uidHash': short_hash(src_uid, 'uid'),
        }, ensure_ascii=False, indent=2))
        return 2
    if src_st and src_st in idx['sts']:
        print(json.dumps({
            'ok': False, 'stage': 'precheck', 'networkRequestsSent': 0, 'smsSent': False,
            'error': '源 api_st 与已有账号 %s 完全相同，拒绝重复导入' % idx['sts'][src_st],
        }, ensure_ascii=False, indent=2))
        return 2

    # 构造新设备 profile（默认现场生成全新指纹；--profile 则使用指定 profile）
    profile_source = None
    base_path = None
    if opts['profile']:
        ppath = os.path.abspath(opts['profile'])
        prof = _read_json_safe(ppath)
        if not isinstance(prof, dict) or not prof.get('query_raw') or prof.get('common_form') is None:
            print(json.dumps({'ok': False, 'stage': 'precheck', 'networkRequestsSent': 0,
                              'error': '--profile 文件无效: %s' % ppath}, ensure_ascii=False, indent=2))
            return 2
        profile_source = ppath
    else:
        base_prof, base_path = _resolve_base_profile(opts['base-profile'])
        prof = _fp_gen_call(base_prof, opts['model'] or 'auto')
        profile_source = 'generated:' + str((prof.get('fingerprint_meta') or {}).get('template') or 'auto')

    # 预检 3：设备指纹撞车检查（did/oDid/rdid/egid；官方默认 kaw 已在体检白名单）
    fv = fp_mod.extract_fp_values(prof)
    if not fv['did'] or not fv['egid'] or not fv['kaw']:
        print(json.dumps({'ok': False, 'stage': 'precheck', 'networkRequestsSent': 0,
                          'error': '新 profile 缺少 did/egid/kaw，拒绝发起登录'}, ensure_ascii=False, indent=2))
        return 2
    for fk in ('did', 'oDid', 'rdid', 'egid'):
        val = fv.get(fk)
        if val and val in idx['fp'].get(fk, {}):
            print(json.dumps({
                'ok': False, 'stage': 'precheck', 'networkRequestsSent': 0, 'smsSent': False,
                'error': 'profile 的 %s 与已有账号 %s 撞车，拒绝绑定（请重新 gen-fingerprint）' % (fk, idx['fp'][fk][val]),
            }, ensure_ascii=False, indent=2))
            return 2

    # 绑定出口代理：显式 --proxy 优先；其次沿用该账号 account.json 已配置的代理；默认 direct 直连
    if opts['proxy'] is not None:
        bind_proxy = opts['proxy']
    else:
        bind_proxy = acct.effective_proxy() or 'direct'

    res = _fp_bind_call(prof, toks, source_cookies, bind_proxy, not opts['no-refresh'])
    pub_bind = fp_mod.public_view(res)
    if not res.get('ok'):
        print(json.dumps({
            'ok': False, 'account': name, 'bind': pub_bind,
            'credentialsWritten': False, 'accountJsonWritten': False,
            'smsSent': False, 'networkWriteRequestsSent': 0,
        }, ensure_ascii=False, indent=2))
        return 2

    # 绑定成功才落盘（标准 accounts/<NAME>/data/ 布局，自动备份旧文件、0600）
    target_data = os.path.join(acct.root_dir, 'data')
    try:
        save_info = fp_mod.save_bound_artifacts(
            target_data, res, overwrite=True, backup=True, target_root_dir=acct.root_dir, include_profile=True)
    except Exception as e:
        print(json.dumps({'ok': False, 'account': name, 'bind': pub_bind, 'credentialsWritten': False,
                          'error': '凭证落盘失败: %s' % sanitize_save_err(e)}, ensure_ascii=False, indent=2))
        return 2

    fresh_acct = Account(name)
    cfg = _read_json_safe(fresh_acct.config_path)
    cfg = dict(cfg) if isinstance(cfg, dict) else {}
    cfg['enabled'] = bool(opts['enabled'])
    if opts['note'] is not None:
        cfg['note'] = opts['note']
    elif not cfg.get('note'):
        cfg['note'] = '独立指纹(%s)' % ((prof.get('fingerprint_meta') or {}).get('template') or 'custom')
    if opts['proxy'] is not None:
        cfg['proxy'] = opts['proxy']
    if opts['disable-receipt-tasks'] or 'disable_receipt_tasks' not in cfg:
        cfg['disable_receipt_tasks'] = bool(opts['disable-receipt-tasks'])
    cfg['fingerprintTemplate'] = (prof.get('fingerprint_meta') or {}).get('template') or 'custom'
    cfg['bindMethod'] = 'quickLogin'
    cfg['lastBindAt'] = int(time.time())
    _write_account_json(fresh_acct, cfg)

    fresh_acct = Account(name)  # 重新加载配置使 proxy/enabled 等立即反映到验证子进程环境
    ver = _verify_bound_account(fresh_acct, verify_online=not opts['no-verify'])
    if not ver['overallOk']:
        cfg['enabled'] = False
        _write_account_json(fresh_acct, cfg)

    full_rep = collect_accounts_report(fix_permissions=True)
    related_collisions = [c for c in full_rep['collisions'] if name in c.get('accounts', [])]
    my_pub = next((a for a in full_rep['accounts'] if a['account'] == name), None)
    if related_collisions:
        cfg['enabled'] = False
        _write_account_json(fresh_acct, cfg)
        my_pub = next((a for a in collect_accounts_report(fix_permissions=False)['accounts'] if a['account'] == name), my_pub)

    overall_ok = bool(ver['overallOk'] and not related_collisions)
    out = {
        'ok': overall_ok,
        'account': name,
        'accountDir': fresh_acct.root_dir,
        'dataDir': fresh_acct.data_dir,
        'profileSource': profile_source,
        'baseProfileUsed': base_path,
        'bind': pub_bind,
        'saved': save_info,
        'config': {k: (mask_proxy_url(v) if k == 'proxy' and v else v) for k, v in cfg.items()},
        'verification': ver,
        'fingerprintCollisionsWithOtherAccounts': related_collisions,
        'accountInfo': my_pub,
        'smsSent': False,
        'networkWriteRequestsSent': 0,
        'nextSteps': [
            'enable 状态说明：%s' % (
                '已启用 enabled=true（已纳入 --all 多号串行调度）' if cfg.get('enabled')
                else '当前 enabled=false（安全默认）；验证通过后执行 ./run.sh set-enabled %s on 或下次绑定加 --enabled' % name),
            '查看体检：./run.sh accounts-doctor --pretty',
            '单号手动跑一趟日常任务：./run.sh --account %s daily --rounds 5' % name,
            '未来 api_st 过期(10007)但 quickloginToken 未过期时：./run.sh rebind-token %s（沿用同一指纹免短信刷新）' % name,
        ],
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if overall_ok else 2


def sanitize_save_err(e):
    return ('%s' % type(e).__name__)[:60]


def cmd_rebind_token(argv, router_accounts=None):
    """沿用子号既有 login_device_profile.json（did/egid/mod/kaw 不变）免短信刷新登录 token。"""
    value_flags = ('from-dir', 'tokens-file', 'proxy')
    bool_flags = ('enabled', 'no-refresh', 'no-verify')
    pos, opts = _parse_kv_argv(argv, value_flags, bool_flags)
    name = _resolve_positional_account_name(pos, router_accounts)
    fp_mod = _get_fp_module()

    acct = Account(name)
    prof_path = os.path.join(acct.data_dir, 'login_device_profile.json')
    tok_path_local = os.path.join(acct.data_dir, 'login_tokens.json')
    if not os.path.isfile(prof_path) or not os.path.isfile(tok_path_local):
        print(json.dumps({'ok': False, 'stage': 'precheck', 'networkRequestsSent': 0,
                          'error': '子号 %s 尚无既有 profile/login_tokens.json（首次绑定请用 bind-fingerprint）' % name},
                         ensure_ascii=False, indent=2))
        return 2
    old_prof = _read_json_safe(prof_path)
    old_toks = _read_json_safe(tok_path_local)
    if not isinstance(old_prof, dict) or not isinstance(old_toks, dict):
        print(json.dumps({'ok': False, 'stage': 'precheck', 'networkRequestsSent': 0,
                          'error': '既有 profile 或 login_tokens.json 损坏，拒绝操作'}, ensure_ascii=False, indent=2))
        return 2

    if opts['from-dir'] or opts['tokens-file']:
        from_dir = os.path.abspath(opts['from-dir']) if opts['from-dir'] else None
        tokens_file = os.path.abspath(opts['tokens-file']) if opts['tokens-file'] else None
        toks, src_path = fp_mod.load_source_tokens(from_dir=from_dir, tokens_path=tokens_file)
        source_cookies = fp_mod.load_source_cookies(from_dir=from_dir)
        if toks is None:
            print(json.dumps({'ok': False, 'stage': 'precheck', 'networkRequestsSent': 0,
                              'error': '指定源 login_tokens.json 不可读: %s' % src_path}, ensure_ascii=False, indent=2))
            return 2
    else:
        toks = old_toks
        source_cookies = fp_mod.load_source_cookies(from_dir=acct.data_dir)

    uo_new = toks.get('user') if isinstance(toks.get('user'), dict) else {}
    uo_old = old_toks.get('user') if isinstance(old_toks.get('user'), dict) else {}
    new_uid = str(uo_new.get('user_id') or toks.get('uid') or '').strip()
    old_uid = str(uo_old.get('user_id') or '').strip()
    if new_uid and old_uid and new_uid != old_uid:
        print(json.dumps({'ok': False, 'stage': 'precheck', 'networkRequestsSent': 0, 'smsSent': False,
                          'error': '源凭证 user_id 与该子号原有 user_id 不一致，拒绝换错账号'}, ensure_ascii=False, indent=2))
        return 2
    if new_uid:
        idx = _collect_existing_identity_index(exclude_name=name)
        if new_uid in idx['uids']:
            print(json.dumps({'ok': False, 'stage': 'precheck', 'networkRequestsSent': 0, 'smsSent': False,
                              'error': '源凭证已属于另一账号 %s，拒绝重复绑定' % idx['uids'][new_uid]},
                             ensure_ascii=False, indent=2))
            return 2

    bind_proxy = opts['proxy'] if opts['proxy'] is not None else (acct.effective_proxy() or 'direct')
    did_hash_before = short_hash(fp_mod.extract_fp_values(old_prof)['did'], 'fp:did')

    # 关键：传入 old_prof 本身（同一台虚拟设备刷新 token，did/egid/mod/build_props/kaw 全部保持原样）
    res = _fp_bind_call(old_prof, toks, source_cookies, bind_proxy, not opts['no-refresh'])
    pub_bind = fp_mod.public_view(res)
    if not res.get('ok'):
        print(json.dumps({
            'ok': False, 'account': name, 'bind': pub_bind,
            'credentialsWritten': False, 'didUnchanged': True,
            'smsSent': False,
        }, ensure_ascii=False, indent=2))
        return 2

    try:
        save_info = fp_mod.save_bound_artifacts(
            acct.data_dir, res, overwrite=True, backup=True, target_root_dir=acct.root_dir, include_profile=False)
    except Exception as e:
        print(json.dumps({'ok': False, 'account': name, 'bind': pub_bind, 'credentialsWritten': False,
                          'error': '凭证落盘失败: %s' % sanitize_save_err(e)}, ensure_ascii=False, indent=2))
        return 2

    after_prof = _read_json_safe(prof_path)
    did_hash_after = short_hash(fp_mod.extract_fp_values(after_prof)['did'], 'fp:did')

    prev_cfg = _read_json_safe(acct.config_path)
    prev_cfg = dict(prev_cfg) if isinstance(prev_cfg, dict) else {}
    desired_enabled = bool(opts['enabled']) if opts['enabled'] else bool(prev_cfg.get('enabled', True))
    prev_cfg['enabled'] = desired_enabled
    if opts['proxy'] is not None:
        prev_cfg['proxy'] = opts['proxy']
    prev_cfg['lastRebindTokenAt'] = int(time.time())
    _write_account_json(acct, prev_cfg)

    fresh_acct = Account(name)
    ver = _verify_bound_account(fresh_acct, verify_online=not opts['no-verify'])
    final_enabled = desired_enabled if ver['overallOk'] else False
    if prev_cfg.get('enabled') != final_enabled:
        prev_cfg['enabled'] = final_enabled
        _write_account_json(fresh_acct, prev_cfg)

    out = {
        'ok': bool(ver['overallOk']),
        'account': name,
        'bind': pub_bind,
        'saved': save_info,
        'didUnchanged': did_hash_before == did_hash_after and did_hash_before is not None,
        'didHash': did_hash_after,
        'enabled': final_enabled,
        'verification': ver,
        'smsSent': False,
        'networkWriteRequestsSent': 0,
        'note': '本次沿用该子号既有设备指纹刷新 token（未改 did/egid/mod）；若提示 quickloginToken 已过期，需用该子号最新凭证 --from-dir 或重新授权登录',
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out['ok'] else 2




# ---------------------------------------------------------------------------
# 执行调度（单号原生输出 / 多号串行错峰汇总）
# ---------------------------------------------------------------------------

def _build_passthrough_cmd(argv, acct):
    if argv and not argv[0].startswith('-') and '--data-dir' not in argv:
        return [PY, SCRIPT, argv[0], '--data-dir', acct.data_dir] + list(argv[1:])
    return [PY, SCRIPT] + list(argv)


def run_one_account(acct, rest_argv, multi_mode=False, skip_lock=False):
    """在给定账号上下文执行命令（调用方负责外层锁与错峰）。返回 dict 结果。"""
    cmd = rest_argv[0] if rest_argv else 'status'
    sub_argv = rest_argv[1:] if rest_argv else []
    t0 = time.time()

    if cmd == 'daily':
        rc = daily_main(sub_argv, acct)
        # 汇总本号 deltaCoin 供 --all 结算参考（从 last_run 结果里提取）
        summary_data = _read_json_safe(acct.last_run_json)
        delta = 0
        after_coin = None
        if isinstance(summary_data, list):
            for item in summary_data:
                d = (item or {}).get('data') or {}
                if isinstance(d, dict) and isinstance(d.get('deltaCoin'), int):
                    delta += d['deltaCoin']
                if isinstance(d, dict) and isinstance(d.get('afterCoin'), int):
                    after_coin = d['afterCoin']
        return {'account': acct.name, 'cmd': cmd, 'rc': rc, 'ok': rc == 0,
                'deltaCoinSumOfSteps': delta, 'lastAfterCoin': after_coin,
                'elapsedSec': round(time.time() - t0, 1)}

    if cmd == 'extra-light':
        rc = extra_light_main(sub_argv, acct)
        return {'account': acct.name, 'cmd': cmd, 'rc': rc, 'ok': rc == 0,
                'elapsedSec': round(time.time() - t0, 1)}

    # 透传命令
    cmd_list = _build_passthrough_cmd(rest_argv or ['status'], acct)
    env = acct.build_env()
    proxy = env.get('KS_PROXY')
    is_write = cmd not in READONLY_CMDS

    def _exec_passthrough():
        if not multi_mode:
            # 单号模式：原样输出子进程 stdout/stderr 与退出码
            p = subprocess.run(cmd_list, env=env, cwd=BASE_DIR)
            return p.returncode, None
        timeout = max(900, 300 + 120 * 10) if cmd == 'watch' else (900 if is_write else 240)
        try:
            p = subprocess.run(cmd_list, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               timeout=timeout, universal_newlines=True, env=env, cwd=BASE_DIR)
        except subprocess.TimeoutExpired:
            return 124, {'ok': False, 'error': 'subprocess_timeout', 'timeout': timeout}
        out = (p.stdout or '').strip()
        try:
            d = json.loads(out) if out else {}
        except ValueError:
            d = {'ok': False, 'rawOutput': mask_proxy_password_in_text(out[-400:], proxy),
                 'stderr': mask_proxy_password_in_text((p.stderr or '')[-200:], proxy)}
        return p.returncode, d

    if multi_mode:
        rc, d = _exec_passthrough()
        log_line('<<< %s: rc=%s %s' % (cmd, rc, fmt_summary(cmd, d)), acct)
        ok_flag = bool(isinstance(d, dict) and (d.get('ok') is not False)) and rc == 0
        auth_exp = is_auth_expired_result(d)
        res = {
            'account': acct.name, 'cmd': cmd, 'rc': rc, 'ok': ok_flag,
            'authExpired': auth_exp, 'elapsedSec': round(time.time() - t0, 1),
            'summary': fmt_summary(cmd, d) if cmd in KNOWN_CMDS else None,
        }
        if cmd == 'status' and isinstance(d, dict):
            res['totalCoin'] = (d.get('account') or {}).get('totalCoin')
            res['allCash'] = (d.get('account') or {}).get('allCash')
        elif cmd == 'doctor' and isinstance(d, dict):
            res['credentialsReady'] = d.get('credentialsReady')
        elif isinstance(d, dict) and 'deltaCoin' in d:
            res['deltaCoin'] = d.get('deltaCoin')
        return res

    rc, _ = _exec_passthrough()
    return {'account': acct.name, 'cmd': cmd, 'rc': rc, 'ok': rc == 0}


def dispatch_targets(accts, rest_argv, opts, is_multi):
    cmd = rest_argv[0] if rest_argv else 'status'
    is_write = cmd not in READONLY_CMDS
    gap_lo, gap_hi = parse_account_gap(opts['account_gap'], is_write)
    # 账号级 account.json 可配置自身完成后额外休息区间 account_jitter: [min, max]
    exclude = set(opts['exclude'])

    ran_any = False
    results = []
    for acct in accts:
        if not acct.is_default and not os.path.isdir(acct.root_dir):
            results.append({'account': acct.name, 'ok': False, 'rc': 2,
                            'error': 'account directory not found: %s' % acct.root_dir})
            if not is_multi:
                print(json.dumps({'ok': False, 'error': 'account_not_found', 'account': acct.name,
                                  'expectedDir': acct.root_dir}, ensure_ascii=False))
                return 2
            continue
        if opts['all'] and not acct.enabled:
            log_line('skip account %s (enabled=false in account.json)' % acct.name, acct)
            results.append({'account': acct.name, 'ok': True, 'skipped': True, 'reason': 'disabled_in_config'})
            continue
        if acct.name in exclude:
            continue

        # 多号模式下，除第一个实际执行的号之前外，号间随机错峰（不并发齐刷）
        if is_multi and ran_any:
            aj = acct.config.get('account_jitter')
            lo, hi = gap_lo, gap_hi
            if isinstance(aj, (list, tuple)) and len(aj) == 2:
                try:
                    lo, hi = max(0.0, float(aj[0])), max(0.0, float(aj[1]))
                    if hi < lo:
                        lo, hi = hi, lo
                except (TypeError, ValueError):
                    pass
            delay = random.uniform(lo, hi) if hi > lo else lo
            log_line('多号串行：与下一账号 %s 之间随机错峰 sleep %.0fs' % (acct.name, delay), acct)
            time.sleep(delay)

        lock = None
        if is_write:
            lock = AccountLock(acct.lock_file)
            if not lock.acquire():
                if not is_multi:
                    # 与旧版 run.sh flock 冲突时输出格式完全保持一致
                    print(json.dumps({'ok': True, 'skipped': 'already_running'}, ensure_ascii=False))
                    return 0
                log_line('账号锁被占用，跳过本号（already_running）', acct)
                results.append({'account': acct.name, 'ok': True, 'skipped': True, 'reason': 'already_running'})
                continue

        try:
            if not acct.enabled and not opts['all'] and not is_multi:
                log_line('注意：account.json 中 enabled=false，因用户显式指定 --account 仍执行本次命令', acct)
            ran_any = True
            r = run_one_account(acct, rest_argv or ['status'], multi_mode=is_multi)
            results.append(r)
            if not is_multi:
                return r['rc']
        finally:
            if lock is not None:
                lock.release()

    if is_multi:
        summary = {
            'ok': all(r.get('ok') is not False or r.get('skipped') for r in results) if results else True,
            'mode': 'all' if opts['all'] else 'multi-account',
            'accountsRequested': len(accts),
            'accountsExecuted': sum(1 for r in results if not r.get('skipped')),
            'authExpiredAccounts': [r['account'] for r in results if r.get('authExpired')],
            'results': results,
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
        try:
            mpath = os.path.join(BASE_DIR, 'logs', 'multi_last_run.json')
            os.makedirs(os.path.dirname(mpath), exist_ok=True)
            with open(mpath, 'w', encoding='utf-8') as f:
                json.dump(summary, f, ensure_ascii=False, indent=2)
            _chmod_safe(mpath, 0o600)
        except OSError:
            pass
        return 0 if summary['ok'] else 1
    return 0


def main():
    if os.name != 'nt':
        try:
            sys.stdout.reconfigure(encoding='utf-8')
        except Exception:
            pass
    argv = sys.argv[1:]
    opts, rest = extract_router_args(argv)
    cmd = rest[0] if rest else 'status'
    sub_argv = rest[1:] if rest else []

    # 管理命令（本地处理，不透传）
    if cmd == 'accounts':
        rep = collect_accounts_report(fix_permissions=False)
        # accounts 列表即使 disabled 账号未放凭证也正常返回 ok 仅代表 enabled 账号健康；单独给出轻量列表退出码 0
        if opts['pretty']:
            print_accounts_pretty(rep, doctor_mode=False)
        else:
            print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 0
    if cmd == 'accounts-doctor':
        rep = collect_accounts_report(fix_permissions=opts['fix_permissions'])
        if opts['pretty']:
            print_accounts_pretty(rep, doctor_mode=True)
        else:
            print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 0 if rep['ok'] else 2
    if cmd == 'init-account':
        return cmd_init_account(sub_argv)
    if cmd == 'gen-fingerprint':
        return cmd_gen_fingerprint(sub_argv)
    if cmd == 'bind-fingerprint':
        return cmd_bind_fingerprint(sub_argv, router_accounts=opts['accounts'])
    if cmd == 'rebind-token':
        return cmd_rebind_token(sub_argv, router_accounts=opts['accounts'])
    if cmd == 'set-enabled':
        return cmd_set_enabled(sub_argv, router_accounts=opts['accounts'])

    accts, is_multi = resolve_target_accounts(opts)
    if not accts:
        raise SystemExit('没有可执行的账号（检查 --all / --account / --no-default 组合）')
    return dispatch_targets(accts, rest or ['status'], opts, is_multi)


if __name__ == '__main__':
    sys.exit(main())
