# -*- coding: utf-8 -*-
"""
pdd_check.py —— 拼多多登录态体检 + 自动修复 + 一键提取（Cookie + 纯 HTTP）

用法：
  python pdd_check.py                # 默认等价于 --refresh --wait 900：先重导 Cookie 体检 -> 需要时自动修复（重导/打开登录页等登录）-> 跑提取
  python pdd_check.py --check-only   # 只体检不提取：有效 exit 0；无效 exit 1
  python pdd_check.py --no-refresh   # 不先强制重导，直接用缓存 Cookie 体检
  python pdd_check.py --no-wait      # 需要重新登录时只提示、不等待
  python pdd_check.py --wait 900     # 等待重新登录的秒数（默认 900）
  python pdd_check.py --account b    # 指定账号（多账号：数据目录/端口自动按账号隔离，见 pdd_accounts.py）

自愈顺序：
  1) 用缓存 Cookie (<数据目录>/cookies_export.json) 纯 HTTP 请求订单页体检
  2) 无效 -> 若 Chrome(CDP 9444) 在跑：重导 Cookie 再体检
  3) 仍无效（登录过期）-> 在 Chrome 里打开手机登录页并等用户完成短信登录，检测到新 PDDAccessToken 后重导+体检
  4) 通过 -> 调用 pdd_fast.main() 提取
Chrome 不在时脚本不会自行在用户桌面弹窗，只给出提示（先启动 start_cdp_chrome.bat）。
数据目录：环境变量 PDD_DATA_DIR，默认 ~/.pdd-logistics；多账号用 --account / PDD_ACCOUNT
"""
import argparse, asyncio, json, os, sys, time
from pathlib import Path
import requests

import pdd_accounts

pdd_accounts.prescan_argv()   # 先认领 --account，再 import pdd_fast（它 import 时按账号算数据目录/端口）
import pdd_fast

OUT = pdd_fast.OUT
DIAG = OUT / "diag"
DIAG.mkdir(parents=True, exist_ok=True)

CDP_URL = pdd_fast.CDP_URL
ORDERS_URL = "https://mobile.yangkeduo.com/orders.html"
PERSONAL_URL = "https://mobile.yangkeduo.com/personal.html"
LOGIN_URL = "https://mobile.yangkeduo.com/login.html"
UA = pdd_fast.UA
WAIT_DEFAULT = 900


def log(*a):
    print(f"[{time.strftime('%H:%M:%S')}]", *a, flush=True)


def cdp_alive():
    try:
        r = requests.get(CDP_URL + "/json/version", timeout=2)
        return r.status_code == 200
    except Exception:
        return False


def check_cookies(cookies):
    """用这批 Cookie 纯 HTTP 体检订单页。返回 (ok, detail, ms)"""
    if not cookies:
        return False, "no cookies", 0
    s = pdd_fast.make_session(cookies)
    try:
        r, ms = pdd_fast.get(s, ORDERS_URL)
    except Exception as e:
        return False, f"http error: {str(e)[:80]}", 0
    raw = pdd_fast.extract_rawData(r.text)
    if not raw or "ordersStore" not in raw:
        return False, f"rawData missing (status={r.status_code}, url={r.url[:70]})", ms
    store = raw["ordersStore"]
    uid = store.get("uid")
    if not uid:
        return False, "uid empty (not logged in)", ms
    orders = store.get("orders", [])
    return True, f"uid={uid} orders={len(orders)}", ms


def dump_from_chrome():
    """从 Chrome 导出 Cookie 并写入缓存"""
    cookies = asyncio.run(pdd_fast._dump_cookies())
    if cookies:
        pdd_fast.COOKIE_FILE.write_text(json.dumps(cookies, ensure_ascii=False, indent=1), encoding="utf-8")
    return cookies


def _token_of(cookies):
    for c in cookies:
        if c.get("name") == "PDDAccessToken":
            return c.get("value")
    return None


# ---------- 在 Chrome 里等待用户重新登录 ----------

MOBILE_JS = """
Object.defineProperty(navigator,'webdriver',{get:()=>undefined});
Object.defineProperty(navigator,'platform',{get:()=>'iPhone'});
Object.defineProperty(navigator,'languages',{get:()=>['zh-CN','zh','en']});
"""


async def _emulate(page):
    cdp = await page.context.new_cdp_session(page)
    await cdp.send("Emulation.setDeviceMetricsOverride", {
        "width": 414, "height": 896, "deviceScaleFactor": 2, "mobile": True,
        "screenWidth": 414, "screenHeight": 896,
    })
    await cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 5})
    await cdp.send("Emulation.setUserAgentOverride", {"userAgent": UA, "platform": "iPhone", "acceptLanguage": "zh-CN,zh;q=0.9"})
    await cdp.send("Emulation.setLocaleOverride", {"locale": "zh-CN"})
    await cdp.send("Page.addScriptToEvaluateOnNewDocument", {"source": MOBILE_JS})


