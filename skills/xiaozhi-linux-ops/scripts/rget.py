#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Download a remote file over the SSH exec channel (base64), no SFTP needed.

Usage:
    RHOST=... RUSER=... RPASS=... python rget.py <remote> <local>

Env vars: RHOST / RUSER / RPASS (or RKEY) / RPORT
"""
import base64
import os
import sys

import paramiko

HOST = os.environ.get("RHOST", "")
USER = os.environ.get("RUSER", "root")
PASS = os.environ.get("RPASS", "")
KEY = os.environ.get("RKEY", "")
PORT = int(os.environ.get("RPORT", "22"))

if len(sys.argv) < 3:
    sys.exit("usage: rget.py <remote> <local>")
if not HOST:
    sys.exit("RHOST is required")

remote, local = sys.argv[1], sys.argv[2]

c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
kw = dict(hostname=HOST, port=PORT, username=USER, timeout=15,
          look_for_keys=False, allow_agent=False)
if KEY:
    kw["key_filename"] = KEY
else:
    kw["password"] = PASS
c.connect(**kw)

# -w0 keeps it on one line so nothing gets mangled in transit.
stdin, stdout, stderr = c.exec_command("base64 -w0 %s" % remote)
data = stdout.read().decode("ascii", "replace")
err = stderr.read().decode("utf-8", "replace")
c.close()

if not data.strip():
    print("FAILED:", err.strip() or "empty")
    sys.exit(1)

raw = base64.b64decode(data)
with open(local, "wb") as f:
    f.write(raw)
print("saved %s (%d bytes)" % (local, len(raw)))
