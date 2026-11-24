#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
lovebits(小小千) 资源站：登录 + 搜索 + 提取网盘链接

用法:
    python lb.py login
    python lb.py search 潜伏6
    python lb.py search 潜伏6 --json

凭据来源（按优先级）:
    1. 命令行 --user / --pass
    2. 环境变量 LB_USER / LB_PASS
    3. 同目录 config.json: {"base": "...", "id": "...", "user": "...", "pass": "..."}
"""

import argparse
import json
import os
import re
import sys

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(os.path.dirname(HERE), "config.json")

DEFAULT_BASE = "https://lovebits.uk"
DEFAULT_TENANT = "test"

# 关键：后端按 UA 过滤，桌面 UA 会拿到空结果，必须用移动端 UA
MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)

# 各数据源接口（POST，参数固定为 name + token）
SOURCES = {
    "getTop": "一号",
    "getJuzi": "四号",
    "getDyfx": "二号",
    "getTTZJB": "五号",
    "getGirls": "七号",
    "getXiaoy": "八号",
}

PAN_RE = re.compile(
    r"https?://pan\.baidu\.com/s/[0-9A-Za-z_\-]+(?:\?pwd=([0-9a-zA-Z]{4}))?"
)
PWD_RE = re.compile(r"(?:提取码|密码|访问码)\s*[:：]?\s*([0-9a-zA-Z]{4})")


def load_config():
    cfg = {"base": DEFAULT_BASE, "id": DEFAULT_TENANT}
    if os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg.update(json.load(f))
    return cfg


def build_session(cfg, user=None, password=None):
    user = user or os.environ.get("LB_USER") or cfg.get("user")
    password = password or os.environ.get("LB_PASS") or cfg.get("pass")
    if not user or not password:
        die("缺少账号密码：请用 --user/--pass、环境变量 LB_USER/LB_PASS，或写入 config.json")

    s = requests.Session()
    s.headers.update({"User-Agent": MOBILE_UA, "Accept-Language": "zh-CN,zh;q=0.9"})
    s.verify = False

    base = cfg["base"].rstrip("/")
    s.get(base + "/app/login.php", timeout=30)

    r = s.post(
        base + "/app/login.php",
        data={"type": "login", "username": user, "password": password},
        timeout=30,
        allow_redirects=True,
    )
    # 成功标志：响应里带 loadingModal 展示 + 跳转 index.php
    if "loadingModal.style.display" not in r.text:
        die("登录失败：账号或密码不正确（服务端未返回登录成功标记）")

    # 二次确认：首页能读到用户名
    home = s.get(base + "/app/index.php?id=" + cfg["id"], timeout=30)
    if user not in home.text:
        die("登录状态未生效：首页未出现当前用户名")
    return s, user


def get_token(s, cfg):
    base = cfg["base"].rstrip("/")
    r = s.get(base + "/v/api/gettoken", timeout=30)
    data = r.json()
    token = data.get("token")
    if not token:
        die("获取 token 失败：%s" % r.text[:200])
    return token


def fetch(s, cfg, token, keyword):
    base = cfg["base"].rstrip("/")
    out = {}
    for ep, label in SOURCES.items():
        try:
            r = s.post(
                base + "/v/api/" + ep,
                data={"name": keyword, "token": token},
                timeout=40,
            )
            out[ep] = {"label": label, "raw": r.json()}
        except Exception as e:  # 单个源失败不影响整体
            out[ep] = {"label": label, "error": str(e)}
    return out


def _guess_title(lines, idx, keyword):
    """从链接所在行往前找最近一条"不含网盘链接"的非空行，作为片名/说明"""
    for j in range(idx, max(idx - 4, -1), -1):
        ln = lines[j].strip()
        if not ln:
            continue
        if PAN_RE.search(ln) or re.match(r"^(BD|XL|AL|KK|UC)\s*[:：]", ln, re.I):
            continue
        if len(ln) < 2:
            continue
        return ln[:120]
    return keyword


def extract(keyword, payloads):
    """从各源的 answer 文本里抽出百度网盘链接 + 提取码，按 URL 去重"""
    seen = {}
    for ep, item in payloads.items():
        if "raw" not in item:
            continue
        raw = item["raw"]
        items = raw.get("list") or []
        if raw.get("data"):
            items = items + [{"answer": str(raw["data"])}]
        for it in items:
            text = (it.get("answer") or "") + "\n" + (it.get("question") or "")
            if not text.strip():
                continue
            lines = text.splitlines()
            for m in PAN_RE.finditer(text):
                url = m.group(0)
                pwd = m.group(1)
                if not pwd:
                    tail = text[m.end():m.end() + 40]
                    pm = PWD_RE.search(tail)
                    pwd = pm.group(1) if pm else ""
                key = re.sub(r"\?.*$", "", url)
                if key in seen:
                    if pwd and not seen[key]["pwd"]:
                        seen[key]["pwd"] = pwd
                    continue
                # 定位该链接所在行，用其上下文推断片名
                line_no = next(
                    (i for i, ln in enumerate(lines) if key in ln), 0
                )
                seen[key] = {
                    "url": url,
                    "pwd": pwd or "",
                    "source": item["label"],
                    "title": _guess_title(lines, line_no, keyword),
                }
    return list(seen.values())


def die(msg):
    print("ERROR: " + msg, file=sys.stderr)
    sys.exit(1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["login", "search"])
    ap.add_argument("keyword", nargs="?", default="")
    ap.add_argument("--id", dest="tenant", default=None)
    ap.add_argument("--user", default=None)
    ap.add_argument("--pass", dest="password", default=None)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    cfg = load_config()
    if a.tenant:
        cfg["id"] = a.tenant

    s, user = build_session(cfg, a.user, a.password)

    if a.action == "login":
        print("登录成功：%s（租户 id=%s）" % (user, cfg["id"]))
        return

    if not a.keyword:
        die("请提供搜索关键词")
    token = get_token(s, cfg)
    payloads = fetch(s, cfg, token, a.keyword)
    links = extract(a.keyword, payloads)

    if a.json:
        print(json.dumps({"keyword": a.keyword, "links": links}, ensure_ascii=False, indent=2))
        return

    if not links:
        print("未找到「%s」的百度网盘链接（其余网盘类型已忽略）" % a.keyword)
        return
    print("「%s」共 %d 个百度网盘链接：" % (a.keyword, len(links)))
    for i, l in enumerate(links, 1):
        pwd = (" 提取码 %s" % l["pwd"]) if l["pwd"] else ""
        print("%d. [%s] %s%s" % (i, l["source"], l["url"], pwd))


if __name__ == "__main__":
    import urllib3

    urllib3.disable_warnings()
    main()