async def _deny_local_network(b):
    """预先拒绝 local-network-access 权限，尽量不让 Chrome 的本地网络权限弹窗挡住页面。
    全新 profile 首次仍可能弹出原生弹窗（点一次「屏蔽/Block」即可，之后记住）。"""
    try:
        bs = await b.new_browser_cdp_session()
        await bs.send("Browser.setPermission", {
            "permission": {"name": "local-network-access"},
            "setting": "denied",
            "origin": "https://mobile.yangkeduo.com",
        })
    except Exception as e:
        log("setPermission(local-network-access) 跳过:", str(e)[:80])


async def _form_visible(page):
    try:
        box = await page.locator(".phone-bind-ui").bounding_box(timeout=1500)
        # 未展开时表单在视口下方（y≈896/视口高 896），展开后 y≈0；阈值取 300 才靠谱
        return bool(box and box["height"] > 50 and -10 <= box["y"] < 300)
    except Exception:
        return False


async def _prepare_login(page):
    """把登录页准备到「可直接填手机号」的状态：
    1) 真实鼠标点击「手机登录」展开 .phone-bind-ui（JS el.click() 不生效）
    2) 海外 IP 默认地区不是中国大陆（如 +81 日本）时，点国家 → 选「中国大陆」(+86)
    """
    await page.wait_for_timeout(800)
    if not await _form_visible(page):
        try:
            await page.locator("text=手机登录").first.click(timeout=6000)
        except Exception as e:
            log("点「手机登录」告警:", str(e)[:80])
            try:
                await page.evaluate("() => { const el=document.querySelector('.phone-login'); if(el) el.click(); }")
            except Exception:
                pass
        await page.wait_for_timeout(900)

    # 国家/地区：中国大陆 +86
    try:
        code = await page.evaluate("() => { const i=document.querySelector('.internation-code-input'); return i ? i.value : ''; }")
        if code and code != "86":
            log(f"登录页默认地区为 +{code}（海外 IP），切换为中国大陆 +86…")
            await page.locator(".country-name").first.click(timeout=5000)
            await page.wait_for_timeout(1500)
            item = page.locator("div.item", has_text="中国大陆").first
            await item.scroll_into_view_if_needed()
            await item.click(timeout=6000)
            await page.wait_for_timeout(1500)
            if "login" not in page.url:
                try:
                    await page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=30000)
                    await page.wait_for_timeout(2500)
                except Exception:
                    pass
            if not await _form_visible(page):
                try:
                    await page.locator("text=手机登录").first.click(timeout=5000)
                except Exception:
                    pass
                await page.wait_for_timeout(800)
            code2 = await page.evaluate("() => { const i=document.querySelector('.internation-code-input'); return i ? i.value : ''; }")
            log(f"地区切换结果：+{code2 or '?'}")
    except Exception as e:
        log("切换中国大陆告警（可在窗口里手动选）:", str(e)[:80])

    # 聚焦手机号输入框
    try:
        await page.locator("#phone-number").click(timeout=3000)
    except Exception:
        try:
            await page.evaluate("() => { const i=document.querySelector('#phone-number, input[placeholder*=\"手机\"]'); if(i) i.focus(); }")
        except Exception:
            pass


async def _relogin_async(old_token, wait_sec):
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.connect_over_cdp(CDP_URL)
        await _deny_local_network(b)
        ctx = b.contexts[0]
        page = None
        for pg in ctx.pages:
            if pg.url in ("about:blank", "") or "yangkeduo" in pg.url or "pinduoduo" in pg.url:
                page = pg
                break
        if page is None:
            page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await _emulate(page)
        log("打开手机登录页（在 Chrome 窗口里操作）…")
        try:
            await page.goto(PERSONAL_URL, wait_until="domcontentloaded", timeout=45000)
        except Exception as e:
            log("goto personal err:", str(e)[:100])
        await page.wait_for_timeout(3500)

        cookies = await ctx.cookies()
        tok = _token_of(cookies)
        if tok and tok != old_token:
            return True

        # 展开「手机登录」表单 + 切中国大陆 +86 + 聚焦手机号
        try:
            await _prepare_login(page)
        except Exception as e:
            log("准备登录表单告警:", str(e)[:100])
        try:
            await page.screenshot(path=str(DIAG / "check_login_ready.png"))
        except Exception:
            pass

        log("WAITING LOGIN >>> 请在 Chrome 窗口完成：输入手机号 → 发送验证码 → 填验证码 → 勾选同意 → 点「同意协议并登录」")
        log("  （若提交后出现「安全验证」：选择用过的收货人姓名/收货地址并确认，属正常风控，脚本会继续等）")
        log(f"（最多等 {wait_sec} 秒；完成后脚本会自动继续）")
        t0 = time.time()
        while time.time() - t0 < wait_sec:
            await page.wait_for_timeout(2000)
            try:
                cookies = await ctx.cookies()
            except Exception:
                break
            tok = _token_of(cookies)
            if tok and tok != old_token:
                await page.wait_for_timeout(2500)  # 等登录后跳转完成，cookie 写全
                log("LOGIN DETECTED（检测到新的 PDDAccessToken）")
                return True
        log("TIMEOUT：等待超时，未检测到新登录")
        return False


