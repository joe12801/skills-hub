# -*- coding: utf-8 -*-
"""
pdd_fast.py —— 拼多多订单物流快速提取（Cookie + 纯 HTTP，requests）

流程：
  1) 从已登录 Chrome（默认 CDP 9444）导出 Cookie 缓存到 <数据目录>/cookies_export.json
  2) requests GET orders.html -> 解析 window.rawData（服务端渲染，直接可取）
  3) 对每个有 trackingNumber 的订单，GET goods_express.html -> 解析 rawData 里的取件码/轨迹

数据目录：环境变量 PDD_DATA_DIR，默认 ~/.pdd-logistics
多账号：环境变量 PDD_ACCOUNT=<name>（或命令行 --account <name>），
        数据目录自动变为 ~/.pdd-logistics/accounts/<name>/、CDP 端口自动派生（见 pdd_accounts.py）
CDP 地址：环境变量 PDD_CDP_PORT（默认 9444）或 PDD_CDP_URL
输出：<数据目录>/pdd_fast.json、<数据目录>/pdd_fast.md

Cookie 失效时：会自动重新从 Chrome 导出；若 Chrome 不在，提示先启动（见 start_cdp_chrome.bat）。
完整的「体检 + 自愈 + 等登录」请用入口 pdd_check.py；多账号批量用 pdd_all.py。
"""
import asyncio, json, os, re, sys, time
from pathlib import Path
from urllib.parse import quote
import requests

import pdd_accounts

pdd_accounts.prescan_argv()          # 先认领 --account <name>，再算路径/端口
CFG = pdd_accounts.resolve()
ACCOUNT = CFG["account"]
OUT = CFG["data_dir"]
OUT.mkdir(parents=True, exist_ok=True)
COOKIE_FILE = OUT / "cookies_export.json"
CDP_URL = (os.environ.get("PDD_CDP_URL") or "").strip() or CFG["cdp_url"]
UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1"


def log(*a):
    print(f"[{time.strftime('%H:%M:%S')}]", *a, flush=True)


def extract_rawData(html: str):
    """从服务端渲染 HTML 中截出 window.rawData = {...} 并解析"""
    m = re.search(r"window\.rawData\s*=\s*", html)
    if not m:
        return None
    j = m.end()
    depth = 0; instr = False; esc = False
    for k in range(j, len(html)):
        ch = html[k]
        if instr:
            if esc: esc = False
            elif ch == "\\": esc = True
            elif ch == '"': instr = False
        else:
            if ch == '"': instr = True
            elif ch == "{": depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(html[j:k + 1])
                    except Exception:
                        return None
    return None


async def _dump_cookies():
    """经 CDP 从正在运行的 Chrome 导出拼多多域 Cookie"""
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.connect_over_cdp(CDP_URL)
        try:
            try:
                res = await (await b.new_browser_cdp_session()).send("Storage.getCookies")
            except Exception:
                page = b.contexts[0].pages[0]
                res = await (await b.contexts[0].new_cdp_session(page)).send("Network.getAllCookies")
        finally:
            await b.close()
        return [c for c in res.get("cookies", [])
                if any(k in c.get("domain", "") for k in ("yangkeduo", "pinduoduo"))]


def load_cookies(force_refresh=False):
    if COOKIE_FILE.exists() and not force_refresh:
        return json.loads(COOKIE_FILE.read_text(encoding="utf-8"))
    cookies = asyncio.run(_dump_cookies())
    COOKIE_FILE.write_text(json.dumps(cookies, ensure_ascii=False, indent=1), encoding="utf-8")
    return cookies


def make_session(cookies):
    s = requests.Session()
    s.headers.update({
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9",
    })
    for c in cookies:
        s.cookies.set(c["name"], c["value"], domain=c.get("domain", ".yangkeduo.com").lstrip("."), path=c.get("path", "/"))
    return s


def cleanup(s):
    """清理会话里已失效的 cookie 并回存 Cookie 缓存"""
    fresh = [{"name": c.name, "value": c.value, "domain": "." + c.domain.lstrip("."), "path": c.path or "/"}
             for c in s.cookies]
    COOKIE_FILE.write_text(json.dumps(fresh, ensure_ascii=False, indent=1), encoding="utf-8")


def get(s, url):
    t0 = time.time()
    r = s.get(url, timeout=20)
    return r, (time.time() - t0) * 1000


_LEAD_RE = re.compile(
    r"^(?:【[^】]{0,12}】\s*|\[[^\]]{0,12}\]\s*|"
    r"(?:适用|适配|专用|全新|正品|包邮|现货|官方|新款|原装|二手|闲置|特价|清仓|爆款|进口|国产|促销|热卖|旗舰|同款)+\s*)+"
)


