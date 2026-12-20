# -*- coding: utf-8 -*-
"""迅雷云盘登录态客户端（纯 HTTP）：转存 / 创建分享 / 目录管理。

登录态由 xunlei_login.py（无头扫码）产生，保存在 ~/.xunlei_to_pan/：
  xunlei_storage.json      Playwright storage_state（cookies + localStorage）
  xunlei_credentials.json  从 localStorage.credentials_<client_id> 抽出的
                           access_token / refresh_token（首次自动生成，之后自动续期）
  xunlei_user_data/        无头浏览器持久化 profile

鉴权链路（逆向自 pan.xunlei.com 网页端，2026-12 实测）：
  1. refresh_token -> POST https://xluser-ssl.xunlei.com/v1/auth/token
     {"client_id": CLIENT_ID, "grant_type": "refresh_token", "refresh_token": ...}
     -> access_token（JWT，12 小时有效）+ refresh_token（一般不变）
  2. captcha_token -> POST https://xluser-ssl.xunlei.com/v1/shield/captcha/init
     （14 层 md5 盐链签名，与匿名探测同一套）
  3. 业务请求头：Authorization: Bearer <access_token> + x-captcha-token
     + x-client-id + x-device-id

用法：
  python xunlei_api.py whoami
  python xunlei_api.py ls [目录]            # 默认根目录
  python xunlei_api.py save "https://pan.xunlei.com/s/xxx?pwd=abcd" --dir /2026/12/20
  python xunlei_api.py save "..." --dir /2026/12/20 --share --title "片名 (年份) 4K+1080p"
  python xunlei_api.py share <file_id> [file_id...] --title "片名 (年份) 4K+1080p"
  python xunlei_api.py refresh
"""
import argparse
import hashlib
import json
import os
import sys
import time
from datetime import datetime, timezone

from curl_cffi import requests

from xunlei_direct import CLIENT_ID, CLIENT_VERSION, PKG_NAME, SALTS, UA, XunleiAnon, human_size, parse_share

API_BASE = "https://api-pan.xunlei.com"
TOKEN_URL = "https://xluser-ssl.xunlei.com/v1/auth/token"
CAPTCHA_URL = "https://xluser-ssl.xunlei.com/v1/shield/captcha/init"
# 网页端固定设备指纹（与 captcha_sign 配套；与 pan-sdk 相同）
DEVICE_ID = "6beec84be70fcc4e6fb7567b464636a3"

BASE_DIR = os.path.expanduser("~/.xunlei_to_pan")
STORAGE_PATH = os.path.join(BASE_DIR, "xunlei_storage.json")
CRED_PATH = os.path.join(BASE_DIR, "xunlei_credentials.json")


# --------------------------------------------------------------------------- 凭证
def _parse_expires(v):
    if isinstance(v, (int, float)):
        return float(v)
    if not v:
        return 0.0
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except Exception:
        return 0.0


def save_credentials(cred):
    os.makedirs(BASE_DIR, exist_ok=True)
    tmp = CRED_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cred, f, ensure_ascii=False, indent=1)
    os.replace(tmp, CRED_PATH)
    try:
        os.chmod(CRED_PATH, 0o600)
    except Exception:
        pass


