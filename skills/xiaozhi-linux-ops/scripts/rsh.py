#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Run a command on a remote Linux box over SSH.

Why this exists: many embedded boxes have no SFTP subsystem, and calling
chan.get_pty() makes some old sshd builds hang forever. Plain exec works.

Config comes from env vars so one script serves every device:
    RHOST  required   host or ip
    RUSER  default root
    RPASS  password (or use RKEY)
    RKEY   private key path (alternative to RPASS)
    RPORT  default 22
    RPTY   set 1 to allocate a pty (interactive commands only)

Usage:
    RHOST=192.168.2.10 RUSER=root RPASS=secret python rsh.py "uptime" 60
"""
import os
import sys
import time

import paramiko

HOST = os.environ.get("RHOST", "")
USER = os.environ.get("RUSER", "root")
PASS = os.environ.get("RPASS", "")
KEY = os.environ.get("RKEY", "")
PORT = int(os.environ.get("RPORT", "22"))
PTY = os.environ.get("RPTY") == "1"

if not HOST:
    sys.exit("RHOST is required")

cmd = sys.argv[1] if len(sys.argv) > 1 else "uname -a"
timeout = int(sys.argv[2]) if len(sys.argv) > 2 else 60

c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
kw = dict(
    hostname=HOST,
    port=PORT,
    username=USER,
    timeout=15,
    banner_timeout=30,
    auth_timeout=30,
    look_for_keys=False,
    allow_agent=False,
)
if KEY:
    kw["key_filename"] = KEY
else:
    kw["password"] = PASS

try:
    c.connect(**kw)
except Exception as e:
    print("CONNECT_FAIL:", type(e).__name__, e)
    sys.exit(2)

# Merge stderr into stdout so callers see everything in order.
chan = c.get_transport().open_session()
if PTY:
    chan.get_pty()
chan.exec_command(cmd)
chan.settimeout(timeout)

out = []
try:
    while True:
        if chan.recv_ready():
            out.append(chan.recv(65536))
        elif chan.recv_stderr_ready():
            out.append(chan.recv_stderr(65536))
        elif chan.exit_status_ready():
            break
        else:
            time.sleep(0.05)
    while chan.recv_ready():
        out.append(chan.recv(65536))
    while chan.recv_stderr_ready():
        out.append(chan.recv_stderr(65536))
except Exception:
    pass

rc = chan.recv_exit_status()
sys.stdout.write(b"".join(out).decode("utf-8", "replace"))
sys.stdout.write("\n[rc=%d]\n" % rc)
c.close()
