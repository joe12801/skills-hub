# -*- coding: utf-8 -*-
"""迅雷云盘无头扫码登录（虚拟窗口，不弹桌面窗口）。

流程：
  1. Playwright 无头启动 Edge/Chrome（持久化 profile: ~/.xunlei_to_pan/xunlei_user_data）
  2. 打开 https://pan.xunlei.com/login/ ，登录表单在 i.xunlei.com 的 iframe 里，
     默认是「手机验证登录」，脚本自动点右上角图标切到「扫码登录」
  3. 截图二维码到 ~/.xunlei_to_pan/xunlei_login_qr.png（裁剪 300x300，可直接发用户扫）
  4. 轮询登录状态；二维码过期自动点「点击刷新」并更新截图
  5. 登录成功 -> 保存 storage_state 到 ~/.xunlei_to_pan/xunlei_storage.json
               -> 自动抽取 access_token/refresh_token 到 xunlei_credentials.json
               -> 打印 LOGGED_IN 退出

用法：
  python xunlei_login.py                       # 后台/前台跑都行，最长等 900 秒
  python xunlei_login.py --timeout 300 --qr-out /tmp/qr.png
  python xunlei_login.py --headed              # 调试：开有头窗口

退出码：0 = 登录成功；2 = 超时/失败
"""
import argparse
import json
import os
import sys
import time

from playwright.sync_api import sync_playwright

BASE_DIR = os.path.expanduser("~/.xunlei_to_pan")
USER_DATA = os.path.join(BASE_DIR, "xunlei_user_data")
STORAGE = os.path.join(BASE_DIR, "xunlei_storage.json")
QR_PATH = os.path.join(BASE_DIR, "xunlei_login_qr.png")
STATE_PATH = os.path.join(BASE_DIR, "xunlei_login_state.json")
FULL_PATH = os.path.join(BASE_DIR, "xunlei_login_full.png")

# 1280x800 视口下：右上角「二维码登录」切换图标 & 二维码裁剪框（实测坐标）
SWITCH_XY = (1127, 162)
QR_CLIP = {"x": 820, "y": 270, "width": 300, "height": 300}
QR_REFRESH_XY = (950, 417)   # 「二维码已失效，请点击刷新」图标中心（fallback）


def save_state(path, **kw):
    kw.setdefault("ts", time.strftime("%H:%M:%S"))
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(kw, f, ensure_ascii=False, indent=1)
    except Exception:
        pass


def login_frame(page):
    """登录表单所在的 iframe（i.xunlei.com 的 oauth 页）。"""
    for fr in page.frames:
        if "i.xunlei.com" in (fr.url or ""):
            return fr
    return None


def qr_visible(page):
    fr = login_frame(page)
    if fr is None:
        return False
    try:
        return "扫码登录" in (fr.locator("body").inner_text(timeout=1200) or "")
    except Exception:
        return False


