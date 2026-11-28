#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""影视资源 → 百度网盘分享链接 的发现器（不依赖 SeedHub，不碰 Cloudflare）。

原理：SeedHub 整站被 Cloudflare 挑战后无法抓取，但公开的百度网盘分享链接
大量散落在贴吧 / 资源站 / 导航页里，且搜索引擎的**摘要本身就带提取码明文**。
所以直接查 DuckDuckGo 的 HTML 端点（纯 curl 可用、无 JS、无验证码），
从结果摘要里正则抠出 pan.baidu.com/s/xxx 和紧随其后的提取码。

本脚本只负责"找到候选"，有效性必须再用百度网盘连接器的
file_sharelink_verify 验证——搜索摘要里的老链接失效率很高。

用法：
    python scripts/find_baidu.py "空山灵雨"
    python scripts/find_baidu.py "奥德赛" --year 2026
    python scripts/find_baidu.py "卧虎藏龙" --json
"""
import argparse
import html
import json
import re
import sys
import time
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

DDG = "https://html.duckduckgo.com/html/"

# 链接后面的提取码写法：提取码：w57k / 密码:ej27 / pwd=abcd / ?pwd=abcd
# 注意结尾不能用 \b：中文紧跟在码后面（如「提取码: ufpb从故事…」）时 \b 会失配。
PWD_PATTERNS = [
    r"(?:提取码|密码|访问码|口令)\s*[:：=]?\s*([A-Za-z0-9]{4})(?![A-Za-z0-9])",
    r"[?&]pwd=([A-Za-z0-9]{4})(?![A-Za-z0-9])",
]

HIGH = ("4k", "2160", "1080", "remux", "原盘", "蓝光", "bluray", "hdr", "中字", "字幕", "国语", "双语")
LOW = ("合集", "全集", "更至", "更新至", "连载", "抢先", "枪版", "ts版", "预告")

# 来源域名权重：贴吧/资源站多为真实分享；百度知道大量是"点击获取"的引流垃圾。
SRC_BONUS = {
    "tieba.baidu.com": 18,
    "yunpan": 8, "pan.baidu.com": 6,
    "zhidao.baidu.com": -18,
    "baijiahao": -8,
}
SPAM = ("点击链接获取", "获取完整版", "免费下载资源素材", "扫码", "关注公众号", "加微信")


def fetch(url, timeout=25):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "ignore")


def clean(s):
    """去标签、还原实体、压缩空白。"""
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    return re.sub(r"\s+", " ", s).strip()


def real_url(href):
    """DDG 的 href 是 //duckduckgo.com/l/?uddg=<encoded> 形式，还原真实地址。"""
    href = html.unescape(href)
    if href.startswith("//"):
        href = "https:" + href
    m = re.search(r"[?&]uddg=([^&]+)", href)
    if m:
        return urllib.parse.unquote(m.group(1))
    return href


