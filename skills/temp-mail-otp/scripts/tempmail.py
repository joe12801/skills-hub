#!/usr/bin/env python3
"""temp-mail-otp — create a disposable mailbox and read verification codes via HTTP API.

Zero third-party dependencies (urllib only). Talks to the cloudflare_temp_email
backend over JSON APIs, so no browser automation is involved.

Auth modes
  user  : Authorization: Bearer <address jwt>   (returned once by POST /api/new_address)
  admin : x-admin-auth: <password>              (reads ANY address; needed when jwt was lost)
"""
import argparse
import email
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CONFIG_PATH = os.path.join(ROOT, "config.json")
# The address ledger holds live JWTs, so it must stay out of version control.
# Default: <skill>/state/addresses.json ; override with TEMPMAIL_STATE_DIR.
STATE_DIR = os.environ.get("TEMPMAIL_STATE_DIR") or os.path.join(ROOT, "state")
STATE_PATH = os.path.join(STATE_DIR, "addresses.json")

DEFAULT_CONFIG = {
    "base_url": "https://xapi.joe1280.cc.cd",
    "mail_ui": "https://webui.joe1280.cc.cd",
    "admin_auth": "",
    "domain": "",
    "timeout": 30,
}


def _reconfigure_stdout():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg.update({k: v for k, v in json.load(f).items() if not k.startswith("_")})
        except Exception as e:
            die(f"config.json parse error: {e}")
    for env, key in (("TEMPMAIL_BASE_URL", "base_url"), ("TEMPMAIL_MAIL_UI", "mail_ui"),
                     ("TEMPMAIL_ADMIN_AUTH", "admin_auth"), ("TEMPMAIL_DOMAIN", "domain")):
        if os.environ.get(env):
            cfg[key] = os.environ[env]
    cfg["base_url"] = (cfg.get("base_url") or "").rstrip("/")
    if not cfg["base_url"]:
        die("base_url is empty; set it in config.json or TEMPMAIL_BASE_URL")
    return cfg


def die(msg, code_=1):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(code_)


# ---------------------------------------------------------------- HTTP

def http(method, url, headers=None, body=None, timeout=30):
    data = None
    hdrs = {"Accept": "application/json", "User-Agent": "temp-mail-otp/1.0"}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    hdrs.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "replace")
            status = r.status
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        status = e.code
    except urllib.error.URLError as e:
        die(f"network error: {e.reason}")
        return 0, ""
    try:
        return status, json.loads(raw)
    except Exception:
        return status, raw


def api(cfg, path, query=None, method="GET", body=None, jwt=None, admin=None):
    url = cfg["base_url"] + path
    if query:
        url += "?" + urllib.parse.urlencode({k: v for k, v in query.items() if v is not None})
    headers = {}
    if jwt:
        headers["Authorization"] = "Bearer " + jwt
    if admin:
        headers["x-admin-auth"] = admin
    status, payload = http(method, url, headers, body, cfg.get("timeout", 30))
    return status, payload


def _explain(status, payload):
    txt = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    txt = (txt or "").strip().replace("\n", " ")[:300]
    if status == 401:
        return f"HTTP 401 — credential rejected. {txt}"
    if status == 403:
        return f"HTTP 403 — forbidden. {txt}"
    if status == 404:
        return f"HTTP 404 — endpoint not found on this deployment. {txt}"
    return f"HTTP {status} — {txt}"


# ---------------------------------------------------------------- state

def load_state():
    if not os.path.exists(STATE_PATH):
        return {"addresses": []}
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as f:
            d = json.load(f)
        d.setdefault("addresses", [])
        return d
    except Exception:
        return {"addresses": []}


def save_state(state):
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    os.replace(tmp, STATE_PATH)
    try:
        os.chmod(STATE_PATH, 0o600)
    except Exception:
        pass


def find_entry(state, key):
    if not key:
        return None
    k = key.strip()
    for e in state["addresses"]:
        if e.get("label") == k or e.get("address") == k:
            return e
    for e in state["addresses"]:
        if e.get("address", "").split("@")[0] == k:
            return e
    return None


