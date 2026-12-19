#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
seedhub_links.py (v2) — 从 SeedHub 取一部片的网盘真实链接（百度 / 夸克 / 迅雷）。

两种通道：
  1) 默认「纯 HTTP」：curl_cffi（Chrome TLS 指纹）+ 浏览器同款请求头，直接请求
     /s/<片名>/ → /movies/<id>/ → /link_start/?redirect_to=pan_id_<id>，几秒出全部链接。
     本机运营商 IP 无需 Cookie；机房 IP 被 Cloudflare 挑战（403）时，自动调用
     seedhub_cookie.py（Playwright 有头 Chromium）过挑战拿 cf_clearance 存到
     ~/.seedhub_cookies.json，再带 Cookie 重试（全自动）。
  2) --browser：agent-browser 有头 Chrome 兜底（没装 playwright 时用）。

用法:
    python seedhub_links.py --check                                   # 自检（换机器/服务器先跑）
    python seedhub_links.py "泥面人" --platform baidu --limit 10
    python seedhub_links.py "泥面人" --platform quark --limit 10 --json
    python seedhub_links.py "https://www.seedhub.cc/movies/138330/" --platform all --limit 30
    python seedhub_links.py "泥面人" --platform baidu --browser      # 兜底：有头浏览器
    python seedhub_cookie.py --status                                # 看 cf_clearance 是否还有效

输出（--json 时）: [{"id","title","domain","status","url"}]
    status: ok / dead(404) / limited(429) / error
依赖: python -m pip install curl_cffi
      可选（机房 IP 被 CF 挑战时）: python -m pip install playwright && python -m playwright install chromium
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

# 站点根地址：换镜像/新域名时设环境变量 SEEDHUB_BASE 即可，无需改脚本
BASE = os.environ.get("SEEDHUB_BASE", "https://www.seedhub.cc").rstrip("/")
# cf_clearance 文件（服务器出口 IP 被 CF 挑战时由 seedhub_cookie.py 生成）
COOKIE_FILE = os.environ.get("SEEDHUB_COOKIE_FILE", os.path.expanduser("~/.seedhub_cookies.json"))

DOMAIN_KEY = {
    "baidu": "pan.baidu.com",
    "quark": "pan.quark.cn",
    "xunlei": "pan.xunlei.com",
}

# 浏览器同款请求头 —— 这是过 Cloudflare 的关键（缺 Sec-Fetch-* / Accept-Language 会 403）
BROWSER_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "same-origin",
    "Sec-Fetch-User": "?1",
}

ANCHOR_RE = re.compile(r"<a\b[^>]*>", re.I)
ATTR_RE = re.compile(r'([a-zA-Z\-]+)="([^"]*)"')


def _attrs(tag):
    return {k.lower(): v for k, v in ATTR_RE.findall(tag)}


def parse_movie_anchors(html):
    """解析影片页 ul.pan-links 里的 <a>：返回 [{id,title,domain}]（保持页面顺序）。"""
    rows = []
    for tag in ANCHOR_RE.findall(html):
        a = _attrs(tag)
        href = a.get("href", "")
        m = re.search(r"pan_id_(\d+)", href)
        if not m:
            continue
        rows.append({
            "id": m.group(1),
            "title": (a.get("title") or "").strip(),
            "domain": a.get("data-link", ""),
        })
    return rows


# ---------------- 纯 HTTP 通道（curl_cffi） ----------------

def _load_cookie():
    """读 seedhub_cookie.py 生成的 cf_clearance（服务器出口 IP 被 CF 挑战时用）"""
    try:
        with open(COOKIE_FILE, encoding="utf-8") as f:
            d = json.load(f)
        if (d.get("cookies") or {}).get("cf_clearance"):
            return d
    except Exception:
        pass
    return None


def _apply_cookie(session, ck):
    if not ck:
        return
    session.headers.update({
        "User-Agent": ck.get("ua") or "",
        "Cookie": "; ".join("%s=%s" % (k, v) for k, v in ck["cookies"].items()),
    })


def _try_refresh_cookie():
    """用 seedhub_cookie.py（Playwright 有头浏览器）刷新 cf_clearance；没装 playwright 返回 None"""
    try:
        import seedhub_cookie
    except Exception:
        return None
    try:
        return seedhub_cookie.refresh()
    except Exception as e:
        print("自动刷新 cf_clearance 失败：%s" % e, file=sys.stderr)
        return None


def _http_get(session, url, referer=None, timeout=25, retries=3):
    h = dict(BROWSER_HEADERS)
    if referer:
        h["Referer"] = referer
    last = None
    for i in range(retries):
        try:
            return session.get(url, headers=h, timeout=timeout)
        except Exception as e:  # 网络抖动重试
            last = e
            time.sleep(1.2 + i)
    raise last


