#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""google-voice-caller — local CLI (runs on your own machine).

It SSHes into a remote Linux box, drives a dedicated Chrome there over CDP
(remote debugging port), places Google Voice calls, and injects edge-tts speech
into the call through a PulseAudio virtual microphone.

Quick start:
    cp config.example.json config.json   # fill host / user / password / remote_dir
    python gv.py setup                   # bootstrap remote box (deps, mic, Chrome, cron)
    python gv.py login                   # sign in (email + password -> SMS code)
    python gv.py login-code 123456
    python gv.py call +8613800138000 --text "你好，我是 Muse。"
    python gv.py billing                 # balance + recent charges
    python gv.py cookies                 # export + verify cookies (also runs daily via cron)

Run `python gv.py <command> -h` for options. Requires: pip install paramiko
"""
import argparse
import json
import os
import re
import shlex
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_ROOT = os.path.dirname(HERE)
REMOTE_SRC = os.path.join(HERE, "remote")
STATE = os.path.join(SKILL_ROOT, "state")
REMOTE_FILES = ["act.py", "callflow.py", "ck_verify.py", "gen_tts.sh",
                "launch_chrome.sh", "refresh_cookies.sh", "setup_remote.sh"]
CORE = ["SID", "HSID", "SSID", "APISID", "SAPISID", "__Secure-1PSID", "__Secure-3PSID"]

STATE_JS = ("({url: location.href, pwd_field: !!document.querySelector('#idvPin, input[type=password], input[type=tel]'), "
            "text: (document.body.innerText||'').replace(/\\s+/g,' ').slice(0,400)})")


# --------------------------------------------------------------------------- config

def load_cfg(path=None):
    p = path or os.environ.get("GV_CONFIG") or os.path.join(SKILL_ROOT, "config.json")
    if not os.path.exists(p):
        sys.exit("config.json not found: %s\nCopy config.example.json to config.json and fill in host/user/password." % p)
    with open(p, encoding="utf-8") as fh:
        cfg = json.load(fh)
    for k in ("host", "user", "password"):
        if not cfg.get(k) or str(cfg[k]).startswith("YOUR_"):
            sys.exit("config.json: please fill in %r" % k)
    cfg.setdefault("port", 22)
    cfg.setdefault("remote_dir", "~/.gv-tools")
    cfg.setdefault("profile_dir", "~/.gv-profile")
    cfg.setdefault("display", ":99")
    cfg.setdefault("cdp_port", 9450)
    cfg.setdefault("chrome_bin", "")
    if "sudo_password" not in cfg:
        cfg["sudo_password"] = cfg["password"]
    return cfg


# --------------------------------------------------------------------------- ssh

class Remote:
    def __init__(self, cfg):
        try:
            import paramiko
        except ImportError:
            sys.exit("missing dependency: pip install paramiko")
        self.cfg = cfg
        self.c = paramiko.SSHClient()
        self.c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        try:
            self.c.connect(cfg["host"], port=int(cfg["port"]), username=cfg["user"], password=cfg["password"],
                           timeout=20, banner_timeout=20, auth_timeout=20, look_for_keys=False, allow_agent=False)
        except Exception as ex:
            sys.exit("SSH connect failed: %s: %s" % (type(ex).__name__, ex))
        i, o, e = self.c.exec_command("echo $HOME")
        self.home = o.read().decode("utf-8", "replace").strip()
        rd = str(cfg["remote_dir"])
        if rd.startswith("~"):
            rd = self.home + rd[1:]
        self.dir = rd.rstrip("/")
        pd = str(cfg["profile_dir"])
        if pd.startswith("~"):
            pd = self.home + pd[1:]
        self.profile = pd.rstrip("/")
        self.env = {
            "GV_DIR": self.dir,
            "GV_PROFILE_DIR": self.profile,
            "GV_DISPLAY": str(cfg["display"]),
            "GV_CDP_PORT": str(cfg["cdp_port"]),
            "GV_CHROME_BIN": str(cfg.get("chrome_bin") or ""),
            "GV_SUDO_PASS": str(cfg.get("sudo_password") or ""),
            "XDG_RUNTIME_DIR": self.dir + "/run",
            "PULSE_RUNTIME_PATH": self.dir + "/run/pulse",
            "PULSE_SERVER": "unix:" + self.dir + "/run/pulse/native",
        }

    def run(self, cmd, timeout=120):
        prefix = " ".join("%s=%s" % (k, shlex.quote(v)) for k, v in self.env.items() if v != "")
        full = prefix + " bash -c " + shlex.quote(cmd)
        i, o, e = self.c.exec_command(full, timeout=timeout)
        out = o.read().decode("utf-8", "replace")
        err = e.read().decode("utf-8", "replace")
        rc = o.channel.recv_exit_status()
        return out, err, rc

    def put(self, local, remote):
        with open(local, "rb") as fh:
            data = fh.read().replace(b"\r\n", b"\n")
        i, o, e = self.c.exec_command("cat > " + shlex.quote(remote))
        i.write(data)
        i.flush()
        i.channel.shutdown_write()
        return o.channel.recv_exit_status()

    def get(self, remote, local):
        i, o, e = self.c.exec_command("cat " + shlex.quote(remote))
        data = o.read()
        os.makedirs(os.path.dirname(local), exist_ok=True)
        with open(local, "wb") as fh:
            fh.write(data)
        return len(data)


def out_dir():
    d = os.path.join(STATE, "out")
    os.makedirs(d, exist_ok=True)
    return d


def upload_scripts(rem):
    for name in REMOTE_FILES:
        local = os.path.join(REMOTE_SRC, name)
        if not os.path.exists(local):
            sys.exit("missing remote script: " + local)
        if rem.put(local, rem.dir + "/" + name) != 0:
            sys.exit("upload failed: " + name)
    rem.run('chmod 755 "$GV_DIR"/*.sh "$GV_DIR"/*.py 2>/dev/null; true', timeout=30)


def ensure_chrome(rem):
    out, err, rc = rem.run('bash "$GV_DIR/launch_chrome.sh"', timeout=90)
    print("chrome:", out.strip())
    if rc != 0 and err.strip():
        print(err.strip()[-500:], file=sys.stderr)
    return rc == 0


# --------------------------------------------------------------------------- act bridge

def act_run(rem, steps, hint="voice.google.com", timeout=150, fetch=True):
    os.makedirs(STATE, exist_ok=True)
    sp = os.path.join(STATE, "_steps.json")
    with open(sp, "w", encoding="utf-8") as fh:
        json.dump(steps, fh, ensure_ascii=False)
    rem.put(sp, rem.dir + "/steps.json")
    cmd = 'timeout %d python3 "$GV_DIR/act.py" "$GV_DIR/steps.json" %s' % (max(60, timeout - 20), shlex.quote(hint))
    out, err, rc = rem.run(cmd, timeout=timeout)
    res = []
    for line in out.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except Exception:
            print("RAW:", line[:300])
            continue
        if fetch and r.get("path") and str(r["path"]).endswith(".png"):
            local = os.path.join(out_dir(), os.path.basename(r["path"]))
            rem.get(r["path"], local)
            r["local"] = local
        res.append(r)
    if err.strip():
        print("STDERR:", err.strip()[-500:])
    return res


def print_act(res):
    for r in res:
        if r.get("op") == "shot" and r.get("local"):
            print("shot:", r["local"])
        elif r.get("op") == "eval":
            print("eval:", json.dumps(r.get("value"), ensure_ascii=False))
        elif not r.get("ok"):
            print("FAIL:", json.dumps(r, ensure_ascii=False)[:300])


def last_eval(res):
    for r in reversed(res):
        if r.get("op") == "eval" and r.get("ok"):
            return r.get("value")
    return None


def js_click_re(pattern):
    return ("(()=>{const re=new RegExp(%s);"
            "const cands=Array.from(document.querySelectorAll('button,[role=button],a')).filter(e=>e.offsetWidth&&re.test((e.innerText||'').trim()));"
            "const el=cands[0]||Array.from(document.querySelectorAll('div,span')).filter(e=>e.offsetWidth&&e.children.length===0&&re.test((e.innerText||'').trim()))[0];"
            "if(!el)return 'notfound';el.click();return 'clicked:'+(el.innerText||'').trim().slice(0,40);})()") % json.dumps(pattern)


# --------------------------------------------------------------------------- commands

def install_cron(rem, hour):
    line = "0 %d * * * /bin/bash %s/refresh_cookies.sh >/dev/null 2>&1" % (hour, rem.dir)
    cmd = "(crontab -l 2>/dev/null | grep -v 'refresh_cookies.sh'; printf '%%s\\n' %s) | crontab -; crontab -l" % shlex.quote(line)
    out, err, rc = rem.run(cmd, timeout=30)
    return (out.strip() or err.strip())


def remove_cron(rem):
    cmd = "(crontab -l 2>/dev/null | grep -v 'refresh_cookies.sh') | crontab -; crontab -l 2>/dev/null; true"
    out, err, rc = rem.run(cmd, timeout=30)
    return out.strip()


def cmd_setup(args, cfg):
    rem = Remote(cfg)
    print("remote dir:", rem.dir, "| profile:", rem.profile)
    upload_scripts(rem)
    print("scripts uploaded")
    out, err, rc = rem.run('bash "$GV_DIR/setup_remote.sh"', timeout=900)
    print(out.strip())
    if err.strip():
        print("STDERR:", err.strip()[-800:])
    if rc != 0:
        print("SETUP_FAILED rc=%d" % rc)
        return 1
    if not args.no_cron:
        print("cron:\n" + install_cron(rem, args.cron_hour))
    print("SETUP_OK")
    return 0


def cmd_status(args, cfg):
    rem = Remote(cfg)
    print("ssh ok: %s@%s home=%s dir=%s" % (cfg["user"], cfg["host"], rem.home, rem.dir))
    if not ensure_chrome(rem):
        return 1
    res = act_run(rem, [{"op": "tabs"}], timeout=60, fetch=False)
    tabs = next((r.get("value") for r in res if r.get("op") == "tabs"), [])
    for t in tabs or []:
        print("  tab[%s] %s | %s" % (t.get("i"), (t.get("title") or "")[:40], (t.get("url") or "")[:90]))
    res2 = act_run(rem, [
        {"op": "use", "hint": "voice.google.com"},
        {"op": "goto", "url": "https://voice.google.com/u/0/calls", "timeout": 45000},
        {"op": "sleep", "ms": 4500},
        {"op": "eval", "js": "({url: location.href, text: (document.body.innerText||'').replace(/\\s+/g,' ').slice(0,140)})"},
        {"op": "eval", "js": "(()=>{window.__gvmic='pending'; if(navigator.mediaDevices&&navigator.mediaDevices.enumerateDevices){navigator.mediaDevices.enumerateDevices().then(ds=>{window.__gvmic=ds.filter(d=>d.kind==='audioinput').map(d=>d.label);}).catch(e=>{window.__gvmic='err:'+e});} return 'started';})()"},
        {"op": "sleep", "ms": 900},
        {"op": "eval", "js": "window.__gvmic"},
    ], timeout=60, fetch=False)
    evals = [r.get("value") for r in res2 if r.get("op") == "eval" and r.get("ok")]
    print("voice page:", json.dumps(evals[0] if evals else None, ensure_ascii=False))
    print("audio inputs:", json.dumps(evals[-1] if len(evals) > 1 else None, ensure_ascii=False))
    out, err, rc = rem.run('export PATH="$HOME/.local/bin:$PATH"; pactl list short sources; echo ---; pactl list short sinks; echo ---; '
                           'echo "edge-tts=$(command -v edge-tts || echo missing)"; echo "ffmpeg=$(command -v ffmpeg || echo missing)"; echo ---; '
                           'crontab -l 2>/dev/null | grep refresh_cookies || echo "no cron"', timeout=30)
    print(out.strip())
    return 0


def cmd_login(args, cfg):
    rem = Remote(cfg)
    if not ensure_chrome(rem):
        return 1
    email = args.email or cfg.get("voice_account")
    if not email:
        print("need --email or voice_account in config.json")
        return 2
    password = args.password or cfg.get("voice_password")
    if not password:
        import getpass
        password = getpass.getpass("Google password for %s: " % email)
    res1 = act_run(rem, [
        {"op": "goto", "url": "https://accounts.google.com/ServiceLogin?hl=en&continue=https://voice.google.com/", "timeout": 45000},
        {"op": "sleep", "ms": 3500},
        {"op": "click", "sel": "#identifierId", "timeout": 15000},
        {"op": "type", "sel": "#identifierId", "value": email, "delay": 45},
        {"op": "sleep", "ms": 500},
        {"op": "key", "key": "Enter"},
        {"op": "sleep", "ms": 4500},
        {"op": "shot", "name": "login_1_email"},
        {"op": "eval", "js": STATE_JS},
    ], hint="accounts.google.com", timeout=120)
    st = last_eval(res1)
    print("step1:", json.dumps(st, ensure_ascii=False))
    if not st or not st.get("pwd_field"):
        print("password field not found; see state/out/login_1_email.png")
        return 1
    res2 = act_run(rem, [
        {"op": "click", "sel": "input[type=password]", "timeout": 15000},
        {"op": "type", "sel": "input[type=password]", "value": password, "delay": 45},
        {"op": "sleep", "ms": 400},
        {"op": "key", "key": "Enter"},
        {"op": "sleep", "ms": 7000},
        {"op": "shot", "name": "login_2_password"},
        {"op": "eval", "js": STATE_JS},
    ], hint="accounts.google.com", timeout=150)
    st = last_eval(res2)
    print("step2:", json.dumps(st, ensure_ascii=False))
    url = (st or {}).get("url", "")
    text = (st or {}).get("text", "")
    if "voice.google.com" in url and "accounts.google.com" not in url:
        print("LOGIN_OK (already at voice.google.com)")
        return 0
    if re.search(r"Try another way|尝试其他方式|Get a verification code|获取验证码|2-Step|两步|Verify|验证|确认", text):
        res3 = act_run(rem, [
            {"op": "eval", "js": js_click_re("Try another way|尝试其他方式|尝试其他方法|更多方式")},
            {"op": "sleep", "ms": 3000},
            {"op": "shot", "name": "login_3_ways"},
            {"op": "eval", "js": "document.body.innerText.replace(/\\s+/g,' ').slice(0,500)"},
            {"op": "eval", "js": js_click_re("Get a verification code at|获取验证码|通过短信|发送验证码|短信")},
            {"op": "sleep", "ms": 3500},
            {"op": "shot", "name": "login_4_code_page"},
            {"op": "eval", "js": STATE_JS},
        ], hint="accounts.google.com", timeout=120)
        print_act(res3)
        print("VERIFICATION_REQUIRED: ask the user for the SMS code, then run: gv.py login-code <code>")
        return 3
    print("UNKNOWN_STATE: see state/out/login_2_password.png")
    return 1


def cmd_login_code(args, cfg):
    rem = Remote(cfg)
    res = act_run(rem, [
        {"op": "click", "sel": "#idvPin", "timeout": 10000},
        {"op": "key", "key": "Backspace"},
        {"op": "type", "sel": "#idvPin", "value": args.code, "delay": 120},
        {"op": "sleep", "ms": 500},
        {"op": "key", "key": "Enter"},
        {"op": "sleep", "ms": 9000},
        {"op": "shot", "name": "login_5_after_code"},
        {"op": "eval", "js": STATE_JS},
    ], hint="accounts.google.com", timeout=150)
    st = last_eval(res)
    print("after code:", json.dumps(st, ensure_ascii=False))
    if not st or "voice.google.com" not in st.get("url", ""):
        print("LOGIN_CODE_FAILED: see state/out/login_5_after_code.png")
        return 1
    res2 = act_run(rem, [
        {"op": "eval", "js": "(()=>{const b=Array.from(document.querySelectorAll('button')).find(e=>e.offsetWidth&&/^(关闭|Close)$/.test((e.innerText||'').trim())); if(b){b.click();return 'dialog closed';} return 'no dialog';})()"},
    ], timeout=60, fetch=False)
    for r in res2:
        if r.get("op") == "eval":
            print(r.get("value"))
    print("LOGIN_OK")
    return 0


def synth(rem, text, name=None, voice="zh-CN-XiaoxiaoNeural", rate="-5%"):
    name = name or ("msg_%s" % time.strftime("%H%M%S"))
    cmd = 'bash "$GV_DIR/gen_tts.sh" %s %s %s %s' % (
        shlex.quote(text), shlex.quote(name), shlex.quote(voice), shlex.quote(rate))
    out, err, rc = rem.run(cmd, timeout=150)
    lines = [l.strip() for l in out.splitlines() if l.strip()]
    if rc != 0 or len(lines) < 2:
        print(out)
        print(err[-500:])
        sys.exit("TTS failed rc=%s" % rc)
    return lines[0], float(lines[1])


def cmd_tts(args, cfg):
    rem = Remote(cfg)
    wav, dur = synth(rem, args.text, args.name, args.voice, args.rate)
    print("wav:", wav)
    print("duration: %.2fs" % dur)
    return 0


def cmd_call(args, cfg):
    rem = Remote(cfg)
    if not ensure_chrome(rem):
        return 1
    wav = None
    if args.text:
        wav, dur = synth(rem, args.text, args.name, args.voice, args.rate)
        print("TTS: %s (%.2fs)" % (wav, dur))
    elif args.wav:
        w = args.wav
        if "/" not in w:
            w = rem.dir + "/wav/" + (w if w.endswith(".wav") else w + ".wav")
        wav = w
    secs = args.secs or int(args.maxwait + args.delay + (args.loop if wav else args.tail) + 20)
    rec = "%s/out/rec_%s.wav" % (rem.dir, time.strftime("%H%M%S")) if args.rec else None
    parts = ['python3 "$GV_DIR/callflow.py"', shlex.quote(args.number), str(int(secs))]
    if wav:
        parts.append(shlex.quote(wav))
    parts += ["--maxwait", str(args.maxwait), "--delay", str(args.delay), "--tail", str(args.tail), "--loop", str(args.loop)]
    if rec:
        parts += ["--rec", shlex.quote(rec)]
    cmd = " ".join(parts)
    if args.dry_run:
        print("DRY-RUN:", cmd)
        return 0
    out, err, rc = rem.run(cmd, timeout=int(secs) + 60)
    print(out.strip())
    if err.strip():
        print("STDERR:", err.strip()[-600:])
    if rec:
        local = os.path.join(out_dir(), os.path.basename(rec))
        n = rem.get(rec, local)
        print("rec saved: %s (%d bytes)" % (local, n))
    return 0 if rc == 0 else rc


def cmd_hangup(args, cfg):
    rem = Remote(cfg)
    js = ("(()=>{const b=Array.from(document.querySelectorAll('button')).find(e=>e.offsetWidth&&"
          "/挂断|结束通话|Hang up|End call/i.test(e.getAttribute('aria-label')||'')); if(b){b.click();return 'hangup clicked';} return 'no hangup button';})()")
    res = act_run(rem, [{"op": "eval", "js": js}], timeout=60, fetch=False)
    print(last_eval(res))
    return 0


def cmd_cookies(args, cfg):
    rem = Remote(cfg)
    res = act_run(rem, [{"op": "cookies", "name": "cookies"}], timeout=90, fetch=False)
    cnt = 0
    for r in res:
        if r.get("op") == "cookies":
            cnt = r.get("count", 0)
    if cnt <= 0:
        print("COOKIE_FAIL export failed")
        return 1
    os.makedirs(STATE, exist_ok=True)
    local = os.path.join(STATE, "cookies.json")
    if os.path.exists(local):
        shutil.copy2(local, os.path.join(STATE, "cookies.prev.json"))
    n = rem.get(rem.dir + "/out/cookies.json", local)
    try:
        os.chmod(local, 0o600)
    except Exception:
        pass
    ck = json.load(open(local, encoding="utf-8"))
    now = time.time()
    missing = [nm for nm in CORE if not any(x["name"] == nm and "google" in x["domain"] for x in ck)]
    exps = [x["expires"] for x in ck if x["name"] in CORE and "google" in x["domain"] and x.get("expires", -1) > 0]
    min_exp = time.strftime("%Y-%m-%d", time.localtime(min(exps))) if exps else "session"
    soon = [x["name"] for x in ck if x.get("expires", -1) > 0 and x["expires"] - now < 7 * 86400]
    print("cookies=%d saved=%s missing_core=%s core_min_exp=%s expiring_7d=%s" % (len(ck), local, missing, min_exp, soon[:5]))
    out, err, rc = rem.run('GV_DIR="$GV_DIR" timeout 40 python3 "$GV_DIR/ck_verify.py"', timeout=60)
    line = next((l for l in out.splitlines() if l.startswith("VERIFY")), "")
    print(line or ("VERIFY_FAIL " + (out + err)[:200]))
    if missing or "status=200" not in line or "login_redirect=False" not in line:
        print("COOKIE_FAIL")
        return 1
    print("COOKIE_OK")
    return 0


def cmd_billing(args, cfg):
    rem = Remote(cfg)
    js = ("(()=>{const t=document.body.innerText.replace(/\\s+/g,' ');"
          "let i=t.indexOf('账单历史记录'); if(i<0) i=t.indexOf('Billing history');"
          "if(i<0) i=t.indexOf('余额'); if(i<0) i=t.indexOf('Balance');"
          "return i>=0 ? t.slice(Math.max(0,i-40), i+700) : t.slice(0,600);})()")
    res = act_run(rem, [
        {"op": "goto", "url": "https://voice.google.com/u/0/billing", "timeout": 45000},
        {"op": "sleep", "ms": 5000},
        {"op": "shot", "name": "billing"},
        {"op": "eval", "js": js},
        {"op": "goto", "url": "https://voice.google.com/u/0/calls", "timeout": 45000},
        {"op": "sleep", "ms": 3500},
    ], timeout=120)
    for r in res:
        if r.get("op") == "eval":
            print(r.get("value"))
        elif r.get("local"):
            print("screenshot:", r["local"])
    return 0


def cmd_cron(args, cfg):
    rem = Remote(cfg)
    if args.remove:
        print("cron removed; remaining:\n" + remove_cron(rem))
    else:
        print(install_cron(rem, args.hour))
    return 0


def cmd_act(args, cfg):
    rem = Remote(cfg)
    if args.steps.startswith("@"):
        steps = json.load(open(args.steps[1:], encoding="utf-8"))
    else:
        steps = json.loads(args.steps)
    res = act_run(rem, steps, hint=args.hint, timeout=args.timeout)
    for r in res:
        print(json.dumps(r, ensure_ascii=False)[:600])
    return 0


def cmd_sh(args, cfg):
    rem = Remote(cfg)
    out, err, rc = rem.run(args.command, timeout=args.timeout)
    print(out, end="")
    if err.strip():
        print("STDERR:", err.strip()[-800:], file=sys.stderr)
    return rc


def main():
    ap = argparse.ArgumentParser(description="Google Voice auto-caller: remote Chrome + edge-tts + virtual mic")
    ap.add_argument("--config", help="path to config.json (default: <skill>/config.json or $GV_CONFIG)")
    sub = ap.add_subparsers(dest="cmd")

    p = sub.add_parser("setup", help="bootstrap remote box: deps, pulse virtual mic, Chrome, daily cookie cron")
    p.add_argument("--no-cron", action="store_true")
    p.add_argument("--cron-hour", type=int, default=9)

    sub.add_parser("status", help="check ssh / chrome / voice page / mic devices / tools / cron")

    p = sub.add_parser("login", help="sign in to Google in the remote Chrome (email+password; 2SV code via SMS)")
    p.add_argument("--email")
    p.add_argument("--password")

    p = sub.add_parser("login-code", help="submit the SMS verification code")
    p.add_argument("code")

    p = sub.add_parser("tts", help="synthesize text to wav on the server")
    p.add_argument("text")
    p.add_argument("--voice", default="zh-CN-XiaoxiaoNeural")
    p.add_argument("--rate", default="-5%")
    p.add_argument("--name")

    p = sub.add_parser("call", help="dial a number and play TTS (looped during ringing by default)")
    p.add_argument("number", help="E.164, e.g. +8613800138000")
    p.add_argument("--text", help="message text (edge-tts synthesized on the server)")
    p.add_argument("--wav", help="use an existing wav in $GV_DIR/wav (name or absolute path) instead of --text")
    p.add_argument("--name", help="wav base name (default call_HHMMSS)")
    p.add_argument("--voice", default="zh-CN-XiaoxiaoNeural")
    p.add_argument("--rate", default="-5%")
    p.add_argument("--delay", type=float, default=11.0, help="seconds after timer appears before first TTS (GV intl notice ~8s + ring)")
    p.add_argument("--loop", type=float, default=45.0, help="keep replaying the wav for N seconds (0 = play once)")
    p.add_argument("--maxwait", type=float, default=30.0)
    p.add_argument("--tail", type=float, default=2.5)
    p.add_argument("--secs", type=int, default=0, help="hard limit for the whole call loop (auto if 0)")
    p.add_argument("--rec", action="store_true", help="record virtual mic loopback and download it")
    p.add_argument("--dry-run", action="store_true")

    sub.add_parser("hangup", help="click hang up on the Voice page")

    sub.add_parser("cookies", help="export cookies from remote Chrome + verify session (state/cookies.json)")

    sub.add_parser("billing", help="read balance and recent billing rows, then return to dialer")

    p = sub.add_parser("cron", help="install/remove the server-side daily cookie refresh crontab")
    p.add_argument("--hour", type=int, default=9)
    p.add_argument("--remove", action="store_true")

    p = sub.add_parser("act", help="run raw act.py steps (JSON string or @file.json)")
    p.add_argument("steps")
    p.add_argument("--hint", default="voice.google.com")
    p.add_argument("--timeout", type=int, default=150)

    p = sub.add_parser("sh", help="run a shell command on the remote box")
    p.add_argument("command")
    p.add_argument("--timeout", type=int, default=120)

    args = ap.parse_args()
    if not args.cmd:
        ap.print_help()
        return 2
    cfg = load_cfg(args.config)
    fn = {"setup": cmd_setup, "status": cmd_status, "login": cmd_login, "login-code": cmd_login_code,
          "tts": cmd_tts, "call": cmd_call, "hangup": cmd_hangup, "cookies": cmd_cookies,
          "billing": cmd_billing, "cron": cmd_cron, "act": cmd_act, "sh": cmd_sh}[args.cmd]
    try:
        return fn(args, cfg) or 0
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