# ---------------------------------------------------------------- mail parsing

KEY = (r'(?:verification|confirmation|security|login|sign[- ]?in|one[- ]?time|access)\s*'
       r'(?:code|pin|passcode|password|token)'
       r'|\b(?:otp|2fa|mfa|passcode|authcode)\b'
       r'|验证码|校验码|动态码|登录码|确认码|验证代码')

CODE_RE = re.compile(r'(?<![\w#/.])(\d{3,4}(?:[ -]\d{3,4})+|\d{4,8})(?![\w%])')


def part_texts(raw):
    """Return (plain_parts, html_parts) decoded from a raw MIME message."""
    plain, htm = [], []
    try:
        msg = email.message_from_string(raw)
    except Exception:
        return plain, htm
    if msg.is_multipart():
        for p in msg.walk():
            if p.get_content_maintype() == "multipart":
                continue
            ct = p.get_content_type()
            try:
                payload = p.get_payload(decode=True)
                if payload is None:
                    continue
                txt = payload.decode(p.get_content_charset() or "utf-8", "replace")
            except Exception:
                continue
            (plain if ct == "text/plain" else htm if ct == "text/html" else []).append(txt)
    else:
        try:
            payload = msg.get_payload(decode=True)
            txt = payload.decode(msg.get_content_charset() or "utf-8", "replace") if payload else ""
        except Exception:
            txt = ""
        if msg.get_content_type() == "text/html":
            htm.append(txt)
        else:
            plain.append(txt)
    return plain, htm


def strip_html(h):
    h = re.sub(r'(?is)<(script|style|head|title)[^>]*>.*?</\1>', " ", h)
    h = re.sub(r'(?is)<!--.*?-->', " ", h)
    h = re.sub(r'(?is)<br\s*/?>|</p>|</div>|</tr>|</td>', " ", h)
    h = re.sub(r'(?s)<[^>]+>', " ", h)
    h = html.unescape(h)
    h = h.replace("\u00a0", " ").replace("=\r\n", "")
    return re.sub(r"[ \t\r\f\v]+", " ", h)


def body_text(raw):
    """Best-effort readable text of the mail body."""
    plain, htm = part_texts(raw)
    p = "\n".join(plain).strip()
    h = strip_html("\n".join(htm)).strip()
    # Some senders ship HTML inside the text/plain part; prefer the richer one.
    if len(h) > len(p):
        return h
    if not p and not h:
        return strip_html(raw)
    return p


def header(raw, name):
    try:
        return (email.message_from_string(raw).get(name) or "").strip()
    except Exception:
        return ""


# Strong keywords: an OTP word that rarely appears in marketing footers.
STRONG = (r'(?:verification|confirmation|security|one[- ]?time|access|authentication|auth)\s*'
          r'(?:code|pin|passcode|password|token)'
          r'|\b(?:otp|2fa|mfa|passcode|authcode)\b'
          r'|验证码|校验码|动态码|登录码|确认码|验证代码')
# Weak keywords: "code" alone is common English, so it needs tighter proximity rules.
WEAK = r'(?:\bcode\b|\bpin\b|密码|口令)'

STRONG_RE = re.compile(STRONG, re.I)
ANYKEY_RE = re.compile(f'(?:{STRONG}|{WEAK})', re.I)

# Tokens whose digits are almost never an OTP.
NOISE_RE = re.compile(
    r'(?i)(\bcopyright\b|©|\ball rights reserved\b|\bunsubscribe\b|\bprivacy\b|'
    r'\bterms\b|\binc\b|\bltd\b|\bllc\b|\bgmbh\b|'
    r'\bstreet\b|\bsuite\b|\bfloor\b|\bavenue\b|\brose?ad\b|\bzip\b|\bpostal\b|'
    r'\btel\b|\bphone\b|\bfax\b|\bcall\b|\bhelp\b)'
    r'|(?<![A-Z])[A-Z]{2}\s+\d{5}(?:-\d{4})?\b'      # "CA 94025" state + zip
    r'|\b\d{5}(?:-\d{4})\b'                            # bare US zip
)
YEAR_RE = re.compile(r'^(?:19|20)\d{2}$')


