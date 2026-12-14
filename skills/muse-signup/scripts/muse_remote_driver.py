#!/usr/bin/env python3
"""CDP driver for Muse signup over a remote CDP endpoint (e.g. GitHub Actions Chrome via cloudflared tunnel).

Env: CDP_URL=https://xxx.trycloudflare.com  (falls back to 127.0.0.1:9222)
Usage: python muse_remote_driver.py <cmd> [args]

Commands:
  state                 JSON summary of current page (url/title/tz/selects/inputs/buttons)
  text [N]              print document.body.innerText (first N chars, default 4000)
  shot [path]           save PNG screenshot (default /tmp/shot.png)
  nav <url>             navigate current page
  eval [js-or-@file]    evaluate JS (stdin when no arg)
  email <address>       fill "Mobile number or email" and click Continue
  code <otp>            fill "6-digit security code"; waits for auto-submit, clicks Confirm if still needed
  dob <YYYY-MM-DD>      set birthday via hidden React selects (bday-month/day/year)
  name <First> <Last>   fill First name / Last name inputs
  confirm               click the submit button (Confirm / Continue)
  click <text-regex>    click first button/role=button whose text matches regex (case-insensitive)
"""
import os, ssl, sys, json, time, base64, urllib.request, websocket

PORT = 9222
CDP_BASE = os.environ.get('CDP_URL', '').rstrip('/')
CDP_USER = CDP_PASS = ''
if '://' in CDP_BASE:
    _sch, _rest = CDP_BASE.split('://', 1)
    if '@' in _rest.split('/', 1)[0]:
        _cred, _host = _rest.split('@', 1)
        CDP_USER, CDP_PASS = _cred.split(':', 1)
        CDP_BASE = _sch + '://' + _host


def _auth_header():
    if CDP_USER:
        return 'Basic ' + base64.b64encode((CDP_USER + ':' + CDP_PASS).encode()).decode()
    return None

SETVAL = (
    "const setNative=(el,v)=>{"
    "const proto=el.tagName==='SELECT'?HTMLSelectElement.prototype:HTMLInputElement.prototype;"
    "const s=Object.getOwnPropertyDescriptor(proto,'value').set;"
    "s.call(el,v);"
    "el.dispatchEvent(new Event('input',{bubbles:true}));"
    "el.dispatchEvent(new Event('change',{bubbles:true}));"
    "return el.value;};"
)


def targets():
    if CDP_BASE:
        req = urllib.request.Request(CDP_BASE + '/json/list')
        h = _auth_header()
        if h:
            req.add_header('Authorization', h)
        return json.load(urllib.request.urlopen(req, timeout=20))
    return json.load(urllib.request.urlopen('http://127.0.0.1:%d/json/list' % PORT, timeout=10))


def ws_url(t):
    u = t['webSocketDebuggerUrl']
    if CDP_BASE:
        p = u.split('/devtools/', 1)[1]
        host = CDP_BASE.split('://', 1)[1]
        return 'wss://' + host + '/devtools/' + p
    return u


def page_target():
    pages = [t for t in targets() if t.get('type') == 'page']
    for t in pages:
        if 'muse.ai' in (t.get('url') or ''):
            return t
    if pages:
        return pages[0]
    raise SystemExit('ERR: no page target')


