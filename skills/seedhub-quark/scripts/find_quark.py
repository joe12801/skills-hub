#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""片名 → 夸克网盘分享候选（零依赖，只走 HTTP）

数据源：lovebits.uk（"小小千"资源站）的三个聚合接口。
它本身是个多网盘资源索引站，同一条记录里常常同时挂着百度、
夸克、迅雷、阿里的链接，我们只挑夸克那几条。

═══ 为什么用这个站而不是搜索引擎 ═══

DuckDuckGo / Google 的摘要里确实会带网盘链接，但这里是国内环境，
DDG 的 HTML 端点经代理基本连不上（Tunnel 502），而且夸克分享的
索引量远小于百度。这个站的接口是纯 JSON、单次 POST、无验证码、
无 Cloudflare 挑战（站点在 CF 后面但接口不做浏览器校验）。

═══ 三个可用接口（已实测）═══

  /v/api/getDyfx     数据最全，一条记录里多网盘混排     ← 主力
  /v/api/getJuzi     橘子源，标注较清楚（会写 "（夸克）"）
  /v/api/getTTZJB    条数少但偶有独有资源

其余 getTop / getGirls / getXiaoy 返回空列表；getGang / getGGang
是 404（前端仍在调，后端已下线）；getSingle* 需要额外 id 参数，
这里用不上。

═══ 鉴权 ═══

只要一个公开 token（默认 xiaoqian，来自前端 JS 里的搜索跳转逻辑），
**不需要登录账号、不需要 Cookie**。token 缺失时接口返回
{"status":false,"msg":"此链接失效，请重新获取"}，别被这句话误导成
"站点挂了"——它其实是缺 token。

═══ 用法 ═══

  python find_quark.py "沙丘"
  python find_quark.py "庆余年" --year 2019
  python find_quark.py "沙丘" --json
  python find_quark.py "沙丘" --verify          # 顺带验证链接是否可打开

只负责"找到候选"。链接是否真能打开、里面是不是这部片，交给
quark_direct.py 负责（它同时会给出可播放地址）。
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

SITE = "https://lovebits.uk"
DEFAULT_TOKEN = "xiaoqian"
ENDPOINTS = ("getDyfx", "getJuzi", "getTTZJB")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")

# 夸克分享链接：pan.quark.cn/s/xxxxxxxx（12 位十六进制，但别写死长度）
QUARK_RE = re.compile(r"pan\.quark\.cn/s/([0-9a-zA-Z]+)", re.I)
BAIDU_RE = re.compile(r"pan\.baidu\.com/s/([0-9a-zA-Z_\-]+)", re.I)
XUNLEI_RE = re.compile(r"pan\.xunlei\.com/s/([0-9a-zA-Z_\-]+)", re.I)

# 提取码写法：紧跟在夸克链接后面的「提取码：abcd」「?pwd=abcd」
PWD_RES = (
    re.compile(r"(?:提取码|密码|访问码|口令)\s*[:：=]?\s*([A-Za-z0-9]{4})(?![A-Za-z0-9])"),
    re.compile(r"[?&]pwd=([A-Za-z0-9]{4})(?![A-Za-z0-9])"),
)

HIGH = ("4k", "2160", "1080", "720", "remux", "原盘", "蓝光", "bluray",
        "hdr", "中字", "字幕", "国语", "双语", "高码", "杜比", "dv")
LOW = ("预告", "花絮", "枪版", "ts版", "抢先", "解说", "剪辑", "混剪")
# 片名泛化时最容易被游戏/软件/教程蹭上
OFFTOPIC = ("游戏", "破解", "免安装", "单机", "绿色版", "汉化", "安卓", "apk",
            "模组", "补丁", "攻略", "修改器", "教程", "课程", "软件", "插件")
SPAM = ("点击链接", "获取完整", "扫码", "关注公众号", "加微信", "付费", "代下")


def setup_stdio() -> None:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            pass


def http_post(url: str, form: dict[str, str], timeout: int = 25) -> str:
    data = urllib.parse.urlencode(form).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST", headers={
        "User-Agent": UA,
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        "X-Requested-With": "XMLHttpRequest",
        "Origin": SITE,
        "Referer": f"{SITE}/app/index.php?id=test",
        "Accept": "application/json, text/javascript, */*; q=0.01",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "replace")


