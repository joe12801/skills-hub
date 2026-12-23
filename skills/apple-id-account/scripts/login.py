#!/usr/bin/env python3
"""Login to Apple ID account.apple.com. Password via stdin."""
import sys, time, json
sys.path.insert(0, '/tmp')
from apple_drv import CDP, page_target, contexts

def get_ctx(c):
    for x in contexts(c):
        if 'account.apple.com' in (x.get('origin') or '') and x.get('isDefault'):
            return x['id']
    for x in contexts(c):
        if 'idmsa' in (x.get('origin') or ''):
            return x['id']
    return None

def main():
    password = sys.stdin.read().strip()
    if not password:
        print('ERR: no password on stdin')
        return 1

    t = page_target()
    c = CDP(t['webSocketDebuggerUrl'])
    c.send('Runtime.enable')
    c.drain(0.8)

    # Navigate to sign-in
    c.send('Page.navigate', {'url': 'https://account.apple.com/sign-in'})
    time.sleep(5)

    ctx = get_ctx(c)
    print('ctx', ctx)

    # Fill password field (email should already be filled or need filling)
    js = '''
    (() => {
      const pwd = document.querySelector("input[type=password]");
      if (!pwd) return "no-password-field";
      pwd.focus();
      pwd.click();
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set;
      const password = %s;
      // Also try to fill email if there's a text field
      const emailField = document.querySelector("input[type=text]") || document.getElementById("account_name_text_field");
      if (emailField && !emailField.value) {
        const emailSetter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set;
        emailSetter.call(emailField, %s);
        emailField.dispatchEvent(new Event("input", {bubbles: true}));
        emailField.dispatchEvent(new Event("change", {bubbles: true}));
      }
      setter.call(pwd, password);
      pwd.dispatchEvent(new Event("input", {bubbles: true}));
      pwd.dispatchEvent(new Event("change", {bubbles: true}));
      return "filled-pwd";
    })()
    ''' % (repr(password), repr(sys.argv[1] if len(sys.argv) > 1 else ''))

    print('fill:', c.ev(js, ctx))
    time.sleep(1)

    # Click Sign In / Continue
    js_click = '''
    (() => {
      const btns = [...document.querySelectorAll("button, input[type=submit]")].filter(b => b.offsetParent);
      const b = btns.find(x => /^(sign in|continue|登录)$/i.test((x.innerText||x.value||"").trim()));
      if (!b) return "no-btn: " + btns.map(x => (x.innerText||x.value||"").trim()).join(" | ");
      b.dispatchEvent(new PointerEvent("pointerdown", {bubbles: true}));
      b.dispatchEvent(new MouseEvent("mousedown", {bubbles: true}));
      b.dispatchEvent(new PointerEvent("pointerup", {bubbles: true}));
      b.dispatchEvent(new MouseEvent("mouseup", {bubbles: true}));
      b.click();
      return "clicked: " + (b.innerText||b.value||"").trim();
    })()
    '''
    print('click:', c.ev(js_click, ctx))
    time.sleep(6)

    # Check result
    js_result = '''
    JSON.stringify({
      url: location.href,
      text: document.body.innerText.slice(0, 800),
      inputs: [...document.querySelectorAll("input")].filter(i => i.offsetParent).map(i => ({
        id: i.id, type: i.type
      }))
    })
    '''
    print('result:', c.ev(js_result, ctx))
    return 0

if __name__ == '__main__':
    sys.exit(main())
