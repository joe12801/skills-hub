# -*- coding: utf-8 -*-
"""快手极速版（NEBULA）签到 / 宝箱领金币 / 看视频上报与领红包 纯 Python 客户端。

特点：
  - 完全本地离线签名（Unicorn 执行 libkwsgmain.so / libksxgs.so / libw_fixed.so），
    运行时不依赖手机、快手 App、ADB、Frida 或抓包进程。
  - 只复用已有的登录凭证（kuaishou.api_st + kuaishou.api_client_salt）与设备公共参数，
    脚本内【没有任何短信或登录接口】，绝不触发发码。
  - 凭据只从本地数据目录 / 环境变量 / CLI 参数读取，Cookie 仅在内存维护、不写回磁盘，
    所有输出与异常信息自动脱敏 api_st / api_client_salt / kaw，不打印任何完整 token。

数据与凭证查找优先级（后者为兜底）：
  1. CLI 参数 --data-dir / --profile / --tokens
  2. 环境变量 KS_DATA_DIR（默认 ~/.kuaishou-nebula）、KS_PROFILE_PATH、KS_TOKENS_PATH、
     或 KS_API_ST + KS_API_SALT 直接注入
  3. <data_dir>/login_device_profile.json 与 <data_dir>/login_tokens.json
     （若沿用已有登录项目的 work 目录，直接设 KS_DATA_DIR=<项目>/work 即可，无需复制敏感文件）

多账号/出口隔离环境变量（可选，均向后兼容）：
  KS_PROXY               独立代理地址（http/https/socks5/socks5h），设置后原生与 H5 请求统一走该代理并忽略外部 HTTP(S)_PROXY；
                         设为 direct 表示强制直连并忽略外部代理；不设则保持原样。异常信息中的代理密码自动脱敏。
  KS_EXTRA_STATE_FILE    单次任务当日防重状态文件完整路径（多号时必须各自独立）
  KS_DISABLE_RECEIPT_TASKS=1  关闭 20040/20039 评论/收藏纯回执任务

子命令：
  doctor         纯本地自检：依赖、SO、mini APK、凭证文件字段与离线签名链（零网络）
  status         只读查看金币余额、签到、宝箱、视频红包状态（默认命令）
  signin         签到领金币（今日已签自动跳过写请求）
  box            宝箱可开启时领取（冷却中只读提示剩余秒数）
  watch          看视频计时上报 N 轮（真实等待 processDuration+extra_wait 秒），结束后自动领可领红包
  claim-video    只领取当前已可领的视频红包节点
"""
import argparse
import base64
import contextlib
import hashlib
import io
import json
import os
import random
import re
import sys
import time
import urllib.parse

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import requests  # noqa: E402

SIG_SALT = '772867c19925'  # 快手 App 级公开签名常量（非用户凭据）
DEFAULT_UA = 'kwai-android'


class EncourageApiError(RuntimeError):
    """业务接口返回非预期 result 或本地配置缺失时抛出（消息已脱敏）。"""


def mask_proxy_url(proxy):
    """脱敏代理地址：去掉用户名与密码，仅保留 scheme://host:port（供日志/体检展示）。"""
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


@contextlib.contextmanager
def _silence_native():
    """同时静默 Python sys.stdout/stderr 与 C 层 fd 1/2（Unicorn 的 RegisterNatives 打印）。"""
    buf = io.StringIO()
    saved_out = saved_err = None
    with open(os.devnull, 'wb') as devnull:
        try:
            sys.stdout.flush()
            sys.stderr.flush()
            saved_out = os.dup(1)
            saved_err = os.dup(2)
        except OSError:
            saved_out = saved_err = None
        try:
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                if saved_out is not None:
                    os.dup2(devnull.fileno(), 1)
                    os.dup2(devnull.fileno(), 2)
                yield
        finally:
            if saved_out is not None:
                os.dup2(saved_out, 1)
                os.dup2(saved_err, 2)
                os.close(saved_out)
                os.close(saved_err)


def _as_dict(obj):
    if isinstance(obj, dict):
        return obj
    if isinstance(obj, str) and obj.strip():
        try:
            v = json.loads(obj)
            return v if isinstance(v, dict) else {}
        except Exception:
            return {}
    return {}


def _to_task_id(val):
    try:
        return int(val)
    except (TypeError, ValueError):
        return str(val or '')


