# -*- coding: utf-8 -*-
"""迅雷云盘（pan.xunlei.com）匿名只读探测 —— 纯 HTTP，不需要登录。

能力：
  - 校验分享链接是否有效（分享状态 / 提取码 / 过期时间）
  - 列出分享内文件树（文件名、大小、是否目录，默认递归 2 层）
  - 批量校验候选链接（可直接吃 seedhub_links.py --json 的输出）

原理：
  api-pan.xunlei.com 要求每个请求带 x-device-id 与 x-captcha-token。
  网页端（client_id=Xqp0kJBXWhwaTpB6）的 captcha_token 可由
  POST https://xluser-ssl.xunlei.com/v1/shield/captcha/init 自签获得：
    captcha_sign = "1." + md5 链( client_id + client_version + "pan.xunlei.com"
                                  + device_id + timestamp_ms )  共 14 层盐
  拿到的是 700+ 字符的「长 token」（含服务端 client info），匿名即可查分享。
  token 约 5 分钟有效，进程内缓存复用；过期自动重取。

用法：
  python xunlei_direct.py ls "https://pan.xunlei.com/s/VPxxx?pwd=abcd"
  python xunlei_direct.py ls "https://pan.xunlei.com/s/VPxxx?pwd=abcd" --depth 3 --json
  python xunlei_direct.py check "url1" "url2" ...
  python xunlei_direct.py check --from-json candidates.json
"""
import argparse
import hashlib
import json
import re
import sys
import time
import uuid
from urllib.parse import parse_qs, urlparse

from curl_cffi import requests

CLIENT_ID = "Xqp0kJBXWhwaTpB6"
CLIENT_VERSION = "1.92.80"
PKG_NAME = "pan.xunlei.com"
CAPTCHA_URL = "https://xluser-ssl.xunlei.com/v1/shield/captcha/init"
API_BASE = "https://api-pan.xunlei.com"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/139.0.0.0 Safari/537.36")

# 网页端 captcha_sign 的 14 层盐链（顺序敏感，来自对 pan.xunlei.com 前端
# getPubKeySignUtil 的逆向，2026-12 实测有效）
SALTS = [
    "6rD7", "Mz2t5AGjgtLIx", "TZzn05nwcFz", "oxBSe3XKUAsLII0UXV5Q193a7", "",
    "GuJXCiMjeJD5c", "cjGTA6KSD2p3WmOF1z59HiYnmBl3+y7uSJGOr", "zN61",
    "Q+YIIF4xhxfW8kac1BxW32+Bulr/9FBuXUos0",
    "YTErxZcQu5hxG6/xT0CzCQ0IsnfZmizWX", "TK/BPB4YhRXyaPkyb1YM", "+",
    "4WgGImLAtlEd1Puth1eTkeqc/jwDllMiVg", "D15c3uVVOaRgOLAGH",
]

# 分享状态 -> 中文说明
STATUS_TEXT = {
    "OK": "有效",
    "SENSITIVE_RESOURCE": "敏感资源（迅雷已拦截，匿名打不开，转存/分享也会失败）",
    "DELETED": "已删除",
    "EXPIRED": "已过期",
    "CANCELED": "已取消分享",
    "CANCELLED": "已取消分享",
    "NOT_FOUND": "分享不存在",
    "PASS_CODE_EMPTY": "需要提取码",
    "PASS_CODE_ERROR": "提取码错误",
}


def parse_share(url):
    """解析分享链接 -> (share_id, pass_code)。"""
    m = re.search(r"pan\.xunlei\.com/s/([A-Za-z0-9_-]+)", url or "")
    if not m:
        return "", ""
    qs = parse_qs(urlparse(url).query)
    pwd = (qs.get("pwd") or qs.get("code") or qs.get("pass_code") or [""])[0]
    return m.group(1), pwd


def human_size(n):
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return ("%.2f%s" % (n, unit)) if unit != "B" else ("%d B" % n)
        n /= 1024.0