# ---------- 主流程 ----------

def main():
    ap = argparse.ArgumentParser(description="拼多多登录态体检 + 自愈 + 提取（Cookie + 纯 HTTP）")
    ap.add_argument("--check-only", action="store_true", help="只体检不提取")
    ap.add_argument("--refresh", action="store_true", default=True, help="先从 Chrome 重导 Cookie（默认开启）")
    ap.add_argument("--no-refresh", dest="refresh", action="store_false", help="不先重导，直接用缓存 Cookie")
    ap.add_argument("--no-wait", action="store_true", help="需要重登时不等待")
    ap.add_argument("--wait", type=int, default=WAIT_DEFAULT, help="重登等待秒数（默认 900）")
    ap.add_argument("--account", default=pdd_fast.ACCOUNT,
                    help="账号名（默认 default；多账号见 pdd_accounts.py，批量见 pdd_all.py）")
    args = ap.parse_args()

    t0 = time.time()
    log(f"账号：{pdd_fast.ACCOUNT} | 数据目录：{pdd_fast.OUT} | CDP：{pdd_fast.CDP_URL}")

    # --- 步骤 1：缓存 Cookie 体检 ---
    cookies = json.loads(pdd_fast.COOKIE_FILE.read_text(encoding="utf-8")) if pdd_fast.COOKIE_FILE.exists() else []
    if args.refresh and cdp_alive():
        log("强制刷新：从 Chrome 重导 Cookie…")
        cookies = dump_from_chrome()
        log(f"导出 {len(cookies)} 条")

    ok, detail, ms = check_cookies(cookies)
    log(f"[1] Cookie 体检：{'PASS' if ok else 'FAIL'} | {detail} | {ms:.0f}ms")

    # --- 步骤 2：失败且 Chrome 在 -> 重导 Cookie ---
    if not ok:
        if cdp_alive():
            log("[2] 失败 -> Chrome 在线，重新导出 Cookie 并复检…")
            cookies = dump_from_chrome()
            log(f"    导出 {len(cookies)} 条")
            ok, detail, ms = check_cookies(cookies)
            log(f"    复检：{'PASS' if ok else 'FAIL'} | {detail} | {ms:.0f}ms")
        else:
            log(f"[2] Chrome 未运行（CDP {CDP_URL} 连不上）")
            log("    -> 先拉起带调试端口的 Chrome（见 scripts/start_cdp_chrome.bat / .sh），再重试本脚本")
            if pdd_fast.ACCOUNT != "default":
                log(f"       当前账号 {pdd_fast.ACCOUNT}：启动 Chrome 时同样要带 PDD_ACCOUNT={pdd_fast.ACCOUNT}")

        # --- 步骤 3：仍失败且 Chrome 在 -> 打开登录页等用户登录 ---
        if not ok and cdp_alive() and not args.no_wait:
            old_tok = _token_of(cookies)
            log(f"[3] 登录态已失效：打开手机登录页等待（最多 {args.wait}s）…")
            if asyncio.run(_relogin_async(old_tok, args.wait)):
                cookies = dump_from_chrome()
                ok, detail, ms = check_cookies(cookies)
                log(f"    重登后复检：{'PASS' if ok else 'FAIL'} | {detail} | {ms:.0f}ms")
            else:
                log("    未完成登录")

    if not ok:
        log(f"RESULT: 登录态无效（{detail}）")
        sys.exit(1)

    log(f"RESULT: 登录态有效（{detail}），本地体检耗时 {time.time()-t0:.2f}s")

    if args.check_only:
        return

    log("[4] 开始提取（pdd_fast）…")
    try:
        pdd_fast.main()
    except SystemExit as e:
        log("pdd_fast exit:", e.code)
        raise


if __name__ == "__main__":
    main()
