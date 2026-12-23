#!/usr/bin/env python3
"""Confirm password in Apple's 'Confirm Your Password' dialog. Password via stdin."""
import sys, time
sys.path.insert(0, '/tmp')
from apple_drv import CDP, page_target, contexts

def main():
    password = sys.stdin.read().strip()
    if not password:
        print('ERR: no password on stdin')
        return 1

    t = page_target()
    c = CDP(t['webSocketDebuggerUrl'])
    c.send('Runtime.enable')
    c.drain(0.8)
    ctx = None
    for x in contexts(c):
        if 'account.apple.com' in (x.get('origin') or '') and x.get('isDefault'):
            ctx = x['id']
    print('ctx', ctx)

    # Fill password
    js = '''
    (() => {
      const el = document.querySelector("input[type=password]");
      if (!el) return "no-password-input";
      el.focus();
      el.click();
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set;
      setter.call(el, %s);
      el.dispatchEvent(new Event("input", {bubbles: true}));
      el.dispatchEvent(new Event("change", {bubbles: true}));
      return "filled len=" + el.value.length;
    })()
    ''' % repr(password)
    print('fill:', c.ev(js, ctx))
    time.sleep(1)

    # Click Continue
    js2 = '''
    (() => {
      const btns = [...document.querySelectorAll("button")].filter(b => b.offsetParent);
      const b = btns.find(x => (x.innerText||"").trim() === "Continue");
      if (!b) return "no-continue";
      b.dispatchEvent(new PointerEvent("pointerdown", {bubbles: true}));
      b.dispatchEvent(new MouseEvent("mousedown", {bubbles: true}));
      b.dispatchEvent(new PointerEvent("pointerup", {bubbles: true}));
      b.dispatchEvent(new MouseEvent("mouseup", {bubbles: true}));
      b.click();
      return "clicked-continue";
    })()
    '''
    print('click:', c.ev(js2, ctx))
    time.sleep(5)

    # Check result
    js3 = '''
    JSON.stringify({
      dialogs: [...document.querySelectorAll("[role=dialog]")].map(d => ({
        title: d.querySelector(".modal-title") ? d.querySelector(".modal-title").innerText : null,
        text: (d.innerText||"").slice(0, 250)
      })),
      pageText: document.body.innerText.slice(0, 500)
    })
    '''
    print('result:', c.ev(js3, ctx))
    return 0

if __name__ == '__main__':
    sys.exit(main())
