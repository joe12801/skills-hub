#!/usr/bin/env python3
"""Fill 6-digit verification code boxes on Apple forms.

Usage: python fill_code.py <6-digit-code>
"""
import sys, time
sys.path.insert(0, '/tmp')
from apple_drv import CDP, page_target, contexts

def main():
    code = sys.argv[1].strip() if len(sys.argv) > 1 else ''
    if not code or not code.isdigit() or len(code) != 6:
        print('ERR: need 6-digit code as argument')
        return 1

    t = page_target()
    c = CDP(t['webSocketDebuggerUrl'])
    c.send('Runtime.enable')
    c.drain(0.8)
    ctx = None
    for x in contexts(c):
        if ('account.apple.com' in (x.get('origin') or '') or 'idmsa' in (x.get('origin') or '')) and x.get('isDefault'):
            ctx = x['id']
    if not ctx:
        for x in contexts(c):
            if 'account.apple.com' in (x.get('origin') or '') or 'idmsa' in (x.get('origin') or ''):
                ctx = x['id']
    print('ctx', ctx)

    # Fill code boxes
    js = '''
    (() => {
      const boxes = [...document.querySelectorAll("input[type=tel], input[type=text].form-textbox-input, input[maxlength='1']")]
        .filter(i => i.offsetParent);
      if (boxes.length < 6) return "boxes:" + boxes.length;
      const code = %s;
      boxes.forEach((el, i) => {
        el.focus();
        el.click();
        const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set;
        setter.call(el, code[i]);
        el.dispatchEvent(new Event("input", {bubbles: true}));
        el.dispatchEvent(new Event("change", {bubbles: true}));
      });
      return "filled: " + boxes.map(b => b.value).join("");
    })()
    ''' % repr(code)
    print('fill:', c.ev(js, ctx))
    time.sleep(1)

    # Click Continue
    js2 = '''
    (() => {
      const btns = [...document.querySelectorAll("button")].filter(b => b.offsetParent);
      const b = btns.find(x => /^(continue|next|verify)$/i.test((x.innerText||"").trim()));
      if (!b) return "no-continue";
      b.dispatchEvent(new PointerEvent("pointerdown", {bubbles: true}));
      b.dispatchEvent(new MouseEvent("mousedown", {bubbles: true}));
      b.dispatchEvent(new PointerEvent("pointerup", {bubbles: true}));
      b.dispatchEvent(new MouseEvent("mouseup", {bubbles: true}));
      b.click();
      return "clicked-continue";
    })()
    '''
    print('continue:', c.ev(js2, ctx))
    time.sleep(5)

    # Check result
    js3 = '''
    JSON.stringify({
      dialogs: [...document.querySelectorAll("[role=dialog]")].map(d => ({
        title: d.querySelector(".modal-title") ? d.querySelector(".modal-title").innerText : null,
        text: (d.innerText||"").slice(0, 200)
      })),
      pageText: document.body.innerText.slice(0, 500)
    })
    '''
    print('result:', c.ev(js3, ctx))
    return 0

if __name__ == '__main__':
    sys.exit(main())