def clean(s: str) -> str:
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    return re.sub(r"\s+", " ", s).strip()


def parse_pwd(text: str) -> str | None:
    for pat in PWD_RES:
        m = pat.search(text)
        if m:
            return m.group(1)
    return None


def split_records(payload: dict) -> list[dict]:
    """从接口返回里取出 (标题, 正文) 记录。

    三种接口的字段略有差异：
      getDyfx  → [{id, answer}]
      getJuzi   → [{question, answer, copyText?}]
      getTTZJB  → [{question, answer}]
    answer 里的换行被前端替换成 <br> 或 "↵"，这里统一还原成换行。
    """
    out = []
    for it in (payload.get("list") or []):
        body = it.get("answer") or it.get("copyText") or ""
        body = clean(str(body).replace("↵", "\n").replace("<br>", "\n"))
        title = clean(str(it.get("question") or ""))
        out.append({
            "id": it.get("id"),
            "title": title,
            "body": body,
            "views": it.get("view_count"),
        })
    return out


def extract(records: list[dict]) -> list[dict]:
    """把记录拆成一条条夸克候选，并尝试就近取提取码。

    提取码取证要小心：一条记录里常同时挂着百度/迅雷/夸克三家链接，
    各家提取码各不相同。规则是——只在**本链接到下一个任意网盘链接**
    之间找码，绝不跨到别家去；找不到就宁可留空（夸克大部分分享无码）。
    """
    found: dict[str, dict] = {}
    for rec in records:
        body, title = rec["body"], rec["title"]
        blob = f"{title}\n{body}"
        all_links = sorted(
            [(m.start(), m.end()) for m in
             list(QUARK_RE.finditer(blob)) + list(BAIDU_RE.finditer(blob))
             + list(XUNLEI_RE.finditer(blob))]
        )
        for m in QUARK_RE.finditer(blob):
            sid = m.group(1)
            # 本链接之后、下一个网盘链接之前的窗口
            nxt = min([s for s, _ in all_links if s > m.end()] or [len(blob)])
            slot = blob[m.end():min(nxt, m.end() + 100)]
            # 只在本链接之后找码。前面那段坚决不取——实测「BD…XL…?pwd=i6jm#
            # KK：https://pan.quark.cn/…」这种排版里，链接前的码属于迅雷。
            pwd = parse_pwd(slot)

            item = found.setdefault(sid, {
                "share_id": sid,
                "url": f"https://pan.quark.cn/s/{sid}",
                "pwd": None,
                "record_title": title,
                "label": "",
                "body": body[:400],
                "sources": [],
                "score": 0,
            })
            if pwd and not item["pwd"]:
                item["pwd"] = pwd
            if rec["id"] and rec["id"] not in item["sources"]:
                item["sources"].append(rec["id"])

            # 标注「（夸克）」「KK：」这类标签时，取行首到链接前的那段作为标题
            if not item["label"]:
                line_start = blob.rfind("\n", 0, m.start()) + 1
                seg = clean(blob[line_start:m.start()])
                if re.search(r"夸克|KK", seg, re.I):
                    seg = re.sub(r"https?://\S*", "", seg)          # 去掉残留 URL
                    seg = re.sub(r"(?:KK|夸克)\s*[:：]?", "", seg, flags=re.I)
                    seg = re.sub(r"(?:链接|地址|网盘)\s*[:：]?", "", seg)
                    seg = re.sub(r"\s+", " ", seg).strip(" :：-|｜、")
                    seg = re.sub(r"[（(]\s*[)）]", "", seg).strip()   # 空括号
                    if 1 < len(seg) <= 34:
                        item["label"] = seg
    return list(found.values())