def extract_codes(text, max_span=120, weak_span=48):
    """Keyword-anchored OTP extraction, strongest signal first.

    Layered scoring:
      1. strong keyword + code immediately after it  (best)
      2. weak keyword ("code"/"pin") + code right after it
      3. any keyword further away
    Digits glued to '#' (CSS colours), version strings, years and postal
    addresses are rejected so footers like "Menlo Park, CA 94025" or
    "color:#141823" never win.
    """
    hits = []

    def consider(kw_start, kw_end, kw_kind, tok, d_start, tok_len):
        digits = re.sub(r"\D", "", tok)
        if not (4 <= len(digits) <= 8):
            return
        if YEAR_RE.match(digits):
            return
        start = kw_end + d_start
        before = text[max(0, start - 1): start]
        if before.endswith(("#", "/", ".", "-", "$", "_")) or (before and before.isdigit()):
            return
        # Only judge noise by the clause the code belongs to, not the whole
        # sentence, so "Copyright 2024 ... code 661248" still works.
        clause = re.split(r'[.;!?\n]', text[max(0, start - 100): start])[-1]
        clause += text[start: start + tok_len]
        if NOISE_RE.search(clause):
            return
        gap = d_start
        tier = 0 if (kw_kind == "strong" and gap <= max_span) else (
            1 if kw_kind == "weak" and gap <= weak_span else 2)
        hits.append({
            "code": digits,
            "raw": tok,
            "gap": gap,
            "tier": tier,
            "score": (tier, 0 if len(digits) in (6, 8) else 1, gap),
            "context": re.sub(
                r"\s+", " ",
                text[max(0, kw_start - 40): start + tok_len + 40]).strip(),
        })

    for m in ANYKEY_RE.finditer(text):
        kind = "strong" if STRONG_RE.fullmatch(m.group(0)) else "weak"
        span = max_span if kind == "strong" else weak_span
        seg = text[m.end(): m.end() + span]
        # do not cross into another keyword
        nxt = ANYKEY_RE.search(seg)
        limit = nxt.start() if nxt else len(seg)
        for d in CODE_RE.finditer(seg[:limit]):
            consider(m.start(), m.end(), kind, d.group(1).strip(), d.start(), len(d.group(1)))

    hits.sort(key=lambda x: x["score"])
    seen, out = set(), []
    for h in hits:
        if h["code"] in seen:
            continue
        seen.add(h["code"])
        out.append(h)
    return out


# ---------------------------------------------------------------- auth helpers

def resolve_target(cfg, state, key):
    """Resolve a label/address into (address, jwt_or_None, entry_or_None)."""
    entry = find_entry(state, key)
    if entry:
        return entry.get("address"), entry.get("jwt"), entry
    if key and "@" in key:
        return key.strip(), None, None
    if key and not entry:
        die(f"unknown address or label: {key!r} (see `list`)")
    if state["addresses"]:
        last = state["addresses"][-1]
        return last.get("address"), last.get("jwt"), last
    die("no address yet — run `new` first, or pass --address")
    return None, None, None


def require_admin(cfg, force=False):
    pwd = cfg.get("admin_auth") or ""
    if not pwd:
        if force:
            die("admin mode requested but admin_auth is empty in config.json")
        return None
    return pwd


def fetch_mails(cfg, address, jwt=None, admin=None, limit=10, offset=0):
    """Read a mailbox. Uses user JWT when available, else admin API."""
    if jwt:
        st, p = api(cfg, "/api/mails", {"limit": limit, "offset": offset}, jwt=jwt)
        if st == 200:
            return p.get("results", []), p.get("count"), "user"
        if st in (401, 403) and admin:
            pass  # fall through to admin
        else:
            die(_explain(st, p))
    if not admin:
        pwd = require_admin(cfg)
        admin = pwd
    if not admin:
        die("no usable credential for this address: jwt missing and admin_auth not configured")
    st, p = api(cfg, "/admin/mails", {"address": address, "limit": limit, "offset": offset}, admin=admin)
    if st != 200:
        die(_explain(st, p))
    return p.get("results", []), p.get("count"), "admin"