def short_name(name, n=8):
    """物品简称：去掉开头营销词/括号后取前面几个字（含英文时按空格取整词），方便一眼认出是什么东西"""
    s = re.sub(r"\s+", " ", (name or "")).strip()
    orig = s
    for _ in range(3):
        t = _LEAD_RE.sub("", s).strip()
        if not t or t == s:
            break
        s = t
    s = s or orig
    if len(s) <= n:
        return s
    if " " in s:
        acc = ""
        for tok in s.split(" "):
            if len(acc) >= n:
                break
            acc = f"{acc} {tok}".strip()
        if len(acc) <= max(n + 10, 16):
            return acc
    return s[:n] + "…"


def parse_orders(raw):
    """ordersStore.orders -> 记录列表（多多买菜聚合单保留为一条 type=多多买菜）"""
    store = raw.get("ordersStore", {})
    out = []
    for o in store.get("orders", []):
        if o.get("orders"):  # 多多买菜聚合单：保留记录，不抓物流
            names = "、".join((g.get("goodsName") or "")[:14] for so in o["orders"] for g in (so.get("orderGoods") or []))
            out.append({
                "orderSn": o.get("orderSn"), "mall": (o.get("mall") or {}).get("mallName"),
                "goodsName": names, "shortName": short_name(names),
                "amount": (o.get("displayAmount") or 0) / 100,
                "statusPrompt": o.get("orderStatusPrompt"), "type": "多多买菜",
                "trackingNumber": None, "orderLinkUrl": o.get("orderLinkUrl"),
                "subOrders": [so.get("orderSn") for so in o["orders"]],
            })
            continue
        g = (o.get("orderGoods") or [{}])[0]
        out.append({
            "orderSn": o.get("orderSn"),
            "mall": (o.get("mall") or {}).get("mallName"),
            "goodsName": g.get("goodsName"),
            "shortName": short_name(g.get("goodsName")),
            "spec": g.get("spec"),
            "qty": g.get("goodsNumber"),
            "amount": (o.get("orderAmountCent") or 0) / 100 if o.get("orderAmountCent") else o.get("orderAmount"),
            "statusPrompt": o.get("orderStatusPrompt"),
            "status": o.get("status"),
            "trackingNumber": o.get("trackingNumber") or None,
            "shippingId": o.get("shippingId"),
            "goodsId": g.get("goodsId"),
            "thumbUrl": g.get("thumbUrl"),
            "orderTime": o.get("orderTime"),
            "orderLinkUrl": o.get("orderLinkUrl"),
        })
    return out


def express_url(rec):
    return ("https://mobile.yangkeduo.com/goods_express.html?"
            f"tracking_number={rec['trackingNumber']}&shipping_id={rec.get('shippingId') or 1}"
            f"&order_sn={rec['orderSn']}&goods_id={rec.get('goodsId') or ''}&needs_login=1"
            f"&thumb_url={quote(rec.get('thumbUrl') or '', safe='')}")


def parse_express(html):
    raw = extract_rawData(html)
    if not raw:
        return None
    st = raw.get("store", {})
    tr = st.get("traceData") or {}
    sh = tr.get("shipping") or {}
    cab = st.get("cabinetData") or {}
    traces = []
    for t in (sh.get("traces") or []):
        traces.append({
            "status": t.get("status") or "",
            "time": t.get("displayTime") or t.get("time") or "",
            "desc": (t.get("info") or ""),
            "pc": t.get("pc") or None,
            "postman": t.get("postmanName") or None,
            "postmanTel": t.get("postmanContact") or None,
        })
    return {
        "shippingName": sh.get("shippingName"),
        "trackingNumber": sh.get("trackingNumber"),
        "shippingStatus": sh.get("shippingStatus"),
        "pickupCode": cab.get("code") or sh.get("pickCode") or None,
        "pickupCodeTip": (cab.get("pickupCodeTip") or "").strip() or None,
        "cabinetCompany": cab.get("companyName"),
        "cabinetAddress": cab.get("address"),
        "postman": sh.get("postmanInfo") or (traces[0].get("postman") if traces else None),
        "postmanTel": sh.get("postmanContact") or (traces[0].get("postmanTel") if traces else None),
        "address": sh.get("address"),
        "traces": traces,
        "isRisk": "活动太火爆" in html,
    }


