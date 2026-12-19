#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""夸克分享链接 → 内容清单 + 可播放 https 地址（零依赖，免登录）

配套 find_quark.py 使用：前者找候选，这个验证并交付。

═══ 能力边界（都是实测结论，不是推测）═══

  做得到 ✅  免登录取到分享里的**播放地址**（HLS / .m3u8）
             接口：GET /share/sharepage/video_preview
             只要 pwd_id + stoken + fid + fid_token，不要 Cookie。

  做不到 ❌  免登录取到**原始文件**的 OSS 直链（download_url）
             实测这些端点全部要登录态：
               /file/download              → 401 require login [share missing]
               /file/play                  → 401 require login [guest]
               /file/preview               → 401 require login [guest]
               /share/sharepage/save       → 401 require login [guest]
               /share/sharepage/download   → 404 端点不存在
             要原画只有一条路：用自己的夸克账号转存（见 --save / --cookie）。

═══ 播放地址的三个特征（决定了它怎么用）═══

  1. 约 3 小时过期（auth_key 里 x-ttl=10800）。不是永久外链。
  2. 是转码流，不是原盘。4K 原盘会被压到 1440x780 / 1~3 Mbps。
  3. 拉流**不需要任何请求头**（无 UA、无 Referer 也是 200），
     所以 nPlayer / VLC / PotPlayer / IINA 直接把 URL 粘进去就能播。

═══ 用法 ═══

  python quark_direct.py "https://pan.quark.cn/s/7186c279bacf"
  python quark_direct.py "https://pan.quark.cn/s/xxxx?pwd=1234" -n 1 -q
  python quark_direct.py "https://pan.quark.cn/s/xxxx" --match HDR
  python quark_direct.py "https://pan.quark.cn/s/xxxx" --json
  python quark_direct.py "https://pan.quark.cn/s/xxxx" --nplayer

  # 批量：给一串候选，只留下能验通的（配合 find_quark.py --json）
  python find_quark.py "沙丘" --json | python quark_direct.py --stdin --first

  # 要原画：用自己账号转存（需要 QUARK_COOKIE）
  python quark_direct.py "https://pan.quark.cn/s/xxxx" --save --cookie "..."
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

API = "https://drive-pc.quark.cn/1/clouddrive"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")

VIDEO_EXT = (".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".ts", ".m2ts",
             ".rmvb", ".webm", ".mpg", ".mpeg", ".m4v", ".rm", ".iso")


def setup_stdio() -> None:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            pass


class QuarkError(RuntimeError):
    pass


def human(n: Any) -> str:
    try:
        v = float(n)
    except (TypeError, ValueError):
        return "-"
    if v <= 0:
        return "-"
    for u in ("B", "KB", "MB", "GB", "TB"):
        if v < 1024 or u == "TB":
            return f"{v:.1f}{u}" if u != "B" else f"{int(v)}B"
        v /= 1024
    return "-"


def is_video(name: str) -> bool:
    return name.lower().endswith(VIDEO_EXT)


def parse_share(url: str) -> tuple[str, str]:
    url = url.strip()
    m = re.search(r"/s/([0-9a-zA-Z]+)", url)
    if not m:
        raise QuarkError("认不出这个链接，需要形如 https://pan.quark.cn/s/xxxxxxxx")
    pwd_id = m.group(1)

    passcode = ""
    q = urllib.parse.urlparse(url).query
    if q:
        vals = urllib.parse.parse_qs(q)
        for k in ("pwd", "passcode", "password"):
            if vals.get(k):
                passcode = vals[k][0]
                break
    if not passcode:
        m2 = re.search(r"提取码[:：\s]*([0-9a-zA-Z]{4})", url)
        if m2:
            passcode = m2.group(1)
    return pwd_id, passcode


# ---------------------------------------------------------------------------

