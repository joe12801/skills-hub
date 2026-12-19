#!/usr/bin/env python3
"""
SeedHub cf_clearance 刷新器 —— 服务器出口 IP 被 Cloudflare 挑战（403 / cf-mitigated: challenge）时用。

做法：Playwright 有头 Chromium（DISPLAY 指向 Xvfb，如 :99）打开 seedhub.cc，
自动通过 Cloudflare 的 JS 挑战，把 cf_clearance 存到 ~/.seedhub_cookies.json；
之后 seedhub_links.py 自动带上它走纯 HTTP（快）。

用法：
  DISPLAY=:99 python3 seedhub_cookie.py            # 刷新 cookie（默认有头）
  python3 seedhub_cookie.py --status               # 看当前 cookie 是否有效
  python3 seedhub_cookie.py --json

依赖：pip install playwright && python -m playwright install chromium
服务器无显示器：用已存在的 Xvfb（如 :99）；没有就 `Xvfb :99 -screen 0 1600x900x24 -ac &`
"""
import argparse
import json
import os
import sys
import time

BASE = os.environ.get("SEEDHUB_BASE", "https://www.seedhub.cc").rstrip("/")
COOKIE_FILE = os.environ.get("SEEDHUB_COOKIE_FILE", os.path.expanduser("~/.seedhub_cookies.json"))

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def _detect_display():
    """优先用 DISPLAY 环境变量；否则自动探测本机 Xvfb（:99/:1/:0）。"""
    d = os.environ.get("DISPLAY")
    if d:
        return d
    for n in (99, 1, 0):
        if os.path.exists("/tmp/.X11-unix/X%d" % n):
            return ":%d" % n
    return None


def refresh(headless=False, timeout=60, display=None):
    """有头 Chromium 过挑战，写 cookie 文件，返回 dict。"""
    from playwright.sync_api import sync_playwright

    d = display or _detect_display()
    if d:
        os.environ["DISPLAY"] = d
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=headless,
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox",
                  "--disable-dev-shm-usage", "--start-maximized"],
            ignore_default_args=["--enable-automation"],
        )
        ctx = browser.new_context(locale="zh-CN", timezone_id="Asia/Shanghai",
                                  viewport={"width": 1440, "height": 900})
        page = ctx.new_page()
        page.goto(BASE + "/", wait_until="domcontentloaded", timeout=60000)
        deadline = time.time() + timeout
        title = ""
        while time.time() < deadline:
            time.sleep(2)
            try:
                title = page.title()
            except Exception:
                title = ""
            if "SeedHub" in title:
                break
        cks = ctx.cookies()
        ua = page.evaluate("navigator.userAgent")
        browser.close()

    cf = [c for c in cks if c["name"] == "cf_clearance"]
    if not cf or "SeedHub" not in (title or ""):
        raise RuntimeError("没能通过 Cloudflare 挑战（title=%r）" % title)
    data = {
        "saved_at": int(time.time()),
        "expires": cf[0].get("expires"),
        "ua": ua,
        "cookies": {c["name"]: c["value"] for c in cks if "seedhub" in c["domain"]},
    }
    with open(COOKIE_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    try:
        os.chmod(COOKIE_FILE, 0o600)
    except Exception:
        pass
    return data


def status():
    """用现有 cookie 走一次 curl_cffi 首页，看是否还有效。"""
    try:
        with open(COOKIE_FILE, encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        return {"ok": False, "reason": "no cookie file"}
    try:
        from curl_cffi import requests as creq
    except ImportError:
        return {"ok": False, "reason": "curl_cffi not installed"}
    s = creq.Session(impersonate="chrome")
    s.headers.update({
        "User-Agent": d.get("ua") or "",
        "Cookie": "; ".join("%s=%s" % (k, v) for k, v in (d.get("cookies") or {}).items()),
    })
    try:
        r = s.get(BASE + "/", timeout=25)
        return {"ok": r.status_code == 200, "http": r.status_code,
                "expires": d.get("expires"), "saved_at": d.get("saved_at"),
                "age_s": int(time.time()) - int(d.get("saved_at") or 0)}
    except Exception as e:
        return {"ok": False, "reason": str(e)[:120]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--status", action="store_true", help="只检查现有 cookie 是否有效")
    ap.add_argument("--headless", action="store_true", help="用 headless（一般过不了 CF，仅调试）")
    ap.add_argument("--display", default=None, help="X display，如 :99（默认读环境变量 DISPLAY）")
    ap.add_argument("--timeout", type=int, default=60)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    if a.status:
        st = status()
        print(json.dumps(st, ensure_ascii=False, indent=1) if a.json else
              ("有效  " if st.get("ok") else "无效  ") + json.dumps(st, ensure_ascii=False))
        return 0 if st.get("ok") else 3

    try:
        d = refresh(headless=a.headless, timeout=a.timeout, display=a.display)
    except Exception as e:
        print("刷新失败：%s" % e, file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps({k: v for k, v in d.items() if k != "cookies"}, ensure_ascii=False))
    else:
        exp = d.get("expires")
        left = (exp - time.time()) if isinstance(exp, (int, float)) and exp > 0 else None
        print("已写入 %s" % COOKIE_FILE)
        print("  UA: %s" % d.get("ua"))
        print("  cf_clearance: %d 字节, 过期: %s" % (
            len(d["cookies"].get("cf_clearance", "")),
            (time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(exp)) + "（约 %d 分钟后）" % (left // 60)) if left else "未知/会话级"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
