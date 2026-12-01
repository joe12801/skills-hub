#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""百度网盘 → 可播放的 https 直链（复用本机 bdpan CLI 登录态，不转存）

═══ 和夸克那条路的区别 ═══

  夸克：免登录，拿到的是**转码流**（720p 左右、约 3 小时过期）。
  百度：要 bdpan CLI 已登录，拿到的是**原画直链**（dlink、约 8 小时过期）。

  两条路都**不需要转存**。百度这条之所以能做到，是因为 bdpan 的
  access_token 能直接调官方开放平台，而 dlink 只对「自己网盘里的文件」生效。

═══ 核心坑（不加这一行，链接就是废的）═══

  filemetas 返回的 dlink 直接请求会：

      403 {"error_code":31045,"error_msg":"user not exists"}

  **必须在末尾追加 `&access_token=<token>`** 才能下载。追加后：

      d.pcs.baidu.com → 302 → bdbl-cm00.baidupcs.com (CDN) → 206 video/mp4

  其它修法全部无效：加 Referer、换 host 到 pcs.baidu.com、改 chkbd=1。

═══ UA 兼容性（实测）═══

  pan.baidu.com / VLC / nPlayer / okhttp  → 200 / 206 ✅
  Mozilla/5.0 (iPhone; CPU iPhone OS 17_0) → 403 31326 ❌
  所以别用浏览器打开，播放器直接粘就行。

═══ 用法 ═══

  python bd_direct.py whoami
  python bd_direct.py ls /                    # 列目录
  python bd_direct.py ls / --video            # 只列视频
  python bd_direct.py link /1.mp4             # 出一条直链
  python bd_direct.py link 69909477819234 --json
  python bd_direct.py pick /                  # 在目录里挑一条小体积 1080p

  # 取 token（给别的脚本用）
  python bd_direct.py token
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

API = "https://pan.baidu.com/rest/2.0"
VIDEO_EXT = ("mp4", "mkv", "avi", "mov", "ts", "m4v", "flv", "wmv", "rmvb", "webm")
CFG_DIR = os.path.expanduser("~/.config/bdpan")
BIG_TAG = ("2160p", "4k", "uhd", "原盘", "remux", "bluray", "bdrip")


class BdError(Exception):
    pass


# ─────────────────────────── token ───────────────────────────

def load_token() -> str:
    """解密 bdpan 保存的 access_token（AES-GCM，密钥在同目录 .token_key）。"""
    cfg_path = os.path.join(CFG_DIR, "config.json")
    key_path = os.path.join(CFG_DIR, ".token_key")
    if not os.path.exists(cfg_path) or not os.path.exists(key_path):
        raise BdError(
            "没找到 bdpan 登录态。先安装并登录：\n"
            "  npx skills add https://github.com/baidu-netdisk/bdpan-storage/skills --skill baidu-drive\n"
            "  bash scripts/login.sh"
        )
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError:
        raise BdError("需要解密 token，请先 pip install cryptography")

    cfg = json.load(open(cfg_path, encoding="utf-8"))
    enc = (cfg.get("auth") or {}).get("access_token") or ""
    if not enc.startswith("enc:v1:"):
        raise BdError("token 格式不是预期的 enc:v1:，bdpan 版本可能变了")

    key = bytes.fromhex(open(key_path, encoding="utf-8").read().strip())
    raw = base64.b64decode(enc[len("enc:v1:"):])
    try:
        return AESGCM(key).decrypt(raw[:12], raw[12:], None).decode()
    except Exception as e:
        raise BdError(f"token 解密失败（{e}），去 bdpan 重新登录一次")


# ─────────────────────────── 请求 ───────────────────────────

def api(url: str, ua: str = "pan.baidu.com", timeout: int = 25) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": ua})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "ignore"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "ignore")
        try:
            return json.loads(body)
        except Exception:
            raise BdError(f"HTTP {e.code}: {body[:200]}")
    except urllib.error.URLError as e:
        raise BdError(f"网络错误：{e.reason}")


def whoami(token: str) -> dict:
    j = api(f"{API}/xpan/nas?method=uinfo&access_token={token}")
    if j.get("errno") not in (0, None):
        raise BdError(f"账号信息失败：errno={j.get('errno')} {j.get('errmsg') or ''}")
    j.pop("uk", None)   # 内部字段，不展示
    return j


def ls(token: str, path: str = "/", video_only: bool = False, limit: int = 200) -> list:
    q = urllib.parse.urlencode({
        "method": "list", "access_token": token,
        "dir": path, "order": "time", "limit": limit,
    })
    j = api(f"{API}/xpan/file?{q}")
    if j.get("errno") != 0:
        raise BdError(f"列目录失败：errno={j.get('errno')} {j.get('show_msg') or ''}")
    items = j.get("list") or []
    if video_only:
        items = [i for i in items
                 if not i.get("isdir")
                 and i.get("server_filename", "").rsplit(".", 1)[-1].lower() in VIDEO_EXT]
    return items


def metas(token: str, fsids: list) -> list:
    ids = ",".join(str(x) for x in fsids)
    q = urllib.parse.urlencode({"method": "filemetas", "access_token": token,
                                "dlink": "1", "fsids": f"[{ids}]"})
    j = api(f"{API}/xpan/multimedia?{q}")
    if j.get("errno") != 0:
        raise BdError(f"取文件信息失败：errno={j.get('errno')}")
    return j.get("list") or []


