#!/usr/bin/env python3
"""CDP driver for Apple account signup widget (iframe on appleid.apple.com).
Runs ON the remote host: python3 /tmp/apple_drv.py <cmd> [args]
Commands:
  ctxs                list execution contexts
  state               JSON summary of signup form (auto picks appleid iframe ctx)
  text [N]            innerText of the form context
  eval [--ctx N|--main]  evaluate JS (stdin when no arg; default: appleid iframe ctx)
  shot [path]         screenshot of the page
  nav <url>           navigate main page
  click <regex>       click first clickable whose text matches regex
"""
import sys, os, json, time, base64, urllib.request, websocket

# CDP port: default 9222 (the VNC desktop browser). Set APPLE_CDP_PORT=9223 to drive a
# separate headless Chromium without disturbing the user's VNC session.
PORT = int(os.environ.get('APPLE_CDP_PORT', '9222'))

def targets():
    return json.load(urllib.request.urlopen('http://127.0.0.1:%d/json/list' % PORT, timeout=10))

def page_target():
    for t in targets():
        if t.get('type') == 'page':
            return t
    raise SystemExit('ERR: no page target on port %d' % PORT)

class CDP:
    def __init__(self, url):
        self.ws = websocket.create_connection(url, timeout=90, suppress_origin=True)
        self.i = 0
        self.events = []
    def send(self, method, params=None):
        self.i += 1
        self.ws.send(json.dumps({'id': self.i, 'method': method, 'params': params or {}}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get('id') == self.i:
                if 'error' in msg:
                    raise RuntimeError(json.dumps(msg['error'], ensure_ascii=False))
                return msg.get('result', {})
            self.events.append(msg)
    def drain(self, t=0.6):
        self.ws.settimeout(t)
        try:
            while True:
                self.events.append(json.loads(self.ws.recv()))
        except Exception:
            pass
        self.ws.settimeout(90)
    def ev(self, expr, ctx=None, await_promise=True):
        params = {'expression': expr, 'awaitPromise': await_promise, 'returnByValue': True}
        if ctx: params['contextId'] = int(ctx)
        r = self.send('Runtime.evaluate', params)
        if 'exceptionDetails' in r:
            raise RuntimeError('JS EXC: ' + json.dumps(r['exceptionDetails'], ensure_ascii=False)[:900])
        v = r.get('result', {}).get('value')
        return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)

def contexts(c):
    c.send('Runtime.enable')
    c.drain(0.8)
    out = []
    for e in c.events:
        if e.get('method') == 'Runtime.executionContextCreated':
            ctx = e['params']['context']
            aux = ctx.get('auxData', {})
            out.append({'id': ctx['id'], 'origin': ctx.get('origin', ''), 'name': ctx.get('name', ''),
                        'frameId': aux.get('frameId'), 'isDefault': aux.get('isDefault')})
    return out

def pick_ctx(c, ctxid=None):
    if ctxid:
        return int(ctxid)
    cs = contexts(c)
    apple = [x for x in cs if 'appleid.apple.com' in (x['origin'] or '') and x.get('isDefault')]
    if apple:
        return apple[0]['id']
    apple = [x for x in cs if 'appleid.apple.com' in (x['origin'] or '')]
    if apple:
        return apple[0]['id']
    return None

STATE_JS = r"""(()=>{
const vis = el => !!(el.offsetParent || el.getClientRects().length);
const lab = el => el.getAttribute('aria-label') || el.getAttribute('placeholder') || el.getAttribute('name') || el.id || '';
const inputs=[...document.querySelectorAll('input')].map(i=>({id:i.id,name:i.name,type:i.type,label:lab(i),ac:i.getAttribute('autocomplete'),vis:vis(i),val:(i.type==='password'?'***':i.value),checked:i.checked}));
const sels=[...document.querySelectorAll('select')].map(s=>({id:s.id,name:s.name,label:lab(s),ac:s.getAttribute('autocomplete'),vis:vis(s),val:s.value,opts:[...s.options].slice(0,8).map(o=>o.value+'|'+o.text)}));
const btns=[...document.querySelectorAll('button,[role=button]')].filter(vis).map(b=>((b.innerText||'').trim().replace(/\s+/g,' ')||b.getAttribute('aria-label')||'').slice(0,60));
const cbs=[...document.querySelectorAll('input[type=checkbox]')].map(c=>({id:c.id,name:c.name,label:lab(c),checked:c.checked,vis:vis(c)}));
const imgs=[...document.querySelectorAll('img')].filter(vis).map(i=>({src:(i.src||'').slice(0,90),alt:i.alt,id:i.id}));
return JSON.stringify({url:location.href,title:document.title,h:document.body.innerText.slice(-1600),inputs,sels,btns,cbs,imgs});
})()"""

def main():
    cmd = sys.argv[1]
    t = page_target()
    c = CDP(t['webSocketDebuggerUrl'])
    if cmd == 'ctxs':
        for x in contexts(c): print(json.dumps(x, ensure_ascii=False))
    elif cmd == 'state':
        ctx = pick_ctx(c)
        print('ctx=', ctx)
        print(c.ev(STATE_JS, ctx))
    elif cmd == 'text':
        ctx = pick_ctx(c)
        n = int(sys.argv[2]) if len(sys.argv) > 2 else 4000
        print(c.ev('document.body.innerText.slice(0,%d)' % n, ctx))
    elif cmd == 'eval':
        args = sys.argv[2:]
        ctx = pick_ctx(c)
        if args and args[0] == '--ctx':
            ctx = args[1]; args = args[2:]
        elif args and args[0] == '--main':
            ctx = None; args = args[1:]
        expr = args[0] if args else sys.stdin.read()
        print(c.ev(expr, ctx))
    elif cmd == 'shot':
        out = sys.argv[2] if len(sys.argv) > 2 else '/tmp/shot.png'
        r = c.send('Page.captureScreenshot', {'format': 'png'})
        open(out, 'wb').write(base64.b64decode(r['data']))
        print('saved', out)
    elif cmd == 'nav':
        c.send('Page.enable')
        c.send('Page.navigate', {'url': sys.argv[2]})
        time.sleep(6)
        print(c.ev('JSON.stringify({url:location.href,title:document.title})'))
    elif cmd == 'click':
        pat = sys.argv[2]
        ctx = pick_ctx(c)
        js = r"""(()=>{const re=new RegExp(%s,'i');
const vis = el => !!(el.offsetParent || el.getClientRects().length);
const els=[...document.querySelectorAll('button,[role=button],a,input[type=submit]')].filter(vis).filter(e=>re.test(((e.innerText||e.value||'').trim().replace(/\s+/g,' '))));
if(!els.length) return 'NOT_FOUND';
els[0].click(); return 'CLICKED: '+((els[0].innerText||els[0].value||'').trim().slice(0,60));})()""" % json.dumps(pat)
        print(c.ev(js, ctx))
    else:
        raise SystemExit('unknown cmd: ' + cmd)

if __name__ == '__main__':
    main()