def score(item: dict, title: str, year: int | None) -> int:
    blob = f"{item['record_title']} {item['label']} {item['body']}".lower()
    s = 0
    core = re.sub(r"[《》\s]", "", title).lower()
    flat = re.sub(r"[《》\s]", "", blob)

    if core and core in flat:
        s += 50
        # 片名后紧跟汉字往往是被蹭词头（英雄→英雄连、沙丘→沙丘虫暴）
        tails = [flat[m.end():m.end() + 1] for m in re.finditer(re.escape(core), flat)]
        if tails and all(re.match(r"[\u4e00-\u9fa5]", t or " ") for t in tails):
            s -= 22
    else:
        pairs = sum(1 for i in range(len(core) - 1) if core[i:i + 2] in blob)
        s += min(pairs * 8, 32)

    if year:
        if str(year) in blob:
            s += 30
        elif re.search(r"\((?:19|20)\d{2}\)", blob):
            s -= 20

    s += sum(5 for k in HIGH if k in blob)
    s -= sum(10 for k in LOW if k in blob)
    s -= sum(18 for k in OFFTOPIC if k in blob)
    s -= sum(14 for k in SPAM if k in blob)

    if item["pwd"]:
        s += 6
    if item["label"]:
        s += 8                      # 明确标了夸克的多半是真分享
    if len(item["sources"]) > 1:
        s += 6                      # 多个源都收录，说明流传较广、失效概率低

    item["score"] = s
    return s


def search(keyword: str, token: str = DEFAULT_TOKEN,
           endpoints: tuple[str, ...] = ENDPOINTS,
           verbose: bool = True) -> tuple[list[dict], list[str]]:
    records, errors = [], []
    for ep in endpoints:
        url = f"{SITE}/v/api/{ep}"
        try:
            raw = http_post(url, {"name": keyword, "token": token})
            if '<!DOCTYPE' in raw[:60] or raw.lstrip().startswith("<"):
                errors.append(f"{ep}: 该接口已下线（返回 HTML 404）")
                continue
            payload = json.loads(raw)
            if payload.get("status") is False:
                errors.append(f"{ep}: {payload.get('msg') or '接口拒绝'}")
                continue
            got = split_records(payload)
            records.extend(got)
            if verbose:
                n_q = len(QUARK_RE.findall(" ".join(r["body"] for r in got)))
                print(f"[{ep}] {len(got)} 条记录 / {n_q} 个夸克链接",
                      file=sys.stderr)
        except urllib.error.HTTPError as exc:
            errors.append(f"{ep}: HTTP {exc.code}")
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            errors.append(f"{ep}: {exc}")
        time.sleep(0.6)             # 别把人家站打疼

    cands = extract(records)
    for c in cands:
        score(c, keyword, None)
    cands.sort(key=lambda x: (-x["score"], x["url"]))
    return cands, errors


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser(
        description="片名 → 夸克网盘分享候选（lovebits.uk 聚合接口，免登录）")
    ap.add_argument("title", help="片名，如 沙丘 / 庆余年")
    ap.add_argument("--year", type=int, help="年份，用于把同名/重制版排后")
    ap.add_argument("--token", default=os.environ.get("LOVEBITS_TOKEN", DEFAULT_TOKEN),
                    help=f"站点 token，默认 {DEFAULT_TOKEN}")
    ap.add_argument("--endpoint", action="append",
                    help="只查指定接口，可重复，如 --endpoint getJuzi")
    ap.add_argument("--limit", type=int, default=15)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    eps = tuple(args.endpoint) if args.endpoint else ENDPOINTS
    cands, errors = search(args.title, args.token, eps)

    if args.year:
        for c in cands:
            score(c, args.title, args.year)
        cands.sort(key=lambda x: (-x["score"], x["url"]))

    cands = cands[:args.limit]

    if args.json:
        print(json.dumps({"title": args.title, "year": args.year,
                          "count": len(cands), "candidates": cands,
                          "errors": errors}, ensure_ascii=False, indent=2))
        return 0 if cands else 3

    if not cands:
        print(f"没搜到《{args.title}》的夸克分享。")
        for e in errors:
            print("  !", e)
        print("\n建议：换别名/英文名再试；或把关键词缩短（接口按名称模糊匹配）。")
        return 3

    print(f"《{args.title}》夸克候选 {len(cands)} 条"
          f"（按相关度排序，尚未验证有效性）：\n")
    for i, c in enumerate(cands, 1):
        tag = f"  «{c['label']}»" if c["label"] else ""
        print(f"{i}. [score {c['score']}] {c['record_title'][:56]}{tag}")
        print(f"   {c['url']}" + (f"   提取码 {c['pwd']}" if c["pwd"] else ""))
        print(f"   {c['body'][:110]}")
        print()
    print("下一步：逐条用 quark_direct.py 验证，能验通的第一条就是可用资源：")
    print(f'  python quark_direct.py "{cands[0]["url"]}"')
    return 0


if __name__ == "__main__":
    sys.exit(main())
