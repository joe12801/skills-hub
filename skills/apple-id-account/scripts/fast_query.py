#!/usr/bin/env python3
"""Fast account query using in-browser fetch (hybrid mode).
5-8x faster than UI-driven reads.

Usage: python fast_query.py [info|contacts|security|all]
  info:      basic account info
  contacts:  email/phone list
  security:  security settings status
  all:       everything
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

def fetch_query(c, ctx, url, label):
    """Use in-browser fetch to query Apple internal API (bypasses UI render)."""
    js = '''
    (async () => {
      try {
        const resp = await fetch(%s, {
          credentials: "include",
          headers: {
            "Accept": "application/json",
            "scnt": window.localStorage.getItem("scnt") || ""
          }
        });
        const data = await resp.json();
        return JSON.stringify({ok: true, status: resp.status, data: data});
      } catch(e) {
        return JSON.stringify({ok: false, error: e.message});
      }
    })()
    ''' % repr(url)
    result = c.ev(js, ctx)
    print(f"=== {label} ===")
    try:
        parsed = json.loads(result)
        if parsed.get('ok'):
            print(json.dumps(parsed.get('data'), indent=2, ensure_ascii=False)[:2000])
        else:
            print(f"fetch failed: {parsed.get('error')}, falling back to DOM")
    except:
        print(result[:500])

def dom_query(c, ctx):
    """Fallback: read from DOM (always works)."""
    js = '''
    JSON.stringify({
      accountName: (document.querySelector(".formatted-account-name") || {}).innerText || "",
      contacts: [...document.querySelectorAll(".security-reachable-contacts .card")].map(c => ({
        text: (c.innerText||"").trim().slice(0, 80)
      })),
      passwordUpdated: (() => {
        const el = [...document.querySelectorAll("*")].find(e => e.children.length === 0 && (e.textContent||"").includes("Last updated"));
        return el ? el.textContent.trim() : "";
      })(),
      securityQuestions: (() => {
        const el = [...document.querySelectorAll("*")].find(e => e.children.length === 0 && (e.textContent||"").includes("Not using two-factor"));
        return el ? el.textContent.trim() : "";
      })(),
      pageText: document.body.innerText.slice(0, 1200)
    })
    '''
    result = c.ev(js, ctx)
    try:
        data = json.loads(result)
        print(json.dumps(data, indent=2, ensure_ascii=False))
    except:
        print(result[:800])

def main():
    action = sys.argv[1] if len(sys.argv) > 1 else 'all'

    c, ctx = get_cdp()
    print('ctx', ctx)

    # Ensure we're on the right page
    current_url = c.ev('location.href', ctx)
    if 'account.apple.com' not in str(current_url):
        c.send('Page.navigate', {'url': 'https://account.apple.com/account/manage/section/security'})
        time.sleep(4)

    # Try fast fetch first, fall back to DOM
    if action in ('info', 'all'):
        fetch_query(c, ctx, '/account/manage/api/account', 'account-info')

    if action in ('contacts', 'all'):
        fetch_query(c, ctx, '/account/manage/api/reachable-contacts', 'contacts')

    # Always include DOM fallback (reliable)
    print("\n=== DOM State (reliable) ===")
    dom_query(c, ctx)
    return 0

if __name__ == '__main__':
    sys.exit(main())