def pick_mails(mails, sender=None, subject=None, since_id=None, keyword=None):
    out = []
    for m in mails:
        mid = m.get("id") or 0
        if since_id is not None and mid <= since_id:
            continue
        src = (m.get("source") or "").lower()
        if sender and sender.lower() not in src:
            continue
        # raw is large; only parse headers for filtering
        subj = header(m.get("raw", ""), "Subject")
        if subject and subject.lower() not in subj.lower():
            continue
        if keyword:
            blob = (subj + " " + body_text(m.get("raw", ""))).lower()
            if keyword.lower() not in blob:
                continue
        m["_subject"] = subj
        out.append(m)
    out.sort(key=lambda x: x.get("id") or 0, reverse=True)
    return out


def scan(mails, max_scan=5):
    """Try to pull a code out of the newest mails, newest first."""
    for m in mails[:max_scan]:
        text = body_text(m.get("raw", ""))
        subj = m.get("_subject") or header(m.get("raw", ""), "Subject")
        cands = extract_codes(text + "\n" + subj)
        if cands:
            return m, cands[0], cands
    return (mails[0], None, []) if mails else (None, None, [])


# ---------------------------------------------------------------- commands

def cmd_settings(cfg, args):
    # Local config first: it must be inspectable even when the server is
    # unreachable or the base_url is wrong (that is exactly when you need it).
    print(f"base_url : {cfg['base_url']}")
    print(f"mail_ui  : {cfg['mail_ui']}")
    print(f"{'admin_auth':28}= {'set' if cfg.get('admin_auth') else 'MISSING'}")
    print(f"{'domain':28}= {cfg.get('domain') or '(server default)'}")
    print(f"{'state file':28}= {STATE_PATH}")

    st, p = api(cfg, "/open_api/settings")
    if st != 200:
        print(f"\nserver probe failed: {_explain(st, p)}")
        print("(local config above is still valid; check base_url / network)")
        raise SystemExit(1)
    print("\n--- server ---")
    keys = ("domains", "defaultDomains", "needAuth", "enableUserCreateEmail",
            "disableCustomAddressName", "maxAddressLen", "minAddressLen",
            "enableGlobalTurnstileCheck", "version")
    for k in keys:
        if k in p:
            print(f"{k:28}= {p[k]}")


def cmd_new(cfg, args):
    st, p = api(cfg, "/open_api/settings")
    domain = args.domain or cfg.get("domain") or ""
    if not domain and st == 200:
        doms = p.get("defaultDomains") or p.get("domains") or []
        domain = doms[0] if doms else ""
    if not domain:
        die("no domain available; pass --domain")

    body = {"name": args.name or "", "domain": domain,
            "cf_token": "", "enableRandomSubdomain": False}
    st, p = api(cfg, "/api/new_address", method="POST", body=body)
    if st != 200 or not isinstance(p, dict) or not p.get("address"):
        hint = ""
        if st in (401, 403):
            hint = "\n  hint: the site may require a Turnstile token; get the address from the web UI instead, then `bind` it with an existing jwt or use admin mode."
        die(_explain(st, p) + hint)

    state = load_state()
    entry = {
        "label": args.label or p["address"].split("@")[0],
        "address": p["address"],
        "jwt": p.get("jwt"),
        "address_id": p.get("address_id"),
        "domain": domain,
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "note": args.note or "",
    }
    state["addresses"].append(entry)
    save_state(state)

    if args.json:
        print(json.dumps({"address": entry["address"], "label": entry["label"],
                          "address_id": entry["address_id"]}, ensure_ascii=False))
    else:
        print(f"address     : {entry['address']}")
        print(f"label       : {entry['label']}")
        print(f"address_id  : {entry['address_id']}")
        print(f"jwt         : {'saved' if entry['jwt'] else 'MISSING'}")
        print(f"stored in   : {STATE_PATH}")


