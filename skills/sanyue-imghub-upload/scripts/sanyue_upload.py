#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
sanyue_upload.py — Sanyue ImgHub / CloudFlare-ImgBed 命令行客户端

支持：普通上传、>20MB 自动分块上传、上传后回验、后台容量/目录/删除。

配置来源（优先级从高到低）：
  1. 命令行参数 --base / --auth-code / --admin-user / --admin-password
  2. 环境变量 SANYUE_BASE_URL / SANYUE_AUTH_CODE / SANYUE_ADMIN_USER / SANYUE_ADMIN_PASSWORD
  3. 技能目录下 assets/config.json 或 config.json

只要装了 requests 就能跑：
  python -m pip install requests
"""

from __future__ import annotations

import argparse
import hashlib
import json
import mimetypes
import os
import sys
import time
from urllib.parse import quote

try:
    import requests
except ImportError:  # pragma: no cover
    sys.exit("缺少依赖：python -m pip install requests")

CHUNK_THRESHOLD = 20 * 1024 * 1024   # 超过则分块
CHUNK_SIZE = 16 * 1024 * 1024        # 单块大小
CHANNEL_TYPES = ("telegram", "cfr2", "s3", "discord")


# ----------------------------- 配置 -----------------------------

def _script_dir() -> str:
    return os.path.dirname(os.path.abspath(__file__))


def load_config() -> dict:
    cfg: dict = {}
    for rel in ("../assets/config.json", "../config.json"):
        path = os.path.normpath(os.path.join(_script_dir(), rel))
        if os.path.isfile(path):
            try:
                with open(path, encoding="utf-8") as fh:
                    cfg.update(json.load(fh))
                break
            except (OSError, ValueError):
                pass
    env_map = {
        "base_url": "SANYUE_BASE_URL",
        "auth_code": "SANYUE_AUTH_CODE",
        "admin_user": "SANYUE_ADMIN_USER",
        "admin_password": "SANYUE_ADMIN_PASSWORD",
    }
    for key, env in env_map.items():
        if os.environ.get(env):
            cfg[key] = os.environ[env]
    return cfg


# ----------------------------- 客户端 -----------------------------

class ImgHub:
    def __init__(self, base: str, auth_code: str = "", admin_user: str = "",
                 admin_password: str = "", timeout: int = 180,
                 chunk_size: int = CHUNK_SIZE, retries: int = 3,
                 default_folder: str = ""):
        if not base:
            raise ValueError("缺少站点地址：用 --base 或配置 base_url")
        self.base = base.rstrip("/")
        self.auth_code = auth_code
        self.admin_user = admin_user
        self.admin_password = admin_password
        self.timeout = timeout
        self.chunk_size = max(1024 * 1024, chunk_size)
        self.retries = max(1, retries)
        self.default_folder = default_folder
        self.http = requests.Session()
        self.http.headers.update({
            "User-Agent": "Mozilla/5.0 (compatible; SanyueImgHubUploader/1.0)",
            "Accept": "application/json, text/plain, */*",
            "Origin": self.base,
            "Referer": self.base + "/",
        })

    # ---------- 认证 ----------
    def login(self) -> bool:
        r = self.http.post(f"{self.base}/api/auth/login",
                           json={"authCode": self.auth_code}, timeout=self.timeout)
        return r.status_code == 200

    def admin_login(self) -> bool:
        if not (self.admin_user and self.admin_password):
            return False
        r = self.http.post(f"{self.base}/api/auth/adminLogin",
                           json={"username": self.admin_user,
                                 "password": self.admin_password},
                           timeout=self.timeout)
        if r.status_code != 200:
            return False
        try:
            return bool(r.json().get("success"))
        except ValueError:
            return False

    def session_check(self) -> dict:
        return self.http.get(f"{self.base}/api/auth/sessionCheck",
                             timeout=self.timeout).json()

    # ---------- 管理端 ----------
    def quota(self) -> dict:
        return self.http.get(f"{self.base}/api/manage/quota", timeout=self.timeout).json()

    def channels(self) -> dict:
        return self.http.get(f"{self.base}/api/channels", timeout=self.timeout).json()

    def directory_tree(self) -> dict:
        return self.http.get(f"{self.base}/api/directoryTree",
                             timeout=self.timeout).json()

    def list_files(self, folder: str = "") -> list:
        r = self.http.get(f"{self.base}/api/manage/list",
                          params={"count": -1, "dir": folder}, timeout=self.timeout)
        return r.json().get("files", [])

    def delete(self, path: str, is_folder: bool = False) -> bool:
        r = self.http.get(f"{self.base}/api/manage/delete/{path}",
                          params={"folder": "true" if is_folder else "false"},
                          timeout=self.timeout)
        return r.status_code == 200 and bool(r.json().get("success"))

    # ---------- 渠道 ----------
    def resolve_channel(self, channel: str) -> str:
        """分块上传必须用具体渠道类型，default 会让服务端分块任务全部失败。"""
        if channel and channel != "default":
            return channel
        if self.admin_login():
            try:
                data = self.channels()
                for t in CHANNEL_TYPES:
                    if data.get(t):
                        return t
            except Exception:  # noqa: BLE001
                pass
        return "telegram"

    # ---------- 上传 ----------
    def upload(self, filepath: str, folder: str = "", channel: str = "default",
               name_type: str = "default", compress: bool = False,
               force_chunked: bool = False, channel_name: str = "") -> dict:
        path = os.path.abspath(os.path.expanduser(filepath))
        if not os.path.isfile(path):
            raise FileNotFoundError(path)
        size = os.path.getsize(path)
        use_chunk = force_chunked or size > CHUNK_THRESHOLD
        real_channel = self.resolve_channel(channel) if use_chunk else channel
        if use_chunk:
            src = self._upload_chunked(path, folder, real_channel, name_type,
                                       compress, channel_name)
        else:
            src = self._upload_single(path, folder, channel, name_type,
                                      compress, channel_name)
        return {
            "name": os.path.basename(path),
            "size": size,
            "src": src,
            "url": src if src.startswith("http") else self.base + src,
            "chunked": use_chunk,
            "channel": real_channel if use_chunk else channel,
        }

    def _query(self, folder: str, channel: str, name_type: str, compress: bool,
               channel_name: str = "", extra: str = "") -> str:
        q = ("/upload?serverCompress={}&uploadChannel={}&uploadNameType={}"
             "&autoRetry=true&uploadFolder={}").format(
                 "true" if compress else "false", channel, name_type,
                 quote(folder or "", safe=""))
        if channel_name:
            q += "&channelName=" + quote(channel_name, safe="")
        return q + extra

    def _headers(self) -> dict:
        if not self.auth_code:
            raise ValueError("缺少上传密码：--auth-code 或配置 auth_code")
        return {"authCode": self.auth_code}

    def _upload_single(self, path, folder, channel, name_type, compress, channel_name) -> str:
        url = self.base + self._query(folder, channel, name_type, compress, channel_name)
        mime = mimetypes.guess_type(path)[0] or "application/octet-stream"
        last = None
        for attempt in range(1, self.retries + 1):
            try:
                with open(path, "rb") as fh:
                    r = self.http.post(
                        url, headers=self._headers(), timeout=self.timeout,
                        files={"file": (os.path.basename(path), fh, mime)})
                return self._parse_src(r)
            except Exception as exc:  # noqa: BLE001
                last = exc
                if attempt < self.retries:
                    time.sleep(2 * attempt)
        raise RuntimeError(f"上传失败：{last}")

    def _upload_chunked(self, path, folder, channel, name_type, compress,
                        channel_name) -> str:
        name = os.path.basename(path)
        mime = mimetypes.guess_type(path)[0] or "application/octet-stream"
        total = max(1, (os.path.getsize(path) + self.chunk_size - 1) // self.chunk_size)

        init_url = self.base + self._query(folder, channel, name_type, compress,
                                           channel_name, "&initChunked=true")
        r = self.http.post(init_url, headers=self._headers(), timeout=self.timeout,
                           data={"originalFileName": name, "originalFileType": mime,
                                 "totalChunks": str(total)})
        r.raise_for_status()
        body = r.json()
        if not body.get("success"):
            raise RuntimeError(f"初始化分块失败：{body}")
        upload_id = body["uploadId"]

        chunk_url = self.base + self._query(folder, channel, name_type, compress,
                                            channel_name, "&chunked=true")
        with open(path, "rb") as fh:
            for idx in range(total):
                blob = fh.read(self.chunk_size)
                for attempt in range(1, self.retries + 1):
                    try:
                        r = self.http.post(
                            chunk_url, headers=self._headers(), timeout=self.timeout,
                            data={"chunkIndex": str(idx), "totalChunks": str(total),
                                  "uploadId": upload_id, "originalFileName": name,
                                  "originalFileType": mime},
                            files={"file": (f"{name}.part{idx:03d}", blob, mime)})
                        r.raise_for_status()
                        break
                    except Exception:  # noqa: BLE001
                        if attempt == self.retries:
                            raise
                        time.sleep(2 * attempt)
                self._progress(idx + 1, total)

        merge_url = self.base + self._query(folder, channel, name_type, compress,
                                            channel_name, "&chunked=true&merge=true")
        r = self.http.post(merge_url, headers=self._headers(), timeout=self.timeout,
                           data={"uploadId": upload_id, "totalChunks": str(total),
                                 "originalFileName": name, "originalFileType": mime})
        return self._parse_src(r)

    @staticmethod
    def _progress(done: int, total: int) -> None:
        pct = done * 100 // total
        bar = "#" * (pct // 5) + "." * (20 - pct // 5)
        sys.stderr.write(f"\r  分块 {done}/{total} [{bar}] {pct}%")
        sys.stderr.flush()
        if done == total:
            sys.stderr.write("\n")

    @staticmethod
    def _parse_src(resp) -> str:
        if resp.status_code == 401:
            raise RuntimeError("401 Unauthorized：authCode 缺失或错误（注意不要用 Authorization 头）")
        try:
            data = resp.json()
        except ValueError:
            resp.raise_for_status()
            raise RuntimeError(f"返回非 JSON：{resp.text[:300]}")
        if isinstance(data, list):
            if not data:
                raise RuntimeError("返回空列表")
            item = data[0]
        elif isinstance(data, dict):
            if data.get("success") is False:
                raise RuntimeError(f"服务端拒绝：{data}")
            item = data
        else:
            raise RuntimeError(f"未知返回：{data}")
        src = item.get("src") or item.get("url") or item.get("fileUrl")
        if not src:
            raise RuntimeError(f"返回中没有 src：{data}")
        return src

    # ---------- 回验 ----------
    def verify(self, url: str, filepath: str) -> dict:
        path = os.path.abspath(os.path.expanduser(filepath))
        local_size = os.path.getsize(path)
        local_hash = hashlib.sha256()
        with open(path, "rb") as fh:
            for block in iter(lambda: fh.read(1024 * 1024), b""):
                local_hash.update(block)

        remote_hash = hashlib.sha256()
        remote_size = 0
        with self.http.get(url, stream=True, timeout=self.timeout) as r:
            r.raise_for_status()
            content_type = r.headers.get("Content-Type", "")
            for block in r.iter_content(1024 * 1024):
                remote_size += len(block)
                remote_hash.update(block)

        return {
            "url": url,
            "content_type": content_type,
            "local_size": local_size,
            "remote_size": remote_size,
            "local_sha256": local_hash.hexdigest(),
            "remote_sha256": remote_hash.hexdigest(),
            "match": local_size == remote_size and local_hash.digest() == remote_hash.digest(),
        }


# ----------------------------- CLI -----------------------------

def build_client(args) -> ImgHub:
    cfg = load_config()
    return ImgHub(
        base=getattr(args, "base", None) or cfg.get("base_url", ""),
        auth_code=getattr(args, "auth_code", None) or cfg.get("auth_code", ""),
        admin_user=getattr(args, "admin_user", None) or cfg.get("admin_user", ""),
        admin_password=getattr(args, "admin_password", None) or cfg.get("admin_password", ""),
        timeout=getattr(args, "timeout", 180),
        chunk_size=getattr(args, "chunk_size_mb", 16) * 1024 * 1024,
        retries=getattr(args, "retries", 3),
        default_folder=cfg.get("default_folder", ""),
    )


def build_parser() -> argparse.ArgumentParser:
    """全局参数既能在子命令前也能在子命令后写。"""
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--base", help="站点地址，如 https://img.example.com")
    common.add_argument("--auth-code", help="上传密码")
    common.add_argument("--admin-user", help="后台用户名")
    common.add_argument("--admin-password", help="后台密码")
    common.add_argument("--timeout", type=int, help="单请求超时秒数（默认 180）")
    common.add_argument("--chunk-size-mb", type=int, help="分块大小，单位 MB（默认 16）")
    common.add_argument("--retries", type=int, help="失败重试次数（默认 3）")
    common.add_argument("--json", action="store_true", help="以 JSON 输出")
    for act in common._actions:
        act.default = argparse.SUPPRESS

    ap = argparse.ArgumentParser(description="Sanyue ImgHub 上传与管理客户端",
                                 parents=[common])
    sub = ap.add_subparsers(dest="cmd", required=True)

    up = sub.add_parser("upload", parents=[common], help="上传一个或多个文件")
    up.add_argument("files", nargs="*", help="文件路径（可多个）")
    up.add_argument("--file", action="append", default=[], help="文件路径，可重复")
    up.add_argument("--folder", default="", help="目标目录，不存在会自动创建")
    up.add_argument("--channel", default="default",
                    choices=["default", "telegram", "cfr2", "s3", "discord", "webdav"])
    up.add_argument("--channel-name", default="", help="同类型多渠道时指定渠道名")
    up.add_argument("--name-type", default="default",
                    choices=["default", "index", "origin", "short"])
    up.add_argument("--compress", action="store_true", help="服务端压缩（仅图片）")
    up.add_argument("--chunked", action="store_true", help="强制分块上传")

    vf = sub.add_parser("verify", parents=[common], help="回验远端文件大小与 SHA256")
    vf.add_argument("--url", required=True)
    vf.add_argument("--file", required=True)

    sub.add_parser("login", parents=[common], help="验证上传密码")
    sub.add_parser("session", parents=[common], help="会话状态")
    sub.add_parser("quota", parents=[common], help="后台容量统计")
    sub.add_parser("channels", parents=[common], help="后台渠道列表")
    sub.add_parser("browse", parents=[common], help="后台目录树")

    ls = sub.add_parser("list", parents=[common], help="列出目录文件")
    ls.add_argument("--dir", default="")

    dl = sub.add_parser("delete", parents=[common], help="删除文件或目录")
    dl.add_argument("--path", required=True, help="列表返回的 name，含目录前缀")
    dl.add_argument("--folder", action="store_true", help="删除整个目录")

    return ap


def main() -> int:
    a = build_parser().parse_args()
    as_json = getattr(a, "json", False)

    try:
        c = build_client(a)
    except ValueError as exc:
        print(f"配置错误：{exc}", file=sys.stderr)
        return 2

    if a.cmd == "upload":
        targets = list(a.files) + list(a.file)
        if not targets:
            print("缺少文件：用 --file <路径> 或直接跟文件路径", file=sys.stderr)
            return 2
        folder = a.folder or c.default_folder
        results = []
        for f in targets:
            try:
                results.append(c.upload(f, folder=folder, channel=a.channel,
                                        name_type=a.name_type, compress=a.compress,
                                        force_chunked=a.chunked,
                                        channel_name=a.channel_name))
            except Exception as exc:  # noqa: BLE001
                print(f"✘ {f}: {exc}", file=sys.stderr)
                return 1
        if as_json:
            print(json.dumps(results, ensure_ascii=False, indent=2))
        else:
            for r in results:
                mode = "分块" if r["chunked"] else "单请求"
                print(f"{r['name']}  {r['size'] / 1024:.1f} KB  ({mode})")
                print(f"  {r['url']}")
        return 0

    if a.cmd == "verify":
        rep = c.verify(a.url, a.file)
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 0 if rep["match"] else 1

    if a.cmd == "login":
        ok = c.login()
        print("用户认证：成功" if ok else "用户认证：失败（密码错误？）")
        return 0 if ok else 1

    if a.cmd == "session":
        print(json.dumps(c.session_check(), ensure_ascii=False, indent=2))
        return 0

    if not c.admin_login():
        print("后台登录失败：缺少账号或密码错误", file=sys.stderr)
        return 2

    if a.cmd == "quota":
        print(json.dumps(c.quota(), ensure_ascii=False, indent=2))
    elif a.cmd == "channels":
        print(json.dumps(c.channels(), ensure_ascii=False, indent=2))
    elif a.cmd == "list":
        for f in c.list_files(a.dir):
            print(f.get("name"))
    elif a.cmd == "delete":
        print("已删除" if c.delete(a.path, a.folder) else "删除失败", a.path)
    elif a.cmd == "browse":
        tree = c.directory_tree().get("tree", {})

        def walk(node, depth=0):
            nm = node.get("name") or "/"
            print("  " * depth + (nm if nm == "/" else nm + "/"))
            for ch in node.get("children") or []:
                walk(ch, depth + 1)

        walk(tree)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
