#!/usr/bin/env python3
"""Fill security questions during Apple ID login verification.

Usage: python fill_secq.py <answer1> <answer2>
  Answers match the questions shown on the login page.
  Shipping format: friend->q1, work->q2, parents->q3
"""
import sys, time
sys.path.insert(0, '/tmp')
from apple_drv import CDP, page_target, contexts

def main():
    if len(sys.argv) < 3:
        print('ERR: need 2+ answers as arguments')
        return 1
    answers = [a.strip() for a in sys.argv[1:]]

    t = page_target()
    c = CDP(t['webSocketDebuggerUrl'])
    c.send('Runtime.enable')
    c.drain(0.8)
    ctx = None
    for x in contexts(c):
        if ('account.apple.com' in (x.get('origin') or '') or 'idmsa' in (x.get('origin') or '')) and x.get('isDefault'):
            ctx = x['id']
    print('ctx', ctx)

    # Fill answer inputs
    js = '''
    (() => {
      const inputs = [...document.querySelectorAll("input[type=text], input[type=password]")]
        .filter(i => i.offsetParent && !i.id.includes("search") && i.type !== "hidden");
      if (inputs.length < %d) return "inputs:" + inputs.length;
      const answers = %s;
      inputs.forEach((el, i) => {
        el.focus();
        el.click();
        const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set;
        setter.call(el, answers[i]);
        el.dispatchEvent(new Event("input", {bubbles: true}));
        el.dispatchEvent(new Event("change", {bubbles: true}));
      });
      return "filled " + inputs.length + " answers";
    })()
    ''' % (len(answers), repr(answers))
    print('fill:', c.ev(js, ctx))
    time.sleep(1)

    # Click Continue/Submit
    js2 = '''
    (() => {
      const btns = [...document.querySelectorAll("button, input[type=submit]")].filter(b => b.offsetParent);
      const b = btns.find(x => /^(continue|submit|verify|next)$/i.test((x.innerText||x.value||"").trim()));
      if (!b) return "no-btn: " + btns.map(x => (x.innerText||x.value||"").trim()).join(" | ");
      b.dispatchEvent(new PointerEvent("pointerdown", {bubbles: true}));
      b.dispatchEvent(new MouseEvent("mousedown", {bubbles: true}));
      b.dispatchEvent(new PointerEvent("pointerup", {bubbles: true}));
      b.dispatchEvent(new MouseEvent("mouseup", {bubbles: true}));
      b.click();
      return "clicked: " + (b.innerText||b.value||"").trim();
    })()
    '''
    print('submit:', c.ev(js2, ctx))
    time.sleep(5)

    # Check result
    js3 = '''
    JSON.stringify({
      url: location.href,
      text: document.body.innerText.slice(0, 500),
      dialogs: [...document.querySelectorAll("[role=dialog]")].map(d => (d.innerText||"").slice(0, 200))
    })
    '''
    print('result:', c.ev(js3, ctx))
    return 0

if __name__ == '__main__':
    sys.exit(main())