def cmd_bind(cfg, args):
    state = load_state()
    addr = args.address
    if "@" not in addr:
        die("--address must be a full email address")
    if find_entry(state, addr):
        die(f"already stored: {addr}")
    entry = {"label": args.label or addr.split("@")[0], "address": addr,
             "jwt": args.jwt or None, "address_id": None, "domain": addr.split("@")[-1],
             "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
             "note": args.note or "bound manually"}
    state["addresses"].append(entry)
    save_state(state)
    print(f"bound {addr} as {entry['label']}"
          + (" (jwt attached)" if entry["jwt"] else " (no jwt — needs admin mode to read)"))


def cmd_list(cfg, args):
    state = load_state()
    if not state["addresses"]:
        print("(empty) — run `new` to create an address")
        return
    print(f"{'label':22} {'address':34} {'jwt':4} {'created':20} note")
    for e in state["addresses"]:
        print(f"{(e.get('label') or '')[:22]:22} {(e.get('address') or '')[:34]:34} "
              f"{'yes' if e.get('jwt') else '-':4} {(e.get('created_at') or '')[:20]:20} {e.get('note') or ''}")


def cmd_inbox(cfg, args):
    state = load_state()
    address, jwt, _ = resolve_target(cfg, state, args.target or args.address)
    admin = require_admin(cfg) if (args.admin or not jwt) else None
    mails, count, mode = fetch_mails(cfg, address, jwt, admin, args.limit, 0)
    picked = pick_mails(mails, args.from_, args.subject, args.since, args.keyword)
    print(f"address: {address}   auth: {mode}   total: {count}   shown: {len(picked)}")
    for m in picked:
        subj = m.get("_subject", "")
        body = body_text(m.get("raw", ""))
        head = re.sub(r"\s+", " ", body.strip())[:90]
        print(f"  [{m.get('id')}] {m.get('created_at')}  {m.get('source')}")
        print(f"        {subj}")
        if args.preview:
            print(f"        {head}")
    if not picked:
        print("  (no matching mail yet)")
        return 2


def cmd_code(cfg, args):
    state = load_state()
    address, jwt, entry = resolve_target(cfg, state, args.target or args.address)
    admin = require_admin(cfg)
    if not jwt and not admin:
        die("this address has no jwt and admin_auth is not set — cannot read mail")

    limit = 100 if args.all else min(max(args.pagesize, 1), 100)
    last_seen = args.since
    deadline = time.time() + max(args.wait, 0)
    attempt = 0
    while True:
        attempt += 1
        mails, count, mode = fetch_mails(cfg, address, jwt, admin, limit, 0)
        picked = pick_mails(mails, args.from_, args.subject, last_seen, args.keyword)
        if picked:
            m, best, cands = scan(picked, args.scan)
            if best:
                if args.json:
                    print(json.dumps({
                        "address": address, "code": best["code"],
                        "mail_id": m.get("id"), "from": m.get("source"),
                        "subject": m.get("_subject"), "created_at": m.get("created_at"),
                        "context": best["context"], "candidates": [c["code"] for c in cands],
                        "auth": mode,
                    }, ensure_ascii=False, indent=2))
                else:
                    print(f"CODE     : {best['code']}")
                    print(f"address  : {address}")
                    print(f"mail     : id={m.get('id')}  from={m.get('source')}  {m.get('created_at')}")
                    print(f"subject  : {m.get('_subject')}")
                    print(f"context  : ...{best['context'][:110]}...")
                    if len(cands) > 1:
                        print(f"others   : {', '.join(c['code'] for c in cands[1:5])}")
                return
            if args.verbose and picked:
                print(f"  mail id={picked[0].get('id')} has no keyword-anchored code yet",
                      file=sys.stderr)
        if time.time() >= deadline:
            print(f"No verification code found for {address} "
                  f"(auth={mode}, mails={count}, scanned={len(picked)}, attempt={attempt}).",
                  file=sys.stderr)
            if picked:
                print(f"Newest subject: {picked[0].get('_subject')!r}", file=sys.stderr)
                print("Try --scan 20, or inspect with `inbox`/`show`.", file=sys.stderr)
            sys.exit(2)
        time.sleep(max(args.interval, 1))