def main():
    t_start = time.time()
    log(f"account={ACCOUNT} data={OUT} cdp={CDP_URL}")
    cookies = load_cookies()
    s = make_session(cookies)
    log(f"cookies loaded: {len(cookies)}")

    r, ms = get(s, "https://mobile.yangkeduo.com/orders.html")
    raw = extract_rawData(r.text)
    if not raw or "login" in r.url:
        log("cookie 可能失效，重新从 Chrome 导出并重试…")
        cookies = load_cookies(force_refresh=True)
        s = make_session(cookies)
        r, ms = get(s, "https://mobile.yangkeduo.com/orders.html")
        raw = extract_rawData(r.text)
    if not raw:
        log("FAILED to read orders rawData; url=", r.url[:100])
        sys.exit(2)

    orders = parse_orders(raw)
    log(f"orders.html {r.status_code} {len(r.text)//1024}KB in {ms:.0f}ms | orders={len(orders)}")

    express = []
    for o in orders:
        if not o["trackingNumber"]:
            continue
        r2, ms2 = get(s, express_url(o))
        ex = parse_express(r2.text) or {}
        rec = {**o, **{k: v for k, v in ex.items() if k != "trackingNumber"}}
        rec["trackingNumber"] = o["trackingNumber"]
        rec["fetchMs"] = round(ms2)
        express.append(rec)
        log(f"  express {o['orderSn']} {r2.status_code} {len(r2.text)//1024}KB {ms2:.0f}ms | {ex.get('shippingName')} | code={ex.get('pickupCode')} | risk={ex.get('isRisk')}")

    others = [o for o in orders if not o["trackingNumber"]]

    # 多多买菜：尝试纯 HTTP 拉详情（一般被服务端拦截，仅作记录）
    for o in others:
        if o.get("orderLinkUrl") and "ywgnpxpt" in (o.get("orderLinkUrl") or ""):
            u = "https://mobile.yangkeduo.com/" + o["orderLinkUrl"]
            r3, ms3 = get(s, u)
            o["detailHttpStatus"] = r3.status_code
            o["detailBlocked"] = "活动太火爆" in r3.text
            o["detailFetchMs"] = round(ms3)
            codes = re.findall(r'"(?:pickupCode|pickCode|pickup_code|extractCode|takeCode|cabinetCode)"\s*:\s*"([^"]{3,12})"', r3.text)
            extra = re.findall(r'[提提取]货码[^0-9A-Za-z]{0,6}([0-9A-Za-z]{4,10})', r3.text)
            o["detailCodeHints"] = list(dict.fromkeys(codes + extra))[:5]
            log(f"  duoduo {o['orderSn']} http={r3.status_code} {len(r3.text)//1024}KB {ms3:.0f}ms blocked={o['detailBlocked']} hints={o['detailCodeHints']}")

    total = time.time() - t_start
    result = {
        "fetchedAt": time.strftime("%Y-%m-%d %H:%M:%S"),
        "account": ACCOUNT,
        "uid": raw.get("ordersStore", {}).get("uid"),
        "elapsedSec": round(total, 2),
        "orders": orders, "express": express, "others": others,
    }
    (OUT / "pdd_fast.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    cleanup(s)
    write_md(result)
    log(f"DONE in {total:.2f}s -> {OUT / 'pdd_fast.json'} / {OUT / 'pdd_fast.md'}")
    for e in express:
        print("  >>>", e.get("shortName") or short_name(e.get("goodsName")), "|", e.get("mall"), "|", e.get("shippingName"), "|", e["trackingNumber"],
              "| 取件码:", e.get("pickupCode"), "|", e.get("cabinetCompany"), e.get("cabinetAddress"))
    return result


def write_md(r):
    L = ["# 拼多多订单物流（快速版 · Cookie + HTTP）", ""]
    L.append(f"- 账号：**{r.get('account') or ACCOUNT}**｜提取时间：{r['fetchedAt']}（uid {r.get('uid')}）｜总耗时 **{r['elapsedSec']}s**")
    L.append("")
    L.append("| 物品 | 店铺 | 实付 | 快递 | 单号 | 取件码 | 取件点 |")
    L.append("|---|---|---|---|---|---|---|")
    for e in r["express"]:
        L.append(f"| {e.get('shortName') or short_name(e.get('goodsName'))} | {e.get('mall')} | ￥{e.get('amount')} | {e.get('shippingName')} | {e['trackingNumber']} | **{e.get('pickupCode') or '-'}** | {e.get('cabinetCompany') or ''} {e.get('cabinetAddress') or ''} |")
    L.append("")
    for e in r["express"]:
        L.append(f"## {e.get('shortName') or short_name(e.get('goodsName'))}（{e.get('mall')}）")
        L.append(f"- 商品：{e.get('goodsName') or '-'}")
        L.append(f"- 订单 `{e['orderSn']}`｜{e.get('spec') or '-'} ×{e.get('qty')}｜￥{e.get('amount')}")
        L.append(f"- 快递：{e.get('shippingName')} `{e['trackingNumber']}`｜取件码 **{e.get('pickupCode') or '未显示'}**")
        L.append(f"- 取件点：{e.get('cabinetCompany') or '-'} {e.get('cabinetAddress') or ''}")
        L.append(f"- 派件员：{e.get('postman') or '-'} {e.get('postmanTel') or ''}")
        L.append("- 轨迹：")
        for t in e.get("traces", []):
            L.append(f"  - [{t['status']}] {t['time']} — {t['desc'][:160]}")
        L.append("")
    L.append("## 无快递单号订单")
    for o in r["others"]:
        L.append(f"- `{o['orderSn']}`｜{o.get('mall')}｜{o.get('shortName') or short_name(o.get('goodsName'))}｜￥{o.get('amount')}｜{o.get('statusPrompt')}"
                 + (f"｜详情被拦={o.get('detailBlocked')}｜线索={o.get('detailCodeHints')}" if "detailBlocked" in o else ""))
    (OUT / "pdd_fast.md").write_text("\n".join(L), encoding="utf-8")


if __name__ == "__main__":
    main()