def ddg_search(query, timeout=25):
    """返回 [(title, snippet, source_url), ...]"""
    url = DDG + "?" + urllib.parse.urlencode({"q": query, "kl": "cn-zh"})
    try:
        page = fetch(url, timeout)
    except Exception as exc:                      # 网络/限流
        return [], str(exc)
    out = []
    blocks = re.split(r'<div class="result[^"]*results_links', page)
    for b in blocks[1:]:
        m = re.search(r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', b, re.S)
        if not m:
            continue
        title = clean(m.group(2))
        snip = ""
        sm = re.search(r'class="result__snippet"[^>]*>(.*?)</a>', b, re.S)
        if sm:
            snip = clean(sm.group(1))
        out.append((title, snip, real_url(m.group(1))))
    return out, None


def extract_candidates(results):
    """从标题/摘要里抠出 (short_url, pwd, context)。"""
    found = {}
    for title, snip, src in results:
        blob = title + " " + snip
        links = list(re.finditer(r"pan\.baidu\.com/s/([A-Za-z0-9_\-]+)", blob, re.I))
        for m in links:
            sid = m.group(1)
            # 取窗口：优先紧跟链接的 80 字；只有一条链接时退化为整条摘要
            tail = blob[m.end():m.end() + 80]
            if not any(re.search(p, tail) for p in PWD_PATTERNS) and len(links) == 1:
                tail = blob
            pwd = None
            for pat in PWD_PATTERNS:
                pm = re.search(pat, tail)
                if pm:
                    pwd = pm.group(1)
                    break
            key = sid.lstrip("1") or sid
            item = found.setdefault(key, {
                "short_url": key,
                "full_url": "https://pan.baidu.com/s/" + sid,
                "pwd": None,
                "title": title,
                "snippet": snip[:160],
                "source": src,
                "score": 0,
            })
            if pwd and not item["pwd"]:
                item["pwd"] = pwd
    return list(found.values())


def score(item, title, year):
    """按标题命中、年份、画质关键词打分，用于把无关结果排到后面。"""
    blob = (item["title"] + " " + item["snippet"]).lower()
    s = 0
    core = re.sub(r"[《》\s]", "", title).lower()
    if core and core in re.sub(r"[《》\s]", "", blob):
        s += 50
    else:
        # 宽松命中：任一二字以上片段出现
        hits = sum(1 for i in range(len(core) - 1) if core[i:i + 2] in blob)
        s += min(hits * 8, 32)
    if year:
        if str(year) in blob:
            s += 30
        elif re.search(r"\((?:19|20)\d{2}\)", blob):
            s -= 25
    s += sum(6 for k in HIGH if k in blob)
    s -= sum(12 for k in LOW if k in blob)

    src = (item.get("source") or "").lower()
    for host, bonus in SRC_BONUS.items():
        if host in src:
            s += bonus
            break
    s -= sum(15 for k in SPAM if k in blob)

    if item["pwd"]:
        s += 10                     # 带提取码的才可能直接可用
    item["score"] = s
    return s


def run(title, year=None, limit=6, extra_queries=None, verbose=True):
    queries = [f"{title} 百度网盘", f"{title} pan.baidu.com 提取码"]
    if year:
        queries.insert(1, f"{title} {year} 百度网盘")
    if extra_queries:
        queries = list(extra_queries) + queries

    all_results, errors = [], []
    for i, q in enumerate(queries):
        if i:
            time.sleep(2)           # DDG 对连发有限流
        res, err = ddg_search(q)
        if err:
            errors.append(f"{q}: {err}")
            continue
        all_results.extend(res)
        if verbose:
            print(f"[query] {q} → {len(res)} 条", file=sys.stderr)
        # 第一批就有带码的命中，就不必再查
        if extract_candidates(all_results):
            break

    cands = extract_candidates(all_results)
    for c in cands:
        score(c, title, year)
    cands.sort(key=lambda x: (-x["score"], not x["pwd"]))
    return cands[:limit], errors


def main():
    ap = argparse.ArgumentParser(description="影视名 → 百度网盘分享候选（DDG 搜索，无 Cloudflare）")
    ap.add_argument("title", help="片名，如 空山灵雨")
    ap.add_argument("--year", type=int, help="年份，用于排除同名/重制版")
    ap.add_argument("--limit", type=int, default=6, help="最多返回几条候选")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args()

    cands, errors = run(args.title, args.year, args.limit)

    if args.json:
        print(json.dumps({"title": args.title, "year": args.year,
                          "candidates": cands, "errors": errors},
                         ensure_ascii=False, indent=2))
        return 0 if cands else 3

    if not cands:
        print(f"没搜到《{args.title}》的百度网盘候选。")
        for e in errors:
            print("  !", e)
        print("建议：换个片名（原名/别名/英文名），或用 WebSearch 兜底。")
        return 3

    print(f"《{args.title}》候选 {len(cands)} 条（按相关度排序，尚未验证有效性）：\n")
    for i, c in enumerate(cands, 1):
        print(f"{i}. [score {c['score']}] {c['title'][:60]}")
        print(f"   {c['full_url']}   提取码 {c['pwd'] or '未取到'}")
        if c["snippet"]:
            print(f"   {c['snippet'][:100]}")
        print()
    print("下一步：用 file_sharelink_verify 逐条验证，取第一条 errno=0 的转存。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
