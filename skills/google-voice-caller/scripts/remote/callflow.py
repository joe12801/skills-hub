#!/usr/bin/env python3
"""Drive the logged-in Google Voice tab on the remote Chrome (remote side).

Dials a number, waits for the call timer ("已通话时长" / "In call"), optionally waits
--delay seconds (so Google's international routing notice finishes and the phone
starts ringing), then plays a wav into the virtual mic (PulseAudio sink gvmic).
With --loop N the wav is replayed every (wav duration + 0.3s) for N seconds so the
callee hears it whenever they pick up. Finally hangs up.

Usage:
  callflow.py <number> <seconds> [wav] [--maxwait 30] [--delay 11] [--loop 45]
              [--tail 2.5] [--rec out.wav]

Env: GV_DIR (default ~/.gv-tools), GV_CDP_PORT (default 9450).
Prints a timestamped log; last line is "RESULT answer_t=...".
"""
import sys, time, os, subprocess, re, faulthandler
from playwright.sync_api import sync_playwright

GV_DIR = os.environ.get("GV_DIR") or os.path.expanduser("~/.gv-tools")
OUT = os.path.join(GV_DIR, "out")
os.makedirs(OUT, exist_ok=True)
ENV = dict(os.environ, PULSE_SERVER="unix:%s/run/pulse/native" % GV_DIR)
CDP = os.environ.get("GV_CDP_URL", "http://127.0.0.1:%s" % os.environ.get("GV_CDP_PORT", "9450"))

number = sys.argv[1]
secs = float(sys.argv[2]) if len(sys.argv) > 2 and not sys.argv[2].startswith("--") else 20.0
wav = None
for a in sys.argv[3:]:
    if a.endswith(".wav") and "--rec" not in sys.argv[sys.argv.index(a) - 1:sys.argv.index(a)]:
        wav = a
maxwait = 30.0
tail = 2.5
rec = None
delay = 0.0
loop = 0.0
if "--maxwait" in sys.argv:
    maxwait = float(sys.argv[sys.argv.index("--maxwait") + 1])
if "--tail" in sys.argv:
    tail = float(sys.argv[sys.argv.index("--tail") + 1])
if "--rec" in sys.argv:
    rec = sys.argv[sys.argv.index("--rec") + 1]
if "--delay" in sys.argv:
    delay = float(sys.argv[sys.argv.index("--delay") + 1])
if "--loop" in sys.argv:
    loop = float(sys.argv[sys.argv.index("--loop") + 1])

faulthandler.dump_traceback_later(int(secs) + 60, exit=True)

DEEP = r"""(()=>{const walk=(n)=>{if(n.nodeType===3)return n.textContent;if(n.nodeType!==1&&n.nodeType!==11)return '';if(n.nodeType===1){const cs=getComputedStyle(n);if(cs.display==='none'||cs.visibility==='hidden')return '';}let s='';if(n.shadowRoot)s+=walk(n.shadowRoot)+' ';for(const c of n.childNodes){s+=walk(c)+' ';}return s;};return walk(document.body).replace(/\s+/g,' ').trim();})()"""
STATE_RE = re.compile(r"((?:正在连接|正在呼叫|已通话时长|通话结束|呼叫失败|无法接通|余额不足|语音信箱|忙碌|无人接听|Connecting|Calling|In call|Call ended|Call failed|No answer|Busy)[^a-z]{0,40})")
ANSWER_RE = re.compile(r"已通话时长|In call\b|Call time")


def log(*a):
    print(*a, flush=True)


def wav_duration(path):
    try:
        out = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path], stderr=subprocess.DEVNULL)
        return float(out.decode().strip())
    except Exception:
        return 5.0


