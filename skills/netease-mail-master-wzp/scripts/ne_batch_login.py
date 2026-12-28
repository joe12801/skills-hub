#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ne_batch_login.py — 网易邮箱大师 WZP 多账号批量登录

复用 ne_wzp_client.py 的协议实现（wzpa:loginone，appId=3 / serviceId=4），
逐个账号登录并把 sid/cookie/host/token 等落盘到 $NE_WZP_HOME/sessions/ne_session_<account>.json
（默认 ~/.ne_wzp/sessions）。

账号文件格式（每行一个账号，支持 # 注释与空行）：
    account password
    account----password
    account,password
    account<TAB>password

设备指纹：同一台设备的所有账号共用一套（device_id/masterfp/masterdi/sdid）。
新账号若已有会话带 masterfp/masterdi 会自动复用那套设备字段；没有也能登录
（loginone 不强制要求 masterfp/masterdi/sdid，device_id 会自动生成 uuid4 并落盘）。

用法：
    python ne_batch_login.py -f accounts.txt --delay 5 --jitter 3
    python ne_batch_login.py --accounts a@126.com,b@126.com --password '***'
    python ne_batch_login.py -f accounts.txt --dry-run
"""

import argparse
import datetime
import json
import os
import random
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import ne_wzp_client as c

# 设备级字段：所有账号共用同一套（可选的设备指纹，来自已有 session；没有也能登录）
DEVICE_KEYS = ("device_id", "masterfp", "masterdi", "sdid", "channel", "app_ver", "app_ver_int", "os_version")
OUT_DIR = os.path.join(c.WZP_HOME, "out")


# ----------------------------------------------------------------------------
# 账号解析
# ----------------------------------------------------------------------------
def parse_line(line):
    """解析一行 'account <sep> password'，返回 (account, password|None)。"""
    line = line.strip()
    if not line or line.startswith("#") or line.startswith("//"):
        return None
    if "----" in line:
        parts = line.split("----", 1)
    elif "\t" in line:
        parts = line.split("\t", 1)
    elif "," in line:
        parts = line.split(",", 1)
    elif "|" in line:
        parts = line.split("|", 1)
    else:
        parts = re.split(r"\s+", line, maxsplit=1)
    acc = parts[0].strip()
    pwd = parts[1].strip() if len(parts) > 1 else None
    return (acc, pwd) if acc else None


def load_accounts_file(path):
    out = []
    with open(path, "r", encoding="utf-8-sig") as f:
        for lineno, raw in enumerate(f, 1):
            item = parse_line(raw)
            if item:
                out.append(item)
    return out


def collect_accounts(args):
    items = []
    path = args.file
    if not path and not args.accounts and not args.account:
        path = os.path.join(c.WZP_HOME, "accounts.txt")  # 默认账号文件
    if path:
        if not os.path.exists(path):
            raise SystemExit("账号文件不存在: %s" % path)
        items += load_accounts_file(path)
    for acc in (args.accounts or []):
        for a in acc.split(","):
            a = a.strip()
            if a:
                items.append((a, args.password))
    for acc in (args.account or []):
        items.append((acc.strip(), args.password))
    # 去重（保留首次出现），补默认密码
    seen, out = set(), []
    for acc, pwd in items:
        if acc in seen:
            continue
        seen.add(acc)
        out.append((acc, pwd if pwd else args.password))
    return out


# ----------------------------------------------------------------------------
# 设备指纹模板
# ----------------------------------------------------------------------------
def load_template_device(template_account):
    """从已有 session 里取设备级字段作为模板（同设备共用）。"""
    cands = []
    if template_account:
        cands.append(template_account)
    # 其余已有 session 兜底
    if os.path.isdir(c.SESS_DIR):
        for fn in sorted(os.listdir(c.SESS_DIR)):
            if fn.startswith("ne_session_") and fn.endswith(".json"):
                cands.append(fn[len("ne_session_"):-len(".json")])
    for acc in cands:
        p = c.session_path(acc)
        if not os.path.exists(p):
            continue
        try:
            raw = json.load(open(p, "r", encoding="utf-8"))
        except Exception:
            continue
        dev = {k: raw[k] for k in DEVICE_KEYS if raw.get(k) not in (None, "")}
        if dev.get("masterfp") and dev.get("masterdi"):
            return dev, acc
    return {}, None


# ----------------------------------------------------------------------------
# 错误分类
# ----------------------------------------------------------------------------
def classify_error(msg):
    low = (msg or "").lower()
    if any(k in low for k in ("risk", "verify", "captcha", "二次验证", "验证码", "need2fa", "need_auth")):
        return "risk"
    if any(k in low for k in ("password", "密码", "pwd", "no such user", "user not exist", "not exist")):
        return "auth"
    if any(k in low for k in ("timed out", "timeout", "connection", "reset", "refused", "locate",
                              "handshake", "socket", "network", "eof", "broken pipe")):
        return "net"
    return "other"


# ----------------------------------------------------------------------------
# 登录单个账号
# ----------------------------------------------------------------------------
def fetch_stats(sess, want_unread=False):
    cli = c.WzpMailClient(sess)
    try:
        ids = cli.list_messages(fid=1, limit=2000)
        st = {"inbox": len(ids)}
        if want_unread and ids:
            unread = 0
            for i in range(0, len(ids), 40):
                chunk = ids[i:i + 40]
                try:
                    infos = cli.get_message_infos(chunk)
                except Exception:
                    cli.close()
                    time.sleep(1)
                    cli = c.WzpMailClient(sess)
                    infos = cli.get_message_infos(chunk)
                unread += sum(1 for it in infos if not (it.get("flags") or {}).get("read"))
            st["unread"] = unread
        return st
    finally:
        cli.close()


def login_one(account, password, tmpl_dev, args):
    """返回结果 dict：ok / kind / error / sid / host / uid / inbox / unread / elapsed。"""
    res = {"account": account, "ok": False, "kind": None, "error": None,
           "sid": None, "host": None, "uid": None, "inbox": None, "unread": None, "elapsed": 0.0}
    t0 = time.time()
    last_err = None
    for attempt in range(args.retries + 1):
        sess, path = c.load_session(account)
        # 新账号补齐设备字段（同设备共用一套指纹）
        for k, v in tmpl_dev.items():
            if not getattr(sess, k, None):
                setattr(sess, k, v)
        sess.account = account
        try:
            sess, j = c.wzp_login(sess, password, verbose=args.verbose)
            c.save_session(sess, path)
            res.update(ok=True, sid=sess.sid, host=sess.host, uid=sess.uid)
            if args.stats:
                try:
                    st = fetch_stats(sess, want_unread=args.unread)
                    res.update(st)
                except Exception as e:
                    res["stats_error"] = "%s: %s" % (type(e).__name__, e)
            break
        except Exception as e:
            last_err = e
            msg = "%s: %s" % (type(e).__name__, e)
            kind = classify_error(msg)
            res.update(kind=kind, error=msg[:600])
            if kind == "net" and attempt < args.retries:
                if args.verbose:
                    print("      retry %d/%d after net error: %s" % (attempt + 1, args.retries, msg[:120]))
                time.sleep(args.retry_delay)
                continue
            break
    res["elapsed"] = round(time.time() - t0, 2)
    if not res["ok"] and last_err is not None and res["error"] is None:
        res["error"] = "%s: %s" % (type(last_err).__name__, last_err)
    return res


# ----------------------------------------------------------------------------
# 主流程
# ----------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description="网易邮箱大师 WZP 多账号批量登录")
    ap.add_argument("-f", "--file", default=None,
                    help="账号文件（默认 $NE_WZP_HOME/accounts.txt；若传了 --account/--accounts 则不再读默认文件）")
    ap.add_argument("--accounts", action="append", default=[], help="逗号分隔的账号列表")
    ap.add_argument("--account", action="append", default=[], help="单个账号，可重复")
    ap.add_argument("--password", default=None, help="默认密码（账号行里没写密码时使用）")
    ap.add_argument("--template", default=None, help="设备指纹模板账号（默认取任一含 masterfp/masterdi 的已有会话）")
    ap.add_argument("--delay", type=float, default=4.0, help="每个账号之间的基础间隔秒数（默认 4）")
    ap.add_argument("--jitter", type=float, default=2.0, help="额外随机抖动 0~N 秒（默认 2）")
    ap.add_argument("--retries", type=int, default=2, help="网络类错误重试次数（默认 2）")
    ap.add_argument("--retry-delay", type=float, default=5.0, help="重试前等待秒数（默认 5）")
    ap.add_argument("--stop-on-risk", dest="stop_on_risk", action="store_true", default=True,
                    help="遇到风控/需验证时停止（默认开启）")
    ap.add_argument("--no-stop-on-risk", dest="stop_on_risk", action="store_false")
    ap.add_argument("--stop-on-fail", action="store_true", default=False, help="任何失败都停止")
    ap.add_argument("--skip-existing", action="store_true", help="已有 sid 的 session 跳过登录")
    ap.add_argument("--stats", action="store_true", help="登录后统计收件箱邮件数")
    ap.add_argument("--unread", action="store_true", help="配合 --stats 统计未读数（较慢）")
    ap.add_argument("--dry-run", action="store_true", help="只列出将要登录的账号，不实际登录")
    ap.add_argument("--report", default=None, help="报告 JSON 输出路径（默认 $NE_WZP_HOME/out/batch_login_<时间>.json）")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    accounts = collect_accounts(args)
    if not accounts:
        ap.print_help()
        return 1
    missing_pwd = [a for a, p in accounts if not p]
    if missing_pwd:
        print("缺少密码的账号: %s（用 --password 提供默认密码）" % ", ".join(missing_pwd))
        return 1

    tmpl_dev, tmpl_from = load_template_device(args.template)
    if not tmpl_dev:
        print("提示: 没找到含 masterfp/masterdi 的已有会话，本次不附带设备指纹字段（loginone 不强制要求）")
    else:
        print("设备指纹模板: %s（device_id=%s, sdid=%s）" % (
            tmpl_from, tmpl_dev.get("device_id"), tmpl_dev.get("sdid")))
    print("待登录账号: %d 个" % len(accounts))
    if args.dry_run:
        for i, (acc, pwd) in enumerate(accounts, 1):
            sess, path = c.load_session(acc)
            print("  %2d. %-24s 密码=%s 已有session=%s sid=%s" % (
                i, acc, ("*" * len(pwd)) if pwd else "-", os.path.exists(path), bool(sess.sid)))
        return 0

    results = []
    stopped = None
    t_start = time.time()
    for i, (acc, pwd) in enumerate(accounts, 1):
        print("\n[%d/%d] %s" % (i, len(accounts), acc))
        if args.skip_existing:
            sess, path = c.load_session(acc)
            if sess.sid:
                print("       SKIP（已有 sid=%s）" % sess.sid)
                results.append({"account": acc, "ok": True, "kind": "skipped", "sid": sess.sid,
                                "host": sess.host, "uid": sess.uid})
                continue
        res = login_one(acc, pwd, tmpl_dev, args)
        results.append(res)
        if res["ok"]:
            line = "       OK   sid=%s host=%s uid=%s (%.2fs)" % (res["sid"], res["host"], res["uid"], res["elapsed"])
            if res.get("inbox") is not None:
                line += " inbox=%s" % res["inbox"]
            if res.get("unread") is not None:
                line += " unread=%s" % res["unread"]
            if res.get("stats_error"):
                line += " [stats错误: %s]" % res["stats_error"][:80]
            print(line)
        else:
            print("       FAIL kind=%s %s" % (res["kind"], (res["error"] or "")[:300]))
            if res["kind"] == "risk" and args.stop_on_risk:
                stopped = "risk"
                print("       >>> 命中风控/需验证，停止后续登录")
                break
            if args.stop_on_fail:
                stopped = "fail"
                print("       >>> 登录失败，停止后续登录")
                break
        # 账号间隔
        if i < len(accounts):
            wait = args.delay + (random.uniform(0, args.jitter) if args.jitter > 0 else 0)
            print("       ... 等待 %.1fs" % wait)
            time.sleep(wait)

    # 汇总
    ok = [r for r in results if r.get("ok")]
    bad = [r for r in results if not r.get("ok")]
    skipped = [r for r in results if r.get("kind") == "skipped"]
    not_tried = len(accounts) - len(results)
    print("\n===== 汇总 =====")
    print("成功: %d  失败: %d  跳过: %d  未执行: %d  用时: %.1fs" % (
        len(ok) - len(skipped), len(bad), len(skipped), not_tried, time.time() - t_start))
    for r in bad:
        print("  FAIL %-24s kind=%-6s %s" % (r["account"], r.get("kind"), (r.get("error") or "")[:160]))
    if stopped:
        print("（因 %s 提前停止）" % stopped)

    report_path = args.report or os.path.join(
        OUT_DIR, "batch_login_%s.json" % datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
    os.makedirs(os.path.dirname(report_path) or ".", exist_ok=True)
    json.dump({
        "started_at": datetime.datetime.fromtimestamp(t_start).strftime("%Y-%m-%d %H:%M:%S"),
        "finished_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "device_template": tmpl_from,
        "device": tmpl_dev,
        "delay": args.delay,
        "jitter": args.jitter,
        "stopped": stopped,
        "results": results,
    }, open(report_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("报告: %s" % report_path)

    if stopped == "risk":
        return 2
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
