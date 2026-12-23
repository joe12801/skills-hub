#!/usr/bin/env python3
"""Change Apple ID password. Reads 3 lines from stdin: current, new, confirm."""
import sys, time
sys.path.insert(0, '/tmp')
from apple_drv import CDP, page_target, contexts

def get_cdp():
    t = page_target()
    c = CDP(t['webSocketDebuggerUrl'])
    c.send('Runtime.enable')
    c.drain(0.8)
    ctx = None
    for x in contexts(c):
        if 'account.apple.com' in (x.get('origin') or '') and x.get('isDefault'):
            ctx = x['id']
    return c, ctx

def main():
    lines = sys.stdin.read().strip().split('\n')
    if len(lines) < 3:
        print('ERR: need 3 lines on stdin: current, new, confirm')
        return 1
    current, new, confirm = [l.strip() for l in lines[:3]]

    c, ctx = get_cdp()
    print('ctx', ctx)

    # Navigate to security section
    c.send('Page.navigate', {'url': 'https://account.apple.com/account/manage/section/security'})
    time.sleep(5)

    # Click Password card
    js1 = '''
    (() => {
      const btns = [...document.querySelectorAll("button")];
      const b = btns.find(x => (x.innerText||"").includes("Password") && (x.innerText||"").includes("Last updated"));
      if (!b) return "no-password-card";
      b.click();
      return "clicked-password-card";
    })()
    '''
    print('step1:', c.ev(js1, ctx))
    time.sleep(3)

    # Fill 3 password fields
    js2 = '''
    (() => {
      const fields = [...document.querySelectorAll("input[type=password]")].filter(i => i.offsetParent);
      if (fields.length < 3) return "fields:" + fields.length;
      const vals = [%s, %s, %s];
      fields.forEach((el, i) => {
        el.focus();
        el.click();
        const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set;
        setter.call(el, vals[i]);
        el.dispatchEvent(new Event("input", {bubbles: true}));
        el.dispatchEvent(new Event("change", {bubbles: true}));
      });
      return "filled: " + fields.map(f => f.value.length).join(",");
    })()
    ''' % (repr(current), repr(new), repr(confirm))
    print('step2:', c.ev(js2, ctx))
    time.sleep(1)

    # Click "Change Password" button
    js3 = '''
    (() => {
      const btns = [...document.querySelectorAll("button")].filter(b => b.offsetParent);
      const b = btns.find(x => (x.innerText||"").trim() === "Change Password");
      if (!b) return "no-btn: " + btns.map(x => (x.innerText||"").trim().slice(0, 25)).join(" | ");
      b.dispatchEvent(new PointerEvent("pointerdown", {bubbles: true}));
      b.dispatchEvent(new MouseEvent("mousedown", {bubbles: true}));
      b.dispatchEvent(new PointerEvent("pointerup", {bubbles: true}));
      b.dispatchEvent(new MouseEvent("mouseup", {bubbles: true}));
      b.click();
      return "clicked-change-password";
    })()
    '''
    print('step3:', c.ev(js3, ctx))
    time.sleep(5)

    # Check result
    js4 = '''
    JSON.stringify({
      dialogs: [...document.querySelectorAll("[role=dialog]")].map(d => ({
        title: d.querySelector(".modal-title") ? d.querySelector(".modal-title").innerText : null,
        text: (d.innerText||"").slice(0, 200)
      })),
      pageText: document.body.innerText.slice(0, 500)
    })
    '''
    print('result:', c.ev(js4, ctx))
    return 0

if __name__ == '__main__':
    sys.exit(main())
