#!/usr/bin/env python3
"""temp-mail-admin — disposable mailbox + OTP reader, admin-only.

All operations go through the admin API of cloudflare_temp_email (v1.6.0):

  GET  /admin/address        list / search mailboxes     (x-admin-auth)
  POST /admin/new_address    create a mailbox            (x-admin-auth)
  GET  /admin/mails          read any mailbox's mails    (x-admin-auth)

One credential (`admin_auth`) creates and reads everything; no per-address
JWT is needed or stored, so nothing here goes stale across restarts or
machines. Zero third-party dependencies (stdlib only).

Exit codes: 0 ok · 1 config/network/credential error · 2 poll timeout / no match
"""
import argparse
import email
import html
import json
import os
import random
import re
import string
import sys
import time
from email.header import decode_header, make_header
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CONFIG_PATH = os.path.join(ROOT, "config.json")
# Ledger: labels/notes only (NO credentials stored). Override with TEMPMAIL_STATE_DIR.
STATE_DIR = os.environ.get("TEMPMAIL_STATE_DIR") or os.path.join(ROOT, "state")
STATE_PATH = os.path.join(STATE_DIR, "addresses.json")

DEFAULT_CONFIG = {
    "base_url": "https://xapi.joe1280.cc.cd",
    "mail_ui": "https://webui.joe1280.cc.cd",
    "admin_auth": "",
    "domain": "",
    "proxy": "",
    "timeout": 30,
}


def _reconfigure_stdout():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def die(msg, code_=1):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(code_)


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg.update({k: v for k, v in json.load(f).items() if not k.startswith("_")})
        except Exception as e:
            die(f"config.json parse error: {e}")
    for env, key in (("TEMPMAIL_BASE_URL", "base_url"), ("TEMPMAIL_MAIL_UI", "mail_ui"),
                     ("TEMPMAIL_ADMIN_AUTH", "admin_auth"), ("TEMPMAIL_DOMAIN", "domain"),
                     ("TEMPMAIL_PROXY", "proxy")):
        if os.environ.get(env):
            cfg[key] = os.environ[env]
    cfg["base_url"] = (cfg.get("base_url") or "").rstrip("/")
    if not cfg["base_url"]:
        die("base_url is empty; set it in config.json or TEMPMAIL_BASE_URL")
    cfg["_opener"] = _build_opener(cfg)
    return cfg


def _build_opener(cfg):
    proxy = (cfg.get("proxy") or "").strip()
    if not proxy:
        # default opener still honours HTTP_PROXY / HTTPS_PROXY from the env
        return urllib.request.build_opener()
    if "://" not in proxy:
        proxy = "http://" + proxy
    return urllib.request.build_opener(
        urllib.request.ProxyHandler({"http": proxy, "https": proxy}))


# ---------------------------------------------------------------- HTTP

class NetError(Exception):
    """Transient network failure (caller decides whether to retry)."""


def http(cfg, method, url, headers=None, body=None):
    data = None
    hdrs = {"Accept": "application/json", "User-Agent": "temp-mail-admin/1.0"}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    hdrs.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with cfg["_opener"].open(req, timeout=cfg.get("timeout", 30)) as r:
            raw = r.read().decode("utf-8", "replace")
            status = r.status
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        status = e.code
    except (urllib.error.URLError, OSError) as e:
        raise NetError(str(getattr(e, "reason", e)))
    try:
        return status, json.loads(raw)
    except Exception:
        return status, raw


def api(cfg, path, query=None, method="GET", body=None, auth=True):
    url = cfg["base_url"] + path
    if query:
        url += "?" + urllib.parse.urlencode({k: v for k, v in query.items() if v is not None})
    headers = {}
    if auth:
        pwd = (cfg.get("admin_auth") or "").strip()
        if not pwd:
            die("admin_auth is empty in config.json (or TEMPMAIL_ADMIN_AUTH) — this skill is admin-only")
        headers["x-admin-auth"] = pwd
    return http(cfg, method, url, headers, body)


def _explain(status, payload):
    txt = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    txt = (txt or "").strip().replace("\n", " ")[:300]
    if status == 401:
        return f"HTTP 401 — admin credential rejected. {txt}"
    if status == 403:
        return f"HTTP 403 — forbidden (check ADMIN_API_IP_WHITELIST / disable password check). {txt}"
    if status == 404:
        return f"HTTP 404 — endpoint not found on this deployment. {txt}"
    return f"HTTP {status} — {txt}"


