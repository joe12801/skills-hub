# -*- coding: utf-8 -*-
"""H5 活动扩展任务（吃饭补贴 4 餐 + 睡觉/起床打卡奖励）。

安全约束：
  - 仅调用已验证的纯领取/只读接口；绝不调用转盘抽奖、瓜分投币(register)、支付或任何扣金币接口。
  - 通过 H5 标准 __NS_sig4（Jose VM 本地 Node 计算）+ Cookie 认证，不依赖手机短信或手机 UI。
  - 无 node 环境时优雅跳过（返回 ok=True, skipped=True），不影响其它原生任务执行。
"""
import os
import time

_HERE = os.path.dirname(os.path.abspath(__file__))

# 活动未开放/已结束/区域未开放等非故障业务码：不视为执行器失败
_NON_FATAL_BIZ_RESULTS = {
    10001, 10003, 103511, 130004, 102001, 102000, 100422, 100424,
}


def _safe_balance(nc):
    try:
        return int(nc.get_coin_balance())
    except Exception:
        return None


def run_dish_subsidy(nc, h5):
    """吃饭补贴（taskId 20008）：领取当前处于时段内且 status==1(REACHED) 且未 awarded 的餐次。

    实测每天 4 餐（CST）：05:00-09:00、11:00-14:00、17:00-20:00、21:00-24:00，纯 HTTP 免费领取。
    """
    out = {'name': 'dishSubsidy', 'ok': True, 'skipped': False, 'claims': []}
    try:
        sc, j = h5.api('GET', '/rest/wd/encourage/unionTask/dish/detail',
                       variables={'source': 'dish'}, content_type='application/x-www-form-urlencoded')
    except Exception as e:
        return {'name': 'dishSubsidy', 'ok': False, 'skipped': False, 'error': type(e).__name__}

    if sc != 200 or j.get('result') != 1:
        res_code = j.get('result')
        non_fatal = res_code in _NON_FATAL_BIZ_RESULTS
        return {
            'name': 'dishSubsidy', 'ok': non_fatal, 'skipped': True,
            'reason': 'detail_not_ok', 'result': res_code, 'error_msg': j.get('error_msg'),
        }

    data = j.get('data') or {}
    srv_time = data.get('time') or int(time.time() * 1000)
    items = data.get('items') or []
    claimable = []
    for it in items:
        if not isinstance(it, dict):
            continue
        if (it.get('status') == 1 and not it.get('awarded')
                and (it.get('startTime') or 0) <= srv_time <= (it.get('endTime') or 0)):
            claimable.append(it)

    out['mealStatus'] = [
        {'stageIndex': it.get('stageIndex'), 'status': it.get('status'),
         'awarded': it.get('awarded'), 'amount': it.get('amount')}
        for it in items if isinstance(it, dict)
    ]

    if not claimable:
        out['skipped'] = True
        out['reason'] = 'no_meal_in_window_unclaimed'
        return out

    all_ok = True
    for idx, it in enumerate(claimable[:4]):
        if idx > 0:
            time.sleep(2.5)
        try:
            sc2, r = h5.api('POST', '/rest/wd/encourage/unionTask/dish/report', json_body={})
        except Exception as e:
            all_ok = False
            out['claims'].append({'stageIndex': it.get('stageIndex'), 'ok': False, 'error': type(e).__name__})
            break
        rd = r.get('data') if isinstance(r.get('data'), dict) else {}
        rcode = r.get('result')
        c_ok = (sc2 == 200 and rcode == 1)
        if not c_ok and rcode not in _NON_FATAL_BIZ_RESULTS:
            # result=50 签名校验失败属于签名链路故障；普通业务不可领视为非致命跳过
            if rcode == 50:
                all_ok = False
        out['claims'].append({
            'stageIndex': it.get('stageIndex'),
            'ok': c_ok,
            'result': rcode,
            'error_msg': r.get('error_msg'),
            'amount': rd.get('amount'),
            'title': rd.get('title'),
            'desc': rd.get('desc'),
        })
    out['ok'] = all_ok
    return out


