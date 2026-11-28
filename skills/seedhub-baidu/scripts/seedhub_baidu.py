#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SeedHub 百度网盘链接提取器

站点资源区是 JS 标签页 + 跳转页现画二维码，静态抓取拿不到东西。
本脚本用本地 Chromium 无头渲染，走完三步：
  1. /s/<关键词>  搜索，拿到条目 ID
  2. /movies/<id>/ 渲染后从 DOM 里取 data-link="pan.baidu.com" 的条目
  3. /link_start/?redirect_to=pan_id_xxx 里读取 var panLink = "..."（含 pwd）

用法:
  python seedhub_baidu.py "空山灵雨"
  python seedhub_baidu.py "空山灵雨" --json
  python seedhub_baidu.py "空山灵雨" --all          # 列出所有百度条目
  python seedhub_baidu.py "空山灵雨" --skip 1       # 跳过前 1 条（第一条失效时用）
"""

import argparse
import html
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime
from urllib.parse import quote

BASE = "https://www.seedhub.cc"
SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(SKILL_DIR, "config.json")
DEFAULT_TO_PATH = "/{yyyy}/{mm}/{dd}"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

CHROME_CANDIDATES = [
    os.environ.get("SEEDHUB_CHROME", ""),
    os.path.join(os.environ.get("PROGRAMFILES", r"C:/Program Files"),
                 "Google/Chrome/Application/chrome.exe"),
    os.path.join(os.environ.get("PROGRAMFILES(X86)", r"C:/Program Files (x86)"),
                 "Google/Chrome/Application/chrome.exe"),
    os.path.join(os.environ.get("PROGRAMFILES(X86)", r"C:/Program Files (x86)"),
                 "Microsoft/Edge/Application/msedge.exe"),
    os.path.join(os.environ.get("PROGRAMFILES", r"C:/Program Files"),
                 "Microsoft/Edge/Application/msedge.exe"),
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "/usr/bin/google-chrome",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
]


def playwright_roots():
    """列出可能的 Playwright 浏览器根目录（跨平台，不写死本机路径）。"""
    roots = []
    for env in ("PLAYWRIGHT_BROWSERS_PATH", "LOCALAPPDATA"):
        val = os.environ.get(env)
        if val:
            roots.append(val if env == "PLAYWRIGHT_BROWSERS_PATH"
                         else os.path.join(val, "ms-playwright"))
    roots.append(os.path.expanduser("~/.cache/ms-playwright"))
    roots.append(os.path.expanduser("~/Library/Caches/ms-playwright"))
    return [r for r in roots if r and os.path.isdir(r)]


def load_config():
    """读取技能配置：转存目录模板、分享有效期、分享密码策略。"""
    cfg = {"to_path_template": "/{yyyy}/{mm}/{dd}", "share_period": 0, "share_pwd": "random"}
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as fh:
            cfg.update({k: v for k, v in json.load(fh).items() if k != "note"})
    except (OSError, ValueError):
        pass
    return cfg


def resolve_to_path(cfg, override=None):
    """把 /{yyyy}/{mm}/{dd} 模板解析成今天的目标目录，月/日补零。"""
    if override:
        return override.rstrip("/") or "/"
    tpl = cfg.get("to_path_template") or cfg.get("to_path") or DEFAULT_TO_PATH
    now = datetime.now()
    return tpl.format(yyyy=f"{now.year:04d}", mm=f"{now.month:02d}", dd=f"{now.day:02d}")


def find_chrome():
    for p in CHROME_CANDIDATES:
        if p and os.path.exists(p):
            return p
    # 兜底：扫 Playwright 的 chromium-* 目录
    for root in playwright_roots():
        for d in sorted(os.listdir(root), reverse=True):
            if d.startswith("chromium"):
                for sub in ("chrome-win64/chrome.exe", "chrome-win/chrome.exe",
                            "chrome-linux/chrome",
                            "chrome-mac/Chromium.app/Contents/MacOS/Chromium"):
                    p = os.path.join(root, d, sub)
                    if os.path.exists(p):
                        return p
    return None


def render(url, wait_ms=12000):
    """无头 Chromium 渲染页面，返回 DOM 文本（已过 Cloudflare 的 JS 挑战）。"""
    chrome = find_chrome()
    if not chrome:
        raise RuntimeError(
            "找不到本地 Chromium/Chrome。请设置环境变量 SEEDHUB_CHROME 指向浏览器可执行文件。")
    fd, out = tempfile.mkstemp(suffix=".html")
    os.close(fd)
    cmd = [
        chrome, "--headless=new", "--disable-gpu", "--no-sandbox",
        "--hide-scrollbars", "--disable-dev-shm-usage",
        f"--virtual-time-budget={wait_ms}",
        f"--user-agent={UA}",
        "--dump-dom", url,
    ]
    try:
        with open(out, "w", encoding="utf-8") as fh:
            subprocess.run(cmd, stdout=fh, stderr=subprocess.DEVNULL, timeout=90)
        with open(out, "r", encoding="utf-8", errors="ignore") as fh:
            return fh.read()
    finally:
        try:
            os.remove(out)
        except OSError:
            pass


def strip_tags(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def search(keyword, limit=8):
    """搜索并返回 [{id, title, info}]。"""
    dom = render(f"{BASE}/s/{quote(keyword)}")
    if "Just a moment" in dom:
        raise RuntimeError("搜索页被 Cloudflare 拦截，未拿到结果。")
    results, seen = [], set()
    for block in re.split(r'<div class="cover">', dom)[1:]:
        m = re.search(r'href="/movies/(\d+)/"', block)
        if not m:
            continue
        mid = m.group(1)
        if mid in seen:
            continue
        seen.add(mid)
        t = re.search(r'<a[^>]*title="([^"]+)"[^>]*class="image"', block) or \
            re.search(r'<h2><a[^>]*>#</a>\s*([^<]+)</h2>', block)
        info = re.search(r"<li>([^<]*/\s*\d{4}[^<]*)</li>", block)
        results.append({
            "id": mid,
            "title": html.unescape(t.group(1)).strip() if t else "",
            "info": strip_tags(info.group(1)) if info else "",
            "url": f"{BASE}/movies/{mid}/",
        })
        if len(results) >= limit:
            break
    return results


def baidu_entries(movie_id):
    """详情页里所有百度网盘条目，按“看起来更好”排序。"""
    dom = render(f"{BASE}/movies/{movie_id}/")
    entries = []
    pat = re.compile(
        r'<a[^>]*?(?:title="([^"]*)")?[^>]*?data-link="pan\.baidu\.com"[^>]*?'
        r'href="(/link_start/\?[^"]*redirect_to=pan_id_\d+[^"]*)"[^>]*>(.*?)</a>',
        re.S)
    for m in pat.finditer(dom):
        title = html.unescape(m.group(1) or "")
        txt = strip_tags(m.group(3))
        label = title or txt
        pid = re.search(r"pan_id_(\d+)", m.group(2))
        if not pid:
            continue
        entries.append({"pan_id": pid.group(1), "label": label,
                        "hint": txt, "href": BASE + html.unescape(m.group(2))})
    # 去重
    uniq, seen = [], set()
    for e in entries:
        if e["pan_id"] in seen:
            continue
        seen.add(e["pan_id"])
        uniq.append(e)

    def score(e):
        s = e["label"] + " " + e["hint"]
        good = ("1080p", "4K", "2160", "REMUX", "原盘", "蓝光", "BluRay", "国英双语", "中字")
        bad = ("自动追更", "合集", "预告", "花絮")
        return sum(2 for g in good if g.lower() in s.lower()) - sum(3 for b in bad if b in s)

    return sorted(uniq, key=score, reverse=True)


def real_link(link_start_url):
    """跳转页里真实地址明文写在 var panLink = "..." 中。"""
    dom = render(link_start_url, wait_ms=8000)
    m = re.search(r'var\s+panLink\s*=\s*"([^"]+)"', dom)
    if not m:
        m = re.search(r"https?://pan\.baidu\.com/s/[A-Za-z0-9_\-]+(?:\?pwd=[A-Za-z0-9]+)?", dom)
    if not m:
        return None, None
    url = html.unescape(m.group(1) if m.re.groups else m.group(0))
    pwd = None
    pm = re.search(r"[?&]pwd=([A-Za-z0-9]+)", url)
    if pm:
        pwd = pm.group(1)
    else:
        pm = re.search(r'提取码[：:\s]*</?[^>]*>\s*([A-Za-z0-9]{4})', dom)
        pwd = pm.group(1) if pm else None
    short = re.search(r"pan\.baidu\.com/s/([A-Za-z0-9_\-]+)", url)
    # 百度网盘接口的 short_url 约定：/s/ 后面的字符串去掉第一个字符 "1"
    su = short.group(1) if short else None
    if su and su.startswith("1"):
        su = su[1:]
    return {
        "url": url,
        "pwd": pwd,
        "short_url": su,
    }, dom


def main():
    ap = argparse.ArgumentParser(description="SeedHub 搜索并取百度网盘链接")
    ap.add_argument("keyword", help="影片名")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出")
    ap.add_argument("--all", action="store_true", help="列出该条目全部百度链接")
    ap.add_argument("--skip", type=int, default=0, help="跳过前 N 条")
    ap.add_argument("--movie", help="跳过搜索，直接用条目 ID")
    ap.add_argument("--link", help="跳过搜索与详情页，直接解析一个 link_start URL")
    ap.add_argument("--to-path", help="转存目标目录（覆盖配置，仅用于输出提示）")
    args = ap.parse_args()

    if args.link:
        info, _ = real_link(args.link)
        if not info:
            print("解析失败：跳转页里没找到 panLink", file=sys.stderr)
            return 2
        print(json.dumps(info, ensure_ascii=False, indent=2) if args.json
              else f"{info['url']}\n提取码：{info['pwd'] or '无'}")
        return 0

    movie = None
    if args.movie:
        movie = {"id": args.movie, "title": args.keyword, "info": "", "url": f"{BASE}/movies/{args.movie}/"}
    else:
        hits = search(args.keyword)
        if not hits:
            print(f"站内没有搜到「{args.keyword}」", file=sys.stderr)
            return 1
        # 标题完全匹配优先
        exact = [h for h in hits if h["title"] == args.keyword]
        movie = exact[0] if exact else hits[0]

    entries = baidu_entries(movie["id"])
    if not entries:
        print(json.dumps({"movie": movie, "baidu": [], "error": "该条目没有百度网盘资源"},
                         ensure_ascii=False, indent=2) if args.json
              else f"{movie['title']}（{movie['url']}）没有百度网盘资源。")
        return 1

    picked = entries[args.skip:]
    if not picked:
        print("可选的百度条目已经用完了。", file=sys.stderr)
        return 1

    if args.all:
        out = []
        for e in picked:
            info, _ = real_link(e["href"])
            out.append({**e, **(info or {"error": "解析失败"}), "movie": movie["title"],
                        "movie_url": movie["url"]})
        if args.json:
            print(json.dumps({"movie": movie, "baidu": out}, ensure_ascii=False, indent=2))
        else:
            print(f"# {movie['title']}  {movie['url']}")
            for i, e in enumerate(out, 1):
                print(f"\n[{i}] {e['label'] or e['hint']}")
                print(f"    {e.get('url', '解析失败')}")
                print(f"    提取码：{e.get('pwd') or '无'}")
        return 0

    first = picked[0]
    info, _ = real_link(first["href"])
    if not info:
        print("跳转页解析失败，可加 --skip 1 换下一条。", file=sys.stderr)
        return 2

    cfg = load_config()
    payload = {
        "movie": movie["title"],
        "movie_url": movie["url"],
        "label": first["label"] or first["hint"],
        "variants": len(entries),
        "to_path": resolve_to_path(cfg, args.to_path),
        **info,
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"影片：{payload['movie']}")
        print(f"条目：{payload['movie_url']}")
        print(f"版本：{payload['label']}")
        print(f"链接：{payload['url']}")
        print(f"提取码：{payload['pwd'] or '无'}")
        print(f"转存目录：{payload['to_path']}")
        print(f"（本站该条目共有 {len(entries)} 条百度资源，--skip 1 可换下一条）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
