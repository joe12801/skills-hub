#!/usr/bin/env python3
"""Apple ID email management: add / set-primary / remove / status.

Usage:
  python change_email.py status
  python change_email.py add <email>
  python change_email.py set-primary <email>
  python change_email.py remove <email>
"""
import sys, time, json
sys.path.insert(0, '/tmp')
from apple_drv import CDP, page_target, contexts

def get_ctx(c):
    for x in contexts(c):
        if 'account.apple.com' in (x.get('origin') or '') and x.get('isDefault'):
            return x['id']
    return None

def get_cdp():
    t = page_target()
    c = CDP(t['webSocketDebuggerUrl'])
    c.send('Runtime.enable')
    c.drain(0.8)
    return c, get_ctx(c)

def close_dialogs(c, ctx):
    """Close all open modal dialogs."""
    js = '''
    (() => {
      let closed = 0;
      document.querySelectorAll("[role=dialog]").forEach(d => {
        const btns = [...d.querySelectorAll("button")];
        const closeBtn = btns.find(b => ["Close", "Cancel", "Done", "Don't remove"].includes((b.innerText||"").trim()));
        if (closeBtn) { closeBtn.click(); closed++; }
      });
      return "closed:" + closed;
    })()
    '''
    c.ev(js, ctx)
    time.sleep(1)

def status(c, ctx):
    c.send('Page.navigate', {'url': 'https://account.apple.com/account/manage/section/security/reachable'})
    time.sleep(5)
    js = '''
    JSON.stringify({
      emails: [...document.querySelectorAll(".security-reachable-contacts .card")].map(c => ({
        text: (c.innerText||"").slice(0, 80)
      }))
    })
    '''
    print(c.ev(js, ctx))

