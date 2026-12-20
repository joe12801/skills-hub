# -*- coding: utf-8 -*-
"""
pdd_all.py —— 多账号批量提取 + 合并报告

用法：
  python pdd_all.py                  # 依次跑所有账号（default + 已登记账号），输出合并报告
  python pdd_all.py --accounts a,b   # 只跑指定账号（逗号分隔）
  python pdd_all.py --parallel       # 并发跑（默认顺序执行，避免同时请求触发风控）
  python pdd_all.py --timeout 90     # 单账号超时秒数（默认 90）

原理：每个账号一个子进程调用 `pdd_fast.py --account <name>`（环境完全隔离：各账号独立
数据目录 / Cookie 缓存 / CDP 端口）。Cookie 缓存失效时 pdd_fast 会尝试经该账号的 CDP
重导（要求对应 Chrome 实例在线）；要交互式重新登录某个账号，请先跑：
  python pdd_check.py --account <name>

合并输出（写在 ROOT，默认 ~/.pdd-logistics）：
  all_accounts.md    合并表格：账号 | uid | 物品 | 店铺 | 快递 | 单号 | 取件码 | 取件点
  all_accounts.json  各账号完整结果
"""
import argparse
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pdd_accounts

HERE = Path(__file__).resolve().parent


def run_account(name, timeout=90):
    """子进程跑单账号 pdd_fast，返回 {account, ok, rc, elapsed, log, data}"""
    cfg = pdd_accounts.resolve(name)
    data_dir = Path(cfg["data_dir"])
    res_file = data_dir / "pdd_fast.json"

    env = os.environ.copy()
    env["PDD_ACCOUNT"] = cfg["account"]
    for k in ("PDD_DATA_DIR", "PDD_CDP_PORT", "PDD_CDP_URL"):
        env.pop(k, None)  # 让子进程按账号自己解析目录与端口

    started = time.time()
    try:
        p = subprocess.run([sys.executable, str(HERE / "pdd_fast.py")], env=env,
                           capture_output=True, text=True, timeout=timeout)
        out, rc = ((p.stdout or "") + (p.stderr or "")).strip(), p.returncode
    except subprocess.TimeoutExpired:
        out, rc = f"TIMEOUT after {timeout}s", -1
    elapsed = round(time.time() - started, 2)

    data = None
    if rc == 0 and res_file.exists() and res_file.stat().st_mtime >= started - 1:
        try:
            data = json.loads(res_file.read_text(encoding="utf-8"))
        except Exception:
            data = None

    reason = ""
    if data is None:
        st = pdd_accounts.account_status(data_dir)
        if not st["hasToken"]:
            reason = "未登录（没有 Cookie）"
        else:
            reason = "提取失败（登录可能过期，跑 pdd_check.py --account %s 看看）" % cfg["account"]

    return {"account": cfg["account"], "ok": data is not None, "rc": rc, "elapsed": elapsed,
            "log": out.splitlines()[-8:], "reason": reason, "data": data}


def write_summary(results, root):
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    ok_n = sum(1 for x in results if x["ok"])

    L = ["# 拼多多多账号物流汇总", ""]
    L.append(f"- 汇总时间：{now}｜账号数：{len(results)}｜成功：{ok_n}")
    L.append("")
    L.append("| 账号 | uid | 物品 | 店铺 | 快递 | 单号 | 取件码 | 取件点 |")
    L.append("|---|---|---|---|---|---|---|---|")
    for x in results:
        if not x["ok"]:
            continue
        d = x["data"]
        uid = d.get("uid")
        ex = d.get("express") or []
        if not ex:
            L.append(f"| {x['account']} | {uid} | （无带快递单号的订单） | - | - | - | - | - |")
        for e in ex:
            L.append(
                f"| {x['account']} | {uid} | {e.get('shortName') or e.get('goodsName') or ''} | {e.get('mall')} | "
                f"{e.get('shippingName')} | {e['trackingNumber']} | **{e.get('pickupCode') or '-'}** | "
                f"{e.get('cabinetCompany') or ''} {e.get('cabinetAddress') or ''} |"
            )
    L.append("")

    for x in results:
        if x["ok"]:
            continue
        acct = x["account"]
        how = "python pdd_check.py" if acct == "default" else f"python pdd_check.py --account {acct}"
        L.append(f"- 未成功账号 `{acct}`：{x.get('reason') or '未知原因'}"
                 + (f"（先跑 `{how}` 登录）" if "未登录" in (x.get("reason") or "") else ""))
    (root / "all_accounts.md").write_text("\n".join(L) + "\n", encoding="utf-8", newline="\n")

    j = {"generatedAt": now, "accounts": {}}
    for x in results:
        j["accounts"][x["account"]] = x["data"] if x["ok"] else {"error": x.get("reason") or f"rc={x['rc']}"}
    (root / "all_accounts.json").write_text(json.dumps(j, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    return now


def main():
    ap = argparse.ArgumentParser(description="拼多多多账号批量提取 + 合并报告")
    ap.add_argument("--accounts", default="", help="只跑指定账号，逗号分隔（默认全部已登记账号）")
    ap.add_argument("--parallel", action="store_true", help="并发跑（默认顺序执行）")
    ap.add_argument("--timeout", type=int, default=90, help="单账号超时秒数（默认 90）")
    args = ap.parse_args()

    if args.accounts.strip():
        names = [pdd_accounts.norm_account(x) for x in args.accounts.split(",") if x.strip()]
    else:
        names = [r["account"] for r in pdd_accounts.list_accounts()]

    root = pdd_accounts.root_dir()
    root.mkdir(parents=True, exist_ok=True)
    print(f"[pdd_all] 账号 {len(names)} 个：{', '.join(names)}", flush=True)
    t0 = time.time()

    if args.parallel and len(names) > 1:
        with ThreadPoolExecutor(max_workers=min(4, len(names))) as ex:
            results = list(ex.map(lambda n: run_account(n, args.timeout), names))
    else:
        results = []
        for n in names:
            r = run_account(n, args.timeout)
            results.append(r)
            print(f"[pdd_all] {n}: {'OK' if r['ok'] else 'FAIL'} ({r['elapsed']}s)", flush=True)

    now = write_summary(results, root)
    print(f"[pdd_all] 完成于 {now}，用时 {time.time() - t0:.2f}s -> {root / 'all_accounts.md'} / all_accounts.json", flush=True)

    for x in results:
        if not x["ok"]:
            print(f"  [FAIL] {x['account']}: {x.get('reason') or ('rc=' + str(x['rc']))}")
            for line in x["log"][-3:]:
                print(f"         {line}")
            continue
        d = x["data"]
        print(f"  [OK] {x['account']} uid={d.get('uid')} orders={len(d.get('orders') or [])} express={len(d.get('express') or [])}")
        for e in d.get("express") or []:
            print(f"       >>> {e.get('shortName') or e.get('goodsName')} | {e.get('mall')} | {e.get('shippingName')} | "
                  f"{e['trackingNumber']} | 取件码: {e.get('pickupCode')} | {e.get('cabinetCompany') or ''} {e.get('cabinetAddress') or ''}")
    return 0 if any(x["ok"] for x in results) else 1


if __name__ == "__main__":
    sys.exit(main())