def _request(path: str, params: dict[str, Any], body: dict[str, Any] | None = None,
             cookie: str = "", tries: int = 3) -> dict[str, Any]:
    p = {"pr": "ucpro", "fr": "pc", "uc_param_str": "",
         "__dt": random.randint(200, 9999), "__t": int(time.time() * 1000)}
    p.update(params)
    url = API + path + "?" + urllib.parse.urlencode(p)
    data = json.dumps(body).encode("utf-8") if body is not None else None

    headers = {
        "User-Agent": UA,
        "Referer": "https://pan.quark.cn/",
        "Accept": "application/json, text/plain, */*",
    }
    if body is not None:
        headers["Content-Type"] = "application/json"
    if cookie:
        headers["Cookie"] = cookie

    last: Exception | None = None
    for i in range(tries):
        req = urllib.request.Request(url, data=data, headers=headers,
                                     method="POST" if body is not None else "GET")
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                payload = json.loads(resp.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as exc:
            raw = ""
            try:
                raw = exc.read().decode("utf-8", "replace")
                payload = json.loads(raw)
            except Exception:  # noqa: BLE001
                payload = {}
            payload.setdefault("_http", exc.code)
            payload.setdefault("_raw", raw[:200])
        except (urllib.error.URLError, TimeoutError) as exc:
            last = exc
            if i < tries - 1:
                time.sleep(1.2 * (i + 1))
            continue

        status = payload.get("status")
        if status in (200, "200", None) and "_http" not in payload:
            return payload

        code = payload.get("code")
        msg = payload.get("message") or payload.get("msg") or payload.get("_raw") or ""
        if code == 41006 or "分享不存在" in str(msg):
            raise QuarkError("分享不存在或已失效（链接错了 / 被取消 / 过期）")
        if "提取码" in str(msg) or code in (41004, 41005):
            raise QuarkError(f"提取码不对：{msg}")
        if "require login" in str(msg):
            raise QuarkError(f"该接口需要登录态：{msg}")
        raise QuarkError(f"接口失败 status={status} code={code} {msg}")

    raise QuarkError(f"网络请求失败：{last}")


def get_stoken(pwd_id: str, passcode: str = "") -> str:
    j = _request("/share/sharepage/token", {},
                 {"pwd_id": pwd_id, "passcode": passcode or ""})
    tok = (j.get("data") or {}).get("stoken")
    if not tok:
        raise QuarkError("没拿到 stoken，分享可能已失效")
    return str(tok)


def list_dir(pwd_id: str, stoken: str, pdir_fid: str = "0") -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    page = 1
    while page <= 40:
        j = _request("/share/sharepage/detail", {
            "pwd_id": pwd_id, "stoken": stoken, "pdir_fid": pdir_fid,
            "force": "0", "_page": page, "_size": 100,
            "_sort": "file_type:asc,updated_at:desc",
        })
        items = (j.get("data") or {}).get("list") or []
        out.extend(items)
        total = (j.get("metadata") or {}).get("_total")
        if not items or (isinstance(total, int) and len(out) >= total):
            break
        page += 1
    return out


def walk(pwd_id: str, stoken: str, pdir_fid: str = "0",
         depth: int = 0, max_depth: int = 6) -> list[dict[str, Any]]:
    files: list[dict[str, Any]] = []
    for it in list_dir(pwd_id, stoken, pdir_fid):
        name = it.get("file_name") or ""
        if it.get("dir") or it.get("file_type") == 0:
            if depth < max_depth:
                for sub in walk(pwd_id, stoken, str(it.get("fid")), depth + 1, max_depth):
                    sub["_path"] = f"{name}/{sub.get('_path') or sub.get('file_name')}"
                    files.append(sub)
        else:
            it["_path"] = name
            files.append(it)
    return files


def preview(f: dict[str, Any], pwd_id: str, stoken: str) -> dict[str, Any]:
    """拿分享态视频的播放地址——整个工具的核心。"""
    j = _request("/share/sharepage/video_preview", {
        "pwd_id": pwd_id, "stoken": stoken,
        "fid": f["fid"], "fid_token": f.get("share_fid_token") or "",
    })
    d = j.get("data") or {}
    pi = d.get("play_info") or {}
    return {
        "ok": bool(pi.get("url")),
        "url": pi.get("url"),
        "format": pi.get("file_format") or pi.get("format"),
        "width": pi.get("width"),
        "height": pi.get("height"),
        "bitrate": pi.get("bitrate"),
        "play_size": pi.get("size"),
        "trans_status": d.get("trans_status"),
        "poster": d.get("preview_url"),
    }


def probe_url(url: str, timeout: int = 20) -> tuple[int, str, int]:
    """用不带任何请求头的方式 HEAD/GET 一下，确认播放器能直接拉。"""
    req = urllib.request.Request(url, method="GET")
    req.add_header("Range", "bytes=0-1023")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read(1024)
            return resp.status, resp.headers.get("Content-Type") or "", len(body)
    except urllib.error.HTTPError as exc:
        return exc.code, "", 0
    except Exception:  # noqa: BLE001
        return -1, "", 0


# ---------------------------------------------------------------------------

def transfer_and_link(pwd_id: str, stoken: str, fids: list[str],
                      tokens: list[str], cookie: str, to_dir: str = "/",
                      clean_after: bool = False) -> dict[str, Any]:
    """用自己的账号转存，再对转存后的文件取原画直链。

    需要 Cookie。这一步不是免登录能做的，但用的是**你自己的**账号，
    不需要分享者的账号。
    """
    if not cookie:
        raise QuarkError("转存取原画需要你自己的夸克 Cookie（浏览器 F12 复制）")

    save = _request("/share/sharepage/save", {}, {
        "fid_list": fids, "fid_token_list": tokens,
        "to_pdir_fid": to_dir, "pwd_id": pwd_id, "stoken": stoken,
        "pdir_fid": "0", "scene": "link",
    }, cookie=cookie)
    task = save.get("data") or {}
    task_id = task.get("task_id")
    if not task_id:
        raise QuarkError(f"转存没返回 task_id：{str(save)[:200]}")

    to_fids: list[str] = []
    for _ in range(30):                      # 异步任务，轮询到完成
        time.sleep(1.0)
        q = _request("/task", {"task_id": task_id, "retry_index": 1}, None, cookie=cookie)
        st = (q.get("data") or {}).get("status")
        if st == 2:                          # 2 = 完成
            to_fids = (q.get("data") or {}).get("save_as", {}).get("save_as_top_fids") or []
            break
        if st == 3:
            raise QuarkError(f"转存任务失败：{str(q)[:200]}")
    if not to_fids:
        raise QuarkError("转存超时或没拿到新 fid")

    dl = _request("/file/download", {}, {"fids": to_fids}, cookie=cookie)
    urls = [x.get("download_url") for x in (dl.get("data") or []) if x.get("download_url")]

    if clean_after and to_fids:
        try:                                  # 顺手删掉转存件，不占空间
            _request("/file/delete", {}, {"fids": to_fids, "dir": False}, cookie=cookie)
        except Exception:  # noqa: BLE001
            pass

    return {"urls": urls, "fids": to_fids}


# ---------------------------------------------------------------------------

def collect(pwd_id: str, stoken: str, match: str | None) -> tuple[list[dict[str, Any]], int]:
    """返回 (命中的视频, 该分享里的视频总数)。

    两个数都要返回：命中 0 条但总数 >0，说明是 --match 筛掉了，
    不能报「这个分享没有视频」——那会把 --match 写错的锅甩给资源。
    """
    vids = [f for f in walk(pwd_id, stoken) if is_video(f.get("file_name") or "")]
    total = len(vids)
    if match:
        kw = match.lower()
        vids = [f for f in vids if kw in (f.get("_path") or "").lower()]
    return vids, total


BIG_TAG = re.compile(r"2160p|4k|uhd|remux|原盘|bdrip.*iso", re.I)


def pick_one(recs: list[dict[str, Any]], prefer: str = "1080p",
             max_gb: float | None = None) -> dict[str, Any]:
    """从已探测过的结果里挑「最省事的一条」。

    排序依据是**播放流体积**（play_size），不是原文件体积。原因：
    夸克会重新转码，一部 30GB 的 4K 原盘转出来可能只有 250MB，而一部
    1.8GB 的"国内版"转出来反而有 960MB。你真正要下载/播放的是转码流，
    所以只有 play_size 才代表实际代价。

    这个优先级顺序：命中 1080p 命名 > 非 4K/原盘 > 播放流最小的。
    """
    ok = [r for r in recs if r.get("ok")]
    if not ok:
        return {}

    cand = ok
    if max_gb:
        limited = [r for r in cand if 0 < (r.get("size") or 0) <= max_gb * 1024 ** 3]
        if limited:
            cand = limited

    kw = (prefer or "").lower()

    def rank(r: dict[str, Any]) -> tuple:
        name = (r.get("file_name") or "").lower()
        return (
            1 if (kw and kw in name) else 0,
            0 if not BIG_TAG.search(name) else -1,
            -(r.get("play_size") or 0),
        )

    return max(cand, key=rank)



def _probe_one(f: dict[str, Any], pwd_id: str, stoken: str,
               verify: bool, quiet: bool) -> dict[str, Any]:
    """探测单个文件，统一成 rec 结构。失败也返回 rec，便于统一排序/输出。"""
    name = f.get("_path") or f.get("file_name")
    try:
        pv = preview(f, pwd_id, stoken)
    except QuarkError as exc:
        if not quiet:
            print(f"[×] {name}：{exc}", file=sys.stderr)
        return {"file_name": name, "ok": False, "error": str(exc)}

    if not pv["ok"]:
        if not quiet:
            print(f"[…] {name}：还在转码，稍后重试", file=sys.stderr)
        return {"file_name": name, "ok": False,
                "error": f"未转码完成（trans_status={pv['trans_status']}）"}

    rec = {
        "file_name": name,
        "ok": True,
        "size": f.get("size"),
        "size_human": human(f.get("size")),
        "play_url": pv["url"],
        "play_size": pv.get("play_size"),
        "resolution": (f"{pv['width']}x{pv['height']}" if pv.get("width") else "-"),
        "bitrate_kbps": round(pv.get("bitrate") or 0, 1),   # 单位已是 kbps
        "play_size_human": human(pv.get("play_size")),
        "format": pv.get("format"),
        "duration": pv.get("duration"),
        "poster": pv.get("poster"),
    }
    if verify:
        code, ct, n = probe_url(pv["url"])
        rec["probe"] = {"http": code, "ctype": ct, "bytes": n}
        rec["ok"] = code == 200
    return rec


def cmd_play(args: argparse.Namespace) -> int:
    pwd_id, passcode = parse_share(args.url)
    stoken = get_stoken(pwd_id, passcode)
    files, total = collect(pwd_id, stoken, args.match)

    if not files:
        if total and args.match:
            print(f"这个分享里有 {total} 个视频，但没有一个路径含「{args.match}」。",
                  file=sys.stderr)
            print("去掉 --match 或换个词再试。", file=sys.stderr)
        else:
            print("这个分享里没有可播放的视频文件。", file=sys.stderr)
            print("（video_preview 接口只对视频生效，文档/压缩包/音频都拿不到）",
                  file=sys.stderr)
        return 4

    one = getattr(args, "one", False)
    results: list[dict[str, Any]] = []

    if one:
        # --one 必须先探测全部：体积要按转码后的 play_size 比，
        # 而这只有调用过 video_preview 才知道。先截断再挑会选错。
        for f in files:
            results.append(_probe_one(f, pwd_id, stoken, args.verify, args.quiet))
        best = pick_one(results, getattr(args, "prefer", "1080p"),
                        getattr(args, "max_gb", None))
        if not best:
            print("所有视频都取不到播放地址。", file=sys.stderr)
            return 5
        results = [best]
    else:
        if args.n:
            files = files[:args.n]
        for f in files:
            results.append(_probe_one(f, pwd_id, stoken, args.verify, args.quiet))

    if args.json:
        print(json.dumps({"share": pwd_id, "passcode": bool(passcode),
                          "results": results}, ensure_ascii=False, indent=2))
        return 0 if any(r.get("ok") for r in results) else 5

    if args.quiet:
        for r in results:
            if r.get("ok") and r.get("play_url"):
                print(r["play_url"])
        return 0 if any(r.get("ok") for r in results) else 5

    good = [r for r in results if r.get("ok")]
    print(f"分享 ID：{pwd_id}  （{'带提取码' if passcode else '无提取码'}）")
    if one and files:
        print(f"从 {len(files)} 个视频里挑出 1 条（优先小体积 1080p）\n")
    else:
        print(f"可播视频 {len(good)}/{len(results)} 个\n")

    for i, r in enumerate(results, 1):
        if not r.get("ok"):
            print(f"{i}. [不可用] {r['file_name']}")
            print(f"   {r.get('error')}\n")
            continue
        print(f"{i}. {r['file_name']}")
        print(f"   原文件 {r['size_human']}  →  播放流 {r['play_size_human']}  "
              f"{r['resolution']}  {r['bitrate_kbps']}kbps  {r['format'] or ''}")
        if r.get("probe"):
            p = r["probe"]
            print(f"   连通性 HTTP {p['http']}  {p['ctype']}")
        print(f"   {r['play_url']}")
        if args.nplayer:
            q = urllib.parse.quote(r["play_url"], safe="")
            print(f"   nplayer://{q}")
        print()

    if good:
        print("提示：地址带签名，约 3 小时后失效，重跑本命令即可刷新。")
        print("      拿到的是转码流（1440x780 左右），不是原盘画质。")
    return 0 if good else 5


def cmd_ls(args: argparse.Namespace) -> int:
    pwd_id, passcode = parse_share(args.url)
    stoken = get_stoken(pwd_id, passcode)

    def show(pdir: str, depth: int) -> None:
        for it in list_dir(pwd_id, stoken, pdir):
            name = it.get("file_name") or ""
            is_dir = it.get("dir") or it.get("file_type") == 0
            pad = "  " * depth
            if is_dir:
                print(f"{pad}[D] {name}/")
                if depth < 4:
                    show(str(it.get("fid")), depth + 1)
            else:
                tag = "视频" if is_video(name) else "    "
                print(f"{pad}[F] {name}  {human(it.get('size'))}  {tag}")

    print(f"分享 ID：{pwd_id}  （{'带提取码' if passcode else '无提取码'}）\n")
    show("0", 0)
    return 0


def cmd_save(args: argparse.Namespace) -> int:
    cookie = args.cookie or os.environ.get("QUARK_COOKIE", "")
    if not cookie:
        print("需要 QUARK_COOKIE 环境变量，或 --cookie 传入。", file=sys.stderr)
        return 2
    pwd_id, passcode = parse_share(args.url)
    stoken = get_stoken(pwd_id, passcode)
    files, _total = collect(pwd_id, stoken, args.match)
    if not files:
        print("没找到视频文件。", file=sys.stderr)
        return 4
    f = files[0]
    out = transfer_and_link(
        pwd_id, stoken, [f["fid"]], [f.get("share_fid_token") or ""],
        cookie, to_dir=args.to_dir, clean_after=args.clean)
    for u in out["urls"]:
        print(u)
    return 0 if out["urls"] else 5


def cmd_stdin(args: argparse.Namespace) -> int:
    """从 find_quark.py --json 的管道里读候选，逐个验证到第一个能用为止。"""
    try:
        data = json.load(sys.stdin)
    except ValueError:
        print("stdin 不是合法 JSON（应来自 find_quark.py --json）", file=sys.stderr)
        return 2

    cands = data.get("candidates") or data.get("results") or []
    if not cands:
        print("stdin 里没有候选。", file=sys.stderr)
        return 3

    limit = args.limit or len(cands)
    for i, c in enumerate(cands[:limit], 1):
        url = c.get("url") or c.get("play_url") or ""
        if not url:
            continue
        if c.get("pwd") and "pwd=" not in url:
            url = f"{url}?pwd={c['pwd']}"
        print(f"[{i}/{min(limit, len(cands))}] 验证 {url}", file=sys.stderr)
        try:
            pwd_id, passcode = parse_share(url)
            stoken = get_stoken(pwd_id, passcode)
            files, total = collect(pwd_id, stoken, args.match)
        except QuarkError as exc:
            print(f"      × {exc}", file=sys.stderr)
            continue

        if not files:
            if total:
                print(f"      × --match 筛掉了（该分享有 {total} 个视频）",
                      file=sys.stderr)
            else:
                print("      × 能打开但没有视频", file=sys.stderr)
            continue

        if getattr(args, "one", False):
            # 先全量探测，再按转码后的 play_size 挑——不能拿原始文件体积累比。
            recs = [_probe_one(f, pwd_id, stoken, False, False) for f in files]
            best = pick_one(recs, getattr(args, "prefer", "1080p"),
                            getattr(args, "max_gb", None))
            if not best:
                print("      × 所有视频都取不到播放地址", file=sys.stderr)
                continue
            rec = {
                "file_name": best["file_name"],
                "share": pwd_id, "source_url": url,
                "size_human": best["size_human"],
                "play_size_human": best["play_size_human"],
                "resolution": best["resolution"],
                "bitrate_kbps": best["bitrate_kbps"],
                "play_url": best["play_url"],
                "ok": True,
            }
        else:
            f = files[0]
            try:
                pv = preview(f, pwd_id, stoken)
            except QuarkError as exc:
                print(f"      × {exc}", file=sys.stderr)
                continue
            if not pv["ok"]:
                print("      × 未转码完成", file=sys.stderr)
                continue

            rec = {
                "file_name": f.get("_path") or f.get("file_name"),
                "share": pwd_id, "source_url": url,
                "size_human": human(f.get("size")),
                "play_size_human": human(pv.get("play_size")),
                "resolution": f"{pv['width']}x{pv['height']}" if pv.get("width") else "-",
                "bitrate_kbps": round(pv.get("bitrate") or 0, 1),
                "play_url": pv["url"],
                "ok": True,
            }
        print(f"      √ 可用：{rec['file_name']}", file=sys.stderr)
        if args.json:
            print(json.dumps(rec, ensure_ascii=False, indent=2))
        else:
            print(rec["play_url"])
        if args.first:
            return 0

    print("所有候选都验不通。", file=sys.stderr)
    return 5


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--match", help="只处理路径含该词的文件，如 --match HDR")
    common.add_argument("--json", action="store_true", help="JSON 输出")
    common.add_argument("-q", "--quiet", action="store_true", help="只输出 URL")
    common.add_argument("--nplayer", action="store_true", help="附带 nplayer:// 唤起链接")

    p = argparse.ArgumentParser(
        prog="quark_direct.py",
        description="夸克分享链接 → 内容清单 + 可播放 https 地址（免登录）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "例子：\n"
            '  python quark_direct.py "https://pan.quark.cn/s/7186c279bacf"\n'
            '  python quark_direct.py "https://pan.quark.cn/s/xxxx?pwd=1234" -n 1 -q\n'
            '  python find_quark.py "沙丘" --json | python quark_direct.py --stdin --first\n'
        ),
    )

    sub = p.add_subparsers(dest="cmd")

    sp = sub.add_parser("play", parents=[common], help="取播放地址（默认）")
    sp.add_argument("url")
    sp.add_argument("-n", type=int, default=0, help="只处理前 N 个视频")
    sp.add_argument("--one", action="store_true",
                    help="只挑一条最省事的（优先 1080p、避开 4K/原盘、体积小）")
    sp.add_argument("--prefer", default="1080p", help="--one 时优先匹配的画质词")
    sp.add_argument("--max-gb", type=float, default=None,
                    help="--one 时忽略超过该体积（GB）的候选")
    sp.add_argument("--verify", action="store_true", help="顺带探测地址连通性")
    sp.set_defaults(func=cmd_play)

    sp = sub.add_parser("ls", parents=[common], help="列目录")
    sp.add_argument("url")
    sp.set_defaults(func=cmd_ls)

    sp = sub.add_parser("save", parents=[common], help="转存到自己网盘并取原画直链")
    sp.add_argument("url")
    sp.add_argument("--cookie", help="夸克 Cookie（或用 QUARK_COOKIE 环境变量）")
    sp.add_argument("--to-dir", default="0", help="转存目标目录 fid，0=根目录")
    sp.add_argument("--clean", action="store_true", help="拿到链接后删掉转存件")
    sp.add_argument("-n", type=int, default=1)
    sp.set_defaults(func=cmd_save)

    sp = sub.add_parser("stdin", parents=[common],
                        help="从 find_quark.py --json 读候选并逐个验证")
    sp.add_argument("--stdin", action="store_true", help=argparse.SUPPRESS)
    sp.add_argument("--first", action="store_true", help="验通第一条就退出")
    sp.add_argument("--one", action="store_true",
                    help="每个分享里只挑一条最省事的（优先 1080p）")
    sp.add_argument("--prefer", default="1080p")
    sp.add_argument("--max-gb", type=float, default=None)
    sp.add_argument("--limit", type=int, default=0, help="最多试几条")
    sp.add_argument("-n", type=int, default=0)
    sp.set_defaults(func=cmd_stdin)

    return p


def main(argv: list[str] | None = None) -> int:
    setup_stdio()
    argv = list(sys.argv[1:] if argv is None else argv)

    # 允许 `quark_direct.py "<url>"` 这种省略子命令的写法
    if not argv or argv[0] not in ("play", "ls", "save", "stdin", "-h", "--help"):
        argv = ["play"] + argv

    p = build_parser()
    args = p.parse_args(argv)
    if not getattr(args, "func", None):
        p.print_help()
        return 0
    for attr, default in (("json", False), ("quiet", False),
                          ("nplayer", False), ("match", None),
                          ("one", False), ("prefer", "1080p"), ("max_gb", None)):
        if not hasattr(args, attr):
            setattr(args, attr, default)
    try:
        return int(args.func(args) or 0)
    except QuarkError as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        return 3
    except KeyboardInterrupt:
        print("\n已中断", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