def load_credentials():
    """优先读 xunlei_credentials.json；没有则从 storage_state 的 localStorage 抽取。"""
    if os.path.exists(CRED_PATH):
        try:
            d = json.load(open(CRED_PATH, encoding="utf-8"))
            if d.get("refresh_token") or d.get("access_token"):
                return d
        except Exception:
            pass
    if not os.path.exists(STORAGE_PATH):
        raise RuntimeError("未找到迅雷登录态（%s 不存在）：请先运行 xunlei_login.py 扫码登录" % STORAGE_PATH)
    st = json.load(open(STORAGE_PATH, encoding="utf-8"))
    for o in st.get("origins", []):
        if o.get("origin") != "https://pan.xunlei.com":
            continue
        for x in o.get("localStorage", []):
            if (x.get("name") or "").startswith("credentials_"):
                try:
                    c = json.loads(x["value"])
                except Exception:
                    continue
                cred = {
                    "client_id": CLIENT_ID,
                    "access_token": c.get("access_token", ""),
                    "refresh_token": c.get("refresh_token", ""),
                    "expires_at": _parse_expires(c.get("expires_at")),
                    "sub": str(c.get("sub", "")),
                    "user_id": str(c.get("user_id", "")),
                    "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                }
                save_credentials(cred)
                return cred
    raise RuntimeError("storage_state 里没有 credentials：请重新运行 xunlei_login.py 扫码登录")


def _pick(d, *paths):
    for p in paths:
        cur = d
        for k in p.split("."):
            cur = cur.get(k) if isinstance(cur, dict) else None
        if isinstance(cur, str) and cur.strip():
            return cur.strip()
    return ""


# --------------------------------------------------------------------------- 客户端
class XunleiClient:
    def __init__(self):
        self.session = requests.Session(impersonate="chrome")
        self.cred = load_credentials()
        self._captcha = {}   # action -> (token, expire_ts)

    # ---------- token ----------
    def access_token(self, force=False):
        exp = float(self.cred.get("expires_at") or 0)
        if not force and self.cred.get("access_token") and time.time() < exp - 60:
            return self.cred["access_token"]
        rt = (self.cred.get("refresh_token") or "").strip()
        if not rt:
            raise RuntimeError("登录态缺少 refresh_token，请重新运行 xunlei_login.py 扫码")
        r = self.session.post(
            TOKEN_URL,
            json={"client_id": CLIENT_ID, "grant_type": "refresh_token", "refresh_token": rt},
            headers={"User-Agent": UA}, timeout=25)
        if r.status_code != 200:
            raise RuntimeError("刷新登录态失败(HTTP %s): %s\n请重新运行 xunlei_login.py 扫码登录"
                               % (r.status_code, r.text[:200]))
        d = r.json()
        at = d.get("access_token") or ""
        if not at:
            raise RuntimeError("刷新登录态失败: %s" % r.text[:200])
        self.cred["access_token"] = at
        if d.get("refresh_token"):
            self.cred["refresh_token"] = d["refresh_token"]
        self.cred["expires_at"] = time.time() + int(d.get("expires_in") or 43200) - 120
        if d.get("sub"):
            self.cred["sub"] = str(d["sub"])
        if d.get("user_id"):
            self.cred["user_id"] = str(d["user_id"])
        self.cred["saved_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        save_credentials(self.cred)
        return at

    def _sign(self, ts_ms):
        h = CLIENT_ID + CLIENT_VERSION + "pan.xunlei.com" + DEVICE_ID + ts_ms
        for salt in SALTS:
            h = hashlib.md5((h + salt).encode("utf-8")).hexdigest()
        return "1." + h

    def captcha_token(self, action, force=False):
        """按 action 取 captcha_token；登录态下 meta.user_id 必须填真实用户 ID。"""
        hit = self._captcha.get(action)
        if not force and hit and time.time() < hit[1]:
            return hit[0]
        ts = str(int(time.time() * 1000))
        body = {
            "client_id": CLIENT_ID,
            "action": action,
            "device_id": DEVICE_ID,
            "meta": {
                "username": "", "phone_number": "", "email": "",
                "package_name": PKG_NAME,
                "client_version": CLIENT_VERSION,
                "captcha_sign": self._sign(ts),
                "timestamp": ts,
                "user_id": str(self.cred.get("user_id") or ""),
            },
        }
        r = self.session.post(CAPTCHA_URL, json=body, headers={"User-Agent": UA}, timeout=20)
        if r.status_code != 200:
            raise RuntimeError("captcha/init HTTP %s: %s" % (r.status_code, r.text[:200]))
        d = r.json()
        tok = d.get("captcha_token") or ""
        if not tok:
            raise RuntimeError("captcha/init 未返回 captcha_token: %s" % r.text[:200])
        self._captcha[action] = (tok, time.time() + min(int(d.get("expires_in") or 280), 280) - 15)
        return tok

    def _headers(self, captcha_tok):
        return {
            "Authorization": "Bearer " + self.access_token(),
            "x-captcha-token": captcha_tok,
            "x-client-id": CLIENT_ID,
            "x-device-id": DEVICE_ID,
            "User-Agent": UA,
            "Origin": "https://pan.xunlei.com",
            "Referer": "https://pan.xunlei.com/",
        }

    def _req(self, method, path, params=None, body=None):
        """业务请求：captcha action 必须与 method+path 对应（登录态下更严格）。"""
        url = API_BASE + path
        action = "%s:%s" % (method.lower(), path)
        candidates = [action]
        if path.startswith("/drive/v1/tasks/"):
            candidates.append("get:/drive/v1/tasks")
        candidates.append("get:/drive/v1/share")      # 通配兜底（匿名探测已验证）
        last = None
        for act in candidates:
            for attempt in range(2):
                tok = self.captcha_token(act, force=(attempt > 0))
                r = self.session.request(method, url, params=params, json=body,
                                         headers=self._headers(tok), timeout=30)
                try:
                    d = r.json()
                except Exception:
                    d = {"error": "non_json", "raw": r.text[:300]}
                last = (r.status_code, d)
                if r.status_code == 400 and d.get("error") == "captcha_invalid":
                    break                          # 换下一个 action 候选
                if r.status_code in (401, 403) and attempt == 0:
                    self.access_token(force=True)  # token 过期：强刷后重试一次
                    continue
                return r.status_code, d
        return last

    # ---------- 目录 ----------
    def about(self):
        return self._req("GET", "/drive/v1/about", params={"space": "SPACE_SAFE"})

    def list_all(self, parent_id="", limit=100):
        out, token = [], ""
        for _ in range(20):
            params = {
                "parent_id": parent_id,
                "limit": str(limit),
                "with_audit": "true",
                "filters": '{"phase":{"eq":"PHASE_TYPE_COMPLETE"},"trashed":{"eq":false}}',
            }
            if token:
                params["page_token"] = token
            code, d = self._req("GET", "/drive/v1/files", params=params)
            if code != 200:
                raise RuntimeError("列目录失败(HTTP %s): %s" % (code, json.dumps(d, ensure_ascii=False)[:200]))
            out.extend(d.get("files") or [])
            token = d.get("next_page_token") or ""
            if not token:
                break
        return out

    def find_child(self, parent_id, name, kind=None):
        target = (name or "").strip().lower()
        for f in self.list_all(parent_id):
            if (f.get("name") or "").strip().lower() != target:
                continue
            if kind is None or kind in (f.get("kind") or ""):
                return f
        return None

    def create_folder(self, parent_id, name):
        code, d = self._req("POST", "/drive/v1/files",
                            body={"parent_id": parent_id, "kind": "drive#folder", "name": name})
        fid = _pick(d, "id", "file_id", "file.id", "data.id", "data.file_id", "data.file.id")
        if not fid and code == 200:
            for _ in range(3):
                time.sleep(0.4)
                f = self.find_child(parent_id, name, kind="folder")
                if f:
                    return f["id"]
        if not fid:
            raise RuntimeError("创建目录失败(HTTP %s): %s" % (code, json.dumps(d, ensure_ascii=False)[:200]))
        return fid

    def resolve_path(self, path, create=False):
        """把 /a/b/c 解析成目录 ID（根目录返回 ""）；create=True 时不存在则逐级创建。"""
        parent = ""
        for seg in [p.strip() for p in (path or "").strip("/").split("/") if p.strip()]:
            f = self.find_child(parent, seg, kind="folder")
            if f is None:
                if not create:
                    raise RuntimeError("目录不存在: /%s" % seg)
                parent = self.create_folder(parent, seg)
            else:
                parent = f["id"]
        return parent

    # ---------- 转存 / 分享 ----------
    def restore(self, share_id, pass_code_token, parent_id, file_ids):
        body = {
            "parent_id": parent_id,
            "share_id": share_id,
            "pass_code_token": pass_code_token,
            "ancestor_ids": [],
            "specify_parent_id": True,
            "file_ids": list(file_ids),
        }
        code, d = self._req("POST", "/drive/v1/share/restore", body=body)
        tid = _pick(d, "restore_task_id", "data.restore_task_id")
        if not tid:
            raise RuntimeError("发起转存失败(HTTP %s): %s" % (code, json.dumps(d, ensure_ascii=False)[:300]))
        return tid

    def task(self, task_id):
        return self._req("GET", "/drive/v1/tasks/" + task_id)

    def wait_task(self, task_id, tries=60, interval=2.0):
        last = None
        for _ in range(tries):
            code, d = self.task(task_id)
            last = d
            if code == 200 and int(d.get("progress") or 0) >= 100:
                return d
            if d.get("error_code"):
                break
            time.sleep(interval)
        raise RuntimeError("转存任务未完成: %s" % json.dumps(last, ensure_ascii=False)[:300])

    def rename(self, file_id, name):
        """重命名文件/文件夹（分享里的名字会同步更新）。"""
        code, d = self._req("PATCH", "/drive/v1/files/" + file_id, body={"name": name})
        if code != 200 or (d.get("name") or "") != name:
            raise RuntimeError("重命名失败(HTTP %s): %s" % (code, json.dumps(d, ensure_ascii=False)[:200]))
        return d

    def create_share(self, file_ids, title, expiration_days="-1"):
        body = {
            "file_ids": list(file_ids),
            "share_to": "copy",
            "params": {"subscribe_push": "false", "WithPassCodeInLink": "true"},
            "title": title,
            "restore_limit": "-1",
            "expiration_days": str(expiration_days),
        }
        code, d = self._req("POST", "/drive/v1/share", body=body)
        share_url = _pick(d, "share_url", "data.share_url", "share.share_url", "data.share.share_url")
        pass_code = _pick(d, "pass_code", "data.pass_code", "share.pass_code", "data.share.pass_code")
        share_id = _pick(d, "share_id", "data.share_id", "share.share_id", "data.share.share_id")
        if not share_url:
            raise RuntimeError("创建分享失败(HTTP %s): %s" % (code, json.dumps(d, ensure_ascii=False)[:300]))
        return {"share_url": share_url, "pass_code": pass_code, "share_id": share_id}


def parse_trace_ids(prog):
    params = prog.get("params") or {}
    raw = params.get("trace_file_ids") or prog.get("trace_file_ids") or ""
    if isinstance(raw, (list, dict)):
        obj = raw
    else:
        try:
            obj = json.loads(raw)
        except Exception:
            return []
    if isinstance(obj, list):
        return [str(x) for x in obj if x]
    if isinstance(obj, dict):
        return [str(v) for v in obj.values() if v]
    return []


# --------------------------------------------------------------------------- CLI
def cmd_whoami(args):
    c = XunleiClient()
    code, d = c.about()
    cred = c.cred
    print("user_id: %s   sub: %s" % (cred.get("user_id", ""), cred.get("sub", "")))
    exp = float(cred.get("expires_at") or 0)
    print("access_token 到期: %s" % time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(exp)))
    print("refresh_token: %s（长度 %d）" % ("有" if cred.get("refresh_token") else "无", len(cred.get("refresh_token") or "")))
    if code == 200:
        q = d.get("quota") or {}
        lim = int(q.get("limit") or 0)
        use = int(q.get("usage") or 0)
        print("空间: 已用 %s / %s" % (human_size(use), human_size(lim) if lim > 0 else "未知（limit=0，非会员接口不返回上限）"))
    else:
        print("about 失败(HTTP %s): %s" % (code, json.dumps(d, ensure_ascii=False)[:200]))
        return 2
    return 0


def cmd_ls(args):
    c = XunleiClient()
    parent = c.resolve_path(args.path, create=False) if args.path and args.path != "/" else ""
    files = c.list_all(parent)
    if args.json:
        print(json.dumps(files, ensure_ascii=False, indent=1))
        return 0
    print("目录: %s  （%d 项）" % (args.path or "/", len(files)))
    for f in files:
        is_dir = "folder" in (f.get("kind") or "")
        print("  %s %-62s %s  id=%s" % ("DIR " if is_dir else "FILE",
                                        (f.get("name") or "")[:62],
                                        "-" if is_dir else human_size(f.get("size")),
                                        f.get("id", "")))
    return 0


def cmd_save(args):
    c = XunleiClient()
    sid, pwd = parse_share(args.url)
    if not sid:
        print("不是合法的迅雷分享链接: %s" % args.url)
        return 2
    anon = XunleiAnon()
    code, info = anon.share_info(sid, pwd)
    status = info.get("share_status") or ("HTTP_%s" % code)
    if code != 200 or status != "OK":
        print("分享不可用 [%s] %s" % (status, info.get("error_description") or info.get("error") or ""))
        return 2
    pct = info.get("pass_code_token") or ""
    files = info.get("files") or []
    fids = [f["id"] for f in files if f.get("id")]
    if not fids:
        print("分享里没有可转存的文件")
        return 2
    target_dir = args.dir or "/"
    parent = c.resolve_path(target_dir, create=True)
    print("转存 %d 个顶层项 -> %s (parent_id=%s)" % (len(fids), target_dir, parent or "<root>"), flush=True)
    task_id = c.restore(sid, pct, parent, fids)
    print("转存任务: %s，等待完成..." % task_id, flush=True)
    prog = c.wait_task(task_id, tries=args.tries, interval=2.0)
    new_ids = parse_trace_ids(prog)
    print("转存完成，新文件 ID: %s" % ", ".join(new_ids), flush=True)
    result = {"ok": True, "dir": target_dir, "parent_id": parent, "task_id": task_id,
              "file_ids": new_ids, "source_files": [f.get("name") for f in files]}
    if args.share:
        title = args.title or (info.get("title") or "迅雷分享")
        sh = c.create_share(new_ids, title, args.days)
        result["share"] = sh
        print("分享链接: %s" % sh["share_url"])
        if sh.get("pass_code"):
            print("提取码: %s" % sh["pass_code"])
        print("share_id: %s" % sh.get("share_id", ""))
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0


def cmd_share(args):
    c = XunleiClient()
    sh = c.create_share(args.file_ids, args.title, args.days)
    print("分享链接: %s" % sh["share_url"])
    if sh.get("pass_code"):
        print("提取码: %s" % sh["pass_code"])
    print("share_id: %s" % sh.get("share_id", ""))
    return 0


def cmd_rename(args):
    c = XunleiClient()
    d = c.rename(args.file_id, args.name)
    print("已重命名: %s -> %s" % (d.get("id"), d.get("name")))
    return 0


def cmd_refresh(args):
    c = XunleiClient()
    c.access_token(force=True)
    c.captcha_token("get:/drive/v1/share", force=True)
    print("已刷新 access_token 与 captcha_token，到期: %s"
          % time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(float(c.cred.get("expires_at") or 0))))
    return 0


