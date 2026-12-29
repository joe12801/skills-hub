#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""拼多多纯 Python 自造设备指纹模拟登录 + 多多果园任务 + 订单/物流查询。

不依赖 ADB、不借 App 签名、不依赖抓包文件；只依赖：
    python -m pip install unicorn pyelftools
以及从拼多多 App 8.35.0 (arm64) 提取的 libpdd_secure.so
（默认 ~/.pdd-virtual-device/libpdd_secure.so，或用 PDD_SECURE_SO 指定）。

数据目录默认 ~/.pdd-virtual-device/（PDD_DATA_DIR 可覆盖）：
    device.json                     当前自造设备包（含敏感 token，勿提交）
    sessions/pdd_full_session_*.json 各账号登录会话（敏感）
    tubetokens.json                 按 uid 隔离的果园 tubetoken 轮换链
    verify_auth_token.json          发码风控图像验证 token（按 etag 缓存）

用法：
    python pdd_client.py gen --force
    python pdd_client.py sms-send --mobile 13800138000
    python pdd_client.py sms-verify 123456 --mobile 13800138000
    python pdd_client.py refresh
    python pdd_client.py claim
    python pdd_client.py browse
    python pdd_client.py water 50 --times 3
    python pdd_client.py harvest
    python pdd_client.py run 50
    python pdd_client.py tree-check 10
    python pdd_client.py orders
    python pdd_client.py shipping <order_sn>
    python pdd_client.py status
    python pdd_client.py call "https://api.pinduoduo.com/api/..." '{}'