def cmd_show(cfg, args):
    state = load_state()
    address, jwt, _ = resolve_target(cfg, state, args.target or args.address)
    admin = require_admin(cfg)
    mails, count, mode = fetch_mails(cfg, address, jwt, admin, 20, 0)
    m = None
    for x in mails:
        if str(x.get("id")) == str(args.id):
            m = x
            break
    if not m:
        die(f"mail id {args.id} not found in newest 20 of {address}")
    print(f"id      : {m.get('id')}")
    print(f"from    : {m.get('source')}")
    print(f"to      : {m.get('address')}")
    print(f"date    : {m.get('created_at')}")
    print(f"subject : {header(m.get('raw', ''), 'Subject')}")
    print("-" * 60)
    body = body_text(m.get("raw", ""))
    if args.full:
        print(body)
    else:
        print(re.sub(r"\n{3,}", "\n\n", body)[: args.chars])
        if len(body) > args.chars:
            print(f"\n... ({len(body)} chars total, use --full)")


def main():
    _reconfigure_stdout()
    p = argparse.ArgumentParser(prog="tempmail.py", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd")

    s = sub.add_parser("settings", help="show server capabilities and local config")
    s.set_defaults(func=cmd_settings)

    s = sub.add_parser("new", help="create a new disposable address")
    s.add_argument("--name", help="desired local-part (empty = random)")
    s.add_argument("--domain", help="domain to use (default: server default)")
    s.add_argument("--label", help="label to store it under (default: local-part)")
    s.add_argument("--note", help="free-form note, e.g. which site it was made for")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_new)

    s = sub.add_parser("bind", help="store an existing address (optionally with its jwt)")
    s.add_argument("--address", required=True)
    s.add_argument("--jwt", help="address JWT, if you have one")
    s.add_argument("--label")
    s.add_argument("--note")
    s.set_defaults(func=cmd_bind)

    s = sub.add_parser("list", help="list stored addresses")
    s.set_defaults(func=cmd_list)

    def target_args(sp):
        sp.add_argument("target", nargs="?", help="label or address (default: last created)")
        sp.add_argument("--address", help="explicit address")
        sp.add_argument("--admin", action="store_true", help="force admin auth")
        sp.add_argument("--from", dest="from_", help="filter by sender substring")
        sp.add_argument("--subject", help="filter by subject substring")
        sp.add_argument("--keyword", help="filter by substring in subject or body")

    s = sub.add_parser("inbox", help="list mails")
    target_args(s)
    s.add_argument("--limit", type=int, default=10, help="max rows (cap 100)")
    s.add_argument("--since", type=int, help="only mails with id greater than this")
    s.add_argument("--preview", action="store_true", help="print a body snippet")
    s.set_defaults(func=cmd_inbox)

    s = sub.add_parser("code", help="extract the verification code (polls when --wait > 0)")
    target_args(s)
    s.add_argument("--wait", type=int, default=0, help="seconds to keep polling")
    s.add_argument("--interval", type=int, default=5, help="poll interval seconds")
    s.add_argument("--scan", type=int, default=5, help="how many newest mails to scan")
    s.add_argument("--pagesize", type=int, default=20, help="mails fetched per poll (cap 100)")
    s.add_argument("--all", action="store_true", help="fetch 100 per poll")
    s.add_argument("--since", type=int, help="ignore mails with id <= this")
    s.add_argument("--json", action="store_true")
    s.add_argument("--verbose", action="store_true")
    s.set_defaults(func=cmd_code)

    s = sub.add_parser("show", help="print one mail in full")
    s.add_argument("id", help="mail id")
    s.add_argument("target", nargs="?")
    s.add_argument("--address")
    s.add_argument("--full", action="store_true")
    s.add_argument("--chars", type=int, default=2000)
    s.set_defaults(func=cmd_show)

    args = p.parse_args()
    if not args.cmd:
        p.print_help()
        return
    cfg = load_config()
    args.func(cfg, args)


if __name__ == "__main__":
    main()