def main():
    ap = argparse.ArgumentParser(description="迅雷云盘登录态客户端（纯 HTTP）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("whoami", help="查看登录账号与空间")
    p.set_defaults(func=cmd_whoami)

    p = sub.add_parser("ls", help="列目录")
    p.add_argument("path", nargs="?", default="/")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_ls)

    p = sub.add_parser("save", help="转存分享到指定目录（可选直接创建分享）")
    p.add_argument("url")
    p.add_argument("--dir", default="/", help="目标目录，如 /2026/12/20（不存在会创建）")
    p.add_argument("--share", action="store_true", help="转存后立即创建分享")
    p.add_argument("--title", default="", help="分享标题")
    p.add_argument("--days", default="-1", help="有效期天数，-1 永久（默认）")
    p.add_argument("--tries", type=int, default=60, help="转存任务轮询次数（每次 2 秒）")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_save)

    p = sub.add_parser("share", help="为已有文件创建分享")
    p.add_argument("file_ids", nargs="+")
    p.add_argument("--title", required=True)
    p.add_argument("--days", default="-1")
    p.set_defaults(func=cmd_share)

    p = sub.add_parser("rename", help="重命名文件/文件夹")
    p.add_argument("file_id")
    p.add_argument("name")
    p.set_defaults(func=cmd_rename)

    p = sub.add_parser("refresh", help="强制刷新 access_token / captcha_token")
    p.set_defaults(func=cmd_refresh)

    args = ap.parse_args()
    sys.exit(args.func(args))


if __name__ == "__main__":
    main()
