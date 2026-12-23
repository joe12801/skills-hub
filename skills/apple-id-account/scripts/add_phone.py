#!/usr/bin/env python3
"""Add phone number to Apple ID. Needs SMS verification code after.

Usage: python add_phone.py <phone> [country_code]
  phone: without country code prefix, e.g. 15999961150
  country_code: ISO code, default CN
"""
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
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    phone = sys.argv[1].strip()
    country = sys.argv[2].strip() if len(sys.argv) > 2 else 'CN'

    c, ctx = get_cdp()
    print('ctx', ctx)

    # Navigate to contacts section
    c.send('Page.navigate', {'url': 'https://account.apple.com/account/manage/section/security/reachable'})
    time.sleep(5)

    # Click "Add Email or Phone Number"
    js1 = '''
    (() => {
      const btns = [...document.querySelectorAll("button")].filter(b => b.offsetParent);
      const b = btns.find(x => (x.innerText||"").includes("Add Email or Phone Number"));
      if (!b) return "no-add-btn";
      b.click();
      return "clicked-add";
    })()
    '''
    print('step1:', c.ev(js1, ctx))
    time.sleep(3)

    # Click "Phone Number"
    js2 = '''
    (() => {
      const btns = [...document.querySelectorAll("button")].filter(b => b.offsetParent);
      const b = btns.find(x => (x.innerText||"").trim() === "Phone Number");
      if (!b) return "no-phone-btn";
      b.click();
      return "clicked-phone";
    })()
    '''
    print('step2:', c.ev(js2, ctx))
    time.sleep(3)

    # Set country and fill phone
    js3 = '''
    (() => {
      const sel = document.querySelector("select");
      if (sel) {
        const nativeSetter = Object.getOwnPropertyDescriptor(window.HTMLSelectElement.prototype, "value").set;
        nativeSetter.call(sel, %s);
        sel.dispatchEvent(new Event("change", {bubbles: true}));
        sel.dispatchEvent(new Event("input", {bubbles: true}));
      }
      const tel = document.querySelector("input[type=tel]");
      if (!tel) return "no-tel";
      tel.focus();
      tel.click();
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set;
      setter.call(tel, %s);
      tel.dispatchEvent(new Event("input", {bubbles: true}));
      tel.dispatchEvent(new Event("change", {bubbles: true}));
      return "country:" + (sel ? sel.value : "?") + " phone:" + tel.value;
    })()
    ''' % (repr(country), repr(phone))
    print('step3:', c.ev(js3, ctx))
    time.sleep(1)

    # Click Continue
    js4 = '''
    (() => {
      const dialogs = [...document.querySelectorAll("[role=dialog]")];
      for (const d of dialogs) {
        const btns = [...d.querySelectorAll("button")].filter(b => b.offsetParent);
        const b = btns.find(x => (x.innerText||"").trim() === "Continue");
        if (b) {
          b.dispatchEvent(new PointerEvent("pointerdown", {bubbles: true}));
          b.dispatchEvent(new MouseEvent("mousedown", {bubbles: true}));
          b.dispatchEvent(new PointerEvent("pointerup", {bubbles: true}));
          b.dispatchEvent(new MouseEvent("mouseup", {bubbles: true}));
          b.click();
          return "clicked-continue";
        }
      }
      return "no-continue";
    })()
    '''
    print('step4:', c.ev(js4, ctx))
    time.sleep(6)

    # Check result
    js5 = '''
    JSON.stringify({
      dialogs: [...document.querySelectorAll("[role=dialog]")].map(d => ({
        title: d.querySelector(".modal-title") ? d.querySelector(".modal-title").innerText : null,
        text: (d.innerText||"").slice(0, 300)
      })),
      hasCodeInput: [...document.querySelectorAll("input[type=tel]")].filter(i => i.offsetParent).length,
      errors: [...document.querySelectorAll("[class*=error], [role=alert]")].map(e => (e.innerText||"").trim()).filter(Boolean)
    })
    '''
    print('result:', c.ev(js5, ctx))
    return 0

if __name__ == '__main__':
    sys.exit(main())