def run_relax_reward(nc, h5):
    """睡觉/起床赚金币（taskId 20025）：仅在 status==1(可睡觉领奖) 或 status==4(可起床领奖) 时领取。

    status 枚举（前端 Ut）：1=SLEEP_TIME, 2=SLEEPING, 3=SLEEP, 4=WAKE_TIME, 5=WAKING, 6=WAKE。
    前端 changeStatus -> GET /rest/wd/encourage/unionTask/reward?taskId=<taskId>&stageIndex=1|2
    stageIndex: 睡觉阶段=1 (jt.SLEEP)，起床阶段=2 (jt.WAKE)。不调用 relax/behavior。
    """
    out = {'name': 'relaxReward', 'ok': True, 'skipped': False}
    try:
        sc, j = h5.api('GET', '/rest/wd/encourage/unionTask/relax/detail',
                       variables={}, content_type='application/x-www-form-urlencoded')
    except Exception as e:
        return {'name': 'relaxReward', 'ok': False, 'skipped': False, 'error': type(e).__name__}

    if sc != 200 or j.get('result') != 1:
        res_code = j.get('result')
        return {
            'name': 'relaxReward', 'ok': (res_code in _NON_FATAL_BIZ_RESULTS or res_code != 50),
            'skipped': True, 'reason': 'detail_not_ok', 'result': res_code, 'error_msg': j.get('error_msg'),
        }

    data = j.get('data') or {}
    status = data.get('status')
    task_id = data.get('taskId')
    out['status'] = status
    out['title'] = data.get('title')
    out['subTitles'] = data.get('subTitles')

    if status not in (1, 4) or task_id is None:
        out['skipped'] = True
        out['reason'] = 'not_at_reward_stage'
        return out

    stage_index = 1 if status == 1 else 2
    out['stageIndex'] = stage_index
    time.sleep(2.0)
    try:
        sc2, r = h5.api('GET', '/rest/wd/encourage/unionTask/reward',
                        variables={'taskId': task_id, 'stageIndex': stage_index},
                        content_type='application/x-www-form-urlencoded')
    except Exception as e:
        return {'name': 'relaxReward', 'ok': False, 'skipped': False, 'error': type(e).__name__}

    rcode = r.get('result')
    rd = r.get('data') if isinstance(r.get('data'), dict) else {}
    amt = 0
    for k, v in rd.items():
        if str(k).isdigit() and isinstance(v, (int, float)):
            amt += int(v)

    out['httpStatus'] = sc2
    out['result'] = rcode
    out['error_msg'] = r.get('error_msg')
    out['amount'] = amt if amt else None
    out['ok'] = (sc2 == 200 and (rcode == 1 or rcode in _NON_FATAL_BIZ_RESULTS))
    return out


def run_h5_extra(nc):
    """执行全部已验证 H5 扩展任务并返回结构化汇总（不泄漏 token）。"""
    from h5_sig4_client import H5EncourageClient, resolve_node_binary

    node_bin = resolve_node_binary()
    if not node_bin:
        return {'ok': True, 'skipped': True, 'reason': 'node_not_found'}
    jose_cjs = os.path.join(_HERE, 'jose_sig4_real.cjs')
    worker = os.path.join(_HERE, 'jose_worker.cjs')
    if not os.path.isfile(jose_cjs) or not os.path.isfile(worker):
        return {'ok': True, 'skipped': True, 'reason': 'jose_cjs_or_worker_missing'}

    before = _safe_balance(nc)
    h5 = None
    try:
        h5 = H5EncourageClient(nc, jose_cjs, worker_path=worker, node_bin=node_bin)
        dish = run_dish_subsidy(nc, h5)
        time.sleep(3.0)
        relax = run_relax_reward(nc, h5)
    except Exception as e:
        nc._redact(str(e))
        return {'ok': False, 'skipped': False, 'error': 'h5_extra_exception', 'errorType': type(e).__name__}
    finally:
        if h5 is not None:
            h5.close()

    after = _safe_balance(nc)
    ok = bool(dish.get('ok', True) and relax.get('ok', True))
    return {
        'ok': ok,
        'beforeCoin': before,
        'afterCoin': after,
        'deltaCoin': (after - before) if isinstance(before, int) and isinstance(after, int) else None,
        'tasks': [dish, relax],
    }