# ─────────────────────────── 工具 ───────────────────────────

def fname(m: dict) -> str:
    """list 用 server_filename，filemetas 用 filename，统一一下。"""
    return m.get("server_filename") or m.get("filename") or ""


def norm(m: dict) -> dict:
    return {
        "name": fname(m),
        "size": m.get("size") or 0,
        "path": m.get("path"),
        "fs_id": m.get("fs_id"),
        "dlink": m.get("dlink"),
    }


def playable(dlink: str, token: str) -> str:
    """dlink 必须追加 access_token 才能下载 —— 这是全流程最关键的一步。"""
    sep = "&" if "?" in dlink else "?"
    return f"{dlink}{sep}access_token={token}"


def human(n: float) -> str:
    n = float(n or 0)
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or u == "TB":
            return f"{int(n)}B" if u == "B" else f"{n:.1f}{u}"
        n /= 1024
    return f"{n:.1f}TB"


def resolve(token: str, target: str) -> dict:
    """fsid 或网盘路径 → 一条文件元信息（含 dlink）。"""
    if target.isdigit():
        got = metas(token, [int(target)])
        if not got:
            raise BdError(f"fsid {target} 没返回元信息（可能不属于当前账号）")
        return norm(got[0])

    path = target if target.startswith("/") else "/" + target
    parent, name = os.path.split(path)
    parent = parent or "/"
    for it in ls(token, parent, limit=1000):
        if it.get("server_filename") == name:
            if it.get("isdir"):
                raise BdError(f"{path} 是目录，请指定具体文件")
            return norm(it)
    raise BdError(f"在 {parent} 下找不到 {name}")


def score(name: str, size: int) -> tuple:
    """选片：命中 1080p 最优先，然后是别太大（4K/原盘退后），最后体积小的优先。"""
    low = name.lower()
    hit1080 = 1 if "1080" in low else 0
    big = -1 if any(t in low for t in BIG_TAG) else 0
    return (hit1080, big, -size)


def pick(token: str, path: str) -> dict:
    """在目录里挑一条最省事的视频。"""
    vids = ls(token, path, video_only=True, limit=500)
    if not vids:
        raise BdError(f"{path} 下没有视频文件")
    vids.sort(key=lambda x: score(x.get("server_filename", ""), x.get("size") or 0), reverse=True)
    best = vids[0]
    got = metas(token, [best["fs_id"]])
    if not got or not got[0].get("dlink"):
        raise BdError(f"{best['server_filename']} 没拿到 dlink")
    return norm(got[0])


# ─────────────────────────── 命令 ───────────────────────────

def cmd_token(args):
    print(load_token())


def cmd_whoami(args):
    j = whoami(load_token())
    print(f"账号：{j.get('baidu_name')}   网盘昵称：{j.get('netdisk_name') or '(无)'}")


def cmd_ls(args):
    items = ls(load_token(), args.path, video_only=args.video)
    if not items:
        print("(空)")
        return
    for i in items:
        kind = "DIR " if i.get("isdir") else "FILE"
        print(f"{kind} {human(i.get('size')):>9}  {i.get('server_filename')}  [{i.get('fs_id')}]")


def _emit(m: dict, token: str, as_json: bool):
    url = playable(m["dlink"], token)
    if as_json:
        print(json.dumps({
            "name": m["name"], "size": m["size"], "size_human": human(m["size"]),
            "path": m["path"], "fs_id": m["fs_id"], "url": url, "expires": "8h",
        }, ensure_ascii=False, indent=2))
    else:
        print(url)


def cmd_link(args):
    token = load_token()
    m = resolve(token, args.target)
    if not m.get("dlink"):
        got = metas(token, [m["fs_id"]])
        m["dlink"] = got[0].get("dlink") if got else None
    if not m.get("dlink"):
        raise BdError("没拿到 dlink")
    _emit(m, token, args.json)


def cmd_pick(args):
    token = load_token()
    m = pick(token, args.path)
    _emit(m, token, args.json)


def main() -> int:
    p = argparse.ArgumentParser(
        description="百度网盘直链（复用 bdpan 登录态，不转存）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="提示：Windows Git Bash 下传 / 路径要加 MSYS_NO_PATHCONV=1",
    )
    sub = p.add_subparsers(dest="cmd")

    sub.add_parser("token", help="打印 access_token").set_defaults(func=cmd_token)
    sub.add_parser("whoami", help="当前登录账号").set_defaults(func=cmd_whoami)

    a = sub.add_parser("ls", help="列目录")
    a.add_argument("path", nargs="?", default="/")
    a.add_argument("--video", action="store_true", help="只列视频")
    a.set_defaults(func=cmd_ls)

    b = sub.add_parser("link", help="输出一条直链")
    b.add_argument("target", help="fsid 或网盘路径")
    b.add_argument("--json", action="store_true")
    b.set_defaults(func=cmd_link)

    c = sub.add_parser("pick", help="在目录里挑一条小体积 1080p")
    c.add_argument("path", nargs="?", default="/")
    c.add_argument("--json", action="store_true")
    c.set_defaults(func=cmd_pick)

    args = p.parse_args()
    if not getattr(args, "func", None):
        p.print_help()
        return 1
    try:
        args.func(args)
        return 0
    except BdError as e:
        print(f"错误：{e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