class CDP:
    def __init__(self, url):
        if url.startswith('wss://'):
            h = _auth_header()
            self.ws = websocket.create_connection(url, timeout=60, suppress_origin=True, sslopt={'cert_reqs': ssl.CERT_NONE}, header=(['Authorization: ' + h] if h else None))
        else:
            self.ws = websocket.create_connection(url, timeout=60, suppress_origin=True)
        self.i = 0

    def send(self, method, params=None):
        self.i += 1
        self.ws.send(json.dumps({'id': self.i, 'method': method, 'params': params or {}}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get('id') == self.i:
                if 'error' in msg:
                    raise RuntimeError(msg['error'])
                return msg.get('result', {})

    def ev(self, expr, await_promise=True):
        r = self.send('Runtime.evaluate', {'expression': expr, 'awaitPromise': await_promise, 'returnByValue': True})
        if 'exceptionDetails' in r:
            raise RuntimeError('JS EXC: ' + json.dumps(r['exceptionDetails'], ensure_ascii=False)[:600])
        v = r.get('result', {}).get('value')
        if isinstance(v, str):
            return v
        return json.dumps(v, ensure_ascii=False)


def cmd_state(c):
    js = """(()=>JSON.stringify({
      url: location.href, title: document.title,
      tz: Intl.DateTimeFormat().resolvedOptions().timeZone,
      sels: [...document.querySelectorAll('select')].map(s => (s.getAttribute('autocomplete')||'') + '=' + s.value),
      inputs: [...document.querySelectorAll('input')].filter(i => i.offsetParent).map(i => (i.getAttribute('aria-label')||i.placeholder||i.type)),
      buttons: [...document.querySelectorAll('button')].filter(b => b.offsetParent).map(b => ((b.innerText||'').trim() || b.getAttribute('aria-label') || '')).slice(0,12)
    }))()"""
    return c.ev(js)


def cmd_email(c, addr):
    js = """(()=>{""" + SETVAL + """
      const i = document.querySelector('input[aria-label="Mobile number or email"]')
             || document.querySelector('input[type=email]')
             || [...document.querySelectorAll('input')].find(x => x.offsetParent && x.type === 'text');
      if (!i) return 'ERR: no email input';
      const v = setNative(i, %s);
      const b = [...document.querySelectorAll('button')].find(x => x.type === 'submit' && /continue|next/i.test(x.innerText || ''))
             || [...document.querySelectorAll('button')].find(x => x.type === 'submit');
      if (!b) return 'filled:' + v + ' ERR: no submit button';
      b.click();
      return 'filled:' + v + ' clicked:' + (b.innerText || '').trim();
    })()""" % json.dumps(addr)
    return c.ev(js)


def cmd_code(c, otp):
    js = """(()=>{""" + SETVAL + """
      const i = document.querySelector('input[aria-label="6-digit security code"]')
             || document.querySelector('input[inputmode="numeric"]')
             || document.querySelector('input[type="tel"]')
             || document.querySelector('input[autocomplete="one-time-code"]');
      if (!i) return 'ERR: no code input';
      return 'filled:' + setNative(i, %s);
    })()""" % json.dumps(otp)
    out = c.ev(js)
    if out.startswith('ERR'):
        return out
    # Page auto-submits once the 6 digits are complete; poll for transition.
    for _ in range(10):
        time.sleep(1)
        probe = c.ev("""(()=>JSON.stringify({
          hasInput: !!document.querySelector('input[aria-label="6-digit security code"], input[inputmode="numeric"], input[type="tel"]'),
          confirmEnabled: !!([...document.querySelectorAll('button')].find(x => x.type === 'submit' && /confirm/i.test(x.innerText || '') && !x.disabled)),
          url: location.href
        }))()""")
        st = json.loads(probe)
        if not st.get('hasInput'):
            return out + ' advanced:' + st.get('url', '')
        if st.get('confirmEnabled'):
            r = c.ev("""(()=>{const b=[...document.querySelectorAll('button')].find(x => x.type === 'submit' && /confirm/i.test(x.innerText || '') && !x.disabled); if (!b) return 'ERR: confirm vanished'; b.click(); return 'clicked:' + (b.innerText || '').trim();})()""")
            return out + ' ' + r
    return out + ' STILL_ON_CODE_PAGE'


def cmd_dob(c, date_str):
    y, m, d = [int(x) for x in date_str.split('-')]
    # Set each select in its own task: changing the month can make React re-render
    # (and replace) the day select node, which would silently drop a day value set
    # in the same tick. Re-query every time and pause for the re-render.
    pick = """(()=>{""" + SETVAL + """
      const el = document.querySelector('select[autocomplete="%s"]') || document.querySelectorAll('select')[%d];
      if (!el) return 'ERR: no %s select';
      return 'ok:' + setNative(el, %d);
    })()"""
    out = [c.ev(pick % ('bday-month', 0, 'month', m))]
    time.sleep(0.8)
    out.append(c.ev(pick % ('bday-day', 1, 'day', d)))
    time.sleep(0.8)
    out.append(c.ev(pick % ('bday-year', 2, 'year', y)))
    time.sleep(0.8)
    js = """(()=>JSON.stringify({
      sets: %s,
      vals: [...document.querySelectorAll('select')].map(s => s.value),
      shown: [...document.querySelectorAll('button')].filter(b => ['Month','Day','Year'].includes(b.getAttribute('aria-label')||''))
        .map(b => b.getAttribute('aria-label') + '=' + (b.innerText||'').trim())
    }))()""" % json.dumps(out)
    return c.ev(js)


def cmd_name(c, first, last):
    js = """(()=>{""" + SETVAL + """
      const a = document.querySelector('input[aria-label="First name"]');
      const b = document.querySelector('input[aria-label="Last name"]');
      if (!a || !b) return 'ERR: no name inputs';
      return JSON.stringify([setNative(a, %s), setNative(b, %s)]);
    })()""" % (json.dumps(first), json.dumps(last))
    return c.ev(js)


def cmd_confirm(c):
    js = """(()=>{
      const all = [...document.querySelectorAll('button')].filter(x => x.type === 'submit');
      const b = all.find(x => /confirm|continue/i.test(x.innerText || '')) || all[0];
      if (!b) return 'ERR: no submit button';
      if (b.disabled) return 'disabled:' + (b.innerText || '').trim();
      b.click();
      return 'clicked:' + (b.innerText || '').trim();
    })()"""
    return c.ev(js)


def cmd_click(c, pattern):
    js = """(()=>{
      const re = new RegExp(%s, 'i');
      const els = [...document.querySelectorAll('button, [role=button], a')].filter(e => e.offsetParent);
      const b = els.find(e => re.test((e.innerText || '').trim()) || re.test(e.getAttribute('aria-label') || ''));
      if (!b) return 'ERR: no clickable matching';
      if (b.disabled) return 'disabled:' + (b.innerText || '').trim();
      b.click();
      return 'clicked:' + ((b.innerText || '').trim() || b.getAttribute('aria-label'));
    })()""" % json.dumps(pattern)
    return c.ev(js)


def main():
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    cmd = sys.argv[1]
    if cmd == 'targets':
        for t in targets():
            print(t.get('type'), t.get('url'))
        return
    t = page_target()
    c = CDP(ws_url(t))
    c.send('Runtime.enable')

    if cmd == 'state':
        print(cmd_state(c))
    elif cmd == 'text':
        n = int(sys.argv[2]) if len(sys.argv) > 2 else 4000
        print(c.ev('document.body.innerText')[:n])
    elif cmd == 'shot':
        out = sys.argv[2] if len(sys.argv) > 2 else '/tmp/shot.png'
        c.send('Page.enable')
        r = c.send('Page.captureScreenshot', {'format': 'png'})
        open(out, 'wb').write(base64.b64decode(r['data']))
        print('saved', out)
    elif cmd == 'nav':
        c.send('Page.enable')
        c.send('Page.navigate', {'url': sys.argv[2]})
        time.sleep(4)
        print(c.ev('JSON.stringify({url:location.href,title:document.title})'))
    elif cmd == 'eval':
        if len(sys.argv) > 2:
            arg = sys.argv[2]
            expr = open(arg[1:], encoding='utf-8').read() if arg.startswith('@') else arg
        else:
            expr = sys.stdin.read()
        print(c.ev(expr))
    elif cmd == 'email':
        print(cmd_email(c, sys.argv[2]))
    elif cmd == 'code':
        print(cmd_code(c, sys.argv[2]))
    elif cmd == 'dob':
        print(cmd_dob(c, sys.argv[2]))
    elif cmd == 'name':
        print(cmd_name(c, sys.argv[2], sys.argv[3]))
    elif cmd == 'confirm':
        print(cmd_confirm(c))
    elif cmd == 'click':
        print(cmd_click(c, sys.argv[2]))
    elif cmd == 'cdp':
        params = json.loads(sys.argv[3]) if len(sys.argv) > 3 else {}
        print(json.dumps(c.send(sys.argv[2], params))[:400])
    else:
        raise SystemExit('unknown cmd: ' + cmd)


if __name__ == '__main__':
    main()
