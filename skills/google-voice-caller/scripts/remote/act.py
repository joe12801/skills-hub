#!/usr/bin/env python3
"""CDP action runner for the dedicated Chrome (remote side).

Usage: python3 act.py /path/to/steps.json [url_substring]
Reads GV_DIR (default ~/.gv-tools) and GV_CDP_PORT (default 9450) from env.
Emits one JSON object per line (JSONL).
"""
import sys, json, os, faulthandler
faulthandler.dump_traceback_later(120, exit=True)
from playwright.sync_api import sync_playwright

GV_DIR = os.environ.get("GV_DIR") or os.path.expanduser("~/.gv-tools")
OUT = os.path.join(GV_DIR, "out")
os.makedirs(OUT, exist_ok=True)
CDP = os.environ.get("GV_CDP_URL", "http://127.0.0.1:%s" % os.environ.get("GV_CDP_PORT", "9450"))


def emit(obj):
    print(json.dumps(obj, ensure_ascii=False), flush=True)


def loc_of(pg, st):
    if "sel" in st:
        return pg.locator(st["sel"]).first
    if "role" in st:
        return pg.get_by_role(st["role"], name=st["name"], exact=st.get("exact", False)).first
    if "text" in st:
        return pg.get_by_text(st["text"], exact=st.get("exact", False)).first
    if "placeholder" in st:
        return pg.get_by_placeholder(st["placeholder"], exact=False).first
    raise ValueError("no locator in step: %r" % (st,))


def pick_page(ctx, hint):
    pages = ctx.pages
    if hint:
        for x in pages:
            if hint in (x.url or ""):
                return x
    return pages[0]


def main():
    steps = json.load(open(sys.argv[1], encoding="utf-8"))
    hint = sys.argv[2] if len(sys.argv) > 2 else "voice.google.com"
    with sync_playwright() as p:
        b = p.chromium.connect_over_cdp(CDP)
        ctx = b.contexts[0]
        pg = pick_page(ctx, hint)
        for st in steps:
            op = st["op"]
            r = {"op": op}
            try:
                if op == "goto":
                    pg.goto(st["url"], wait_until=st.get("wait_until", "domcontentloaded"),
                            timeout=st.get("timeout", 45000))
                elif op == "sleep":
                    pg.wait_for_timeout(int(st["ms"]))
                elif op == "fill":
                    loc_of(pg, st).fill(st["value"], timeout=st.get("timeout", 12000))
                elif op == "type":
                    loc_of(pg, st).click(timeout=st.get("timeout", 12000))
                    pg.keyboard.type(st["value"], delay=st.get("delay", 40))
                elif op == "click":
                    loc_of(pg, st).click(timeout=st.get("timeout", 12000))
                elif op == "tap":
                    loc_of(pg, st).click(timeout=st.get("timeout", 12000), force=True)
                elif op == "press":
                    loc_of(pg, st).press(st["key"], timeout=st.get("timeout", 12000))
                elif op == "key":
                    pg.keyboard.press(st["key"])
                elif op == "wait":
                    loc_of(pg, st).wait_for(state=st.get("state", "visible"), timeout=st.get("timeout", 15000))
                elif op == "eval":
                    r["value"] = pg.evaluate(st["js"])
                elif op == "shot":
                    name = st.get("name", "shot")
                    path = os.path.join(OUT, name + ".png")
                    pg.screenshot(path=path, full_page=st.get("full", False), timeout=15000)
                    r["path"] = path
                    r["url"] = pg.url
                    r["title"] = pg.title()
                elif op == "text":
                    r["value"] = pg.evaluate("document.body ? document.body.innerText : ''")[:st.get("limit", 3000)]
                    r["url"] = pg.url
                elif op == "tabs":
                    r["value"] = [{"i": i, "url": x.url, "title": x.title()} for i, x in enumerate(ctx.pages)]
                elif op == "use":
                    pg = pick_page(ctx, st.get("hint", ""))
                    r["url"] = pg.url
                elif op == "newtab":
                    np = ctx.new_page()
                    if st.get("url"):
                        np.goto(st["url"], wait_until="domcontentloaded", timeout=45000)
                    pg = np
                    r["url"] = pg.url
                elif op == "closetab":
                    try:
                        pg.close()
                    except Exception:
                        pass
                    pg = ctx.pages[0] if ctx.pages else ctx.new_page()
                    r["url"] = pg.url
                elif op == "cookies":
                    path = os.path.join(OUT, st.get("name", "cookies") + ".json")
                    json.dump(ctx.cookies(), open(path, "w"))
                    r["path"] = path
                    r["count"] = len(ctx.cookies())
                elif op == "back":
                    pg.go_back(wait_until="domcontentloaded", timeout=st.get("timeout", 30000))
                elif op == "reload":
                    pg.reload(wait_until="domcontentloaded", timeout=st.get("timeout", 45000))
                elif op == "frames":
                    r["value"] = [f.url for f in pg.frames]
                else:
                    raise ValueError("unknown op " + op)
                r["ok"] = True
            except Exception as e:
                r["ok"] = False
                r["error"] = "%s: %s" % (type(e).__name__, str(e)[:300])
            emit(r)
            if not r["ok"] and st.get("stop_on_error", True):
                break
        try:
            emit({"op": "final", "url": pg.url, "title": pg.title()})
        except Exception:
            pass
    os._exit(0)


if __name__ == "__main__":
    main()
