#!/usr/bin/env python3
"""Setup Apple ID two-factor authentication with a trusted phone number.

Usage: python setup_2fa.py <phone> [country_code]
  phone: without country code prefix
  country_code: ISO code, default CN

Note: Apple may refuse to send codes to some numbers (virtual/already bound).
"""
import sys, time, json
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
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    phone = sys.argv[1].strip()
    country = sys.argv[2].strip() if len(sys.argv) > 2 else 'CN'

    c, ctx = get_cdp()
    print('ctx', ctx)

    # Navigate to security and open Account Security
    c.send('Page.navigate', {'url': 'https://account.apple.com/account/manage/section/security'})
    time.sleep(5)

    js0 = '''
    (() => {
      const btns = [...document.querySelectorAll("button")];
      const b = btns.find(x => (x.innerText||"").includes("Account Security") && (x.innerText||"").includes("Not using"));
      if (!b) return "no-account-security";
      b.click();
      return "clicked-account-security";
    })()
    '''
    print('step0:', c.ev(js0, ctx))
    time.sleep(3)

    # Click "Turn on two-factor authentication"
    js1 = '''
    (() => {
      const btns = [...document.querySelectorAll("button")].filter(b => b.offsetParent);
      const b = btns.find(x => (x.innerText||"").includes("Turn on two-factor"));
      if (!b) return "no-2fa-btn";
      b.click();
      return "clicked-2fa";
    })()
    '''
    print('step1:', c.ev(js1, ctx))
    time.sleep(4)

    # Fill trusted phone number in the dialog
    js2 = '''
    (() => {
      const dialog = [...document.querySelectorAll("[role=dialog]")].find(d => (d.innerText||"").includes("trusted phone"));
      if (!dialog) return "no-trusted-dialog";
      const sel = dialog.querySelector("select");
      if (sel) {
        const nativeSetter = Object.getOwnPropertyDescriptor(window.HTMLSelectElement.prototype, "value").set;
        nativeSetter.call(sel, %s);
        sel.dispatchEvent(new Event("change", {bubbles: true}));
        sel.dispatchEvent(new Event("input", {bubbles: true}));
      }
      const tel = dialog.querySelector("input[type=tel]");
      if (!tel) return "no-tel";
      tel.focus();
      tel.click();
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set;
      setter.call(tel, %s);
      tel.dispatchEvent(new Event("input", {bubbles: true}));
      tel.dispatchEvent(new Event("change", {bubbles: true}));
      return "country:" + sel.value + " phone:" + tel.value;
    })()
    ''' % (repr(country), repr(phone))
    print('step2:', c.ev(js2, ctx))
    time.sleep(1)

    # Click Continue in dialog
    js3 = '''
    (() => {
      const dialog = [...document.querySelectorAll("[role=dialog]")].find(d => (d.innerText||"").includes("trusted phone"));
      if (!dialog) return "no-dialog";
      const btns = [...dialog.querySelectorAll("button")].filter(b => b.offsetParent);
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
    print('step3:', c.ev(js3, ctx))
    time.sleep(6)

    # Check result
    js4 = '''
    JSON.stringify({
      dialogs: [...document.querySelectorAll("[role=dialog]")].map(d => ({
        title: d.querySelector(".modal-title") ? d.querySelector(".modal-title").innerText : null,
        text: (d.innerText||"").slice(0, 300)
      })),
      errors: [...document.querySelectorAll("[class*=error], [role=alert]")].map(e => (e.innerText||"").trim()).filter(Boolean),
      hasCodeInput: [...document.querySelectorAll("input[type=tel]")].filter(i => i.offsetParent).length
    })
    '''
    print('result:', c.ev(js4, ctx))
    return 0

if __name__ == '__main__':
    sys.exit(main())