class XunleiAnon:
    """匿名只读客户端（自动管理 device_id 与 captcha_token）。"""

    def __init__(self, device_id=None):
        self.device_id = device_id or uuid.uuid4().hex
        self.session = requests.Session(impersonate="chrome")
        self._token = ""
        self._token_exp = 0.0

    # ---------- captcha ----------
    def _sign(self, ts_ms):
        h = CLIENT_ID + CLIENT_VERSION + "pan.xunlei.com" + self.device_id + ts_ms
        for salt in SALTS:
            h = hashlib.md5((h + salt).encode("utf-8")).hexdigest()
        return "1." + h

    def captcha_token(self, force=False):
        if not force and self._token and time.time() < self._token_exp:
            return self._token
        ts = str(int(time.time() * 1000))
        body = {
            "client_id": CLIENT_ID,
            "action": "get:/drive/v1/share",
            "device_id": self.device_id,
            "meta": {
                "username": "", "phone_number": "", "email": "",
                "package_name": PKG_NAME,
                "client_version": CLIENT_VERSION,
                "captcha_sign": self._sign(ts),
                "timestamp": ts,
                "user_id": "",
            },
        }
        r = self.session.post(CAPTCHA_URL, json=body,
                              headers={"User-Agent": UA}, timeout=20)
        if r.status_code != 200:
            raise RuntimeError("captcha/init HTTP %s: %s" % (r.status_code, r.text[:200]))
        d = r.json()
        tok = d.get("captcha_token") or ""
        if not tok:
            raise RuntimeError("captcha/init 未返回 captcha_token: %s" % r.text[:200])
        self._token = tok
        self._token_exp = time.time() + min(int(d.get("expires_in") or 280), 280) - 15
        return tok

    def _headers(self):
        return {
            "x-client-id": CLIENT_ID,
            "x-device-id": self.device_id,
            "x-captcha-token": self.captcha_token(),
            "User-Agent": UA,
            "Origin": "https://pan.xunlei.com",
            "Referer": "https://pan.xunlei.com/",
        }

    # ---------- api ----------
    def _get(self, path, params):
        r = self.session.get(API_BASE + path, params=params,
                             headers=self._headers(), timeout=20)
        try:
            data = r.json()
        except Exception:
            data = {"error": "non_json", "raw": r.text[:200]}
        return r.status_code, data

    def share_info(self, sid, pwd=""):
        """GET /drive/v1/share -> 原始响应。"""
        return self._get("/drive/v1/share", {
            "share_id": sid, "pass_code": pwd, "limit": 100})

    def detail(self, sid, pass_code_token, parent_id):
        """GET /drive/v1/share/detail -> 子目录列表。"""
        return self._get("/drive/v1/share/detail", {
            "share_id": sid, "pass_code_token": pass_code_token,
            "parent_id": parent_id, "limit": 100})

    def tree(self, url, depth=2):
        """完整探测一条分享，返回结构化结果。"""
        sid, pwd = parse_share(url)
        if not sid:
            return {"ok": False, "status": "BAD_URL", "sid": "", "pwd": "",
                    "url": url, "files": [], "msg": "不是合法的迅雷分享链接"}
        try:
            code, d = self.share_info(sid, pwd)
        except Exception as e:
            return {"ok": False, "status": "ERROR", "sid": sid, "pwd": pwd,
                    "url": url, "files": [], "msg": "请求失败: %s" % str(e)[:120]}
        status = d.get("share_status") or ("HTTP_%s" % code if code != 200 else "EMPTY")
        res = {"ok": False, "status": status, "sid": sid, "pwd": pwd, "url": url,
               "http": code, "title": d.get("title", ""), "files": [],
               "file_num": d.get("file_num"), "expire": d.get("expiration_left"),
               "user": (d.get("user_info") or {}).get("nickname", "")}
        if code != 200 or status != "OK":
            desc = d.get("error_description") or d.get("error") or ""
            res["msg"] = STATUS_TEXT.get(status, desc or ("HTTP %s" % code))
            return res

        pct = d.get("pass_code_token", "")
        files = []

        def walk(items, prefix, lvl):
            for f in items:
                is_dir = "folder" in (f.get("kind") or "")
                size = int(f.get("size") or 0)
                files.append({"path": prefix + f.get("name", ""), "dir": is_dir,
                              "size": size, "id": f.get("id", ""),
                              "mtime": f.get("modified_time", "")})
                if is_dir and lvl < depth:
                    c2, sub = self.detail(sid, pct, f.get("id", ""))
                    if c2 == 200 and sub.get("share_status") == "OK":
                        walk(sub.get("files") or [], prefix + f.get("name", "") + "/", lvl + 1)
                    else:
                        files.append({"path": prefix + f.get("name", "") + "/<子目录读取失败:%s>"
                                      % (sub.get("share_status") or c2), "dir": False, "size": 0})

        walk(d.get("files") or [], "", 0)
        res["ok"] = True
        res["files"] = files
        res["msg"] = "有效"
        res["total_size"] = sum(f["size"] for f in files if not f["dir"])
        return res