def _read_json_file(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


class NebulaApiClient:
    """快手极速版通用签名请求客户端（支持 GET / POST-form / POST-JSON，无登录/短信方法）。"""

    def __init__(self, data_dir=None, profile_path=None, tokens_path=None):
        self.data_dir = os.path.abspath(
            data_dir or os.environ.get('KS_DATA_DIR')
            or os.path.join(os.path.expanduser('~'), '.kuaishou-nebula')
        )
        self.profile_path = os.path.abspath(
            profile_path or os.environ.get('KS_PROFILE_PATH')
            or os.path.join(self.data_dir, 'login_device_profile.json')
        )
        self.tokens_path = os.path.abspath(
            tokens_path or os.environ.get('KS_TOKENS_PATH')
            or os.path.join(self.data_dir, 'login_tokens.json')
        )
        self.proxy = ''
        self._load_secrets_from_disk()
        self._signers = None
        self.http = requests.Session()
        proxy = (os.environ.get('KS_PROXY') or '').strip()
        if proxy.lower() in ('direct', 'none'):
            # 显式直连：不设置 proxies，并忽略外部环境变量 HTTP_PROXY/HTTPS_PROXY/ALL_PROXY
            self.http.trust_env = False
            proxy = 'direct'
        elif proxy:
            scheme = proxy.split('://', 1)[0].lower() if '://' in proxy else ''
            if scheme not in ('http', 'https', 'socks5', 'socks5h'):
                raise EncourageApiError('KS_PROXY 仅支持 http/https/socks5/socks5h:// 代理地址，或 direct 直连')
            # 原生与 H5 全部共用 self.http：统一绑定该代理并关闭外部代理环境变量读取，防止多号串出口
            self.http.proxies.update({'http': proxy, 'https': proxy})
            self.http.trust_env = False
        self.proxy = proxy

    def _load_secrets_from_disk(self):
        if not os.path.isfile(self.profile_path):
            raise EncourageApiError(
                '未找到设备公共参数 login_device_profile.json：%s。'
                '可将已有的 login_device_profile.json 放入该路径，或设环境变量 KS_DATA_DIR '
                '指向已有登录项目的 work 目录，或参考 assets/login_device_profile.example.json 准备。'
                % self.profile_path
            )
        prof = _read_json_file(self.profile_path)
        self.profile = prof
        self.host = prof['host'].rstrip('/')
        self.query_raw = prof['query_raw']
        self.common_form = [(str(k), str(v)) for k, v in prof['common_form']]
        self.kaw = prof.get('kaw') or ''
        self.base_headers = dict(prof.get('base_headers') or {})

        tokens = {}
        if os.path.isfile(self.tokens_path):
            tokens = _read_json_file(self.tokens_path) or {}
        self.api_st = os.environ.get('KS_API_ST') or tokens.get('kuaishou.api_st') or ''
        self.api_client_salt = os.environ.get('KS_API_SALT') or tokens.get('kuaishou.api_client_salt') or ''

        # Cookie 只在内存维护：仅保留真机已登录业务请求携带的三个键
        cookies = {}
        ck_path = os.path.join(os.path.dirname(self.tokens_path), 'login_cookies.json')
        if os.path.isfile(ck_path):
            try:
                raw_ck = _read_json_file(ck_path) or {}
                for k in ('region_ticket', '__NSWJ'):
                    # 保留空值键：__NSWJ= 必须出现在 Cookie 中，否则服务端报 result=50 签名验证失败
                    if k in raw_ck and raw_ck[k] is not None:
                        cookies[k] = str(raw_ck[k])
            except Exception:
                pass
        if self.api_st:
            cookies['kuaishou.api_st'] = self.api_st
        self.cookies = cookies

    def _redact(self, text):
        s = str(text)
        for secret in (self.api_st, self.api_client_salt, self.kaw):
            if secret and len(str(secret)) >= 6:
                s = s.replace(str(secret), '***')
        proxy = getattr(self, 'proxy', '') or ''
        if proxy and proxy not in ('direct', 'none'):
            if proxy in s:
                s = s.replace(proxy, mask_proxy_url(proxy))
            try:
                sp = urllib.parse.urlsplit(proxy)
                if sp.password:
                    for pw in (sp.password, urllib.parse.unquote(sp.password), urllib.parse.quote(urllib.parse.unquote(sp.password), safe='')):
                        if pw and len(pw) >= 2:
                            s = s.replace(pw, '***')
            except Exception:
                pass
        return s

    def _ensure_signers(self):
        if self._signers is None:
            with _silence_native():
                from kwsg_offline import KwsgSigner
                from xgs_offline import XgsSigner
                from kas_offline import KasSigner
                prof = self.profile or {}
                bp = prof.get('build_props') or None
                sp = prof.get('sys_props') or None
                self._signers = (
                    KwsgSigner(rooted=True, build_props=bp, sys_props=sp),
                    XgsSigner(sys_props=sp),
                    KasSigner(sys_props=sp),
                )
        return self._signers

    def _cookie_header(self):
        return ';'.join('%s=%s' % (k, v) for k, v in self.cookies.items())

    @staticmethod
    def _manual_parse_q(qstr):
        """手动按 & 和 = 拆分并 unquote（严禁 parse_qsl / unquote_plus，防止空值或 + 被改变）。"""
        out = {}
        for part in qstr.split('&'):
            if not part:
                continue
            k, _, v = part.partition('=')
            ku = urllib.parse.unquote(k)
            vu = urllib.parse.unquote(v)
            if ku.startswith('__NS') or ku in ('sig', 'sig2'):
                continue
            out[ku] = vu
        return out

    def build_request_any(self, method, path, query=None, form=None, json_body=None, extra_headers=None,
                          sign_json_body=False):
        method = method.upper()
        is_json = json_body is not None
        biz_q = list(query.items()) if isinstance(query, dict) else ([(k, v) for k, v in query] if query else [])
        biz_f = list(form.items()) if isinstance(form, dict) else ([(k, str(v)) for k, v in form] if form else [])

        q_pairs_for_url = list(biz_q)
        # GET 与 POST-JSON：common_form（除 passport_account_image，含空值 uQaTag/videoModelCrowdTag）放进 URL query
        # POST form-urlencoded：common_form 留在 form body
        if method == 'GET' or is_json:
            existing_qk = set(self._manual_parse_q(self.query_raw).keys()) | {str(k) for k, _ in q_pairs_for_url}
            for k, v in self.common_form:
                if k != 'passport_account_image' and k not in existing_qk:
                    q_pairs_for_url.append((k, v))
                    existing_qk.add(k)

        q_str = self.query_raw
        if q_pairs_for_url:
            q_str = q_str + '&' + urllib.parse.urlencode([(str(k), str(v)) for k, v in q_pairs_for_url])

        both = self._manual_parse_q(q_str)
        post_form_items = None
        body_bytes = None
        body_str = None
        ct = None
        if is_json:
            body_str = json.dumps(json_body, ensure_ascii=False, separators=(',', ':'))
            body_bytes = body_str.encode('utf-8')
            ct = 'application/json; charset=UTF-8'
        elif method in ('POST', 'PUT') or form is not None:
            post_form_items = [(str(k), str(v)) for k, v in biz_f] + [(str(k), str(v)) for k, v in self.common_form]
            for k, v in post_form_items:
                both.setdefault(k, v)
            body_bytes = urllib.parse.urlencode(post_form_items).encode('utf-8')
            ct = 'application/x-www-form-urlencoded'

        clean = {k: v for k, v in both.items() if not k.startswith('__NS') and k not in ('sig', 'sig2')}
        pt = ''.join('%s=%s' % (k, clean[k]) for k in sorted(clean))
        # KRN isJsonAndSig / sigForJsonBody（Lmdn/c;->c）：pt 末尾原样拼接紧凑 JSON 请求体字符串
        # 仅用于显式声明 sigForJsonBody 的接口（如 /rest/n/ug/encourage/task/report），默认关闭以兼容普通 JSON 接口。
        if is_json and sign_json_body and body_str is not None:
            pt = pt + body_str

        kw, xgs, ks = self._ensure_signers()
        with _silence_native():
            sig = hashlib.md5((pt + SIG_SALT).encode('utf-8')).hexdigest()
            sig3 = kw.atlas_sign(path + sig)
            xf = xgs.xfalcon(path + pt)
            ori = path + (sig3 or '') + (self.kaw or '')
            kas = ks.kas(ori) if ori else ''

        url = '%s%s?%s&sig=%s&__NS_sig3=%s&__NS_xfalcon=%s' % (
            self.host, path, q_str, sig, sig3, urllib.parse.quote(xf, safe=''))
        if self.api_client_salt:
            tokensig = hashlib.sha256((sig + self.api_client_salt).encode('utf-8')).hexdigest()
            url += '&__NStokensig=' + tokensig

        headers = dict(self.base_headers)
        headers['User-Agent'] = DEFAULT_UA
        headers['X-REQUESTID'] = str(int(time.time() * 1000)) + str(random.randint(100000, 999999))
        if ct:
            headers['Content-Type'] = ct
        headers['kaw'] = self.kaw
        if kas:
            headers['kas'] = kas
        headers['Cookie'] = self._cookie_header()
        if extra_headers:
            headers.update(extra_headers)
        return url, body_bytes, headers

    def api(self, method, path, query=None, form=None, json_body=None, extra_headers=None, sign_json_body=False):
        url, body, headers = self.build_request_any(
            method, path, query=query, form=form, json_body=json_body,
            extra_headers=extra_headers, sign_json_body=sign_json_body)
        resp = self.http.request(method.upper(), url, data=body, headers=headers, timeout=30)
        for k, v in resp.cookies.items():
            self.cookies[k] = v
        self.http.cookies.clear()
        try:
            j = resp.json()
        except Exception:
            j = {'_raw_text': resp.text[:2000], '_http_status': resp.status_code}
        if isinstance(j, dict):
            j = {k: v for k, v in j.items()}
        return resp.status_code, j


class KuaishouEncourageClient(NebulaApiClient):
    KRN_PREFIX = '/rest/nebula'
    UNION_PREFIX = '/rest/n/encourage/unionTask'
    DEFAULT_SOURCE = 'bottom_guide_second'

    CARD_TYPE_WATCH_VIDEO = 1007
    NODE_STATUS_WAIT_AWARD = 2
    CLAIM_ONE_CLICK = 1
    CLAIM_NODE_SPECIFIED = 3
    SIGNIN_TASK_ID = 20022

    def __init__(self, data_dir=None, profile_path=None, tokens_path=None, source=None):
        super().__init__(data_dir=data_dir, profile_path=profile_path, tokens_path=tokens_path)
        if not self.api_st:
            raise EncourageApiError(
                '未找到登录凭证 kuaishou.api_st（读取路径 %s）。任务接口需要本人已登录 token；'
                '本工具不包含短信登录功能，请提供有效 login_tokens.json 或设置 KS_API_ST/KS_API_SALT。'
                % self.tokens_path
            )
        self.source = source or self.DEFAULT_SOURCE
        self.kds_query = {
            'kdsBundleId': 'GrowthUGEPage',
            'kdsBundleVersionCode': 3591,
            'kdsComponentName': 'main',
        }
        self.kds_headers = {'Referer': 'https://rn.kuaishou.com/'}

    # ---------------- 只读查询 ----------------
    def get_basic_info(self):
        sc, j = self.api('GET', self.KRN_PREFIX + '/encourage/homepage/basicInfo',
                         query={'source': self.source})
        if sc != 200 or j.get('result') != 1:
            raise EncourageApiError(self._redact(
                'basicInfo failed: http=%s result=%s err=%r' % (sc, j.get('result'), j.get('error_msg'))))
        return j

    def get_coin_balance(self):
        j = self.get_basic_info()
        ai = (j.get('data') or {}).get('accountInfo') or {}
        return int(ai.get('totalCoin') or 0)

    def get_account_summary(self):
        j = self.get_basic_info()
        ai = (j.get('data') or {}).get('accountInfo') or {}
        return {
            'totalCoin': ai.get('totalCoin'),
            'allCash': ai.get('allCash'),
            'exchangeTips': ai.get('exchangeTips'),
        }

    def get_tasks_data(self):
        q = {'source': self.source}
        q.update(self.kds_query)
        sc, j = self.api('GET', self.KRN_PREFIX + '/encourage/homepage/tasks',
                         query=q, extra_headers=dict(self.kds_headers))
        if sc != 200 or j.get('result') != 1:
            raise EncourageApiError(self._redact(
                'tasks failed: http=%s result=%s err=%r' % (sc, j.get('result'), j.get('error_msg'))))
        return _as_dict(j.get('data'))

    @staticmethod
    def _iter_daily_tasks(tasks_data):
        dmv = (tasks_data or {}).get('dailyTaskView') or {}
        for key in ('unionMatrixDailyTasks', 'dailyTasks', 'frequentlyPlayedTasks', 'flagTaskList'):
            lst = dmv.get(key)
            if isinstance(lst, list):
                for t in lst:
                    if isinstance(t, dict):
                        yield t

    def find_signin_task(self, tasks_data):
        for t in self._iter_daily_tasks(tasks_data):
            if t.get('taskId') == self.SIGNIN_TASK_ID:
                return t
        for t in self._iter_daily_tasks(tasks_data):
            title = str(t.get('title') or '')
            if '签到' in title and '淘宝' not in title:
                return t
        return None

    @staticmethod
    def get_video_card(tasks_data):
        cts = ((tasks_data or {}).get('cardTaskView') or {}).get('cardTasks') or []
        for ct in cts:
            if ct.get('taskCardId') == KuaishouEncourageClient.CARD_TYPE_WATCH_VIDEO:
                return _as_dict(ct.get('taskCardShowDetail'))
        for ct in cts:
            det = _as_dict(ct.get('taskCardShowDetail'))
            if isinstance(det.get('redPacketNodes'), list):
                return det
        return {}

    def get_treasure_box_info(self):
        j = {}
        for prefix in ('/rest/n', '/rest/nebula'):
            sc, j = self.api('GET', prefix + '/encourage/unionTask/treasureBox/info',
                             query={'source': self.source})
            if sc == 200 and j.get('result') == 1:
                j['_queried_path'] = prefix + '/encourage/unionTask/treasureBox/info'
                return j
        return j

    # ---------------- 签到 ----------------
    def sign_in(self, force=False):
        before = self.get_coin_balance()
        tasks_data = self.get_tasks_data()
        task = self.find_signin_task(tasks_data)
        if not task and not force:
            return {'ok': False, 'step': 'find_task', 'message': '未找到签到任务', 'beforeCoin': before}
        if task and task.get('taskStatus') == 'TASK_COMPLETED' and not force:
            return {
                'ok': True, 'alreadySigned': True, 'skipped': True,
                'beforeCoin': before, 'afterCoin': before, 'deltaCoin': 0,
            }
        etli = (task or {}).get('eventTrackingLogInfo')
        etli_str = json.dumps(etli, ensure_ascii=False, separators=(',', ':')) if etli is not None else ''
        sc, j = self.api('POST', self.UNION_PREFIX + '/signIn/report',
                         form={'eventTrackingLogInfo': etli_str})
        after = self.get_coin_balance()
        award_amount = 0
        d = _as_dict(j.get('data'))
        rrr = _as_dict(d.get('reportRewardResult'))
        et = _as_dict(rrr.get('eventTrackingAwardInfo'))
        for item in (et.get('awardInfo') or []):
            if isinstance(item, dict):
                try:
                    award_amount += int(item.get('amount') or 0)
                except (TypeError, ValueError):
                    pass
        return {
            'ok': sc == 200 and j.get('result') == 1,
            'alreadySigned': False,
            'result': j.get('result'),
            'error_msg': j.get('error_msg'),
            'awardAmountFromResp': award_amount,
            'beforeCoin': before, 'afterCoin': after, 'deltaCoin': after - before,
        }

    # ---------------- 宝箱 ----------------
    def treasure_box_reward(self, layout_page='NAVBAR_BUBBLE'):
        before = self.get_coin_balance()
        info = self.get_treasure_box_info()
        if info.get('result') != 1:
            return {'ok': False, 'step': 'info', 'result': info.get('result'),
                    'error_msg': info.get('error_msg'), 'beforeCoin': before}
        d = _as_dict(info.get('data'))
        remain = d.get('remainSeconds')
        reward_count = d.get('rewardCount')
        try:
            remain_int = int(remain or 0)
        except (TypeError, ValueError):
            remain_int = 0
        if remain_int > 0:
            return {
                'ok': True, 'skipped': True, 'reason': 'cooldown',
                'remainSeconds': remain_int, 'rewardCount': reward_count,
                'beforeCoin': before, 'afterCoin': before, 'deltaCoin': 0,
            }
        etli = d.get('eventTrackingLogInfo')
        etli_str = json.dumps(etli, ensure_ascii=False, separators=(',', ':')) if etli is not None else ''
        sc, j = self.api('POST', self.UNION_PREFIX + '/treasureBox/report',
                         form={'layoutPage': layout_page, 'eventTrackingLogInfo': etli_str})
        after = self.get_coin_balance()
        dj = _as_dict(j.get('data'))
        title = _as_dict(dj.get('title'))
        return {
            'ok': sc == 200 and j.get('result') == 1,
            'skipped': False,
            'result': j.get('result'),
            'error_msg': j.get('error_msg'),
            'toast': title.get('text') or dj.get('toast'),
            'awardAmountFromResp': title.get('rewardCount'),
            'beforeCoin': before, 'afterCoin': after, 'deltaCoin': after - before,
        }

    # ---------------- 看视频阶段 A：计时上报 ----------------
    def startup_watch_widget(self):
        extra = json.dumps({'ignoreReclock': True, 'startNewContext': True}, separators=(',', ':'))
        sc, j = self.api('POST', self.UNION_PREFIX + '/startup', form={
            'requestType': '1',
            'encourageStartupSource': 'widgetPrefetch',
            'extraParams': extra,
        })
        if sc != 200 or j.get('result') != 1:
            raise EncourageApiError(self._redact(
                'unionTask/startup failed: http=%s result=%s err=%r' % (sc, j.get('result'), j.get('error_msg'))))
        data = _as_dict(j.get('data'))
        wlist = ((data.get('widgetInfo') or {}).get('widgetList')) or []
        widget = None
        for w in wlist:
            if isinstance(w, dict) and w.get('widgetType') == 'WATCH_PHOTO':
                widget = w
                break
        if widget is None and wlist and isinstance(wlist[0], dict):
            widget = wlist[0]
        if not widget:
            raise EncourageApiError('startup response has no widgetList')
        return widget

    @staticmethod
    def _state_from_metadata(meta, fallback_widget=None):
        meta = _as_dict(meta)
        ev = _as_dict(meta.get('reportEvent'))
        pd = meta.get('processDuration') or 10
        try:
            pd = float(pd)
        except (TypeError, ValueError):
            pd = 10.0
        return {
            'widgetType': (fallback_widget.get('widgetType') if isinstance(fallback_widget, dict) else None) or 'WATCH_PHOTO',
            'reportId': ev.get('reportId') or '',
            'url': ev.get('url') or '/rest/n/encourage/unionTask/widget/reportWatchCompleteEvent',
            'eventType': ev.get('eventType') or 'WATCH_PHOTO_REPORT',
            'processDuration': pd,
            'status': meta.get('status'),
        }

    def watch_video_report_once(self, state=None, extra_wait=2.0):
        if state is None or not state.get('reportId'):
            widget = self.startup_watch_widget()
            wt = _as_dict(widget.get('watchTimer'))
            meta = _as_dict(wt.get('metadata'))
            state = self._state_from_metadata(meta, fallback_widget=widget)
        state['widgetType'] = state.get('widgetType') or 'WATCH_PHOTO'

        wait_s = float(state.get('processDuration') or 10) + float(extra_wait)
        time.sleep(wait_s)

        path = state.get('url') or (self.UNION_PREFIX + '/widget/reportWatchCompleteEvent')
        if path.startswith('http://') or path.startswith('https://'):
            path = urllib.parse.urlsplit(path).path

        form = {
            'widgetType': state.get('widgetType') or 'WATCH_PHOTO',
            'bizType': 'ENCOURAGE_UNION_WIDGET',
            'reportEventType': state.get('eventType') or 'WATCH_PHOTO_REPORT',
            'reportId': state.get('reportId') or '',
            'extraParams': '',
            'repeatRequest': 'false',
        }
        sc, j = self.api('POST', path, form=form)
        w_out = _as_dict(j.get('widget'))
        wt_out = _as_dict(w_out.get('watchTimer'))
        meta_out = _as_dict(wt_out.get('metadata'))
        next_state = self._state_from_metadata(meta_out, fallback_widget=w_out) if meta_out else None
        toast = _as_dict(_as_dict(w_out.get('toast')).get('metadata'))
        return {
            'ok': sc == 200 and j.get('result') == 1,
            'result': j.get('result'),
            'error_msg': j.get('error_msg'),
            'waitSeconds': wait_s,
            'grantInfo': j.get('grantInfo'),
            'toast': {k: toast.get(k) for k in ('title', 'subTitle') if k in toast} or None,
            'nextState': next_state,
        }

    def watch_video_rounds(self, rounds=1, extra_wait=2.0, claim_after=True, max_claims=5):
        before = self.get_coin_balance()
        state = None
        rounds_out = []
        for i in range(int(rounds)):
            r = self.watch_video_report_once(state=state, extra_wait=extra_wait)
            rounds_out.append({k: r.get(k) for k in ('ok', 'result', 'grantInfo', 'toast', 'waitSeconds', 'error_msg')})
            state = r.get('nextState')
            if not r.get('ok'):
                break
            if state is not None and not state.get('reportId') and i < int(rounds) - 1:
                state = None

        claim_res = None
        if claim_after:
            claim_res = self.claim_video_red_packets(max_claims=max_claims)
        after = self.get_coin_balance()
        return {
            'ok': all(r.get('ok') for r in rounds_out),
            'rounds': rounds_out,
            'claim': claim_res,
            'beforeCoin': before, 'afterCoin': after, 'deltaCoin': after - before,
        }

    # ---------------- 看视频阶段 B：领红包金币 ----------------
    def _next_video_claim_body(self, tasks_data):
        card = self.get_video_card(tasks_data)
        if not card:
            return None, None
        task_id = card.get('taskId')
        if task_id in (None, ''):
            return None, card
        pa = _as_dict(card.get('progressArea'))
        base = {
            'taskId': _to_task_id(task_id),
            'source': self.source,
            'rewardSource': 'redPacketCard',
        }
        if pa.get('canReward'):
            return dict(base, rewardClaimType=self.CLAIM_ONE_CLICK), card
        hist = card.get('historyRedPacketCount') or 0
        for node in (card.get('redPacketNodes') or []):
            if isinstance(node, dict) and node.get('status') == self.NODE_STATUS_WAIT_AWARD:
                try:
                    node_index = int(node.get('index')) - int(hist) - 1
                except (TypeError, ValueError):
                    continue
                return dict(base, rewardClaimType=self.CLAIM_NODE_SPECIFIED, rewardNodeIndex=node_index), card
        return None, card

    @staticmethod
    def _extract_reward_amount(resp):
        d = _as_dict(resp.get('data'))
        popup = _as_dict(d.get('popup'))
        for ext in (_as_dict(popup.get('extParams')), _as_dict(_as_dict(popup.get('popupDto')).get('extParams'))):
            amt = ext.get('awardAmount')
            if amt not in (None, ''):
                try:
                    return int(amt)
                except (TypeError, ValueError):
                    return amt
        return None

    def claim_video_red_packets(self, max_claims=5, verify_balance=True):
        before = self.get_coin_balance()
        claims = []
        total_award = 0
        for _ in range(max(0, int(max_claims))):
            tasks_data = self.get_tasks_data()
            body, _card = self._next_video_claim_body(tasks_data)
            if not body:
                break
            sc, j = self.api('POST', self.KRN_PREFIX + '/encourage/homepage/task/reward',
                             query=dict(self.kds_query), json_body=body,
                             extra_headers={'Referer': 'https://rn.kuaishou.com/',
                                            'Content-Type': 'application/json'})
            amt = self._extract_reward_amount(j)
            claims.append({
                'requestBody': body,
                'httpStatus': sc,
                'result': j.get('result'),
                'error_msg': j.get('error_msg'),
                'awardAmount': amt,
            })
            if sc != 200 or j.get('result') != 1:
                break
            if isinstance(amt, int):
                total_award += amt
            if len(claims) < int(max_claims):
                time.sleep(1.5)

        after = before
        if verify_balance and claims and all(c['result'] == 1 for c in claims):
            for attempt in range(4):
                after = self.get_coin_balance()
                if after >= before + total_award or total_award == 0:
                    break
                if attempt < 3:
                    time.sleep(2.0)

        return {
            'ok': all(c['result'] == 1 for c in claims) if claims else True,
            'claimedCount': len(claims),
            'totalAwardAmount': total_award,
            'beforeCoin': before, 'afterCoin': after, 'deltaCoin': after - before,
            'claims': claims,
        }

    # ---------------- 扩展日常任务（原生纯 HTTP，无需 Node） ----------------

    @staticmethod
    def _find_tasks_matching(tasks_data, pred):
        """在任务数据所有列表/字典字段中递归查找满足条件的任务项（去重，按 taskId/taskStatus/title 对象）。"""
        found = []
        seen = set()

        def walk(obj):
            if isinstance(obj, dict):
                oid = id(obj)
                if oid in seen:
                    return
                seen.add(oid)
                if 'taskId' in obj and ('taskStatus' in obj or 'taskToken' in obj or 'title' in obj):
                    try:
                        if pred(obj):
                            found.append(obj)
                            return
                    except Exception:
                        pass
                for v in obj.values():
                    walk(v)
            elif isinstance(obj, list):
                for v in obj:
                    walk(v)

        walk(tasks_data or {})
        return found

    @staticmethod
    def _parse_ext_params(task):
        ext = (task or {}).get('extParams') or {}
        if isinstance(ext, str):
            try:
                ext = json.loads(ext)
            except Exception:
                ext = {}
        return ext if isinstance(ext, dict) else {}

    def push_signin_report(self, verify_balance=True):
        """60279 打开推送每日领金币：仅当 stagePrize 中存在 status==2（可领取）档位时领取一次。

        状态约定（实测）：2=可领取，3=该档已领，4=明天可领，5=未开启。
        上报路径 GET /rest/nebula/encourage/unionTask/pushSignIn/report，query 取 extParams 去掉 stagePrize。
        """
        before = self.get_coin_balance() if verify_balance else None
        try:
            td = self.get_tasks_data()
        except Exception as e:
            return {'name': 'pushSignIn', 'ok': False, 'skipped': False, 'error': str(self._redact(e))}

        tasks = self._find_tasks_matching(
            td, lambda t: t.get('taskId') == 60279 or self._parse_ext_params(t).get('taskMaterialType') == 'pushSignIn')
        if not tasks:
            return {'name': 'pushSignIn', 'ok': True, 'skipped': True, 'reason': 'task_not_in_list'}

        t = tasks[0]
        ext = self._parse_ext_params(t)
        sp = ext.get('stagePrize') or []
        if isinstance(sp, str):
            try:
                sp = json.loads(sp)
            except Exception:
                sp = []
        sp_list = [x for x in sp if isinstance(x, dict)] if isinstance(sp, list) else []
        claimable = [x for x in sp_list if x.get('status') == 2]

        if not claimable:
            after = self.get_coin_balance() if verify_balance else None
            return {
                'name': 'pushSignIn', 'ok': True, 'skipped': True,
                'reason': 'no_stage_status_2',
                'taskStatus': t.get('taskStatus'),
                'stageStatuses': [x.get('status') for x in sp_list],
                'beforeCoin': before, 'afterCoin': after,
                'deltaCoin': (after - before) if isinstance(before, int) and isinstance(after, int) else 0,
            }

        q = {}
        for k, v in ext.items():
            if k == 'stagePrize' or isinstance(v, (dict, list)) or v is None:
                continue
            q[str(k)] = str(v)
        q.setdefault('pageRef', '999')
        q.setdefault('taskMaterialType', 'pushSignIn')
        q.pop('taskId', None)

        time.sleep(2.0)
        sc, j = self.api('GET', self.KRN_PREFIX + '/encourage/unionTask/pushSignIn/report', query=q)
        time.sleep(2.0)
        after = self.get_coin_balance() if verify_balance else None
        d = j.get('data') if isinstance(j.get('data'), dict) else {}
        return {
            'name': 'pushSignIn', 'ok': (sc == 200 and j.get('result') == 1),
            'skipped': False, 'httpStatus': sc, 'result': j.get('result'),
            'error_msg': j.get('error_msg'),
            'amount': d.get('amount') or d.get('awardAmount') or d.get('coinCount'),
            'beforeCoin': before, 'afterCoin': after,
            'deltaCoin': (after - before) if isinstance(before, int) and isinstance(after, int) else None,
        }

    def mall_browse_report(self, verify_balance=True):
        """浏览金币商城（61542）：动态读取任务 extParams.ztReportParams，向 krnReportUrl 发 JSON 上报。

        签名方式：sigForJsonBody（pt 拼接紧凑 JSON body），header 带 KdsNsr: true（实测已验证）。
        每次运行最多上报 1 次；taskStatus 已为 TASK_COMPLETED 时跳过。
        """
        before = self.get_coin_balance() if verify_balance else None
        try:
            td = self.get_tasks_data()
        except Exception as e:
            return {'name': 'mallBrowse', 'ok': False, 'skipped': False, 'error': str(self._redact(e))}

        def is_mall_task(t):
            if t.get('taskId') == 61542:
                return True
            title = str(t.get('title') or '')
            ext = self._parse_ext_params(t)
            return '金币商城' in title and isinstance(ext.get('ztReportParams'), dict)

        tasks = self._find_tasks_matching(td, is_mall_task)
        if not tasks:
            return {'name': 'mallBrowse', 'ok': True, 'skipped': True, 'reason': 'task_not_in_list'}

        t = tasks[0]
        if t.get('taskStatus') == 'TASK_COMPLETED':
            after = self.get_coin_balance() if verify_balance else None
            return {
                'name': 'mallBrowse', 'ok': True, 'skipped': True,
                'reason': 'task_already_completed', 'taskStatus': t.get('taskStatus'),
                'beforeCoin': before, 'afterCoin': after,
                'deltaCoin': (after - before) if isinstance(before, int) and isinstance(after, int) else 0,
            }

        ext = self._parse_ext_params(t)
        zp = ext.get('ztReportParams') or {}
        if isinstance(zp, str):
            try:
                zp = json.loads(zp)
            except Exception:
                zp = {}
        if not isinstance(zp, dict) or not zp.get('taskId'):
            return {'name': 'mallBrowse', 'ok': True, 'skipped': True, 'reason': 'no_ztReportParams'}

        url_path = urllib.parse.urlparse(str(zp.get('krnReportUrl') or '/rest/n/ug/encourage/task/report')).path
        body = {
            'taskId': zp.get('taskId'),
            'subBizId': zp.get('subBizId', 0),
            'reportCount': zp.get('reportCount', 1) or 1,
        }
        time.sleep(2.0)
        sc, j = self.api('POST', url_path, json_body=body, sign_json_body=True,
                         extra_headers={'KdsNsr': 'true'})
        time.sleep(2.0)
        after = self.get_coin_balance() if verify_balance else None
        d = j.get('data') if isinstance(j.get('data'), dict) else {}
        return {
            'name': 'mallBrowse', 'ok': (sc == 200 and j.get('result') == 1),
            'skipped': False, 'httpStatus': sc, 'result': j.get('result'),
            'error_msg': j.get('error_msg'), 'reportPath': url_path,
            'completedTimesChanged': d.get('completedTimesChanged'),
            'beforeCoin': before, 'afterCoin': after,
            'deltaCoin': (after - before) if isinstance(before, int) and isinstance(after, int) else None,
        }

    # ---------------- v1.3.0 新增已验证原生任务（直播阶段 / taskCenter / Kepler / 纯回执） ----------------

    # (外层 taskId, 期望 eventId) 白名单：仅发任务中心回执，绝不调用评论/收藏社区接口
    RECEIPT_TASK_WHITELIST = {
        20040: 'collection_photo',
        20039: 'comment_photo',
    }

    @staticmethod
    def _b64_json(s):
        if not isinstance(s, str) or not s:
            return {}
        try:
            v = json.loads(base64.urlsafe_b64decode(s + '=' * (-len(s) % 4)).decode('utf-8'))
            return v if isinstance(v, dict) else {}
        except Exception:
            return {}

    def _get_widget_params(self, task):
        """从 jumpLink query.widgetParams（base64 JSON）或 extParams 中提取挂件参数（绝不原样输出）。"""
        t = task or {}
        jl = t.get('jumpLink') or ''
        if isinstance(jl, str) and 'widgetParams' in jl:
            try:
                qs = urllib.parse.parse_qs(urllib.parse.urlsplit(jl).query)
                wp = self._b64_json((qs.get('widgetParams') or [''])[0])
                if wp:
                    return wp
            except Exception:
                pass
        ext = self._parse_ext_params(t)
        for cand in (
            ext.get('widgetParams'),
            (ext.get('bridgeParams') or {}).get('widgetParam') if isinstance(ext.get('bridgeParams'), dict) else None,
        ):
            if isinstance(cand, dict) and cand:
                return cand
            if isinstance(cand, str) and cand:
                try:
                    v = json.loads(cand)
                    if isinstance(v, dict) and v:
                        return v
                except Exception:
                    pass
                wp = self._b64_json(cand)
                if wp:
                    return wp
        return {}

    def _get_inner_kepler_task_id(self, task):
        """从实时 jumpLink query.taskId 或 widgetParams.taskId 动态提取内层 Kepler taskId。"""
        jl = (task or {}).get('jumpLink') or ''
        if isinstance(jl, str) and jl:
            try:
                qs = urllib.parse.parse_qs(urllib.parse.urlsplit(jl).query)
                raw = (qs.get('taskId') or [None])[0]
                if raw and str(raw).isdigit():
                    return int(raw)
            except Exception:
                pass
        wp = self._get_widget_params(task)
        inner = wp.get('taskId')
        if isinstance(inner, int) and inner > 0:
            return inner
        if isinstance(inner, str) and inner.isdigit():
            return int(inner)
        return None

    def _find_task_by_outer_id(self, tasks_data, outer_task_id):
        target = _to_task_id(outer_task_id)
        for t in self._iter_daily_tasks(tasks_data):
            if _to_task_id(t.get('taskId')) == target:
                return t
        found = self._find_tasks_matching(tasks_data, lambda x: _to_task_id(x.get('taskId')) == target)
        return found[0] if found else None

    def _extra_state_path(self):
        custom = os.environ.get('KS_EXTRA_STATE_FILE')
        if custom:
            return os.path.abspath(custom)
        base = os.path.dirname(os.path.abspath(self.data_dir))
        return os.path.join(base, 'logs', 'daily_extra_state.json')

    @staticmethod
    def _beijing_date_str():
        return time.strftime('%Y-%m-%d', time.gmtime(time.time() + 8 * 3600))

    def _load_daily_extra_state(self):
        today = self._beijing_date_str()
        st = {}
        p = self._extra_state_path()
        try:
            if os.path.isfile(p):
                with open(p, encoding='utf-8') as f:
                    st = json.load(f) or {}
        except Exception:
            st = {}
        if not isinstance(st, dict) or st.get('date') != today or not isinstance(st.get('tasks'), dict):
            st = {'date': today, 'tasks': {}}
        return st

    def _save_daily_extra_state(self, st):
        """原子写入当日幂等状态（只存次数/结果/金币变化，绝不写 taskToken/reportKey）。"""
        p = self._extra_state_path()
        try:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            tmp = p + '.tmp.%d' % os.getpid()
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(st, f, ensure_ascii=False, indent=2)
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
            os.replace(tmp, p)
        except OSError:
            pass

    @staticmethod
    def _prize_count_from_resp(j):
        if not isinstance(j, dict):
            return None
        infos = j.get('prizeInfos')
        if isinstance(infos, list):
            cnts = [int(x['count']) for x in infos if isinstance(x, dict) and isinstance(x.get('count'), (int, float))]
            if cnts:
                return sum(cnts)
        rewards = j.get('rewardResult')
        if isinstance(rewards, list):
            amts = [int(x['amount']) for x in rewards if isinstance(x, dict) and isinstance(x.get('amount'), (int, float))]
            if amts:
                return sum(amts)
        return None

    def live_stage_report(self, outer_task_id, max_stages=5, verify_balance=True):
        """直播多阶段挂件上报（61199 / 61244，实测各 2292 金币/天 = 528*3 + 708）。

        每轮先从 get_tasks_data() 实时读取最新 widgetParams（服务端会自动轮换 reportKey 与累计 targetProgress），
        向 widgetParams.uri（默认 /rest/n/ug/encourage/task/widget/report）发 form：reportKey, taskToken, eventValue=targetProgress。
        仅当 result==1 且（reportKey 变化 / targetProgress 增大 / 外层 TASK_COMPLETED）时才继续下一阶段，否则立即停。
        单次运行最多 max_stages 个阶段，绝不循环挂机伪造长计时。
        """
        name = 'liveStage%s' % outer_task_id
        b0 = self.get_coin_balance() if verify_balance else None
        steps = []
        prev_rk = None
        prev_target = None
        ok = True
        stopped_reason = None

        for idx in range(max(1, min(int(max_stages), 5))):
            try:
                td = self.get_tasks_data()
            except Exception as e:
                ok = False
                stopped_reason = 'tasks_fetch_error: ' + self._redact(str(e))[:120]
                break
            t = self._find_task_by_outer_id(td, outer_task_id)
            if not t:
                stopped_reason = 'task_not_in_list'
                break
            st = t.get('taskStatus')
            if st == 'TASK_COMPLETED':
                stopped_reason = 'task_already_completed' if idx == 0 else 'all_stages_completed'
                break

            wp = self._get_widget_params(t)
            rk = wp.get('reportKey')
            tk = wp.get('taskToken')
            target = wp.get('targetProgress')
            if not rk or not tk or not target:
                stopped_reason = 'missing_reportKey_or_targetProgress' if idx == 0 else 'no_more_stage_params'
                break
            if prev_rk is not None and rk == prev_rk and target == prev_target:
                stopped_reason = 'stage_key_unchanged'
                break

            uri_path = urllib.parse.urlparse(str(wp.get('uri') or '/rest/n/ug/encourage/task/widget/report')).path
            if not uri_path.startswith('/rest/'):
                uri_path = '/rest/n/ug/encourage/task/widget/report'

            time.sleep(1.5 if idx == 0 else 3.0)
            sc, resp = self.api('POST', uri_path, form={
                'reportKey': rk, 'taskToken': tk, 'eventValue': int(target),
            })
            r_ok = isinstance(resp, dict) and resp.get('result') == 1
            time.sleep(4.5)
            b_now = self.get_coin_balance() if verify_balance else None
            try:
                td_after = self.get_tasks_data()
                t_after = self._find_task_by_outer_id(td_after, outer_task_id)
            except Exception:
                t_after = None
            wp_after = self._get_widget_params(t_after) if t_after else {}
            st_after = (t_after or {}).get('taskStatus') if t_after else 'TASK_DISAPPEARED'

            advanced = (
                (bool(wp_after.get('reportKey')) and wp_after.get('reportKey') != rk)
                or ((wp_after.get('targetProgress') or 0) > int(target))
                or (st_after == 'TASK_COMPLETED')
                or (t_after is None and r_ok)
            )
            steps.append({
                'step': idx + 1, 'sentEventValue': int(target), 'httpStatus': sc,
                'result': resp.get('result') if isinstance(resp, dict) else None,
                'taskCompleted': resp.get('taskCompleted') if isinstance(resp, dict) else None,
                'nextTargetProgress': wp_after.get('targetProgress') if t_after else None,
                'outerStatusAfter': st_after, 'coinAfter': b_now,
                'stageDeltaCoin': (b_now - b0) if isinstance(b0, int) and isinstance(b_now, int) else None,
            })
            prev_rk, prev_target = rk, target

            if not r_ok:
                ok = False
                stopped_reason = 'report_result_not_1'
                break
            if not advanced:
                stopped_reason = 'stage_not_advanced_stop'
                break
        else:
            stopped_reason = 'max_stages_reached'

        b1 = self.get_coin_balance() if verify_balance else None
        if stopped_reason == 'task_already_completed' and not steps:
            return {
                'name': name, 'outerTaskId': outer_task_id, 'ok': True, 'skipped': True,
                'reason': stopped_reason, 'stagesReported': 0,
                'beforeCoin': b0, 'afterCoin': b1,
                'deltaCoin': (b1 - b0) if isinstance(b0, int) and isinstance(b1, int) else 0,
            }
        return {
            'name': name, 'outerTaskId': outer_task_id, 'ok': bool(ok), 'skipped': False,
            'reason': stopped_reason, 'stagesReported': len(steps),
            'taskCompleted': bool(steps and steps[-1].get('outerStatusAfter') == 'TASK_COMPLETED'),
            'steps': steps, 'beforeCoin': b0, 'afterCoin': b1,
            'deltaCoin': (b1 - b0) if isinstance(b0, int) and isinstance(b1, int) else None,
        }

    def taskcenter_once_report(self, outer_task_id, verify_balance=True, state=None):
        """任务中心挂件单次 form 上报（/rest/n/taskCenter/task/report）。

        白名单任务：60546（同城 10 秒）、252（短剧浏览页）、60221（看直播 90 秒）。
        token 必须取 widgetParams.taskToken（60221 在 extParams.bridgeParams.widgetParam 内），
        eventId 取 widgetParams.typeId，eventValue 取官方 checkValue。
        重要幂等约束：60221 等任务领奖后外层 taskStatus 仍可能显示 COMPLETING_TASK，
        因此必须依赖当日状态文件保证每个任务每天最多发 1 次写请求（失败也不换参重试）。
        """
        allowed_defaults = {60546: 10, 252: 300, 60221: 90}
        name = 'taskCenter%s' % outer_task_id
        if outer_task_id not in allowed_defaults:
            return {'name': name, 'ok': True, 'skipped': True, 'reason': 'not_in_taskcenter_whitelist'}

        own_state = state is None
        if own_state:
            state = self._load_daily_extra_state()
        skey = 'taskcenter_%s' % outer_task_id
        rec = state['tasks'].get(skey) or {}

        b0 = self.get_coin_balance() if verify_balance else None
        if int(rec.get('attempts') or 0) >= 1:
            return {
                'name': name, 'outerTaskId': outer_task_id, 'ok': True, 'skipped': True,
                'reason': 'already_attempted_today', 'lastResult': rec.get('result'),
                'beforeCoin': b0, 'afterCoin': b0, 'deltaCoin': 0,
            }

        try:
            td = self.get_tasks_data()
        except Exception as e:
            return {'name': name, 'ok': False, 'skipped': False, 'reason': 'tasks_fetch_error',
                    'error': self._redact(str(e))[:150]}
        t = self._find_task_by_outer_id(td, outer_task_id)
        if not t:
            return {'name': name, 'ok': True, 'skipped': True, 'reason': 'task_not_in_list',
                    'beforeCoin': b0, 'afterCoin': b0, 'deltaCoin': 0}
        if t.get('taskStatus') == 'TASK_COMPLETED':
            return {'name': name, 'ok': True, 'skipped': True, 'reason': 'task_already_completed',
                    'taskStatus': t.get('taskStatus'), 'beforeCoin': b0, 'afterCoin': b0, 'deltaCoin': 0}

        wp = self._get_widget_params(t)
        tk = wp.get('taskToken')
        ev_id = wp.get('typeId')
        ev_val = wp.get('checkValue') or wp.get('targetProgress') or allowed_defaults[outer_task_id]
        if not tk or not ev_id:
            return {'name': name, 'ok': True, 'skipped': True, 'reason': 'missing_taskToken_or_typeId',
                    'beforeCoin': b0, 'afterCoin': b0, 'deltaCoin': 0}

        form = {
            'bizId': str(wp.get('bizId', 200000000)),
            'taskToken': tk,
            'eventId': str(ev_id),
            'eventValue': int(ev_val),
            'reportId': str(int(time.time() * 1000)),
        }
        time.sleep(2.0)
        sc, j = self.api('POST', '/rest/n/taskCenter/task/report', form=form)
        time.sleep(3.5)
        b1 = self.get_coin_balance() if verify_balance else None

        state['tasks'][skey] = {
            'attempts': 1, 'ts': int(time.time()),
            'result': j.get('result') if isinstance(j, dict) else None,
            'deltaCoin': (b1 - b0) if isinstance(b0, int) and isinstance(b1, int) else None,
        }
        self._save_daily_extra_state(state)
        return {
            'name': name, 'outerTaskId': outer_task_id, 'ok': bool(sc == 200 and isinstance(j, dict) and j.get('result') == 1),
            'skipped': False, 'httpStatus': sc, 'result': j.get('result') if isinstance(j, dict) else None,
            'taskCompleted': j.get('taskCompleted') if isinstance(j, dict) else None,
            'prizeAmount': self._prize_count_from_resp(j), 'eventId': str(ev_id), 'eventValue': int(ev_val),
            'error_msg': (j.get('error_msg') or j.get('errorMsg')) if isinstance(j, dict) else None,
            'beforeCoin': b0, 'afterCoin': b1,
            'deltaCoin': (b1 - b0) if isinstance(b0, int) and isinstance(b1, int) else None,
        }

    def kepler_inner_report(self, outer_task_id, verify_balance=True, state=None):
        """Kepler 单次内层直报（/rest/n/ug/encourage/task/report，sigForJsonBody + KdsNsr）。

        白名单任务：60587（快影）、61504（萌宠 PK）、61525（拆盲盒，外层标题带 (x/2)）。
        内层 taskId 动态取自实时 jumpLink query.taskId 或 widgetParams.taskId，body 紧凑 JSON {'taskId': inner, 'reportCount': 1}。
        频控：60587/61504 每天最多 1 次；61525 每次运行最多 1 次、每天最多 2 次（靠每日多趟 cron 自然推进，不连发）。
        """
        max_attempts_map = {60587: 1, 61504: 1, 61525: 2}
        name = 'keplerInner%s' % outer_task_id
        if outer_task_id not in max_attempts_map:
            return {'name': name, 'ok': True, 'skipped': True, 'reason': 'not_in_kepler_whitelist'}

        own_state = state is None
        if own_state:
            state = self._load_daily_extra_state()
        skey = 'kepler_%s' % outer_task_id
        rec = state['tasks'].get(skey) or {}
        attempts = int(rec.get('attempts') or 0)
        max_attempts = max_attempts_map[outer_task_id]

        b0 = self.get_coin_balance() if verify_balance else None
        if attempts >= max_attempts:
            return {
                'name': name, 'outerTaskId': outer_task_id, 'ok': True, 'skipped': True,
                'reason': 'daily_attempt_limit_reached', 'attemptsToday': attempts,
                'beforeCoin': b0, 'afterCoin': b0, 'deltaCoin': 0,
            }

        try:
            td = self.get_tasks_data()
        except Exception as e:
            return {'name': name, 'ok': False, 'skipped': False, 'reason': 'tasks_fetch_error',
                    'error': self._redact(str(e))[:150]}
        t = self._find_task_by_outer_id(td, outer_task_id)
        if not t:
            return {'name': name, 'ok': True, 'skipped': True, 'reason': 'task_not_in_list',
                    'beforeCoin': b0, 'afterCoin': b0, 'deltaCoin': 0}
        title = str(t.get('title') or '')
        if t.get('taskStatus') == 'TASK_COMPLETED':
            return {'name': name, 'ok': True, 'skipped': True, 'reason': 'task_already_completed',
                    'taskStatus': t.get('taskStatus'), 'beforeCoin': b0, 'afterCoin': b0, 'deltaCoin': 0}

        m_prog = re.search(r'\((\d+)/(\d+)\)', title)
        if outer_task_id == 61525 and m_prog:
            cur, tot = int(m_prog.group(1)), int(m_prog.group(2))
            if cur >= tot:
                return {'name': name, 'ok': True, 'skipped': True, 'reason': 'stage_counter_full_in_title',
                        'titleProgress': '%d/%d' % (cur, tot), 'beforeCoin': b0, 'afterCoin': b0, 'deltaCoin': 0}

        inner_tid = self._get_inner_kepler_task_id(t)
        if not inner_tid:
            return {'name': name, 'ok': True, 'skipped': True, 'reason': 'inner_task_id_not_found',
                    'beforeCoin': b0, 'afterCoin': b0, 'deltaCoin': 0}

        time.sleep(2.0)
        sc, j = self.api('POST', '/rest/n/ug/encourage/task/report',
                         json_body={'taskId': int(inner_tid), 'reportCount': 1},
                         sign_json_body=True, extra_headers={'KdsNsr': 'true'})
        time.sleep(3.5)
        b1 = self.get_coin_balance() if verify_balance else None
        try:
            td_after = self.get_tasks_data()
            t_after = self._find_task_by_outer_id(td_after, outer_task_id)
        except Exception:
            t_after = None
        title_after = str((t_after or {}).get('title') or '')
        st_after = (t_after or {}).get('taskStatus')
        d_inner = (j.get('data') or {}) if isinstance(j.get('data'), dict) else {}

        state['tasks'][skey] = {
            'attempts': attempts + 1, 'ts': int(time.time()),
            'result': j.get('result') if isinstance(j, dict) else None,
            'deltaCoin': (b1 - b0) if isinstance(b0, int) and isinstance(b1, int) else None,
        }
        self._save_daily_extra_state(state)
        return {
            'name': name, 'outerTaskId': outer_task_id,
            'ok': bool(sc == 200 and isinstance(j, dict) and j.get('result') == 1),
            'skipped': False, 'httpStatus': sc, 'result': j.get('result') if isinstance(j, dict) else None,
            'completedTimesChanged': d_inner.get('completedTimesChanged'),
            'taskStatusAfter': st_after, 'titleAfter': title_after[:40],
            'attemptsToday': attempts + 1, 'maxAttemptsPerDay': max_attempts,
            'error_msg': (j.get('error_msg') or j.get('errorMsg')) if isinstance(j, dict) else None,
            'beforeCoin': b0, 'afterCoin': b1,
            'deltaCoin': (b1 - b0) if isinstance(b0, int) and isinstance(b1, int) else None,
        }

    def union_receipt_report(self, outer_task_id, verify_balance=True, state=None):
        """挂件纯回执上报（/rest/n/encourage/unionTask/report）：只发任务中心回执，绝不调用社区评论/收藏接口。

        已验证：20040（eventId=collection_photo）与 20039（eventId=comment_photo）各 +2288 金币。
        原理是服务端信任挂件回执直接发奖，账号收藏夹与评论区零真实留痕（未调用 photo/collect/add 或评论发布接口）。
        token 取 widgetParams.taskIdentityToken，eventId 必须与 RECEIPT_TASK_WHITELIST 中该外层任务的白名单值完全一致。
        每天最多 1 次（外层 TASK_COMPLETED 与当日状态文件双重去重）。设环境变量 KS_DISABLE_RECEIPT_TASKS=1 可关闭。
        """
        name = 'unionReceipt%s' % outer_task_id
        if str(os.environ.get('KS_DISABLE_RECEIPT_TASKS', '')).lower() in ('1', 'true', 'yes'):
            return {'name': name, 'ok': True, 'skipped': True, 'reason': 'disabled_by_env'}
        expected_ev = self.RECEIPT_TASK_WHITELIST.get(outer_task_id)
        if not expected_ev:
            return {'name': name, 'ok': True, 'skipped': True, 'reason': 'not_in_receipt_whitelist'}

        own_state = state is None
        if own_state:
            state = self._load_daily_extra_state()
        skey = 'receipt_%s' % outer_task_id
        rec = state['tasks'].get(skey) or {}

        b0 = self.get_coin_balance() if verify_balance else None
        if int(rec.get('attempts') or 0) >= 1:
            return {
                'name': name, 'outerTaskId': outer_task_id, 'ok': True, 'skipped': True,
                'reason': 'already_attempted_today',
                'beforeCoin': b0, 'afterCoin': b0, 'deltaCoin': 0,
            }

        try:
            td = self.get_tasks_data()
        except Exception as e:
            return {'name': name, 'ok': False, 'skipped': False, 'reason': 'tasks_fetch_error',
                    'error': self._redact(str(e))[:150]}
        t = self._find_task_by_outer_id(td, outer_task_id)
        if not t:
            return {'name': name, 'ok': True, 'skipped': True, 'reason': 'task_not_in_list',
                    'beforeCoin': b0, 'afterCoin': b0, 'deltaCoin': 0}
        if t.get('taskStatus') == 'TASK_COMPLETED':
            return {'name': name, 'ok': True, 'skipped': True, 'reason': 'task_already_completed',
                    'taskStatus': t.get('taskStatus'), 'beforeCoin': b0, 'afterCoin': b0, 'deltaCoin': 0}

        wp = self._get_widget_params(t)
        token = wp.get('taskIdentityToken')
        ev_id = wp.get('eventId')
        if not token or not ev_id:
            return {'name': name, 'ok': True, 'skipped': True, 'reason': 'missing_taskIdentityToken_or_eventId',
                    'beforeCoin': b0, 'afterCoin': b0, 'deltaCoin': 0}
        if ev_id != expected_ev:
            return {'name': name, 'ok': True, 'skipped': True, 'reason': 'unexpected_event_id_not_whitelisted',
                    'beforeCoin': b0, 'afterCoin': b0, 'deltaCoin': 0}

        form = {
            'bizId': str(wp.get('bizId', 90000000)),
            'taskToken': token,
            'eventId': str(ev_id),
            'eventValue': int(wp.get('reportCheckValue') or 1),
            'reportId': str(int(time.time() * 1000)),
            'extraParam': '',
        }
        time.sleep(2.0)
        sc, j = self.api('POST', '/rest/n/encourage/unionTask/report', form=form)
        time.sleep(3.5)
        b1 = self.get_coin_balance() if verify_balance else None

        state['tasks'][skey] = {
            'attempts': 1, 'ts': int(time.time()),
            'result': j.get('result') if isinstance(j, dict) else None,
            'deltaCoin': (b1 - b0) if isinstance(b0, int) and isinstance(b1, int) else None,
        }
        self._save_daily_extra_state(state)
        return {
            'name': name, 'outerTaskId': outer_task_id,
            'ok': bool(sc == 200 and isinstance(j, dict) and j.get('result') == 1),
            'skipped': False, 'httpStatus': sc, 'result': j.get('result') if isinstance(j, dict) else None,
            'taskCompleted': j.get('taskCompleted') if isinstance(j, dict) else None,
            'prizeAmount': self._prize_count_from_resp(j), 'eventId': str(ev_id),
            'error_msg': (j.get('error_msg') or j.get('errorMsg')) if isinstance(j, dict) else None,
            'beforeCoin': b0, 'afterCoin': b1,
            'deltaCoin': (b1 - b0) if isinstance(b0, int) and isinstance(b1, int) else None,
        }

    def extra_native_tasks(self):
        """运行所有已验证的原生扩展任务（纯 Python 无需 Node、不发短信、不消耗金币本金、失败单次即停）。"""
        b0 = self.get_coin_balance()
        state = self._load_daily_extra_state()
        results = []

        results.append(self.push_signin_report(verify_balance=True))
        time.sleep(2.0)
        results.append(self.mall_browse_report(verify_balance=True))
        time.sleep(2.0)

        for tid in (61199, 61244):
            results.append(self.live_stage_report(tid, verify_balance=True))
            time.sleep(2.0)

        for tid in (60546, 252, 60221):
            results.append(self.taskcenter_once_report(tid, verify_balance=True, state=state))
            time.sleep(2.0)

        for tid in (60587, 61504, 61525):
            results.append(self.kepler_inner_report(tid, verify_balance=True, state=state))
            time.sleep(2.0)

        for tid in (20040, 20039):
            results.append(self.union_receipt_report(tid, verify_balance=True, state=state))
            time.sleep(2.0)

        b1 = self.get_coin_balance()
        return {
            'ok': all(r.get('ok') for r in results),
            'date': state.get('date'),
            'stateFile': self._extra_state_path(),
            'beforeCoin': b0, 'afterCoin': b1, 'deltaCoin': b1 - b0,
            'tasks': results,
        }

    def status(self):
        acct = self.get_account_summary()
        tasks_data = self.get_tasks_data()
        st = self.find_signin_task(tasks_data) or {}
        box = self.get_treasure_box_info()
        bd = _as_dict(box.get('data'))
        card = self.get_video_card(tasks_data)
        nodes = card.get('redPacketNodes') or []
        return {
            'account': acct,
            'signIn': {
                'taskId': st.get('taskId'),
                'taskStatus': st.get('taskStatus'),
                'signedToday': st.get('taskStatus') == 'TASK_COMPLETED',
                'title': st.get('title'),
            },
            'treasureBox': {
                'result': box.get('result'),
                'queriedPath': box.get('_queried_path'),
                'remainSeconds': bd.get('remainSeconds'),
                'rewardCount': bd.get('rewardCount'),
                'status': bd.get('status'),
            },
            'videoRedPacket': {
                'taskId': card.get('taskId'),
                'canReward': _as_dict(card.get('progressArea')).get('canReward'),
                'buttonText': _as_dict(card.get('progressArea')).get('buttonText'),
                'progressText': _as_dict(card.get('progressArea')).get('text'),
                'claimableNodes': [
                    {'index': n.get('index'), 'amount': n.get('totalAmount'), 'status': n.get('status')}
                    for n in nodes if isinstance(n, dict) and n.get('status') == self.NODE_STATUS_WAIT_AWARD
                ],
            },
        }


def run_doctor(args):
    """纯本地自检：不发出任何网络请求。"""
    checks = {}
    for mod in ('requests', 'unicorn', 'elftools'):
        try:
            __import__(mod)
            checks['pydep_' + mod] = True
        except Exception as e:
            checks['pydep_' + mod] = str(e)

    import ks_paths
    sdir = ks_paths.so_dir()
    for name in ('libc++_shared.so', 'libkwsgmain.so', 'libksxgs.so', 'libw_fixed.so', 'nebula_mini.apk'):
        p = os.path.join(sdir, name)
        checks['file_' + name] = os.path.isfile(p)
    checks['kwsg_cert.der'] = os.path.isfile(os.path.join(_HERE, 'kwsg_cert.der'))

    # 离线签名器自检（不依赖 profile/token，可在未放凭证的新机器上单独验证签名链）
    try:
        with _silence_native():
            from kwsg_offline import KwsgSigner
            from xgs_offline import XgsSigner
            from kas_offline import KasSigner
            kw = KwsgSigner(rooted=True)
            xgs = XgsSigner()
            ks = KasSigner()
            s3 = kw.atlas_sign('/rest/n/test' + '0' * 32)
            xf = xgs.xfalcon('/rest/n/test')
            kas = ks.kas('/rest/n/test' + s3)
        checks['offlineSignersWork'] = bool(s3 and xf and kas and len(kas) == 34)
        info_signer_lens = {'sig3': len(s3 or ''), 'xfalcon': len(xf or ''), 'kas': len(kas or '')}
    except Exception as e:
        checks['offlineSignersWork'] = False
        info_signer_lens = {'error': str(e)}

    info = {
        'dataDir': args.data_dir or os.environ.get('KS_DATA_DIR') or os.path.join(os.path.expanduser('~'), '.kuaishou-nebula'),
        'signerOutputLengths': info_signer_lens,
    }
    try:
        c = NebulaApiClient(data_dir=args.data_dir, profile_path=args.profile, tokens_path=args.tokens)
        info['profilePath'] = c.profile_path
        info['tokensPath'] = c.tokens_path
        info['profileLoaded'] = True
        info['hasApiSt'] = bool(c.api_st)
        info['hasApiClientSalt'] = bool(c.api_client_salt)
        info['hasKaw'] = bool(c.kaw)
        info['credentialsReady'] = bool(c.api_st and c.api_client_salt)
        _tk = _read_json_file(c.tokens_path) if os.path.isfile(c.tokens_path) else {}
        info['hasH5St'] = bool((_tk or {}).get('kuaishou.h5_st'))
        info['hasNswjCookie'] = ('__NSWJ' in c.cookies)
        info['proxy'] = mask_proxy_url(getattr(c, 'proxy', ''))
    except Exception as e:
        info['profileLoaded'] = False
        info['credentialsReady'] = False
        info['profileError'] = str(e)

    ok = all(v is True for k, v in checks.items() if k.startswith('file_') or k in (
        'pydep_requests', 'pydep_unicorn', 'pydep_elftools', 'kwsg_cert.der', 'offlineSignersWork'))
    return {
        'ok': ok,
        'credentialsReady': bool(info.get('credentialsReady')),
        'networkRequestsSent': 0,
        'checks': checks,
        'credentials': info,
    }


def build_parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument('--data-dir', default=None, help='凭证与设备 profile 所在目录（默认 KS_DATA_DIR 或 ~/.kuaishou-nebula）')
    common.add_argument('--profile', default=None, help='login_device_profile.json 完整路径（优先级高于 --data-dir）')
    common.add_argument('--tokens', default=None, help='login_tokens.json 完整路径（优先级高于 --data-dir）')

    p = argparse.ArgumentParser(description='快手极速版 签到/宝箱/看视频领金币 纯 Python 客户端（无短信接口、不依赖手机）',
                                parents=[common])
    sub = p.add_subparsers(dest='cmd')

    sub.add_parser('doctor', parents=[common], help='纯本地自检环境与离线签名器（零网络请求）')
    sub.add_parser('status', parents=[common], help='只读查看余额与任务状态（默认）')
    sub.add_parser('signin', parents=[common], help='执行签到（已签到则跳过）')
    sub.add_parser('box', parents=[common], help='领取宝箱金币（冷却中则跳过）')
    pw = sub.add_parser('watch', parents=[common], help='看视频计时上报 N 轮，默认结束后自动领视频红包')
    pw.add_argument('--rounds', type=int, default=1, help='观看上报轮数（每轮约 processDuration+extra_wait 秒，默认 1）')
    pw.add_argument('--extra-wait', type=float, default=2.0, help='每轮在 processDuration 基础上多加等待秒数（默认 2.0）')
    pw.add_argument('--no-claim', action='store_true', help='只上报观看时长，不上报后自动领取红包')
    sub.add_parser('claim-video', parents=[common], help='只领取当前已可领的视频红包节点')
    sub.add_parser('native-extra', parents=[common], help='扩展原生任务：推送签到、商城浏览、直播阶段、单次浏览、Kepler 内层直报与纯回执（纯 Python 无需 Node）')
    sub.add_parser('h5-extra', parents=[common], help='扩展 H5 任务：吃饭补贴 4 餐 + 睡觉/起床打卡 + 连续打卡每日签到（需本机 node 生成签名）')
    sub.add_parser('extra', parents=[common], help='依次执行 native-extra 与 h5-extra（h5-extra 在无 node 时自动跳过）')
    return p


def main():
    args = build_parser().parse_args()
    cmd = args.cmd or 'status'
    try:
        if cmd == 'doctor':
            out = run_doctor(args)
            code = 0 if out['ok'] else 1
        else:
            c = KuaishouEncourageClient(data_dir=args.data_dir, profile_path=args.profile, tokens_path=args.tokens)
            if cmd == 'status':
                out = c.status()
            elif cmd == 'signin':
                out = c.sign_in()
            elif cmd == 'box':
                out = c.treasure_box_reward()
            elif cmd == 'watch':
                out = c.watch_video_rounds(rounds=args.rounds, extra_wait=args.extra_wait,
                                           claim_after=not args.no_claim)
            elif cmd == 'claim-video':
                out = c.claim_video_red_packets()
            elif cmd == 'native-extra':
                out = c.extra_native_tasks()
            elif cmd in ('h5-extra', 'extra'):
                native_res = None
                if cmd == 'extra':
                    native_res = c.extra_native_tasks()
                    time.sleep(2.0)
                if _HERE not in sys.path:
                    sys.path.insert(0, _HERE)
                try:
                    import h5_extra_tasks
                    h5_res = h5_extra_tasks.run_h5_extra(c)
                except Exception as he:
                    h5_res = {'ok': True, 'skipped': True, 'reason': 'h5_module_error', 'detail': str(c._redact(he))}
                if cmd == 'h5-extra':
                    out = h5_res
                else:
                    out = {
                        'ok': bool(native_res.get('ok', True) and h5_res.get('ok', True)),
                        'nativeExtra': native_res,
                        'h5Extra': h5_res,
                    }
            else:
                raise EncourageApiError('unknown cmd: %s' % cmd)
            code = 0 if out.get('ok', True) else 1
        text = json.dumps(out, ensure_ascii=False, indent=2)
        print(c._redact(text) if 'c' in locals() else text)
        sys.exit(code)
    except Exception as e:
        msg = str(e)
        for env_k in ('KS_API_ST', 'KS_API_SALT'):
            v = os.environ.get(env_k)
            if v:
                msg = msg.replace(v, '***')
        print(json.dumps({'ok': False, 'error': type(e).__name__, 'message': msg}, ensure_ascii=False, indent=2))
        sys.exit(1)


if __name__ == '__main__':
    main()
