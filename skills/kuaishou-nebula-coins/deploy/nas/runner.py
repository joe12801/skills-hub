# -*- coding: utf-8 -*-
"""快手极速版任务编排器（供 run.sh 调用）。

daily 模式流程（全程只读预判、低频真实等待、不伪造计时、不消耗金币本金）：
  1. 随机抖动（--jitter 指定上限秒数，默认 0）
  2. status 只读快照
  3. signin 签到（今日已签自动跳过写请求）
  4. native-extra 扩展原生任务（推送签到、商城浏览、直播多阶段 61199/61244、单次浏览 60546/252/60221、
     Kepler 内层 60587/61504/61525、评论/收藏纯回执 20040/20039 零社区留痕，全部当日幂等）
  5. h5-extra 扩展 H5 任务（吃饭补贴时段内未领餐次、睡觉/起床到点领奖；无 node 自动跳过）
  6. watch 看视频计时上报 N 轮并自动领取已达可领条件的视频红包
  7. box 宝箱领取（若冷却剩余 <= --box-max-wait 秒，真实等待后再试 1 次）
  8. claim-video 兜底领取一次可领红包
  9. status 只读结算快照

extra 模式：只跑 native-extra + h5-extra 轻量任务（不跑视频轮次），供午/夜宵与睡前补跑。
当日幂等状态文件：默认位于 BASE_DIR/logs/daily_extra_state.json（可用环境变量 KS_EXTRA_STATE_FILE 覆盖），
按北京时间日期记录当日各单次任务的已尝试次数；设 KS_DISABLE_RECEIPT_TASKS=1 可关闭 20040/20039 纯回执任务。
其它子命令（status / signin / box / watch / claim-video / native-extra / h5-extra / doctor）原样透传给 ks_coins.py。
"""
import json
import os
import random
import subprocess
import sys
import time
from datetime import datetime

_HERE = os.path.dirname(os.path.abspath(__file__))
BASE_DIR = os.environ.get('KS_BASE_DIR') or _HERE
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
DATA_DIR = os.environ.get('KS_DATA_DIR') or os.path.join(BASE_DIR, 'data')
LOG_DIR = os.path.join(BASE_DIR, 'logs')
CRON_LOG = os.path.join(LOG_DIR, 'cron.log')
LAST_RUN_JSON = os.path.join(LOG_DIR, 'last_run.json')

KNOWN_CMDS = ('status', 'signin', 'box', 'watch', 'claim-video', 'doctor', 'daily',
              'native-extra', 'h5-extra', 'extra', 'extra-light')


def log_line(msg):
    ts = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    print('[%s] %s' % (ts, msg), flush=True)


def trim_cron_log(max_bytes=5 * 1024 * 1024, keep_bytes=2 * 1024 * 1024):
    try:
        if os.path.isfile(CRON_LOG) and os.path.getsize(CRON_LOG) > max_bytes:
            with open(CRON_LOG, 'rb') as f:
                f.seek(-keep_bytes, os.SEEK_END)
                tail = f.read()
            with open(CRON_LOG, 'r+b') as f:
                f.truncate(0)
                f.write(tail)
    except OSError:
        pass


def run_ks(extra_args, timeout=900):
    """调用 ks_coins.py；--data-dir 放在子命令后防止被 subparser 默认值覆盖。"""
    cmd = [PY, SCRIPT] + list(extra_args)
    if '--data-dir' not in extra_args:
        # 子命令位于第一个位置参数
        sub_idx = 0
        cmd = [PY, SCRIPT, extra_args[0], '--data-dir', DATA_DIR] + list(extra_args[1:])
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       timeout=timeout, universal_newlines=True)
    out = (p.stdout or '').strip()
    data = None
    try:
        data = json.loads(out) if out else {}
    except ValueError:
        data = {'ok': False, 'rawOutput': out[-500:], 'stderr': (p.stderr or '')[-300:]}
    return p.returncode, data


