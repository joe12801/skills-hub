#!/usr/bin/env python3
"""Muse invite helper — runs ON the remote host (talks to Chromium CDP 127.0.0.1:9222).

Usage (on the remote host):
  python3 /tmp/muse_invite.py status          # JSON: 当前登录账号 + 邀请码状态
  python3 /tmp/muse_invite.py code            # 打印当前账号的邀请码（没有则打印 null）
  python3 /tmp/muse_invite.py redeem <CODE>   # 用当前账号兑换邀请码，并回显兑换后的状态

The page must be on https://muse.ai/ (same-origin fetch with cookies).
"""
import sys, json, urllib.request, websocket

PORT = 9222


def page_ws():
    tabs = json.load(urllib.request.urlopen('http://127.0.0.1:%d/json/list' % PORT, timeout=10))
    for t in tabs:
        if t.get('type') == 'page':
            return t['webSocketDebuggerUrl']
    raise SystemExit('ERR: no page target on port %d' % PORT)


class CDP:
    def __init__(self, url):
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

    def ev(self, expr):
        r = self.send('Runtime.evaluate', {'expression': expr, 'awaitPromise': True, 'returnByValue': True})
        if 'exceptionDetails' in r:
            raise RuntimeError('JS EXC: ' + json.dumps(r['exceptionDetails'], ensure_ascii=False)[:600])
        v = r.get('result', {}).get('value')
        return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)


STATUS_JS = r"""(async()=>{
  const out = {url: location.href};
  try {
    const r = await fetch('/api/auth/check', {method:'POST', credentials:'include', cache:'no-store'});
    const j = await r.json().catch(()=>({}));
    out.auth = {status: r.status, ok: !!j.ok, viewer_id: j.viewer_id || null, type: j.type || null};
  } catch(e) { out.auth = 'ERR ' + e; }
  try {
    const r = await fetch('/api/hatch/invite', {credentials:'include', cache:'no-store'});
    const j = await r.json().catch(()=>({}));
    const m = (j.subtitle || '').match(/(\d+)\s+uses?\s+left/i);
    out.invite = {
      status: r.status,
      invite_state: j.invite_state || null,
      code: j.code || null,
      has_redeemed_invite_code: j.has_redeemed_invite_code,
      use_count: j.use_count,
      max_uses: j.max_uses,
      uses_left: m ? Number(m[1]) : null
    };
  } catch(e) { out.invite = 'ERR ' + e; }
  return JSON.stringify(out);
})()"""


def status(c):
    return c.ev(STATUS_JS)


def redeem(c, code):
    js = r"""(async()=>{
      try {
        const r = await fetch('/api/hatch/invite-code/redeem', {
          method:'POST', credentials:'include', cache:'no-store',
          headers:{'Content-Type':'application/json'},
          body: JSON.stringify({code: %s, supportsRedemptionStatus: true})
        });
        return r.status + ' ' + (await r.text());
      } catch(e) { return 'ERR ' + e; }
    })()""" % json.dumps(code)
    return c.ev(js)


def main():
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    cmd = sys.argv[1]
    c = CDP(page_ws())
    c.send('Runtime.enable')
    if cmd == 'status':
        print(status(c))
    elif cmd == 'code':
        st = json.loads(status(c))
        inv = st.get('invite') or {}
        print(inv.get('code') if isinstance(inv, dict) else None)
    elif cmd == 'redeem':
        if len(sys.argv) < 3:
            raise SystemExit('usage: muse_invite.py redeem <CODE>')
        code = sys.argv[2].strip()
        print('redeem:', redeem(c, code))
        print('after:', status(c))
    else:
        raise SystemExit('unknown cmd: ' + cmd)


if __name__ == '__main__':
    main()
