import base64
import os
import subprocess
import tempfile

SERIAL = os.environ.get('KS_ADB_SERIAL', '')


def run_adb(args, timeout=15):
    if not SERIAL:
        return '[ERROR] KS_ADB_SERIAL env var not set (explicit target serial required)', -2
    with tempfile.TemporaryFile() as fo, tempfile.TemporaryFile() as fe:
        p = subprocess.Popen(['adb', '-s', SERIAL] + args, stdin=subprocess.DEVNULL, stdout=fo, stderr=fe)
        try:
            rc = p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                p.kill()
                p.wait(timeout=5)
            except Exception:
                pass
            return '[TIMEOUT after %ss]' % timeout, -999
        fo.seek(0)
        fe.seek(0)
        out = fo.read().decode('utf-8', 'replace')
        err = fe.read().decode('utf-8', 'replace')
        if err and rc != 0:
            out += '\n[stderr] ' + err
        return out, rc


def sh_root(cmd, timeout=15):
    b64 = base64.b64encode(cmd.encode('utf-8')).decode('ascii')
    # echo/base64 runs as shell, pipes script into su -c sh; su stdin is DEVNULL via Popen stdin
    out, rc = run_adb(['shell', 'echo %s | base64 -d | su -c sh' % b64], timeout=timeout)
    return out