def fmt_summary(cmd, d):
    if not isinstance(d, dict):
        return str(d)[:300]
    if 'error' in d:
        return 'error=%s msg=%s' % (d.get('error'), d.get('message'))
    if cmd == 'doctor':
        return 'ok=%s offlineSignersWork=%s credentialsReady=%s' % (
            d.get('ok'), (d.get('checks') or {}).get('offlineSignersWork'),
            (d.get('credentials') or {}).get('credentialsReady'))
    if cmd == 'status':
        acct = d.get('account') or {}
        si = d.get('signIn') or {}
        tb = d.get('treasureBox') or {}
        vp = d.get('videoRedPacket') or {}
        return ('totalCoin=%s allCash=%s signedToday=%s boxRemain=%ss boxReward=%s '
                'videoProgress=%s claimableNodes=%s') % (
            acct.get('totalCoin'), acct.get('allCash'), si.get('signedToday'),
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


def do_step(label, args, results):
    cmd_name = args[0]
    log_line('>>> %s: %s' % (label, ' '.join(args)))
    rc, d = run_ks(args)
    log_line('<<< %s: rc=%s %s' % (label, rc, fmt_summary(cmd_name, d)))
    results.append({'label': label, 'args': args, 'rc': rc, 'data': d})
    try:
        with open(LAST_RUN_JSON, 'w', encoding='utf-8') as f:
            json.dump(results, f, ensure_ascii=False, indent=2)
        os.chmod(LAST_RUN_JSON, 0o600)
    except OSError:
        pass
    return rc, d


def daily_main(argv):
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

    os.makedirs(LOG_DIR, exist_ok=True)
    trim_cron_log()
    try:
        os.chmod(LAST_RUN_JSON, 0o600)
    except OSError:
        pass

    t0 = time.time()
    log_line('==== ks-coins daily start (rounds=%d, extra_wait=%.1fs, jitter<=%ds) ====' % (rounds, extra_wait, jitter))
    if jitter > 0:
        delay = random.uniform(0, jitter)
        log_line('随机抖动 sleep %.0fs' % delay)
        time.sleep(delay)

    results = []
    do_step('before_status', ['status'], results)
    time.sleep(2)

    do_step('signin', ['signin'], results)
    time.sleep(3)

    do_step('native_extra', ['native-extra'], results)
    time.sleep(3)

    do_step('h5_extra', ['h5-extra'], results)
    time.sleep(3)

    watch_ok = True
    if rounds > 0:
        rc, wd = do_step('watch', ['watch', '--rounds', str(rounds), '--extra-wait', str(extra_wait)], results)
        watch_ok = bool(wd.get('ok'))
    time.sleep(3)

    rc, bd = do_step('box', ['box'], results)
    remain = bd.get('remainSeconds') or 0
    if (bd.get('ok') and bd.get('skipped') and bd.get('reason') == 'cooldown'
            and 0 < int(remain) <= box_max_wait):
        wait_s = int(remain) + 3
        log_line('宝箱冷却剩余 %ss（<=%ss），真实等待 %ss 后重试 1 次' % (remain, box_max_wait, wait_s))
        time.sleep(wait_s)
        do_step('box_retry', ['box'], results)
    time.sleep(3)

    if watch_ok:
        do_step('claim_video_final', ['claim-video'], results)
        time.sleep(2)
    else:
        log_line('watch 存在失败轮次，跳过额外 claim-video 以避免风控叠加')

    do_step('after_status', ['status'], results)
    log_line('==== ks-coins daily done in %.0fs ====' % (time.time() - t0))
    return 0


def extra_light_main(argv):
    """轻量扩展任务模式（不跑视频轮次、不随机长抖动）：推送签到/商城 + 吃饭/睡觉起床。

    支持 --jitter 秒（默认 0）：用于 cron 错峰。
    """
    jitter = 0
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == '--jitter' and i + 1 < len(argv):
            jitter = max(0, int(argv[i + 1])); i += 2
        else:
            raise SystemExit('未知 extra 参数: %s' % a)
    os.makedirs(LOG_DIR, exist_ok=True)
    trim_cron_log()
    log_line('==== ks-coins extra start (jitter<=%ds) ====' % jitter)
    if jitter > 0:
        delay = random.uniform(0, jitter)
        log_line('随机抖动 sleep %.0fs' % delay)
        time.sleep(delay)
    results = []
    do_step('extra_all', ['extra'], results)
    log_line('==== ks-coins extra done ====')
    return 0


def main():
    argv = sys.argv[1:]
    if not argv:
        argv = ['status']
    if argv[0] == 'daily':
        sys.exit(daily_main(argv[1:]))
    if argv[0] == 'extra-light':
        sys.exit(extra_light_main(argv[1:]))
    # 透传模式：交给 ks_coins.py 并保留原始 JSON 输出与退出码
    # POSIX 下用 execv；Windows 的 os.execv 不等子进程且丢输出，改用 subprocess.call 阻塞等待
    extra = list(argv) if argv[0] not in KNOWN_CMDS else (
        argv if '--data-dir' in argv else [argv[0], '--data-dir', DATA_DIR] + argv[1:])
    cmd = [PY, SCRIPT] + extra
    if os.name == 'nt':
        sys.exit(subprocess.call(cmd))
    os.execv(PY, cmd)


if __name__ == '__main__':
    main()