def add_email(c, ctx, email):
    """Add a new email address (needs verification code afterwards)."""
    c.send('Page.navigate', {'url': 'https://account.apple.com/account/manage/section/security/reachable'})
    time.sleep(5)
    close_dialogs(c, ctx)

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

    # Click "Existing Email Address"
    js2 = '''
    (() => {
      const btns = [...document.querySelectorAll("button")].filter(b => b.offsetParent);
      const b = btns.find(x => (x.innerText||"").trim() === "Existing Email Address");
      if (!b) return "no-existing-btn";
      b.click();
      return "clicked-existing";
    })()
    '''
    print('step2:', c.ev(js2, ctx))
    time.sleep(3)

    # Fill email
    js3 = '''
    (() => {
      const el = document.querySelector("input[type=text].form-textbox-input") ||
                 [...document.querySelectorAll("input[type=text]")].find(i => i.id && i.id.startsWith("form-textbox"));
      if (!el) return "no-input";
      el.focus();
      el.click();
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set;
      setter.call(el, %s);
      el.dispatchEvent(new Event("input", {bubbles: true}));
      el.dispatchEvent(new Event("change", {bubbles: true}));
      return "filled:" + el.value;
    })()
    ''' % repr(email)
    print('step3:', c.ev(js3, ctx))
    time.sleep(1)

    # Click Continue
    js4 = '''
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
    print('step4:', c.ev(js4, ctx))
    time.sleep(5)

    # Check if verification code is needed
    js5 = '''
    JSON.stringify({
      dialogs: [...document.querySelectorAll("[role=dialog]")].map(d => ({
        title: d.querySelector(".modal-title") ? d.querySelector(".modal-title").innerText : null,
        text: (d.innerText||"").slice(0, 300)
      })),
      hasCodeInput: !!document.querySelector("input[type=tel]")
    })
    '''
    print('result:', c.ev(js5, ctx))

def set_primary(c, ctx, email):
    """Set an email as primary (needs password confirmation)."""
    c.send('Page.navigate', {'url': 'https://account.apple.com/account/manage/section/security/reachable'})
    time.sleep(5)
    close_dialogs(c, ctx)

    # Click on the email card
    js1 = '''
    (() => {
      const section = document.querySelector(".security-reachable-contacts");
      if (!section) return "no-section";
      const cards = [...section.querySelectorAll(".card")];
      const target = cards.find(c => (c.innerText||"").includes(%s));
      if (!target) return "no-card";
      target.click();
      return "clicked-card";
    })()
    ''' % repr(email)
    print('step1:', c.ev(js1, ctx))
    time.sleep(3)

    # Check Primary Email checkbox
    js2 = '''
    (() => {
      const dialogs = [...document.querySelectorAll("[role=dialog]")];
      for (const d of dialogs) {
        if ((d.innerText||"").includes(%s)) {
          const cb = d.querySelector("input[type=checkbox]");
          if (!cb) return "no-checkbox";
          if (cb.checked) return "already-primary";
          const label = d.querySelector("label[for='" + cb.id + "']");
          if (label) label.click(); else cb.click();
          return "checked-primary";
        }
      }
      return "no-dialog";
    })()
    ''' % repr(email)
    print('step2:', c.ev(js2, ctx))
    time.sleep(2)

    # Click "Make Primary" confirmation
    js3 = '''
    (() => {
      const dialogs = [...document.querySelectorAll("[role=dialog]")];
      for (const d of dialogs) {
        if ((d.innerText||"").includes("primary")) {
          const btns = [...d.querySelectorAll("button")];
          const b = btns.find(x => (x.innerText||"").trim() === "Make Primary");
          if (b) { b.click(); return "clicked-make-primary"; }
        }
      }
      return "no-make-primary-btn";
    })()
    '''
    print('step3:', c.ev(js3, ctx))
    time.sleep(3)
    print('Note: password confirmation may be required - use confirm_pw.py')

def remove_email(c, ctx, email):
    """Remove an email from the account."""
    c.send('Page.navigate', {'url': 'https://account.apple.com/account/manage/section/security/reachable'})
    time.sleep(5)
    close_dialogs(c, ctx)

    # Click on the email card
    js1 = '''
    (() => {
      const section = document.querySelector(".security-reachable-contacts");
      const cards = [...section.querySelectorAll(".card")];
      const target = cards.find(c => (c.innerText||"").includes(%s));
      if (!target) return "no-card";
      target.click();
      return "clicked-card";
    })()
    ''' % repr(email)
    print('step1:', c.ev(js1, ctx))
    time.sleep(3)

    # Click "Remove from account"
    js2 = '''
    (() => {
      const dialogs = [...document.querySelectorAll("[role=dialog]")];
      for (const d of dialogs) {
        if ((d.innerText||"").includes(%s)) {
          const btns = [...d.querySelectorAll("button")];
          const b = btns.find(x => (x.innerText||"").trim() === "Remove from account");
          if (b) { b.click(); return "clicked-remove"; }
        }
      }
      return "no-remove-btn";
    })()
    ''' % repr(email)
    print('step2:', c.ev(js2, ctx))
    time.sleep(3)

    # Confirm removal
    js3 = '''
    (() => {
      const dialogs = [...document.querySelectorAll("[role=dialog]")];
      for (const d of dialogs) {
        if ((d.innerText||"").includes("Remove email")) {
          const btns = [...d.querySelectorAll("button")];
          const b = btns.find(x => (x.innerText||"").trim() === "Remove");
          if (b) { b.click(); return "confirmed-remove"; }
        }
      }
      return "no-confirm-btn";
    })()
    '''
    print('step3:', c.ev(js3, ctx))
    time.sleep(4)

    js4 = '''
    JSON.stringify({
      pageEmails: [...document.querySelectorAll(".security-reachable-contacts .card")].map(c => (c.innerText||"").slice(0, 60)),
      dialogs: [...document.querySelectorAll("[role=dialog]")].map(d => (d.innerText||"").slice(0, 150))
    })
    '''
    print('result:', c.ev(js4, ctx))

def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1

    action = sys.argv[1]
    email = sys.argv[2] if len(sys.argv) > 2 else None

    c, ctx = get_cdp()
    print('ctx', ctx)

    if action == 'status':
        status(c, ctx)
    elif action == 'add' and email:
        add_email(c, ctx, email)
    elif action == 'set-primary' and email:
        set_primary(c, ctx, email)
    elif action == 'remove' and email:
        remove_email(c, ctx, email)
    else:
        print(__doc__)
        return 1
    return 0

if __name__ == '__main__':
    sys.exit(main())