def http_resolve_movie(query, session):
    if query.startswith("http"):
        return query
    url = BASE + "/s/%s/" % urllib.parse.quote(query)
    r = _http_get(session, url, referer=BASE + "/")
    if r.status_code == 403:
        raise PermissionError("search page 403（Cloudflare 挑战）")
    if r.status_code != 200:
        raise RuntimeError("search page HTTP %s（被 CF 拦？换 --browser）" % r.status_code)
    m = re.findall(r"/movies/\d+/?", r.text)
    if not m:
        return None
    return BASE + m[0]


def http_fetch_links(ids, session, referer, delay=1.0, backoff=8.0, max_retry=3):
    out = {}
    for pid in ids:
        url = BASE + "/link_start/?redirect_to=pan_id_%s" % pid
        item = {"id": pid, "status": 0, "link": None}
        for attempt in range(max_retry + 1):
            try:
                r = _http_get(session, url, referer=referer)
            except Exception as e:
                item = {"id": pid, "status": 0, "link": None, "err": str(e)[:80]}
                break
            if r.status_code == 429:  # 限流：退避后重试
                item = {"id": pid, "status": 429, "link": None}
                if attempt < max_retry:
                    time.sleep(backoff)
                    continue
                break
            m = re.search(r'panLink\s*=\s*"([^"]+)"', r.text)
            item = {"id": pid, "status": r.status_code, "link": m.group(1) if m else None}
            break
        out[pid] = item
        time.sleep(delay)
    return out


def run_http(query, platform, limit, delay, backoff, auto_cookie=True):
    try:
        from curl_cffi import requests as creq
    except ImportError:
        print("缺少 curl_cffi：请先 `python -m pip install curl_cffi`，或加 --browser 走有头浏览器", file=sys.stderr)
        return None

    def attempt():
        s = creq.Session(impersonate="chrome")
        _apply_cookie(s, _load_cookie())
        movie = http_resolve_movie(query, s)
        if not movie:
            return []
        r = _http_get(s, movie, referer=BASE + "/")
        if r.status_code == 403:
            raise PermissionError("movie page 403（Cloudflare 挑战）")
        if r.status_code != 200:
            raise RuntimeError("movie page HTTP %s" % r.status_code)
        rows = parse_movie_anchors(r.text)
        if platform != "all":
            key = DOMAIN_KEY[platform]
            rows = [x for x in rows if key in x["domain"]]
        rows = rows[:limit]
        links = http_fetch_links([x["id"] for x in rows], s, movie, delay=delay, backoff=backoff)
        return _merge(rows, links)

    try:
        return attempt()
    except PermissionError as e:
        hint = ("跑 `python3 seedhub_cookie.py` 刷新 cf_clearance（有头浏览器过挑战），或加 --browser")
        if not auto_cookie:
            raise RuntimeError("%s —— 被 Cloudflare 拦：%s" % (e, hint))
        ck = _try_refresh_cookie()
        if not ck:
            raise RuntimeError("%s —— 被 Cloudflare 拦：服务器需 `pip install playwright && python -m playwright install chromium` 后 %s" % (e, hint))
        return attempt()


# ---------------- 有头浏览器通道（agent-browser 兜底） ----------------

def _find_ab():
    """Windows 上 node 的 shim 是 agent-browser.cmd，CreateProcess 不认无扩展名脚本。"""
    for name in ("agent-browser", "agent-browser.cmd", "agent-browser.exe"):
        p = shutil.which(name)
        if p:
            return p
    return "agent-browser"


JS_LIST = r"""(()=>{
  const as=[...document.querySelectorAll('ul.pan-links li a')];
  return JSON.stringify(as.map(a=>{
    const h=a.getAttribute('href')||'';
    const m=h.match(/pan_id_(\d+)/);
    return {t:(a.getAttribute('title')||a.textContent||'').replace(/\s+/g,' ').trim(),
            d:(a.getAttribute('data-link')||''), id:m?m[1]:null};
  }).filter(r=>r.id));
})()"""

JS_MOVIE = r"""(()=>{
  const as=[...document.querySelectorAll('a[href]')];
  const hs=as.map(a=>a.getAttribute('href')||'')
    .filter(h=>/\/movies\/\d+\/?$/.test(h));
  return JSON.stringify([...new Set(hs)].slice(0,5));
})()"""


