#!/usr/bin/env python3
"""Change Apple ID security questions. Reads 3 lines from stdin: answers for Q1/Q2/Q3.

Questions are fixed by Apple in 3 groups:
  Q1 (friends): best friend in high school name
  Q2 (work):    dream job
  Q3 (parents): city where parents met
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
    lines = sys.stdin.read().strip().split('\n')
    if len(lines) < 3:
        print('ERR: need 3 lines on stdin: q1_answer, q2_answer, q3_answer')
        return 1
    a1, a2, a3 = [l.strip() for l in lines[:3]]

    c, ctx = get_cdp()
    print('ctx', ctx)

    # Navigate and open Account Security
    c.send('Page.navigate', {'url': 'https://account.apple.com/account/manage/section/security'})
    time.sleep(5)

    # Click Account Security card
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

    # Click "Change security questions"
    js1 = '''
    (() => {
      const btns = [...document.querySelectorAll("button")].filter(b => b.offsetParent);
      const b = btns.find(x => (x.innerText||"").includes("Change security questions"));
      if (!b) return "no-change-secq-btn";
      b.click();
      return "clicked-change-secq";
    })()
    '''
    print('step1:', c.ev(js1, ctx))
    time.sleep(3)

    # Set questions and answers
    js2 = '''
    (() => {
      const sels = [...document.querySelectorAll("select")];
      const texts = [...document.querySelectorAll("input[type=text]")].filter(i => !i.placeholder && i.offsetParent);
      if (sels.length < 3 || texts.length < 3) return "sels:" + sels.length + " texts:" + texts.length;

      // Select the 3 fixed questions (first non-empty option in each group)
      sels[0].value = sels[0].options[1].value;
      sels[0].dispatchEvent(new Event("change", {bubbles: true}));
      sels[1].value = sels[1].options[1].value;
      sels[1].dispatchEvent(new Event("change", {bubbles: true}));
      sels[2].value = sels[2].options[1].value;
      sels[2].dispatchEvent(new Event("change", {bubbles: true}));

      const answers = [%s, %s, %s];
      texts.forEach((el, i) => {
        el.focus();
        el.click();
        const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set;
        setter.call(el, answers[i]);
        el.dispatchEvent(new Event("input", {bubbles: true}));
        el.dispatchEvent(new Event("change", {bubbles: true}));
      });
      return "set a:" + texts.map(t => t.value).join(",");
    })()
    ''' % (repr(a1), repr(a2), repr(a3))
    print('step2:', c.ev(js2, ctx))
    time.sleep(1)

    # Click Update
    js3 = '''
    (() => {
      const btns = [...document.querySelectorAll("button")].filter(b => b.offsetParent);
      const b = btns.find(x => (x.innerText||"").trim() === "Update");
      if (!b) return "no-update-btn";
      b.dispatchEvent(new PointerEvent("pointerdown", {bubbles: true}));
      b.dispatchEvent(new MouseEvent("mousedown", {bubbles: true}));
      b.dispatchEvent(new PointerEvent("pointerup", {bubbles: true}));
      b.dispatchEvent(new MouseEvent("mouseup", {bubbles: true}));
      b.click();
      return "clicked-update";
    })()
    '''
    print('step3:', c.ev(js3, ctx))
    time.sleep(5)

    # Check result (may need password confirmation)
    js4 = '''
    JSON.stringify({
      dialogs: [...document.querySelectorAll("[role=dialog]")].map(d => ({
        title: d.querySelector(".modal-title") ? d.querySelector(".modal-title").innerText : null,
        text: (d.innerText||"").slice(0, 250)
      }))
    })
    '''
    print('result:', c.ev(js4, ctx))
    print('Note: if password confirmation dialog appears, use confirm_pw.py')
    return 0

if __name__ == '__main__':
    sys.exit(main())
