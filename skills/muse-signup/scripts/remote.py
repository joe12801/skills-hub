#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SSH helper for the Muse signup remote host (password auth, non-interactive).

Usage:
  python remote.py '<remote command>'                  run a command on the remote host
  python remote.py --put <local_file> [name]           upload to /tmp/<name> (default: basename)
  python remote.py --get <name> <local_file>           download /tmp/<name>
  python remote.py --cfg <key>                         print a config value (desktop_user / display / ...)
  python remote.py --check                             connectivity + WARP proxy probe

Credentials come from environment variables first, then config.json in the skill
root (same directory as SKILL.md; gitignored):
  MUSE_SSH_HOST   MUSE_SSH_USER   MUSE_SSH_PORT   MUSE_SSH_PASS
Other config.json keys: desktop_user, display, warp_proxy, warp_port, chromium, mail_ui
"""
import json
import os
import shlex
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)

DEFAULTS = {
    'ssh_user': 'root',
    'ssh_port': 22,
    'desktop_user': 'joe1280',
    'display': ':1',
    'warp_proxy': 'http://127.0.0.1:40000',
    'warp_port': '40000',
    'chromium': '/usr/bin/chromium',
    'mail_ui': 'https://webui.joe1280.cc.cd/',
}


def load_cfg():
    cfg = {}
    path = os.path.join(SKILL_DIR, 'config.json')
    if os.path.isfile(path):
        with open(path, encoding='utf-8') as fh:
            cfg = json.load(fh)
    merged = dict(DEFAULTS)
    merged.update({k: v for k, v in cfg.items() if v not in (None, '')})
    for env_key, cfg_key in (
        ('MUSE_SSH_HOST', 'ssh_host'),
        ('MUSE_SSH_USER', 'ssh_user'),
        ('MUSE_SSH_PORT', 'ssh_port'),
        ('MUSE_SSH_PASS', 'ssh_pass'),
    ):
        if os.environ.get(env_key):
            merged[cfg_key] = os.environ[env_key]
    return merged


def make_askpass(password):
    fd, path = tempfile.mkstemp(prefix='muse_askpass_', suffix='.sh')
    os.close(fd)
    quoted = password.replace("'", "'\"'\"'")
    with open(path, 'w', encoding='utf-8', newline='\n') as fh:
        fh.write("#!/bin/sh\nprintf '%s' '" + quoted + "'\n")
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass
    return path


def ssh_base(cfg):
    return [
        'ssh',
        '-o', 'StrictHostKeyChecking=accept-new',
        '-o', 'ConnectTimeout=20',
        '-o', 'PreferredAuthentications=password',
        '-o', 'PubkeyAuthentication=no',
        '-p', str(cfg.get('ssh_port', 22)),
        '%s@%s' % (cfg.get('ssh_user', 'root'), cfg['ssh_host']),
    ]


def run_ssh(cfg, remote_cmd, stdin_data=None, capture=False):
    ask = make_askpass(cfg.get('ssh_pass', ''))
    env = dict(os.environ)
    env['SSH_ASKPASS'] = ask
    env['SSH_ASKPASS_REQUIRE'] = 'force'
    env['DISPLAY'] = env.get('DISPLAY', ':0')
    try:
        return subprocess.run(
            ssh_base(cfg) + [remote_cmd],
            input=stdin_data,
            env=env,
            stdout=subprocess.PIPE if capture else None,
        )
    finally:
        try:
            os.unlink(ask)
        except OSError:
            pass


def main():
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    cfg = load_cfg()
    arg = sys.argv[1]

    if arg == '--cfg':
        key = sys.argv[2]
        val = cfg.get(key)
        if val is None:
            raise SystemExit('unknown config key: %s' % key)
        print(val)
        return 0

    if not cfg.get('ssh_host'):
        raise SystemExit(
            'missing ssh_host: copy config.example.json to config.json and fill it in, '
            'or set MUSE_SSH_HOST / MUSE_SSH_PASS')

    if arg == '--check':
        cmd = ('echo SSH_OK; uname -sr; '
               'warp-cli --accept-tos status 2>&1 | head -2; '
               'ss -ltnp 2>/dev/null | grep ":%s" || echo "no warp proxy"; '
               'curl -s -m 10 --proxy %s https://www.cloudflare.com/cdn-cgi/trace '
               '| grep -E "^(ip|loc|colo|warp)="' % (cfg['warp_port'], cfg['warp_proxy']))
        return run_ssh(cfg, cmd).returncode

    if arg == '--put':
        # Remote target is always /tmp/<name>: on Windows Git Bash, passing a remote
        # "/tmp/..." argument would be rewritten into a local Windows path by MSYS.
        local = sys.argv[2]
        name = os.path.basename(sys.argv[3]) if len(sys.argv) > 3 else os.path.basename(local)
        if '/' in name or '\\' in name:
            raise SystemExit('remote name must be a bare file name (uploads go to /tmp/<name>)')
        with open(local, 'rb') as fh:
            data = fh.read()
        return run_ssh(cfg, 'cat > %s' % shlex.quote('/tmp/' + name), stdin_data=data).returncode

    if arg == '--get':
        name = os.path.basename(sys.argv[2])
        local = sys.argv[3]
        res = run_ssh(cfg, 'cat %s' % shlex.quote('/tmp/' + name), capture=True)
        if res.returncode != 0:
            return res.returncode
        with open(local, 'wb') as fh:
            fh.write(res.stdout or b'')
        print('saved', local)
        return 0

    if arg.startswith('--'):
        raise SystemExit('unknown option: %s' % arg)

    # Plain remote command; keep stdin attached so `... | python remote.py 'cat > /tmp/x'` works.
    return run_ssh(cfg, arg).returncode


if __name__ == '__main__':
    sys.exit(main())