def _ab_eval(js, session, timeout=240):
    cmd = [_find_ab(), "eval", "--stdin", "--json", "--session", session]
    try:
        r = subprocess.run(cmd, input=js, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        return None
    out = (r.stdout or "").strip()
    idx = out.find('{"success"')
    if idx < 0:
        return None
    try:
        j = json.loads(out[idx:])
    except Exception:
        return None
    if not j.get("success"):
        return None
    return (j.get("data") or {}).get("result")


def _ab_open(url, session):
    subprocess.run([_find_ab(), "open", url, "--headed", "--json", "--session", session],
                   capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)


def run_browser(query, platform, limit, session="seedhub", delay=2.5, chunk=5):
    movie = query
    if not query.startswith("http"):
        _ab_open(BASE + "/s/%s/" % urllib.parse.quote(query), session)
        time.sleep(2.5)
        raw = _ab_eval(JS_MOVIE, session)
        if not raw:
            print("未找到影片页（搜索无结果或浏览器未就绪）", file=sys.stderr)
            return []
        hs = json.loads(raw)
        if not hs:
            print("未找到影片页（搜索无结果）", file=sys.stderr)
            return []
        movie = hs[0] if hs[0].startswith("http") else BASE + hs[0]
    _ab_open(movie, session)
    time.sleep(2.5)
    raw = _ab_eval(JS_LIST, session)
    if not raw:
        print("影片页没有 pan-links（可能仍卡在 Cloudflare 挑战，重开一次）", file=sys.stderr)
        return []
    rows = json.loads(raw)
    if platform != "all":
        key = DOMAIN_KEY[platform]
        rows = [x for x in rows if key in x["d"]]
    rows = rows[:limit]
    ids = [x["id"] for x in rows]
    links = {}
    for i in range(0, len(ids), chunk):
        part = ids[i:i + chunk]
        js = r"""(async()=>{
          const ids=%s; const out=[];
          for(const id of ids){
            try{
              const r=await fetch('/link_start/?redirect_to=pan_id_'+id,{credentials:'include'});
              const t=await r.text();
              const m=t.match(/panLink\s*=\s*"([^"]+)"/);
              out.push({id,status:r.status,link:m?m[1]:null});
            }catch(e){out.push({id,status:0,link:null,err:String(e)})}
            await new Promise(r=>setTimeout(r,%d));
          }
          return JSON.stringify(out);
        })()""" % (json.dumps(part), int(delay * 1000))
        raw = _ab_eval(js, session, timeout=60 + len(part) * (delay + 3))
        if raw:
            try:
                for it in json.loads(raw):
                    links[it["id"]] = it
            except Exception:
                pass
        if i + chunk < len(ids):
            time.sleep(1.5)
    norm = [{"id": x["id"], "title": x["t"], "domain": x["d"]} for x in rows]
    return _merge(norm, links)


def _merge(rows, links):
    res = []
    for x in rows:
        it = links.get(x["id"], {})
        st = it.get("status", 0)
        res.append({
            "id": x["id"], "title": x["title"], "domain": x["domain"],
            "status": "ok" if (st == 200 and it.get("link")) else
                      ("dead" if st == 404 else ("limited" if st == 429 else "error")),
            "http": st, "url": it.get("link"),
        })
    return res


# ---------------- 自检（换机器 / 换网络 / 换服务器后先跑这个） ----------------

def _cf_trace(session):
    """Cloudflare 视角的出口 IP（失败不影响自检）。"""
    try:
        r = session.get("https://www.cloudflare.com/cdn-cgi/trace", timeout=15)
        d = {}
        for line in r.text.splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                d[k.strip()] = v.strip()
        return {"ip": d.get("ip"), "loc": d.get("loc"), "colo": d.get("colo")}
    except Exception:
        return {}


def _check_once(creq):
    s = creq.Session(impersonate="chrome")
    _apply_cookie(s, _load_cookie())
    res = {"base": BASE, "egress": _cf_trace(s)}

    def hit(url, referer=None):
        try:
            return _http_get(s, url, referer=referer)
        except Exception as e:
            return {"err": str(e)[:120]}

    def meta(r, **kw):
        if isinstance(r, dict):
            return {"http": 0, "err": r.get("err")}
        d = {"http": r.status_code, "cf_mitigated": r.headers.get("cf-mitigated")}
        d.update(kw)
        return d

    r = hit(BASE + "/", BASE + "/")
    res["home"] = meta(r, challenge=bool(not isinstance(r, dict) and ("Just a moment" in r.text or "请稍候" in r.text)))

    r = hit(BASE + "/s/%s/" % urllib.parse.quote("泥面人"), BASE + "/")
    ms = [] if isinstance(r, dict) else re.findall(r"/movies/\d+/?", r.text)
    res["search"] = meta(r, movies=len(ms))

    if ms:
        movie = BASE + ms[0]
        r = hit(movie, BASE + "/")
        rows = [] if isinstance(r, dict) else parse_movie_anchors(r.text)
        res["movie"] = meta(r, pan_links=len(rows), url=movie)
        if rows:
            r = hit(BASE + "/link_start/?redirect_to=pan_id_%s" % rows[0]["id"], movie)
            has = bool(not isinstance(r, dict) and re.search(r'panLink\s*=\s*"([^"]+)"', r.text))
            res["link_start"] = meta(r, has_panlink=has)

    ls = res.get("link_start", {})
    codes = [res.get(k, {}).get("http") for k in ("home", "search", "movie", "link_start")]
    if ls.get("http") == 200 and ls.get("has_panlink"):
        verdict = "PASS"
    elif 429 in codes or ls.get("http") == 429:
        verdict = "LIMITED"
    elif 403 in codes or any(res.get(k, {}).get("cf_mitigated") for k in ("home", "search", "movie")):
        verdict = "BLOCKED"
    else:
        verdict = "FAIL"
    res["verdict"] = verdict
    return res


def run_check(as_json=False, auto_cookie=True):
    try:
        from curl_cffi import requests as creq
    except ImportError:
        print("缺少 curl_cffi：python -m pip install curl_cffi", file=sys.stderr)
        return 2

    res = _check_once(creq)
    if res["verdict"] == "BLOCKED" and auto_cookie:
        if _try_refresh_cookie():
            res = _check_once(creq)
            res["cookie_refreshed"] = True
    verdict = res["verdict"]

    if as_json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        eg = res.get("egress") or {}
        print("SeedHub 自检  base=%s" % BASE)
        print("  出口 IP   : %s (%s, colo=%s)" % (eg.get("ip"), eg.get("loc"), eg.get("colo")))
        for k, label in (("home", "首页"), ("search", "搜索页"), ("movie", "影片页"), ("link_start", "link_start")):
            d = res.get(k)
            if not d:
                continue
            extra = ""
            if k == "search":
                extra = " movies=%s" % d.get("movies")
            elif k == "movie":
                extra = " pan_links=%s" % d.get("pan_links")
            elif k == "link_start":
                extra = " panLink=%s" % ("yes" if d.get("has_panlink") else "no")
            cf = " cf-mitigated=%s" % d["cf_mitigated"] if d.get("cf_mitigated") else ""
            print("  %-9s : %s%s%s" % (label, d.get("http") or d.get("err"), extra, cf))
        tips = {
            "PASS": "这台机器可直接跑纯 HTTP 通道（curl_cffi）",
            "LIMITED": "通了但被限流：加大 --delay / 等 1-2 分钟再跑",
            "BLOCKED": "Cloudflare 拦了这台机器：服务器先跑 `python3 seedhub_cookie.py`（有头浏览器过挑战拿 cf_clearance，需 playwright）；或换出口 IP / --browser 兜底",
            "FAIL": "网络不通或站点结构变了：先确认能访问 %s" % BASE,
        }
        print("  结论      : %s —— %s" % (verdict, tips[verdict]))
    return 0 if verdict == "PASS" else 3


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("query", nargs="?", help="片名 或 SeedHub 影片页 URL")
    ap.add_argument("--platform", default="all", choices=["baidu", "quark", "xunlei", "all"])
    ap.add_argument("--limit", type=int, default=10, help="最多取前 N 条（列表按新→旧）")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--check", action="store_true", help="自检：这台机器/这个网络能否直连 SeedHub（换服务器先跑）")
    ap.add_argument("--no-auto-cookie", action="store_true", help="403 时不自动用有头浏览器刷新 cf_clearance")
    ap.add_argument("--browser", action="store_true", help="改用有头 Chrome 通道（curl_cffi 被 403 时兜底）")
    ap.add_argument("--delay", type=float, default=None, help="每条间隔秒（HTTP 默认 1.0；browser 默认 2.5）")
    ap.add_argument("--backoff", type=float, default=8.0, help="遇 429 的退避秒数（HTTP 通道）")
    ap.add_argument("--session", default="seedhub", help="--browser 通道的会话名")
    a = ap.parse_args()

    if a.check:
        return run_check(as_json=a.json, auto_cookie=not a.no_auto_cookie)
    if not a.query:
        ap.error("缺少片名（或用 --check 自检）")

    if a.browser:
        res = run_browser(a.query, a.platform, a.limit, session=a.session,
                          delay=a.delay if a.delay is not None else 2.5)
    else:
        try:
            res = run_http(a.query, a.platform, a.limit,
                           delay=a.delay if a.delay is not None else 1.0, backoff=a.backoff,
                           auto_cookie=not a.no_auto_cookie)
        except Exception as e:
            print("HTTP 通道失败：%s（可加 --browser 走有头浏览器兜底）" % e, file=sys.stderr)
            return 2
        if res is None:
            return 2

    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        for x in res:
            print("[%s] %s\n    %s" % (x["status"], x["title"][:80], x["url"] or "-"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
