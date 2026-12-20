#!/usr/bin/env python3
"""Verify that exported Google cookies still carry a valid Voice session (remote side).

Usage: ck_verify.py [cookies.json]
Prints one line: VERIFY status=<code> login_redirect=<bool> len=<n>
"""
import json, os, sys
import requests

GV_DIR = os.environ.get("GV_DIR") or os.path.expanduser("~/.gv-tools")
path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(GV_DIR, "out", "cookies.json")
ck = json.load(open(path))
s = requests.Session()
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
s.headers.update({"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8"})
for c in ck:
    dom = c["domain"].lstrip(".")
    if dom.endswith("google.com"):
        s.cookies.set(c["name"], c["value"], domain=dom, path=c["path"])
r = s.get("https://voice.google.com/u/0/calls", timeout=30, allow_redirects=True)
print("VERIFY status=%s login_redirect=%s len=%d" % (r.status_code, "accounts.google.com" in r.url, len(r.text)))