def main():
    ap = argparse.ArgumentParser(description="迅雷云盘无头扫码登录")
    ap.add_argument("--timeout", type=int, default=900, help="最长等待秒数（默认 900）")
    ap.add_argument("--qr-out", default=QR_PATH)
    ap.add_argument("--state-out", default=STATE_PATH)
    ap.add_argument("--headed", action="store_true", help="有头模式（调试用）")
    ap.add_argument("--no-auto-refresh", action="store_true", help="二维码过期不自动点刷新")
    args = ap.parse_args()

    os.makedirs(BASE_DIR, exist_ok=True)
    os.makedirs(os.path.dirname(os.path.abspath(args.qr_out)) or ".", exist_ok=True)
    with sync_playwright() as p:
        ctx = None
        last_err = ""
        for kw in (dict(channel="msedge"), dict(channel="chrome"), dict()):
            try:
                ctx = p.chromium.launch_persistent_context(
                    USER_DATA, headless=not args.headed, viewport={"width": 1280, "height": 800},
                    args=["--disable-blink-features=AutomationControlled"],
                    ignore_default_args=["--enable-automation"], **kw)
                break
            except Exception as e:
                last_err = str(e)[:120]
        if ctx is None:
            print("NO_BROWSER: 未找到 Edge/Chrome 或 Playwright 自带 Chromium 启动失败: %s" % last_err, flush=True)
            return 2
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        api_auth = {}

        def on_req(req):
            try:
                if "api-pan.xunlei.com" in req.url:
                    h = req.headers
                    if h.get("authorization"):
                        api_auth["authorization"] = h["authorization"]
                        api_auth["url"] = req.url
            except Exception:
                pass

        page.on("request", on_req)
        try:
            page.goto("https://pan.xunlei.com/login/", wait_until="domcontentloaded", timeout=30000)
        except Exception as e:
            print("goto err:", str(e)[:160], flush=True)
        page.wait_for_timeout(4000)
        if not qr_visible(page):
            page.mouse.click(*SWITCH_XY)          # 右上角图标 -> 切到扫码登录
            page.wait_for_timeout(2500)
        ok = qr_visible(page)
        save_state(args.state_out, logged=False, stage="qr" if ok else "form", url=page.url)
        print("QR_VIEW" if ok else "NOT_QR", page.url, flush=True)
        try:
            page.screenshot(path=FULL_PATH)
            page.screenshot(path=args.qr_out, clip=QR_CLIP)
        except Exception as e:
            print("shot err", str(e)[:120], flush=True)

        logged = False
        t0 = time.time()
        i = 0
        while time.time() - t0 < args.timeout:
            time.sleep(2)
            i += 1
            u = page.url or ""
            body = ""
            try:
                body = page.locator("body").inner_text(timeout=1200)
            except Exception:
                pass
            looks_in = any(k in body for k in ("我的文件", "我的云盘", "全部文件", "新建", "传输"))
            if ("/login" not in u and "passport" not in u and "i.xunlei.com" not in u
                    and (looks_in or api_auth.get("authorization"))):
                logged = True
                break
            # 二维码过期 -> 自动点刷新
            fr = login_frame(page)
            ftxt = ""
            if fr is not None:
                try:
                    ftxt = fr.locator("body").inner_text(timeout=800) or ""
                except Exception:
                    pass
            if not args.no_auto_refresh and ("已失效" in ftxt or "点击刷新" in ftxt):
                clicked = False
                try:
                    fr.get_by_text("点击刷新").first.click(timeout=2500)
                    clicked = True
                except Exception:
                    pass
                if not clicked:
                    try:
                        page.mouse.click(*QR_REFRESH_XY)
                    except Exception:
                        pass
                time.sleep(2)
                try:
                    page.screenshot(path=args.qr_out, clip=QR_CLIP)
                except Exception:
                    pass
                save_state(args.state_out, logged=False, stage="refreshed", url=u, i=i)
                print("QR_REFRESHED", i, flush=True)
            elif i % 5 == 0:
                try:
                    page.screenshot(path=args.qr_out, clip=QR_CLIP)
                except Exception:
                    pass
                save_state(args.state_out, logged=False, stage="waiting", url=u, i=i)

        if logged:
            try:
                page.goto("https://pan.xunlei.com/", wait_until="domcontentloaded", timeout=20000)
                page.wait_for_timeout(5000)
            except Exception:
                pass
            try:
                page.screenshot(path=FULL_PATH)
            except Exception:
                pass
            try:
                ctx.storage_state(path=STORAGE)
            except Exception as e:
                print("storage err", str(e)[:120], flush=True)
            cred_ok = False
            try:
                sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
                from xunlei_api import load_credentials
                cred = load_credentials()
                cred_ok = bool(cred.get("refresh_token") or cred.get("access_token"))
            except Exception as e:
                print("credentials err", str(e)[:160], flush=True)
            save_state(args.state_out, logged=True, url=page.url, cred_ok=cred_ok,
                       auth=bool(api_auth.get("authorization")))
            print("LOGGED_IN cred_ok=%s auth=%s" % (cred_ok, bool(api_auth.get("authorization"))), flush=True)
        else:
            save_state(args.state_out, logged=False, stage="timeout", url=page.url)
            print("TIMEOUT", flush=True)
        time.sleep(2)
        try:
            ctx.close()
        except Exception:
            pass
    return 0 if logged else 2


if __name__ == "__main__":
    sys.exit(main())
