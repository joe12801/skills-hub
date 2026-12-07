#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Upload a local file over the SSH exec channel (base64), no SFTP needed.

Usage:
    RHOST=... RUSER=... RPASS=... python rput.py <local> <remote>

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
    sys.exit("usage: rput.py <local> <remote>")
if not HOST:
    sys.exit("RHOST is required")

local, remote = sys.argv[1], sys.argv[2]

with open(local, "rb") as f:
    data = base64.b64encode(f.read()).decode()

# Heredoc avoids quoting hell entirely. -d ignores newlines in the payload.
cmd = (
    "base64 -d > %s <<'B64EOF'\n%s\nB64EOF\n"
    "echo UPLOAD_OK; wc -c < %s" % (remote, data, remote)
)

c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
kw = dict(hostname=HOST, port=PORT, username=USER, timeout=15,
          look_for_keys=False, allow_agent=False)
if KEY:
    kw["key_filename"] = KEY
else:
    kw["password"] = PASS
c.connect(**kw)

stdin, stdout, stderr = c.exec_command(cmd)
out = stdout.read().decode("utf-8", "replace")
err = stderr.read().decode("utf-8", "replace")
print(out.strip())
if err.strip():
    print("ERR:", err.strip())
c.close()