"""
import argparse
import base64
import datetime
import hashlib
import http.client as std_http
import json
import os
import random
import re
import string
import sys
import time
from urllib.parse import urlsplit

from pdd_secure_emu import Mint

DATA_DIR = os.environ.get("PDD_DATA_DIR") or os.path.join(
    os.path.expanduser("~"), ".pdd-virtual-device")
DEV_FILE = os.path.join(DATA_DIR, "device.json")
SESS_DIR = os.path.join(DATA_DIR, "sessions")
TUBE_FILE = os.path.join(DATA_DIR, "tubetokens.json")
VTOKEN_FILE = os.path.join(DATA_DIR, "verify_auth_token.json")

API = "https://api.pinduoduo.com"
SHB1 = "https://api-shb1.pinduoduo.com"
SMS_SEND_URL = SHB1 + "/api/sigerus/mobile/code/request?pdduid="
LOGIN_URL = SHB1 + "/api/sigerus/login_mobile"
ORDER_LIST_URL = SHB1 + "/api/aristotle/order_list_v4?type=all&pdduid="

DROP = {"host", "connection", "content-length", "accept-encoding",
        "transfer-encoding", "keep-alive", "proxy-connection", "x-p1"}

# 拼多多 App 8.35.0 通用请求头骨架（不含任何账号/设备/出口 IP 凭据）
DEFAULT_HEADERS = {
    "referer": "Android",
    "x-client-region": "1",
    "x-pdd-info": "bold_free%3Dfalse%26front%3D1%26tz%3DAsia%2FShanghai%26ccy%3DCNY",
    "content-type": "application/json; charset=utf-8",
    "x-app-ui": "dm%3D0%26zm%3D0",
    "p-proc": "main",
    "p-mediainfo": "player=2.1.0&rtc=1.0.0&av1=1",
    "accept-language": "zh-CN",
    "x-client-language": "zh",
    "p-appname": "pinduoduo",
    "multi-set": "1,1,100001624",
    "x-p-t": "t=4&x-p1-t=0",
    "pdd-config": "V4:001.083500",
    "accept-encoding": "gzip",
}
# UA 必须与 libpdd_secure.so PROPS 内嵌指纹一致，否则风控 54011/54001
USER_AGENT = (
    "android Mozilla/5.0 (Linux; Android 8.0.0; MI 5s Plus Build/OPR1.170623.032; wv) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/71.0.3578.99 "
    "Mobile Safari/537.36  phh_android_version/8.35.0 "
    "phh_android_build/db3eb72187ba1895f4f53725db54868ea43e9138_pdd_patch "
    "phh_android_channel/xm pversion/10000")
X_PDD_QUERIES = ("width=1080&height=2340&dpr=3.0&net=1&brand=samsung&model=SM+G9750"
                 "&osv=9.0&appv=8.35.0&pl=2")
# pdd_id_v1 = Base64(RC4(pdd_id, KEY))，来自 Luc2/f0.t / yc2/a.k/o
RC4_KEY = b"bANoelxRIifGL8dUr5zc2ncyYkebkUkd"

MISSION_TIMED_DROP = 36155
MISSION_ASSIST = 37169
MISSION_LIST_BODY = {
    "activity_id_list": [201036, 201655, 201666],
    "mission_types": [38160, 38242, 38090, 38451, 37859, 38594, 38595,
                      38624, 38622, 38645, 38639, 38640],
    "request_params": {},
    "lower_end_device": True,
    "tubetoken": "",
    "fun_pl": 8,
}


def rc4(data, key=RC4_KEY):
    s = list(range(256))
    j = 0
    for i in range(256):
        j = (j + s[i] + key[i % len(key)]) & 255
        s[i], s[j] = s[j], s[i]
    out = bytearray()
    i = j = 0
    for b in data:
        i = (i + 1) & 255
        j = (j + s[i]) & 255
        s[i], s[j] = s[j], s[i]
        out.append(b ^ s[(s[i] + s[j]) & 255])
    return bytes(out)


def enc_pdd_id(pid):
    return base64.b64encode(rc4(pid.encode())).decode()


def make_device(etag=None):
    alpha = string.ascii_uppercase + string.digits
    pid = etag or "".join(random.choices(alpha, k=8))
    return {
        "etag": pid,
        "pdd_id_v1": enc_pdd_id(pid),
        "lat": "TNT7" + "".join(random.choices(alpha, k=45)) + "123cd5e",
        "api_uid": base64.b64encode(os.urandom(16)).decode(),
        "mobile_id": str(random.randint(2 * 10**20, 3 * 10**20 - 1)),
        "user_agent": USER_AGENT,
        "x_pdd_queries": X_PDD_QUERIES,
    }


def save_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def load_json(path, default=None):
    if not os.path.isfile(path):
        return default
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def gen(force=False):
    """生成全新设备包；Mint 为进程内单例，anti-token 由 Unicorn 现算。"""
    if os.path.isfile(DEV_FILE) and not force:
        d = load_json(DEV_FILE)
        print("已有设备包 etag=%s（--force 可重新生成）" % d["etag"])
        return d
    dev = make_device()
    ts = int(time.time() * 1000)
    tok = Mint().info4(ts=ts, host="api-shb1.pinduoduo.com")
    if not tok:
        raise RuntimeError("anti-token 生成失败，请检查 libpdd_secure.so 版本")
    dev["anti_token"] = tok
    dev["anti_token_ts"] = ts
    save_json(DEV_FILE, dev)
    print("新设备包: etag=%s pdd_id_v1=%s anti-token=%s"
          % (dev["etag"], dev["pdd_id_v1"], tok))
    return dev


def load_device():
    dev = load_json(DEV_FILE)
    if not dev:
        raise RuntimeError("尚无设备包：先执行 python pdd_client.py gen --force")
    return dev


def load_session(uid=None):
    if not os.path.isdir(SESS_DIR):
        raise RuntimeError("尚无登录会话：先执行 sms-send / sms-verify")
    files = [os.path.join(SESS_DIR, f) for f in os.listdir(SESS_DIR)
             if f.startswith("pdd_full_session_") and f.endswith(".json")
             and f[len("pdd_full_session_"):-len(".json")].isdigit()]
    if uid:
        files = [f for f in files if os.path.basename(f) == "pdd_full_session_%s.json" % uid]
    if not files:
        raise RuntimeError("没有匹配的会话 uid=%s" % uid)
    files.sort(key=os.path.getmtime, reverse=True)
    return load_json(files[0])


def build_headers(dev, url, sess=None, body=None, extra=None):
    u = urlsplit(url)
    h = dict(DEFAULT_HEADERS)
    h["host"] = u.netloc
    h["x-b3-ptracer"] = "hc" + hashlib.md5(os.urandom(16)).hexdigest()
    h["p-proc-time"] = str(random.randint(30000, 90000))
    h["etag"] = dev["etag"]
    h["lat"] = dev["lat"]
    h["user-agent"] = dev["user_agent"]
    h["x-pdd-queries"] = dev["x_pdd_queries"]
    h["cookie"] = "api_uid=" + dev["api_uid"]
    if sess:
        h["accesstoken"] = sess["access_token"]
        h["cookie"] = "acid=%s; api_uid=%s" % (sess.get("acid", ""), dev["api_uid"])
    if os.environ.get("PDD_CLIENT_IP"):
        h["vip"] = os.environ["PDD_CLIENT_IP"]
    h["anti-token"] = Mint().info4(ts=int(time.time() * 1000), host=u.netloc)
    if extra:
        for k, v in extra.items():
            if v is not None:
                h[k] = v
    if body is not None:
        payload = json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        h["content-type"] = "application/json; charset=utf-8"
        h["content-length"] = str(len(payload))
    else:
        payload = b""
    return h, payload


def request(method, url, body=None, sess=None, dev=None, proxy=None, extra=None, timeout=20):
    """现算 anti-token 发请求，带 3 次 DNS/网络重试。"""
    dev = dev or (sess["virtual_device"] if sess else load_device())
    h, payload = build_headers(dev, url, sess, body, extra)
    u = urlsplit(url)
    port = u.port or (443 if u.scheme == "https" else 80)
    path = u.path + ("?" + u.query if u.query else "")
    last_exc = None
    for attempt in range(3):
        if proxy:
            ph, pp = proxy.split(":", 1)
            conn = std_http.HTTPSConnection(ph, int(pp), timeout=timeout)
            conn.set_tunnel(u.hostname, port)
        elif u.scheme == "https":
            conn = std_http.HTTPSConnection(u.hostname, port, timeout=timeout)
        else:
            conn = std_http.HTTPConnection(u.hostname, port, timeout=timeout)
        try:
            conn.request(method.upper(), path, body=payload if payload else None, headers=h)
            r = conn.getresponse()
            raw_bytes = r.read(500000)
            if raw_bytes[:2] == b"\x1f\x8b":
                import gzip
                raw_bytes = gzip.decompress(raw_bytes)
            return r.status, raw_bytes.decode("utf-8", "replace")
        except (OSError, std_http.HTTPException) as e:
            last_exc = e
            time.sleep(0.4 * (attempt + 1))
        finally:
            conn.close()
    raise last_exc


def get_tubetoken(uid):
    return (load_json(TUBE_FILE, {}) or {}).get(str(uid))


def set_tubetoken(uid, token):
    if not token:
        return
    d = load_json(TUBE_FILE, {}) or {}
    d[str(uid)] = token
    save_json(TUBE_FILE, d)


def post(path, body_obj, sess=None, proxy=None, token=None):
    """果园 POST 统一入口：自动带/轮换当前 uid 的 tubetoken。"""
    sess = sess or load_session()
    uid = str(sess["uid"])
    body_obj = dict(body_obj)
    body_obj.setdefault("fun_pl", 8)
    tk = token or get_tubetoken(uid) or ""
    body_obj["tubetoken"] = tk
    url = (path if path.startswith(("http://", "https://")) else API + path)
    url = url.replace("{uid}", uid)
    st, raw = request("POST", url, body_obj, sess=sess, proxy=proxy)
    try:
        j = json.loads(raw)
        if isinstance(j, dict) and j.get("tubetoken"):
            set_tubetoken(uid, j["tubetoken"])
    except Exception:
        pass
    return st, raw, uid


def cmd_gen(args):
    gen(args.force)


def cmd_sms_send(args):
    dev = gen()
    body = {
        "send_voice_code": False, "request_times": 1, "login_app_id": 5,
        "mobile_type": 2, "digits": 6, "support_enhance_type": 7,
        "device_id": hashlib.md5(dev["lat"].encode()).hexdigest(),
        "mobile": args.mobile,
        "fuzzy_mobile": args.mobile[:3] + "****" + args.mobile[-4:],
        "extra_vo": {},
    }
    extra = {}
    vt = load_json(VTOKEN_FILE, {}) or {}
    if vt.get("etag") == dev["etag"] and vt.get("token"):
        extra["VerifyAuthToken"] = vt["token"]
        print("附带 VerifyAuthToken=%s" % vt["token"])
    print("设备 etag=%s device_id=%s mobile=%s"
          % (dev["etag"], body["device_id"], args.mobile))
    st, data = request("POST", SMS_SEND_URL, body, dev=dev, extra=extra)
    print("HTTP", st, data[:600])
    try:
        j = json.loads(data)
        if j.get("error_code") == 54001:
            tok = j.get("verify_auth_token")
            if tok:
                save_json(VTOKEN_FILE, {"etag": dev["etag"], "token": tok,
                                        "ts": int(time.time() * 1000)})
            print(">>> 触发风控图像验证: verify_auth_token=%s" % tok)
        elif j.get("need_call") is not None:
            if os.path.exists(VTOKEN_FILE):
                os.remove(VTOKEN_FILE)
            print(">>> 发码受理: mobile_des=%s need_call=%s"
                  % (j.get("mobile_des"), j.get("need_call")))
        else:
            print(">>> error_code=%s error_msg=%s" % (j.get("error_code"), j.get("error_msg")))
    except Exception:
        pass


def cmd_sms_verify(args):
    dev = gen()
    body = {
        "code": str(args.code), "mobile": args.mobile,
        "mobile_des": args.mobile[:3] + "****" + args.mobile[-4:],
        "login_app_id": 5, "extra_vo": {}, "support_enhance_type": 7,
        "app_version": "8.35.0", "channel": "xm", "platform": "2",
    }
    print("设备 etag=%s mobile=%s mobile_des=%s"
          % (dev["etag"], args.mobile, body["mobile_des"]))
    st, data = request("POST", LOGIN_URL, body, dev=dev)
    print("HTTP", st, data[:800])
    try:
        j = json.loads(data)
        if j.get("access_token"):
            sess = {
                "uid": j.get("uid"), "uin": j.get("uin"),
                "access_token": j.get("access_token"), "acid": j.get("acid"),
                "mobile": args.mobile, "mobile_id": j.get("mobile_id"),
                "mobile_des": j.get("mobile_des"), "virtual_device": dev,
                "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
            }
            p = os.path.join(SESS_DIR, "pdd_full_session_%s.json" % j["uid"])
            save_json(p, sess)
            print(">>> 登录成功，会话已保存:", p)
        else:
            print(">>> 未登录，错误码:", j.get("error_code"), j.get("error_msg", ""))
    except Exception as e:
        print("JSON ERR", e)


def cmd_refresh(args):
    sess = load_session(args.uid)
    body = dict(MISSION_LIST_BODY)
    body["tubetoken"] = ""
    st, raw, uid = post("/api/manor/mission/list?pdduid={uid}", body, sess=sess, proxy=args.proxy)
    print("当前账号 uid=%s | mission/list -> %s" % (uid, st))
    if st == 200:
        j = json.loads(raw)
        tk = get_tubetoken(uid) or ""
        print("  tubetoken=%s... | 水量=%sg | 金水量=%s"
              % (tk[:36], j.get("water_amount"), j.get("gold_water_amount")))
        print("  可领任务档位: %s" % list((j.get("mission_list") or {}).keys()))
        if args.raw:
            print(raw)
    else:
        print("  %s" % raw[:300])


def anti_token(host="api.pinduoduo.com"):
    """现算 anti-token；前端 body 里的 screen_token 字段装的也是它。"""
    return Mint().info4(ts=int(time.time() * 1000), host=host)


def _is_auth_error(st, j):
    if st in (401, 403, 424):
        return True
    return isinstance(j, dict) and j.get("error_code") in (40001, 40002, 424)


def _parse_body(j):
    return j if isinstance(j, dict) else {}


def _gain_ok(j):
    j = _parse_body(j)
    if j.get("error_code") not in (None, 0):
        return False
    return bool(j.get("result") or j.get("gain_amount") or j.get("reward_list"))


def _gain_water_delta(j):
    """从 water/gain 或 complete/gain 响应里提取本次实得水滴克数。"""
    j = _parse_body(j)
    if isinstance(j.get("gain_amount"), (int, float)) and j.get("gain_amount") > 0:
        return int(j["gain_amount"])
    total = 0
    for r in j.get("reward_list") or []:
        if isinstance(r, dict) and r.get("reward_type") == 1:
            total += int(r.get("reward_amount") or 0)
    return total


def mission_water_gain(sess, mission_type, proxy=None):
    """果园通用领水（对应前端 missionWaterToGain -> api/manor/water/gain）。

    36155 等 random_mode 任务必须走这里；complete/gain 对它们会返回 result:false。
    """
    body = {
        "gain_time": 1, "mission_type": int(mission_type),
        "store_to_water_bag": False, "screen_token": anti_token(),
    }
    return post("/api/manor/water/gain?pdduid={uid}", body, sess=sess, proxy=proxy)


def mission_complete_gain(sess, mission_type, proxy=None):
    """旧版 complete/gain 领奖，作为非 random_mode 任务的回退通道。"""
    body = {
        "mission_type": int(mission_type), "gain_time": 1, "no_reward": False,
        "store_to_water_bag": False, "extra_info_map": {},
        "screen_token": anti_token(),
    }
    url = "%s/api/manor/mission/complete/gain?ts=%d&pdduid={uid}" % (
        API, int(time.time() * 1000))
    return post(url, body, sess=sess, proxy=proxy)


def mission_complete_scan(sess, mission_type, activity_id=0, proxy=None):
    """扫描/浏览任务完成上报（对应前端 zT -> mission/complete?ts=...）。

    scan_mission=True、body 内 screen_token、?ts= 缺一不可，否则 result:false / 10016。
    """
    body = {
        "mission_type": int(mission_type), "biz_ext_map": {}, "app_name": "",
        "activity_id": int(activity_id or 0), "scan_mission": True,
        "screen_token": anti_token(),
    }
    url = "%s/api/manor/mission/complete?ts=%d&pdduid={uid}" % (
        API, int(time.time() * 1000))
    return post(url, body, sess=sess, proxy=proxy)


def _grant_mission_reward(sess, t, proxy=None):
    """先 water/gain，失败回退 complete/gain。返回 (ok, j, amount, st, raw)。"""
    st, raw, _ = mission_water_gain(sess, t, proxy=proxy)
    try:
        j = json.loads(raw)
    except Exception:
        j = {}
    if st == 200 and _gain_ok(j):
        return True, j, _gain_water_delta(j), st, raw
    if _is_auth_error(st, j):
        return False, j, 0, st, raw
    st2, raw2, _ = mission_complete_gain(sess, t, proxy=proxy)
    try:
        j2 = json.loads(raw2)
    except Exception:
        j2 = {}
    if st2 == 200 and _gain_ok(j2):
        return True, j2, _gain_water_delta(j2), st2, raw2
    return False, j2, 0, st2, raw2


def cmd_claim(args):
    sess = load_session(args.uid)
    proxy = getattr(args, "proxy", None)
    st, raw, _ = mission_water_gain(sess, MISSION_TIMED_DROP, proxy=proxy)
    j = _parse_body(json.loads(raw)) if raw else {}
    if st == 200 and _gain_ok(j):
        print("定时领水滴 (water/gain) -> %s" % st)
        print("  获得 %sg | 余额 %sg" % (_gain_water_delta(j), j.get("water_amount")))
        if getattr(args, "raw", False):
            print(raw)
        return st, raw

    # 回退：部分账号/时段 complete/gain 可直接领；仍失败则先 complete 再 water/gain
    st2, raw2, _ = mission_complete_gain(sess, MISSION_TIMED_DROP, proxy=proxy)
    j2 = _parse_body(json.loads(raw2)) if raw2 else {}
    if st2 == 200 and _gain_ok(j2):
        print("定时领水滴 (complete/gain) -> %s" % st2)
        print("  获得 %sg | 余额 %sg" % (_gain_water_delta(j2), j2.get("water_amount")))
        if getattr(args, "raw", False):
            print(raw2)
        return st2, raw2

    if not _is_auth_error(st, j) and not _is_auth_error(st2, j2):
        stc, rawc, _ = mission_complete_scan(sess, MISSION_TIMED_DROP, 0, proxy=proxy)
        jc = _parse_body(json.loads(rawc)) if rawc else {}
        if stc == 200 and jc.get("result"):
            st, raw = mission_water_gain(sess, MISSION_TIMED_DROP, proxy=proxy)
            j = _parse_body(json.loads(raw)) if raw else {}
            if st == 200 and _gain_ok(j):
                print("定时领水滴 (complete+water/gain) -> %s" % st)
                print("  获得 %sg | 余额 %sg" % (_gain_water_delta(j), j.get("water_amount")))
                if getattr(args, "raw", False):
                    print(raw)
                return st, raw
        st, raw, j = st2, raw2, j2

    print("定时领水滴 -> %s（未领取）" % st)
    if st == 200:
        ml = j.get("mission_list") or {}
        nxt = (ml.get(str(MISSION_TIMED_DROP)) or {}).get("next_available_time")
        print("  今日次数可能已用完或在冷却中（error_code=%s, next=%s）" % (
            j.get("error_code"),
            datetime.datetime.fromtimestamp(nxt).strftime("%H:%M:%S") if nxt else "-"))
    else:
        print("  %s" % raw[:300])
    if getattr(args, "raw", False):
        print(raw)
    return st, raw


def cmd_water_gain(args):
    sess = load_session(args.uid)
    st, raw, _ = post("/api/manor/common/water/gain?pdduid={uid}",
                      {"type": int(args.type), "mission_type": None,
                       "store_to_water_bag": False, "params": {"activityId": None}},
                      sess=sess, proxy=args.proxy)
    print("water/gain type=%s -> %s" % (args.type, st))
    if st == 200:
        j = json.loads(raw)
        print("  reward_list=%s | 余额=%sg | error_code=%s"
              % (j.get("reward_list"), j.get("water_amount"), j.get("error_code")))
    else:
        print("  %s" % raw[:300])
    if args.raw:
        print(raw)


def tree_overview(sess, proxy=None):
    """只读拉取果树主页完整信息（含 product / lth 限时收获进度 / status）。"""
    st, raw, _ = post("/api/manor/tree/get?pdduid={uid}",
                      {"fun_id": "app_home", "hidden_wiget_home_popup": True},
                      sess=sess, proxy=proxy)
    if st == 200:
        try:
            return json.loads(raw) or {}
        except Exception:
            pass
    return {}


def fmt_progress(j):
    """同时兼容生长期(level_own_amount)、限时收获计次(lth)与成熟状态(status)。"""
    prod = j.get("product") or {}
    mc = j.get("merge_cost_water_result_vo") or {}
    st_map = {1: "生长中", 2: "已成熟待摘", 3: "已摘取待下单"}
    parts = [
        "余额 %sg" % j.get("now_water_amount"),
        "Lv%s" % prod.get("level"),
        "status=%s(%s)" % (prod.get("status"), st_map.get(prod.get("status"), "?")),
    ]
    lth = prod.get("limited_time_harvesting_period_vo") or {}
    if lth.get("target_cost_water_count"):
        parts.append("有效浇水次数 %s/%s" % (
            lth.get("current_cost_water_count"), lth.get("target_cost_water_count")))
        parts.append("段数 %s" % lth.get("finish_progress_bar_count"))
    else:
        parts.append("本级进度 %s/%s" % (
            prod.get("level_own_amount", prod.get("nutrient")), prod.get("level_amount")))
        parts.append("incrProgress=%s" % mc.get("incrProgress"))
    if lth.get("current_weight") is not None and lth.get("target_weight"):
        parts.append("挂果 %s/%s斤" % (lth.get("current_weight"), lth.get("target_weight")))
    return " | ".join(parts)


def harvest_product(sess, proxy=None):
    """摘取已成熟果子（前端 clickGainFruit -> api/manor/product/gain）。"""
    st, raw, _ = post("/api/manor/product/gain?pdduid={uid}", {}, sess=sess, proxy=proxy)
    try:
        j = json.loads(raw)
    except Exception:
        j = {}
    if st == 200 and j.get("error_code") in (None, 0):
        time.sleep(0.6)
        tj = tree_overview(sess, proxy=proxy)
        st_now = (tj.get("product") or {}).get("status")
        if st_now == 3:
            return True, tj
    return False, j


def check_order_preview(sess, proxy=None):
    """只读预检下单页（api/manor-query/order/page/new），绝不创建订单。"""
    st, raw, _ = post("/api/manor-query/order/page/new?pdduid={uid}",
                      {"show_virtual": True}, sess=sess, proxy=proxy)
    try:
        j = json.loads(raw)
    except Exception:
        j = {"raw": raw[:300]}
    if st != 200 or j.get("error_code") not in (None, 0, "0"):
        print("  下单页预检（只读）：HTTP %s error_code=%s msg=%s" % (
            st, j.get("error_code"), j.get("error_msg")))
        return j
    print("  下单页预检（只读）返回可用：")
    for k, v in j.items():
        if v is not None and k != "tubetoken":
            s = json.dumps(v, ensure_ascii=False)
            print("    %s: %s" % (k, s if len(s) <= 200 else s[:200] + "..."))
    return j


def maybe_harvest_mature(sess, proxy=None, check_order=False):
    """检查果树是否成熟(status=2)，成熟则自动摘取变为 status=3(gained)。"""
    tj = tree_overview(sess, proxy=proxy)
    prod = tj.get("product") or {}
    status = prod.get("status")
    if status == 2:
        print("果树已成熟（status=2），自动执行摘取 product/gain ...")
        ok, r = harvest_product(sess, proxy=proxy)
        if ok:
            print("  >>> 摘取成功！状态已变为 3（gained 已摘取），下一步可确认地址下单。")
        else:
            print("  摘取接口返回：%s" % json.dumps(r, ensure_ascii=False)[:300])
    elif status == 3:
        print("果子已处于已摘取状态（status=3），待确认地址下单。")
    else:
        lth = prod.get("limited_time_harvesting_period_vo") or {}
        extra = ("lth次数 %s/%s，挂果 %s/%s斤" % (
            lth.get("current_cost_water_count"), lth.get("target_cost_water_count"),
            lth.get("current_weight"), lth.get("target_weight"))) if lth.get("target_weight") else (
            "本级进度 %s/%s" % (prod.get("level_own_amount"), prod.get("level_amount")))
        print("果树未成熟：status=%s Lv%s（%s）" % (status, prod.get("level"), extra))

    if check_order:
        check_order_preview(sess, proxy=proxy)
    return status


def cmd_harvest(args):
    sess = load_session(args.uid)
    return maybe_harvest_mature(sess, proxy=getattr(args, "proxy", None), check_order=True)


def cmd_water(args):
    sess = load_session(args.uid)
    proxy = getattr(args, "proxy", None)
    tj = tree_overview(sess, proxy=proxy)
    lth0 = (tj.get("product") or {}).get("limited_time_harvesting_period_vo") or {}
    sw = lth0.get("single_water_cost")
    is_lth = isinstance(sw, (int, float)) and sw > 0
    if is_lth:
        # lth 限时收获模板以 single_water_cost(通常 10g) 为 1 个有效单位推进 cc：
        # 固定按 per_amt=sw 单浇可整除不残留零头（余额 <10g 的碎水无法形成一次有效 cc）。
        per_amt = int(sw)
        merge_cost = False
        if int(args.amount) != per_amt:
            print("限时收获(lth)模板单次固定 %sg 推进 1 次，按 %sg/次精准浇水" % (per_amt, per_amt))
    else:
        per_amt = int(args.amount)
        merge_cost = True

    bal = tj.get("water_amount")
    if bal is None:
        bal = (tj.get("user_water_info") or {}).get("water_amount")
    if isinstance(bal, (int, float)) and bal < per_amt:
        print("当前水量 %sg 不足单次浇水 %sg，跳过浇水（不空发请求）" % (bal, per_amt))
        return 0

    url = "%s/api/manor/water/cost?pdduid=%s" % (API, sess["uid"])
    ok = 0
    prev_cc = lth0.get("current_cost_water_count") if is_lth else None
    for i in range(args.times):
        body = {
            "screen_token": "", "atw": False, "location_auth": True,
            "last_stay_time": random.randint(60, 130),
            "can_trigger_random_mission": False,
            "product_scene": 0, "minor": False, "mission_type": 0,
            "cost_water_amount": per_amt, "merge_cost": merge_cost,
            "no_activity_popup": True, "fun_id": "app_home",
            "lower_end_device": True, "cost_water_competition_in_scene_icon": False,
            "is_small_screen": True,
        }
        st, raw, _ = post(url, body, sess=sess, proxy=proxy)
        print("浇水 #%d (%sg) -> %s" % (i + 1, per_amt, st))
        if st == 200:
            j = json.loads(raw)
            if j.get("error_code") or j.get("result") is False:
                print("  业务失败: %s %s" % (j.get("error_code"), j.get("error_msg")))
                break
            print("  " + fmt_progress(j))
            if getattr(args, "raw", False):
                print(raw)
            ok += 1
            mc = j.get("merge_cost_water_result_vo") or {}
            bal_now = j.get("now_water_amount")
            cc_now = ((j.get("product") or {}).get("limited_time_harvesting_period_vo") or {}).get("current_cost_water_count") if is_lth else None
            if mc.get("canCostWaterAmount") == 0:
                print("  本次实际消耗水量为 0（水量不足），提前结束连浇（本轮共成功 %d 次）" % ok)
                break
            if is_lth and isinstance(cc_now, (int, float)) and isinstance(prev_cc, (int, float)) and cc_now < prev_cc:
                # cc 跨段归零属正常：prev_cc 接近 tcc 时允许继续，不当作停滞
                pass
            elif is_lth and isinstance(cc_now, (int, float)) and isinstance(prev_cc, (int, float)) and cc_now == prev_cc:
                print("  有效浇水次数未增加（%s），提前结束连浇" % cc_now)
                break
            if isinstance(cc_now, (int, float)):
                prev_cc = cc_now
            if isinstance(bal_now, (int, float)) and bal_now < per_amt and i + 1 < args.times:
                print("  剩余水量 %sg 不足下一次 %sg，连浇提前结束（本轮共成功 %d 次）" % (bal_now, per_amt, ok))
                break
        else:
            print("  %s" % raw[:300])
            break
        if i + 1 < args.times:
            time.sleep(args.interval)
    return ok


def _mission_extra(m):
    ei = m.get("extra_info") or {}
    if isinstance(ei, str):
        try:
            ei = json.loads(ei)
        except Exception:
            ei = {}
    return ei if isinstance(ei, dict) else {}


def _water_reward(m):
    total = 0
    for r in m.get("reward_info") or []:
        if isinstance(r, dict) and r.get("reward_type") == 1:
            total += int(r.get("min_reward_amount") or r.get("reward_amount") or 0)
    return total


def _collect_mission_tree(j, found, m2a):
    """mission/list 里任务既在顶层 mission_list，也嵌套在 activity_vo_map[*] 内，需递归收集。"""
    def collect_ml(ml, aid=0):
        vals = ml.values() if isinstance(ml, dict) else (ml if isinstance(ml, list) else [])
        for m in vals:
            if isinstance(m, dict) and m.get("type"):
                try:
                    t = int(m["type"])
                except Exception:
                    continue
                found[t] = m
                if aid:
                    try:
                        m2a.setdefault(t, set()).add(int(aid))
                    except Exception:
                        pass

    def walk(o, aid=0):
        if isinstance(o, dict):
            raw_aid = o.get("activity_id")
            cur_aid = int(raw_aid) if str(raw_aid or "").isdigit() else aid
            for k, v in o.items():
                if k in ("mission_list", "mission_map"):
                    collect_ml(v, cur_aid)
                else:
                    walk(v, cur_aid)
        elif isinstance(o, list):
            for v in o:
                walk(v, aid)

    collect_ml(j.get("mission_list"), 0)
    walk(j.get("activity_vo_map") or {}, 0)


def _query_missions(sess, proxy=None):
    """多来源拉取任务列表并合并，返回 (water, found, m2a, auth_err)。"""
    bodies = [
        {"source": "MAIN", "fun_id": "app_home", "lower_end_device": True},
        {"source": "WATER_LIST_ICON", "fun_id": "app_home"},
        dict(MISSION_LIST_BODY),
    ]
    found, m2a = {}, {}
    water, auth_err = None, False
    for i, b in enumerate(bodies):
        st, raw, _ = post("/api/manor/mission/list?pdduid={uid}", b, sess=sess, proxy=proxy)
        try:
            j = json.loads(raw)
        except Exception:
            j = {}
        if _is_auth_error(st, j):
            auth_err = True
            break
        if st != 200 or not isinstance(j, dict):
            continue
        if isinstance(j.get("water_amount"), (int, float)):
            water = j["water_amount"]
        _collect_mission_tree(j, found, m2a)
        if i + 1 < len(bodies):
            time.sleep(0.3)
    return water, found, m2a, auth_err


def cmd_browse(args):
    """纯 Python 浏览任务闭环：领就绪奖励 + 扫描任务多轮完成 + water/gain 领奖。

    关键过滤：u_st=200(COMPLETABLE) 且 is_open=True 且 scan_second 非空且有水滴奖励。
    u_st=250/350 为 CD 冷却，u_st=400 为已完成，均不空转。
    """
    sess = load_session(args.uid)
    proxy = getattr(args, "proxy", None)
    interval = float(getattr(args, "browse_interval", 0.8) or 0.8)
    max_rounds = int(getattr(args, "browse_rounds", 12) or 12)
    uid = sess["uid"]
    print("浏览任务开始 uid=%s（最多 %d 轮/任务）" % (uid, max_rounds))

    w_cur, found, m2a, auth_err = _query_missions(sess, proxy=proxy)
    if auth_err:
        print("  会话失效或登录态被顶（HTTP 424/40001），请重新登录后再试")
        return 0
    w0 = w_cur
    print("  起始水量 %sg | 发现任务 %d 个" % (w_cur, len(found)))

    total_gain = 0
    # Phase 1：领取已就绪（u_st=300 或 fin>dr）的任务奖励
    ready_ts = []
    for t, m in sorted(found.items()):
        fin = m.get("finished_count") or 0
        dr = m.get("drawed_count") or 0
        us = m.get("unified_status")
        if us == 300 or (fin > dr and us not in (250, 350, 400)):
            ready_ts.append(t)
    for t in ready_ts:
        ok, j, amt, st, _ = _grant_mission_reward(sess, t, proxy=proxy)
        if _is_auth_error(st, j):
            print("  会话失效，终止浏览任务")
            return total_gain
        w_before = w_cur
        if ok:
            w_after = j.get("water_amount")
            if isinstance(w_after, (int, float)):
                w_cur = w_after
            real = int(w_cur - w_before) if isinstance(w_before, (int, float)) and w_cur > w_before else amt
            total_gain += max(0, real)
            print("  [领奖] t=%s -> +%sg (余额 %s)" % (t, real, w_cur))
        else:
            print("  [领奖跳过] t=%s ec=%s" % (t, j.get("error_code")))
        time.sleep(max(0.3, interval * 0.7))

    if ready_ts:
        w_ref, found, m2a, auth_err = _query_missions(sess, proxy=proxy)
        if auth_err:
            print("  会话失效，终止浏览任务")
            return total_gain
        if isinstance(w_ref, (int, float)):
            w_cur = w_ref

    # Phase 2：开放的扫描/浏览任务，多轮 complete(scan_mission=True) + 按需 water/gain
    cands = []
    for t, m in found.items():
        ei = _mission_extra(m)
        if (m.get("unified_status") == 200 and m.get("is_open")
                and ei.get("scan_second") and _water_reward(m) > 0):
            cands.append((t, _water_reward(m), ei.get("scan_second")))
    cands.sort(key=lambda x: -x[1])
    print("  开放浏览候选 %d 个: %s" % (len(cands), [c[0] for c in cands]))

    for t, rw, ss in cands:
        aids = sorted(a for a in (m2a.get(t) or set()) if a)[:2]
        if 0 not in aids:
            aids.append(0)
        prev_sig = None
        for rnd in range(max_rounds):
            round_done = False
            cont = False
            for aid in aids:
                st, raw, _ = mission_complete_scan(sess, t, aid, proxy=proxy)
                try:
                    j = json.loads(raw)
                except Exception:
                    j = {}
                if _is_auth_error(st, j):
                    print("  会话失效，终止浏览任务")
                    return total_gain
                if st != 200 or not j.get("result"):
                    continue

                round_done = True
                w_beg = w_cur
                ml = (j.get("mission_list") or {}).get(str(t)) or {}
                fin = ml.get("finished_count")
                dr = ml.get("drawed_count")
                us = ml.get("unified_status")
                mc = ml.get("max_count")
                if isinstance(j.get("water_amount"), (int, float)):
                    w_cur = j["water_amount"]
                w_after_c = w_cur

                if us == 300 or (isinstance(fin, int) and isinstance(dr, int) and fin > dr):
                    ok_g, jg, gamt, stg, _ = _grant_mission_reward(sess, t, proxy=proxy)
                    if _is_auth_error(stg, jg):
                        print("  会话失效，终止浏览任务")
                        return total_gain
                    if isinstance(jg.get("water_amount"), (int, float)):
                        w_cur = jg["water_amount"]
                    mlg = (jg.get("mission_list") or {}).get(str(t)) or {}
                    fin_g = mlg.get("finished_count", fin)
                    dr_g = mlg.get("drawed_count", dr)
                    us_g = mlg.get("unified_status", us)
                    diff = int(w_cur - w_beg) if isinstance(w_beg, (int, float)) else 0
                    if diff <= 0 and ok_g and isinstance(w_after_c, (int, float)) and isinstance(w_cur, (int, float)):
                        diff = max(gamt, int(w_cur - w_after_c))
                    got = max(0, diff) if (ok_g or diff > 0) else 0
                    total_gain += got
                    print("  [浏览+领奖] t=%s 第%d轮 aid=%s -> +%sg (余额 %s, us=%s, fin=%s/%s)"
                          % (t, rnd + 1, aid, got, w_cur, us_g, fin_g, dr_g))
                    us = us_g
                else:
                    diff = int(w_cur - w_beg) if isinstance(w_beg, (int, float)) else 0
                    got = max(0, diff)
                    total_gain += got
                    print("  [浏览完成] t=%s 第%d轮 aid=%s -> +%sg (余额 %s, fin=%s/%s, us=%s, max=%s)"
                          % (t, rnd + 1, aid, got, w_cur, fin, dr, us, mc))

                cont = bool(us == 200 and (mc is None or (fin or 0) < mc))
                sig = (fin, dr, us)
                if sig == prev_sig:
                    cont = False
                prev_sig = sig
                break

            if not round_done or not cont:
                break
            time.sleep(interval)
        time.sleep(max(0.2, interval * 0.5))

    # 收尾重新查一次水量，确保汇总口径为服务端真实余额
    try:
        st_e, raw_e, _ = post("/api/manor/mission/list?pdduid={uid}",
                              {"source": "MAIN", "fun_id": "app_home"}, sess=sess, proxy=proxy)
        if st_e == 200:
            we = json.loads(raw_e).get("water_amount")
            if isinstance(we, (int, float)):
                w_cur = we
    except Exception:
        pass
    net = int(w_cur - w0) if isinstance(w_cur, (int, float)) and isinstance(w0, (int, float)) else total_gain
    print("浏览任务结束 uid=%s：起始 %sg -> 当前 %sg（净增 %+sg）" % (uid, w0, w_cur, net))
    return net


def cmd_run(args):
    cmd_refresh(args)
    st, raw = cmd_claim(args)
    cur_water = None
    if st == 200:
        try:
            cj = json.loads(raw)
            cur_water = cj.get("water_amount")
        except Exception:
            pass

    if not getattr(args, "no_browse", False):
        try:
            cmd_browse(args)
        except Exception as e:
            print("浏览任务异常（继续后续浇水流程）: %s" % e)
        cur_water = None  # 浏览后重新查询最新水量，避免用到旧余额判断 min_water

    if cur_water is None:
        sess = load_session(args.uid)
        body = dict(MISSION_LIST_BODY)
        body["tubetoken"] = ""
        try:
            st2, raw2, _ = post("/api/manor/mission/list?pdduid={uid}", body,
                                sess=sess, proxy=args.proxy)
            if st2 == 200:
                cur_water = json.loads(raw2).get("water_amount")
        except Exception:
            pass
    min_water = int(getattr(args, "min_water", 0) or 0)
    if min_water > 0 and (cur_water is None or cur_water <= min_water):
        print("跳过浇水：当前水量 %sg <= 保留阈值 %sg" % (cur_water, min_water))
        ok = 0
    else:
        ok = cmd_water(args)
    print("完成：领水已执行，浏览任务%s，浇水成功 %d/%d 次"
          % ("已执行" if not getattr(args, "no_browse", False) else "已跳过", ok, args.times))
    # 自动收获进程：浇水后检查果树是否已成熟(status=2)，成熟则自动摘取（不自动下单）
    try:
        sess = load_session(args.uid)
        maybe_harvest_mature(sess, proxy=getattr(args, "proxy", None), check_order=False)
    except Exception as e:
        print("成熟摘取检查异常（不影响本轮其它任务）: %s" % e)


def cmd_boost(args):
    """领取 mission/recommend 推荐的隐藏水滴档位（如 37203，每次约 +20g）。"""
    sess = load_session(args.uid)
    uid = str(sess["uid"])
    tk = get_tubetoken(uid) or ""
    total = 0
    seen = set()
    for scene in (4, 5, 4, 5):
        st, raw, _ = post("/api/manor-query/mission/recommend?pdduid={uid}",
                          {"recommend_scene_type": scene, "tubetoken": tk},
                          sess=sess, proxy=args.proxy)
        if st != 200:
            continue
        try:
            j = json.loads(raw)
        except Exception:
            continue
        tk = j.get("tubetoken") or tk
        mt = j.get("mission_type")
        if not mt or mt in seen:
            continue
        seen.add(mt)
        body = {"mission_type": mt, "gain_time": 1, "no_reward": False,
                "store_to_water_bag": False, "extra_info_map": {},
                "tubetoken": tk, "fun_pl": 8}
        url = "%s/api/manor/mission/complete/gain?ts=%d&pdduid=%s" % (
            API, int(time.time() * 1000), uid)
        st2, raw2, _ = post(url, body, sess=sess, proxy=args.proxy)
        if st2 == 200:
            try:
                g = json.loads(raw2)
            except Exception:
                continue
            got = g.get("gain_amount") or 0
            if got:
                total += got
                print("  boost 推荐档位 %s -> +%sg (余额 %sg)" % (mt, got, g.get("water_amount")))
        time.sleep(1.0)
    print("boost 完成：共领 +%sg" % total)
    return total


def cmd_app_water(args):
    """按 App 点水壶的完整时序纯 Python 复现：前置活动申请 + water/cost + 后置活动 + report 埋点。"""
    import calendar
    sess = load_session(args.uid)
    uid = str(sess["uid"])
    amount = int(args.arg[0]) if args.arg else int(args.amount)

    body = dict(MISSION_LIST_BODY)
    body["tubetoken"] = ""
    st, raw, _ = post("/api/manor/mission/list?pdduid={uid}", body, sess=sess, proxy=args.proxy)
    if st != 200:
        print("mission/list -> %s %s" % (st, raw[:300]))
        return
    print("起始水量=%sg" % json.loads(raw).get("water_amount"))

    # 1) 前置浇水活动申请（App 点水壶前必发）
    st1, raw1, _ = post("/api/manor/common/apply/activity?pdduid={uid}",
                        {"type": 201632, "params": {"apply_type": 0, "cost_water_amount": amount},
                         "fun_id": "app_home"}, sess=sess, proxy=args.proxy)
    print("apply/activity 201632 -> %s %s" % (st1, raw1[:200] if st1 != 200 else ""))

    # 2) 主浇水请求：与 App 抓包一致的完整参数
    wbody = {
        "screen_token": "", "atw": False, "location_auth": True,
        "last_stay_time": random.randint(60, 130),
        "can_trigger_random_mission": False,
        "product_scene": 0, "minor": False, "mission_type": 0,
        "cost_water_amount": amount, "merge_cost": True,
        "no_activity_popup": True, "fun_id": "app_home",
        "lower_end_device": True, "cost_water_competition_in_scene_icon": False,
        "is_small_screen": True,
    }
    st2, raw2, _ = post("%s/api/manor/water/cost?pdduid=%s" % (API, uid),
                        wbody, sess=sess, proxy=args.proxy)
    print("water/cost -> %s" % st2)
    own = None
    if st2 == 200:
        cj = json.loads(raw2)
        if args.raw:
            print("  RAW:", raw2[:1200])
        prod = cj.get("product") or {}
        own = prod.get("level_own_amount", prod.get("nutrient"))
        print("  " + fmt_progress(cj))
        if args.raw:
            print(raw2)
    else:
        print("  %s" % raw2[:300])
        return

    # 3) 后置活动申请
    for typ, params in [(201811, {"ui_id": 7, "type": 2}), (201082, None)]:
        pb = {"type": typ, "fun_id": "app_home"}
        if params:
            pb["params"] = params
        stx, _, _ = post("/api/manor/common/apply/activity?pdduid={uid}",
                         pb, sess=sess, proxy=args.proxy)
        print("apply/activity %s -> %s" % (typ, stx))
        time.sleep(0.2)

    # 4) App 埋点上报（浇水成功事件 + 弹窗曝光）
    now_s = int(time.time())
    now_ms = int(time.time() * 1000)
    post("/api/manor/report?pdduid={uid}",
         {"scene": 6, "params": {"iconInfos": [{"iconType": "banner", "iconName": "pkWateringBanner"}]},
          "timestamp": now_s, "timestamp_ms": now_ms}, sess=sess, proxy=args.proxy)
    batch = [
        {"scene": 37, "params": {"url": "https://video3.pddpic.com/upload/garden/water_splash.m4a"},
         "timestamp": now_s, "timestamp_ms": now_ms - 300},
        {"scene": 26, "params": {"actionName": "watering_success",
                                 "ext": json.dumps({"popupList": [955], "waterAmount": amount},
                                                   separators=(",", ":"))},
         "timestamp": now_s, "timestamp_ms": now_ms - 100},
        {"scene": 3, "params": {"popupKind": "water_popup", "id": 955,
                                "frontUniqueId": "ddgy_pkTriggerCarRacePopup_%s_wpt_955" % uid,
                                "costWaterTimes": 0, "atw": False},
         "timestamp": now_s + 1, "timestamp_ms": now_ms + 900},
    ]
    str_, _, _ = post("/api/manor/report?pdduid={uid}", {"batch_params": batch},
                      sess=sess, proxy=args.proxy)
    print("manor/report 埋点 -> %s | 本级进度=%s" % (str_, own))


def cmd_tree_check(args):
    """判断该号是否已在 App 激活树苗：优先只读 tree/get 判断（0 扣水），未初始化才最小量浇水探测。"""
    sess = load_session(args.uid)
    tj = tree_overview(sess, proxy=getattr(args, "proxy", None))
    prod0 = tj.get("product") or {}
    lth0 = prod0.get("limited_time_harvesting_period_vo") or {}
    if prod0.get("level") or lth0.get("target_cost_water_count"):
        print("账号 uid=%s | 果树 Lv%s | %s"
              % (sess["uid"], prod0.get("level"),
                 fmt_progress({"now_water_amount": tj.get("water_amount"), "product": prod0})))
        print(">>> 已激活：树苗已初始化，可直接用 Python 跑 claim / browse / run（只读检测，未扣水）")
        return True

    body = dict(MISSION_LIST_BODY)
    body["tubetoken"] = ""
    st, raw, _ = post("/api/manor/mission/list?pdduid={uid}", body, sess=sess, proxy=args.proxy)
    if st != 200:
        print("mission/list -> %s %s" % (st, raw[:300]))
        print(">>> 会话可能已被同号 App 登录顶掉，需重新 sms-send + sms-verify")
        return False
    cost = int(args.arg[0]) if args.arg else 10
    args.amount = str(cost)
    args.times = 1
    args.interval = 1.0
    ok = cmd_water(args)
    tj2 = tree_overview(sess, proxy=getattr(args, "proxy", None))
    prod = tj2.get("product") or {}
    own = prod.get("level_own_amount") or 0
    lvl = prod.get("level") or 0
    lth2 = prod.get("limited_time_harvesting_period_vo") or {}
    print(">>> 探测后：果树 Lv%s | 本级进度 %s/%s | lth %s/%s"
          % (lvl, own, prod.get("level_amount"), lth2.get("current_cost_water_count"),
             lth2.get("target_cost_water_count")))
    if ok and (own > 0 or lvl > 0 or lth2.get("target_cost_water_count")):
        print(">>> 已激活：树苗已初始化，可直接用 Python 跑 claim / browse / run")
        return True
    print(">>> 未激活：先用该手机号登录 App 并进一次多多果园领树苗，")
    print("    再用原 etag 重新 sms-send + sms-verify 恢复 Python 会话")
    return False


def cmd_status(args):
    sess = load_session(args.uid)
    st, raw, _ = post("/api/manor-query/assist/mission?pdduid={uid}",
                      {"mission_type": MISSION_ASSIST}, sess=sess, proxy=args.proxy)
    print("助力任务 -> %s %s" % (st, raw[:600] if st != 200 else ""))
    if st == 200 and args.raw:
        print(raw)
    st, raw, _ = post("/api/fun-gateway/query/inactive/friend?pdduid={uid}",
                      {"business_id": 3, "scene": "FRIEND_ASSIST_REWARD_WATER"},
                      sess=sess, proxy=args.proxy)
    print("可邀请好友 -> %s %s" % (st, raw[:600] if st != 200 else ""))
    if st == 200 and args.raw:
        print(raw)


def cmd_orders(args):
    sess = load_session(args.uid)
    uid = str(sess["uid"])
    st, raw = request("POST", ORDER_LIST_URL + uid,
                      {"size": "20", "offset": "0", "type": "all"}, sess=sess, proxy=args.proxy)
    print("order_list_v4 -> HTTP %s" % st)
    if st == 200:
        j = json.loads(raw)
        orders = j.get("orders") or []
        print("共 %d 笔订单" % len(orders))
        for o in orders:
            print("  %-26s status=%-3s amount=%s"
                  % (o.get("order_sn"), o.get("status"), o.get("order_amount")))
        if args.raw:
            print(raw)
        if args.out:
            save_json(args.out, j)
    else:
        print(raw[:400])


def cmd_shipping(args):
    sess = load_session(args.uid)
    uid = str(sess["uid"])
    sns = args.order_sn or []
    if args.all:
        st, raw = request("POST", ORDER_LIST_URL + uid,
                          {"size": "20", "offset": "0", "type": "all"}, sess=sess, proxy=args.proxy)
        if st != 200:
            print("订单列表失败:", raw[:300])
            return
        sns = [o.get("order_sn") for o in json.loads(raw).get("orders", []) if o.get("order_sn")]
    for sn in sns:
        url = "%s/order/%s/shipping?query_type=1&scene_type=1&pdduid=%s" % (API, sn, uid)
        st, raw = request("GET", url, sess=sess, proxy=args.proxy)
        print("物流 %-26s -> %s" % (sn, st))
        if st == 200:
            j = json.loads(raw)
            sh = j.get("shipping") or {}
            print("  %s | %s | %d 节点" % (
                sh.get("shipping_name") or sh.get("shippingName"),
                sh.get("tracking_number") or sh.get("trackingNumber"),
                len(sh.get("traces") or [])))
            if args.raw:
                print(raw)
        else:
            print("  %s" % raw[:200])
        time.sleep(0.12)


def cmd_call(args):
    sess = load_session(args.uid)
    body = json.loads(args.body) if args.body else {}
    st, raw = request("POST", args.url, body, sess=sess, proxy=args.proxy)
    print("HTTP", st, raw[:3000])


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["gen", "sms-send", "sms-verify", "refresh", "claim",
                                    "browse", "harvest", "boost", "water-gain", "water", "run", "app-water", "tree-check",
                                    "status", "orders", "shipping", "call"])
    ap.add_argument("arg", nargs="*", help="sms-verify 的验证码 / shipping 的订单号 / call 的 URL")
    ap.add_argument("--mobile", help="手机号（sms-send / sms-verify 必填）")
    ap.add_argument("--force", action="store_true", help="gen 强制重新生成设备包")
    ap.add_argument("--uid", help="指定账号 uid（默认取最新会话）")
    ap.add_argument("--amount", default="50", help="每次浇水量 g（默认 50）")
    ap.add_argument("--min-water", type=int, default=0, help="run 模式水量保留阈值，低于等于则跳过浇水（默认 0 不保护）")
    ap.add_argument("--times", type=int, default=1, help="连续浇水次数（默认 1）")
    ap.add_argument("--interval", type=float, default=1.5, help="连续浇水间隔秒")
    ap.add_argument("--browse-rounds", type=int, default=12, help="browse/run 每个多轮浏览任务的最大轮数（默认 12）")
    ap.add_argument("--browse-interval", type=float, default=0.8, help="browse/run 浏览轮次间隔秒（默认 0.8）")
    ap.add_argument("--no-browse", action="store_true", help="run 模式跳过浏览任务，只领水+浇水")
    ap.add_argument("--type", default="33", help="water-gain 的 type（默认 33）")
    ap.add_argument("--proxy", help="可选 HTTP 代理 HOST:PORT")
    ap.add_argument("--raw", action="store_true", help="输出原始 JSON")
    ap.add_argument("--all", action="store_true", help="shipping 自动拉全部订单的物流")
    ap.add_argument("--out", help="orders 保存 JSON 的路径")
    args = ap.parse_args()

    if args.cmd in ("water", "run") and args.arg:
        try:
            int(args.arg[0])
            args.amount = args.arg[0]
        except ValueError:
            pass

    if args.cmd == "gen":
        cmd_gen(args)
    elif args.cmd == "sms-send":
        if not args.mobile:
            ap.error("sms-send 需要 --mobile <手机号>")
        cmd_sms_send(args)
    elif args.cmd == "sms-verify":
        if len(args.arg) < 1 or not args.mobile:
            ap.error("sms-verify 需要 <验证码> 和 --mobile <手机号>")
        args.code = args.arg[0]
        cmd_sms_verify(args)
    elif args.cmd == "refresh":
        cmd_refresh(args)
    elif args.cmd == "claim":
        cmd_claim(args)
    elif args.cmd == "browse":
        cmd_browse(args)
    elif args.cmd == "harvest":
        cmd_harvest(args)
    elif args.cmd == "boost":
        cmd_boost(args)
    elif args.cmd == "water-gain":
        cmd_water_gain(args)
    elif args.cmd == "water":
        cmd_water(args)
    elif args.cmd == "run":
        cmd_run(args)
    elif args.cmd == "app-water":
        cmd_app_water(args)
    elif args.cmd == "tree-check":
        cmd_tree_check(args)
    elif args.cmd == "status":
        cmd_status(args)
    elif args.cmd == "orders":
        cmd_orders(args)
    elif args.cmd == "shipping":
        args.order_sn = args.arg
        cmd_shipping(args)
    elif args.cmd == "call":
        if len(args.arg) < 1:
            ap.error("call 需要 <url> [json_body]")
        args.url = args.arg[0]
        args.body = args.arg[1] if len(args.arg) > 1 else None
        cmd_call(args)


if __name__ == "__main__":
    main()