def call(cfg, path, query=None, method="GET", body=None):
    """One-shot call: raise SystemExit with a readable message on any failure."""
    try:
        st, p = api(cfg, path, query, method, body)
    except NetError as e:
        die(f"network error: {e} (set \"proxy\" in config.json or TEMPMAIL_PROXY if you need a local proxy)")
    if st != 200:
        die(_explain(st, p))
    return p


# ---------------------------------------------------------------- ledger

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
    if len(h) > len(p):
        return h
    if not p and not h:
        return strip_html(raw)
    return p


def header(raw, name):
    try:
        h = email.message_from_string(raw).get(name) or ""
        try:
            return str(make_header(decode_header(h))).strip()
        except Exception:
            return h.strip()
    except Exception:
        return ""


def extract_codes(text, max_span=120, weak_span=48):
    """Keyword-anchored OTP extraction, strongest signal first.

    Layered scoring:
      1. strong keyword + code immediately after it  (best)
      2. weak keyword ("code"/"pin") + code right after it
      3. any keyword further away
    Digits glued to '#' (CSS colours), version strings, years and postal
    addresses are rejected so footers like "Menlo Park, CA 94025" or
    "color:#141823" never win. Codes stay strings (leading zeros survive).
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


def pick_mails(mails, sender=None, subject=None, since_id=None, keyword=None):
    out = []
    for m in mails:
        mid = m.get("id") or 0
        if since_id is not None and mid <= since_id:
            continue
        src = (m.get("source") or "").lower()
        if sender and sender.lower() not in src:
            continue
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


# ---------------------------------------------------------------- target resolution

def resolve_target(cfg, state, key):
    """Resolve a label / local-part / full address into an address string."""
    if key:
        k = key.strip()
        entry = find_entry(state, k)
        if entry:
            return entry["address"]
        if "@" in k:
            return k
        # not in ledger: search the server through the admin API
        p = call(cfg, "/admin/address", {"query": k, "limit": 20, "offset": 0})
        res = p.get("results", []) if isinstance(p, dict) else []
        exact = [x for x in res if x.get("name", "").split("@")[0] == k or x.get("name") == k]
        if len(exact) == 1:
            return exact[0]["name"]
        if len(res) == 1:
            return res[0]["name"]
        if len(res) > 1:
            names = ", ".join(x.get("name", "") for x in res[:10])
            die(f"ambiguous target {k!r}: {len(res)} matches ({names}); pass the full address")
        die(f"unknown target {k!r}: not in ledger, not a full address, nothing matched via admin")
    if state["addresses"]:
        return state["addresses"][-1]["address"]
    die("no target given and the ledger is empty — pass an address or run `new` first")
    return None


def fetch_mails(cfg, address=None, limit=10, offset=0):
    """GET /admin/mails; raises NetError on transient network failure, dies on HTTP error."""
    query = {"limit": limit, "offset": offset}
    if address:
        query["address"] = address
    st, p = api(cfg, "/admin/mails", query)
    if st != 200:
        die(_explain(st, p))
    if not isinstance(p, dict):
        die(f"unexpected /admin/mails response: {str(p)[:200]}")
    return p.get("results", []), p.get("count", 0)


# ---------------------------------------------------------------- commands

def cmd_settings(cfg, args):
    print(f"base_url   : {cfg['base_url']}")
    print(f"mail_ui    : {cfg['mail_ui']}")
    print(f"admin_auth : {'set' if cfg.get('admin_auth') else 'MISSING'}")
    print(f"domain     : {cfg.get('domain') or '(server default)'}")
    print(f"proxy      : {cfg.get('proxy') or '(env default)'}")
    print(f"state file : {STATE_PATH}")

    try:
        st, p = api(cfg, "/open_api/settings", auth=False)
    except NetError as e:
        print(f"\nserver probe failed: network error: {e}")
        print("(local config above is still valid; check base_url / proxy / network)")
        raise SystemExit(1)
    if st == 200 and isinstance(p, dict):
        print("\n--- server ---")
        for k in ("domains", "defaultDomains", "needAuth", "enableUserCreateEmail",
                  "maxAddressLen", "minAddressLen", "enableGlobalTurnstileCheck", "version"):
            if k in p:
                print(f"{k:28}= {p[k]}")
    else:
        print(f"\nserver probe failed: {_explain(st, p)}")

    try:
        st, p = api(cfg, "/admin/address", {"limit": 1, "offset": 0})
    except NetError as e:
        print(f"\nadmin probe failed: network error: {e}")
        raise SystemExit(1)
    if st == 200 and isinstance(p, dict):
        print(f"\nadmin auth OK — addresses on server: {p.get('count')}")
    else:
        print(f"\nadmin auth FAILED — {_explain(st, p)}")
        raise SystemExit(1)


def cmd_new(cfg, args):
    if args.domain:
        domain = args.domain
    else:
        domain = cfg.get("domain") or ""
        if not domain:
            st, p = api(cfg, "/open_api/settings", auth=False)
            if st == 200 and isinstance(p, dict):
                doms = p.get("defaultDomains") or p.get("domains") or []
                domain = doms[0] if doms else ""
        if not domain:
            die("no domain available; pass --domain")
    name = (args.name or "").strip() or "".join(
        random.choices(string.ascii_lowercase + string.digits, k=12))

    body = {"name": name, "domain": domain, "enableRandomSubdomain": False}
    st, p = api(cfg, "/admin/new_address", method="POST", body=body)
    if st != 200 or not isinstance(p, dict) or not p.get("address"):
        die(_explain(st, p) + "\n  hint: admin route requires an explicit name (non-empty); do not send name=\"\"")
    # NOTE: the response also carries a jwt — admin-only flow intentionally ignores it.
    address = p["address"]
    label = args.label or address.split("@")[0]

    state = load_state()
    if not find_entry(state, address):
        state["addresses"].append({
            "label": label,
            "address": address,
            "address_id": p.get("address_id"),
            "domain": domain,
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "note": args.note or "",
        })
        save_state(state)

    if args.json:
        print(json.dumps({"address": address, "label": label,
                          "address_id": p.get("address_id")}, ensure_ascii=False))
    else:
        print(f"address     : {address}")
        print(f"label       : {label}")
        print(f"address_id  : {p.get('address_id')}")
        print(f"web ui      : {cfg['mail_ui']}  (admin password can view any inbox)")


def cmd_addresses(cfg, args):
    limit = min(max(args.limit, 1), 100)
    query = {"limit": limit, "offset": max(args.offset, 0)}
    if args.query:
        query["query"] = args.query
    if args.sort_by:
        query["sort_by"] = args.sort_by
    if args.sort_order:
        query["sort_order"] = args.sort_order
    p = call(cfg, "/admin/address", query)
    res = p.get("results", []) if isinstance(p, dict) else []
    total = p.get("count") if isinstance(p, dict) else "?"
    if args.json:
        print(json.dumps({"count": total, "results": res}, ensure_ascii=False, indent=2))
        return
    print(f"total: {total}   shown: {len(res)}   offset: {query['offset']}")
    if not res:
        print("  (no addresses match)")
        return
    for a in res:
        print(f"  [{a.get('id')}] {a.get('name')}  mails={a.get('mail_count', 0)}  "
              f"created={a.get('created_at')}  src={a.get('source_meta')}")


def _target_args(sp):
    sp.add_argument("target", nargs="?", help="full address, label, or local-part (default: last created)")
    sp.add_argument("--address", dest="address", help="alias of target")
    sp.add_argument("--from", dest="from_", help="filter by sender substring")
    sp.add_argument("--subject", help="filter by subject substring")
    sp.add_argument("--keyword", help="filter by substring in subject or body")


def cmd_inbox(cfg, args):
    state = load_state()
    address = resolve_target(cfg, state, args.target or args.address)
    mails, count = fetch_mails(cfg, address, min(max(args.limit, 1), 100), 0)
    picked = pick_mails(mails, args.from_, args.subject, args.since, args.keyword)
    print(f"address: {address}   auth: admin   total: {count}   shown: {len(picked)}")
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
    return 0


def cmd_code(cfg, args):
    state = load_state()
    address = resolve_target(cfg, state, args.target or args.address)
    limit = 100 if args.all else min(max(args.pagesize, 1), 100)
    last_seen = args.since
    deadline = time.time() + max(args.wait, 0)
    attempt = 0
    while True:
        attempt += 1
        count, picked, best, m, cands = 0, [], None, None, []
        try:
            mails, count = fetch_mails(cfg, address, limit, 0)
            picked = pick_mails(mails, args.from_, args.subject, last_seen, args.keyword)
            if picked:
                m, best, cands = scan(picked, args.scan)
        except NetError as e:
            if args.verbose:
                print(f"  net error (attempt {attempt}, will retry): {e}", file=sys.stderr)
        if picked and best:
            if args.json:
                print(json.dumps({
                    "address": address, "code": best["code"],
                    "mail_id": m.get("id"), "from": m.get("source"),
                    "subject": m.get("_subject"), "created_at": m.get("created_at"),
                    "context": best["context"], "candidates": [c["code"] for c in cands],
                    "auth": "admin",
                }, ensure_ascii=False, indent=2))
            else:
                print(f"CODE     : {best['code']}")
                print(f"address  : {address}")
                print(f"mail     : id={m.get('id')}  from={m.get('source')}  {m.get('created_at')}")
                print(f"subject  : {m.get('_subject')}")
                print(f"context  : ...{best['context'][:110]}...")
                if len(cands) > 1:
                    print(f"others   : {', '.join(c['code'] for c in cands[1:5])}")
            return 0
        if args.verbose and picked:
            print(f"  mail id={picked[0].get('id')} has no keyword-anchored code yet",
                  file=sys.stderr)
        if time.time() >= deadline:
            print(f"No verification code found for {address} "
                  f"(auth=admin, mails={count}, scanned={len(picked)}, attempt={attempt}).",
                  file=sys.stderr)
            if picked:
                print(f"Newest subject: {picked[0].get('_subject')!r}", file=sys.stderr)
                print("Try --scan 20, or inspect with `inbox` / `show`.", file=sys.stderr)
            sys.exit(2)
        for _ in range(max(args.interval, 1) * 10):
            time.sleep(0.1)


def cmd_show(cfg, args):
    state = load_state()
    address = resolve_target(cfg, state, args.target or args.address) if (args.target or args.address) else None
    mails, _count = fetch_mails(cfg, address, 100, 0)
    m = None
    for x in mails:
        if str(x.get("id")) == str(args.id):
            m = x
            break
    if not m:
        scope = address or "all addresses (newest 100)"
        die(f"mail id {args.id} not found in {scope}; pass the address as 2nd arg to narrow")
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
    p = argparse.ArgumentParser(prog="tempmail_admin.py", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd")

    s = sub.add_parser("settings", help="show local config, server capabilities, admin-auth self-check")
    s.set_defaults(func=cmd_settings)

    s = sub.add_parser("new", help="create a new address through the admin API")
    s.add_argument("--name", help="local-part (default: random 12 chars)")
    s.add_argument("--domain", help="domain to use (default: config / server default)")
    s.add_argument("--label", help="label to store it under (default: local-part)")
    s.add_argument("--note", help="free-form note, e.g. which site it is for")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_new)

    s = sub.add_parser("addresses", help="list / search mailboxes via the admin API")
    s.add_argument("--query", help="substring of the address name")
    s.add_argument("--limit", type=int, default=20, help="rows (1..100)")
    s.add_argument("--offset", type=int, default=0)
    s.add_argument("--sort-by", choices=["id", "name", "created_at", "updated_at",
                                         "source_meta", "mail_count", "send_count"])
    s.add_argument("--sort-order", choices=["descend", "ascend"])
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_addresses)

    s = sub.add_parser("inbox", help="list mails of an address (admin)")
    _target_args(s)
    s.add_argument("--limit", type=int, default=10, help="max rows (cap 100)")
    s.add_argument("--since", type=int, help="only mails with id greater than this")
    s.add_argument("--preview", action="store_true", help="print a body snippet")
    s.set_defaults(func=cmd_inbox)

    s = sub.add_parser("code", help="extract the verification code (polls when --wait > 0)")
    _target_args(s)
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
    rc = args.func(cfg, args)
    if isinstance(rc, int):
        sys.exit(rc)


if __name__ == "__main__":
    main()
