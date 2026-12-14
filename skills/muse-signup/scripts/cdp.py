#!/usr/bin/env python3
"""Minimal CDP driver for Chromium on the remote host (remote debugging port 9222).

Commands:
  eval [js-or-@file]   evaluate JS (reads stdin when no arg)
  nav <url>            navigate current page and wait
  text                 print document.body.innerText
  shot [path]          save PNG screenshot
  targets              list debug targets
"""
import sys, json, time, base64, urllib.request, websocket

PORT = 9222

def targets():
    return json.load(urllib.request.urlopen('http://127.0.0.1:%d/json/list' % PORT, timeout=10))

def page_target():
    for t in targets():
        if t.get('type') == 'page':
            return t
    raise SystemExit('no page target')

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

def main():
    cmd = sys.argv[1]
    if cmd == 'targets':
        for t in targets():
            print(t.get('type'), t.get('url'))
        return
    t = page_target()
    c = CDP(t['webSocketDebuggerUrl'])
    c.send('Runtime.enable')
    if cmd == 'eval':
        expr = sys.stdin.read() if len(sys.argv) < 3 else sys.argv[2]
        r = c.send('Runtime.evaluate', {'expression': expr, 'awaitPromise': True, 'returnByValue': True})
        res = r.get('result', {})
        if res.get('subtype') == 'error' or 'exceptionDetails' in r:
            print('EXC:', json.dumps(r.get('exceptionDetails', {}), ensure_ascii=False)[:800])
        v = res.get('value')
        print(v if isinstance(v, str) else json.dumps(v, ensure_ascii=False))
    elif cmd == 'nav':
        url = sys.argv[2]
        c.send('Page.enable')
        c.send('Page.navigate', {'url': url})
        time.sleep(4)
        r = c.send('Runtime.evaluate', {'expression': 'JSON.stringify({url:location.href,title:document.title})', 'returnByValue': True})
        print(r['result'].get('value'))
    elif cmd == 'shot':
        out = sys.argv[2] if len(sys.argv) > 2 else '/tmp/shot.png'
        r = c.send('Page.captureScreenshot', {'format': 'png'})
        open(out, 'wb').write(base64.b64decode(r['data']))
        print('saved', out)
    elif cmd == 'text':
        r = c.send('Runtime.evaluate', {'expression': 'document.body.innerText', 'returnByValue': True})
        print(r['result'].get('value', '')[:6000])
    else:
        raise SystemExit('unknown cmd')

if __name__ == '__main__':
    main()