with sync_playwright() as p:
    b = p.chromium.connect_over_cdp(CDP)
    ctx = b.contexts[0]
    pg = None
    for x in ctx.pages:
        if "voice.google.com" in (x.url or ""):
            pg = x
            break
    if pg is None:
        pg = ctx.new_page()
        pg.goto("https://voice.google.com/u/0/calls", wait_until="domcontentloaded")
        pg.wait_for_timeout(4000)
    log("page:", pg.url)

    js_focus = "(()=>{const i=Array.from(document.querySelectorAll('input')).find(e=>e.placeholder&&/姓名或电话|name or number/i.test(e.placeholder)); if(!i) return 'noinput'; i.focus(); i.select(); return 'ok';})()"
    log("focus:", pg.evaluate(js_focus))
    pg.keyboard.press("Backspace")
    pg.keyboard.type(number, delay=35)
    pg.wait_for_timeout(1200)
    val = pg.evaluate("(()=>{const i=Array.from(document.querySelectorAll('input')).find(e=>e.placeholder&&/姓名或电话|name or number/i.test(e.placeholder)); return i?i.value:null;})()")
    log("typed:", val)
    clicked = pg.evaluate("(()=>{const b=Array.from(document.querySelectorAll('button')).find(e=>e.offsetWidth && /^(呼叫|Call)/i.test(e.getAttribute('aria-label')||'')); if(!b) return 'nobtn'; b.click(); return b.getAttribute('aria-label');})()")
    log("clicked:", clicked)
    t0 = time.time()
    rec_proc = None
    if rec:
        rec_proc = subprocess.Popen(["parec", "-d", "gvmic.monitor", "--file-format=wav", rec], env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    answer_t = None
    tts_proc = None
    tts_end = None
    tts_start_at = None
    tts_done = False
    next_tts = 0.0
    replays = 0
    last = ""
    shots = 0
    empty_hits = 0
    while time.time() - t0 < secs:
        pg.wait_for_timeout(500)
        el = time.time() - t0
        try:
            txt = pg.evaluate(DEEP)
        except Exception as e:
            txt = "ERR " + str(e)
        m = STATE_RE.search(txt)
        short = m.group(1)[:60] if m else ""
        if short != last:
            log("[%4.1fs] state: %s" % (el, short))
            last = short
            shots += 1
            if shots <= 8:
                pg.screenshot(path=OUT + "/d2_state%02d.png" % shots)
        # caller hung up on the page -> stop looping the wav early
        if answer_t is not None and not short:
            empty_hits += 1
            if empty_hits >= 4:
                log("[%4.1fs] call ended on page, stopping" % el)
                break
        else:
            empty_hits = 0
        if answer_t is None and ANSWER_RE.search(txt):
            answer_t = el
            log("[%4.1fs] === CONNECT DETECTED (timer visible) ===" % el)
            pg.screenshot(path=OUT + "/d3_answered.png")
            tts_start_at = el + delay
            if delay > 0:
                log("[%4.1fs] waiting %.1fs before TTS (intl routing notice / ring time)" % (el, delay))
        if tts_start_at is not None and not tts_done and el >= tts_start_at:
            if tts_proc is not None and tts_proc.poll() is None:
                pass
            else:
                if tts_proc is not None:
                    replays += 1
                    if loop > 0 and el < tts_start_at + loop:
                        next_tts = el + 0.3
                    else:
                        tts_end = el
                        tts_done = True
                        log("[%4.1fs] TTS finished (%d passes)" % (el, replays))
                    tts_proc = None
                if not tts_done and tts_proc is None and el >= next_tts:
                    if wav:
                        if replays == 0:
                            try:
                                pg.screenshot(path=OUT + "/d4_tts_start.png")
                            except Exception:
                                pass
                            log("[%4.1fs] TTS start (%s, %.1fs, loop=%s)" % (el, wav, wav_duration(wav), loop))
                        tts_proc = subprocess.Popen(["paplay", "-d", "gvmic", wav], env=ENV)
                    else:
                        tts_end = el + tail
                        tts_done = True
        if tts_end is not None and el >= tts_end + tail:
            log("[%4.1fs] TTS finished + tail, hanging up" % el)
            break
        if answer_t is None and el > maxwait:
            log("[%4.1fs] no answer within %.0fs, giving up" % (el, maxwait))
            break
    pg.screenshot(path=OUT + "/d8_before_hangup.png")
    hung = False
    for sel in ["button[aria-label*='挂断']", "button[aria-label*='结束通话']", "button[aria-label*='End call']", "button[aria-label*='Hang up']"]:
        try:
            loc = pg.locator(sel).first
            if loc.count() > 0:
                loc.click(timeout=4000)
                log("hangup via", sel)
                hung = True
                break
        except Exception as e:
            log("hangup try fail", sel, str(e)[:100])
    if not hung:
        try:
            log("hangup js:", pg.evaluate("(()=>{const b=Array.from(document.querySelectorAll('button')).find(e=>/挂断|结束通话|Hang up|End call/i.test(e.getAttribute('aria-label')||'')); if(b){b.click();return 'ok'} return 'none'})()"))
        except Exception as e:
            log("hangup js err", e)
    if tts_proc and tts_proc.poll() is None:
        tts_proc.terminate()
    pg.wait_for_timeout(1200)
    pg.screenshot(path=OUT + "/d9_after_hangup.png")
    if rec_proc:
        rec_proc.terminate()
        try:
            rec_proc.wait(timeout=3)
        except Exception:
            pass
    log("RESULT answer_t=%s" % (("%.1f" % answer_t) if answer_t else "None"))
os._exit(0)