def cmd_ls(args):
    c = XunleiAnon()
    res = c.tree(args.url, depth=args.depth)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return 0 if res["ok"] else 2
    if not res["ok"]:
        print("[%s] %s  %s" % (res["status"], res.get("sid", ""), res.get("msg", "")))
        return 2
    print("标题: %s" % res["title"])
    print("状态: OK  文件数: %s  过期: %s" % (res["file_num"], "永久" if str(res["expire"]) == "-1" else res["expire"]))
    for f in res["files"]:
        print("  %s %-70s %s" % ("DIR " if f["dir"] else "FILE", f["path"], human_size(f["size"])))
    print("合计: %s" % human_size(res.get("total_size", 0)))
    return 0


def cmd_check(args):
    urls = list(args.urls or [])
    if args.from_json:
        with open(args.from_json, encoding="utf-8") as f:
            data = json.load(f)
        for item in data:
            u = item.get("url") if isinstance(item, dict) else str(item)
            if u:
                urls.append(u)
    c = XunleiAnon()
    out = []
    ok_n = 0
    for i, u in enumerate(urls, 1):
        res = c.tree(u, depth=args.depth)
        out.append(res)
        if res["ok"]:
            ok_n += 1
        total = res.get("total_size", 0)
        brief = " | ".join(
            "%s%s" % (f["path"].split("/")[-1] or f["path"], "" if f["dir"] else " " + human_size(f["size"]))
            for f in res["files"][:4])
        print("[%02d] %-18s %s  %s" % (i, res["status"], (res.get("title") or "")[:28], brief[:120]), flush=True)
        time.sleep(args.delay)
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
    print("\n有效 %d / %d" % (ok_n, len(urls)))
    return 0


def main():
    ap = argparse.ArgumentParser(description="迅雷云盘匿名只读探测（纯 HTTP）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p1 = sub.add_parser("ls", help="查看单条分享的文件树")
    p1.add_argument("url")
    p1.add_argument("--depth", type=int, default=2, help="目录递归深度（默认 2）")
    p1.add_argument("--json", action="store_true")
    p1.set_defaults(func=cmd_ls)

    p2 = sub.add_parser("check", help="批量校验候选链接")
    p2.add_argument("urls", nargs="*")
    p2.add_argument("--from-json", help="seedhub_links.py --json 的输出文件")
    p2.add_argument("--depth", type=int, default=2)
    p2.add_argument("--delay", type=float, default=0.4)
    p2.add_argument("--json-out", help="把完整结果写入 JSON 文件")
    p2.set_defaults(func=cmd_check)

    args = ap.parse_args()
    sys.exit(args.func(args))


if __name__ == "__main__":
    main()
