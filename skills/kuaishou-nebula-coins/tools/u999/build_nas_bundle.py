# -*- coding: utf-8 -*-
"""Assemble NAS three-file bundle from a recovered real session (pure local, ZERO network).

Inputs (all local files, paths passed via CLI, never hardcoded):
  - account_login_data JSON: either --account-json FILE (a JSON dict) OR --windows-json FILE
    (list of {"b64": ...} memory windows from a sibling process such as :messagesdk, e.g. MMKV/KV buffers).
  - --sp-dump FILE: JSON dict containing "wcfg.xml" (dict of key -> [type, value] or raw string) with z_y_x_a (kaw) and a_y_q_z (VIMG_).
  - --getprop FILE: real device `getprop` output (`[key]: [value]` lines) for build_props/sys_props consistency.
  - --log-dir DIR: directory containing plaintext `*.app.log` (App debuglog), used to find real requests whose URL
    query carries the exact same `kuaishou.api_st` (byte-for-byte after unquote) and `ud == account_uid`.

Core self-consistency guarantees:
  - api_st / api_client_salt / h5_st / passToken come from ONE account_login_data JSON for ONE uid.
  - api_st must match byte-for-byte the api_st actually sent on logged-in URLs with ud == uid (strong cross-check).
  - query_raw uses real common query keys from those logged-in URLs; missing template keys filled from example defaults.
  - common_form carries cs/client_key (and passport_account_image = live VIMG_) matching the skill's request builder.
  - build_props/sys_props come from the REAL phone getprop so offline kwsg sig3 matches query_raw mod/sys (NOT default MI9 props).
  - Self-check uses ks_coins.NebulaApiClient.build_request_any ONLY, with requests.Session.request monkeypatched to raise
    if ANY network attempt occurs (hard zero-network guarantee).
"""
import argparse
import base64
import json
import os
import re
import sys
import time
import urllib.parse

sys.dont_write_bytecode = True


def sha8(s):
    return hashlib.sha256(str(s).encode("utf-8")).hexdigest()[:8] if s is not None else None


import hashlib  # noqa: E402  (kept next to sha8 usage for clarity)


def load_account_dict(args):
    if args.account_json:
        with open(args.account_json, encoding="utf-8") as f:
            j = json.load(f)
        if isinstance(j, dict) and isinstance(j.get("account_login_data"), dict):
            j = j["account_login_data"]
        assert isinstance(j, dict), "account-json must be a JSON object"
        return j, []

    assert args.windows_json, "Provide either --account-json or --windows-json"
    with open(args.windows_json, encoding="utf-8") as f:
        blocks = json.load(f)
    acct_jsons = []
    texts = []
    for b in blocks:
        if not isinstance(b, dict) or not b.get("b64"):
            continue
        txt = base64.b64decode(b["b64"]).decode("latin1")
        texts.append(txt)
        for m in re.finditer(r"\{[^{}]{20,4000}\}", txt):
            s = m.group(0)
            if "account_token_client_salt" in s and "account_uid" in s:
                try:
                    j = json.loads(s)
                except Exception:
                    continue
                if j.get("account_uid") and j.get("account_api_service_token") and j.get("account_token_client_salt"):
                    if j not in acct_jsons:
                        acct_jsons.append(j)
    assert acct_jsons, "No complete account_login_data JSON found in memory windows"
    acct_jsons.sort(key=lambda j: sum(1 for v in j.values() if v not in (None, "")), reverse=True)
    best_uid = str(acct_jsons[0].get("account_uid"))
    same_uid = [j for j in acct_jsons if str(j.get("account_uid")) == best_uid]
    print("account candidates: total=%d, chosen uid group count=%d (uids sha8=%s)" % (
        len(acct_jsons), len(same_uid), sha8(best_uid)))
    return same_uid[0], texts


def find_region_ticket(texts, explicit):
    if explicit:
        return explicit
    cands = set()
    for txt in texts:
        for m in re.finditer(r"region_ticket=([^;\s,&\"']{10,200})", txt):
            cands.add(m.group(1))
    assert len(cands) == 1, (
        "region_ticket cookie candidates not unique (%d); pass --region-ticket explicitly" % len(cands)
    )
    return next(iter(cands))


def sp_val(entry):
    # sp_dump entries can be [type, value] or plain string
    if isinstance(entry, (list, tuple)) and len(entry) >= 2:
        return str(entry[1])
    return str(entry or "")


def main():
    ap = argparse.ArgumentParser(description="Assemble NAS three-file bundle locally (offline, zero network)")
    ap.add_argument("--account-json", default=None, help="Path to recovered account_login_data JSON dict file")
    ap.add_argument("--windows-json", default=None, help="Path to memory windows JSON list of {'b64': ...}")
    ap.add_argument("--sp-dump", required=True, help="Path to sp_dump.json (contains wcfg.xml)")
    ap.add_argument("--getprop", required=True, help="Path to real device getprop output text file")
    ap.add_argument("--log-dir", required=True, help="Directory with plaintext *.app.log files")
    ap.add_argument("--out-dir", required=True, help="Output directory for the 3 JSON files")
    ap.add_argument("--region-ticket", default=None, help="Optional explicit region_ticket cookie value")
    ap.add_argument("--nswj", default="", help="Optional __NSWJ cookie value (default empty string, key kept)")
    ap.add_argument("--user-name", default="", help="Optional account nickname for user.user_name metadata")
    ap.add_argument("--host", default=None, help="Optional API host override (default: best matched URL origin)")
    ap.add_argument("--skill-dir", default=None, help="Skill root containing scripts/ and assets/ (default: auto ../../)")
    args = ap.parse_args()

    skill_dir = args.skill_dir or os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
    skill_scripts = os.path.join(skill_dir, "scripts")
    example_path = os.path.join(skill_dir, "assets", "login_device_profile.example.json")
    assert os.path.isfile(os.path.join(skill_scripts, "ks_coins.py")), "ks_coins.py not found in %s" % skill_scripts
    assert os.path.isfile(example_path), "example profile not found at %s" % example_path

    acct, texts = load_account_dict(args)
    api_st = acct["account_api_service_token"]
    salt = acct["account_token_client_salt"]
    h5_st = acct.get("account_h5_service_token") or ""
    pass_token = acct.get("account_pass_token") or ""
    uid = str(acct["account_uid"])

    # Generic structural assertions (no per-account hardcoded lengths/hashes)
    assert isinstance(api_st, str) and len(api_st) >= 100, "api_st too short or invalid"
    assert isinstance(salt, str) and re.fullmatch(r"[0-9a-fA-F]{32}", salt), "api_client_salt must be 32 hex chars"
    assert uid.isdigit(), "account_uid must be numeric string"
    if h5_st:
        assert len(h5_st) >= 100, "h5_st looks truncated"
    if pass_token:
        assert len(pass_token) >= 100, "pass_token looks truncated"
    print("credentials loaded: api_st(len=%d) salt(len=32 hex) h5_st(len=%d) passToken(len=%d) uid_sha8=%s" % (
        len(api_st), len(h5_st), len(pass_token), sha8(uid)))

    with open(example_path, encoding="utf-8") as f:
        ex = json.load(f)
    ex_q_pairs = urllib.parse.parse_qsl(ex["query_raw"], keep_blank_values=True)
    ex_q_keys = [k for k, _ in ex_q_pairs]
    ex_q_map = dict(ex_q_pairs)

    clean_urls = []
    pai_u1 = None
    cs_val = None
    ck_val = None
    log_files = sorted(fn for fn in os.listdir(args.log_dir) if fn.endswith(".app.log"))
    assert log_files, "No *.app.log files in %s" % args.log_dir
    for fn in log_files:
        with open(os.path.join(args.log_dir, fn), encoding="utf-8", errors="replace") as fp:
            for line in fp:
                if "CommonParamsCompressInterceptor" not in line or "https://" not in line:
                    continue
                m = re.search(r"(https://[^\s|,]+)", line)
                if not m:
                    continue
                u = m.group(1)
                if "/rest/" not in u or "?" not in u:
                    continue
                base, q = u.split("?", 1)
                qp = dict(urllib.parse.parse_qsl(q, keep_blank_values=True))
                # fast pre-filter on parsed value, then raw byte equality on unquoted segment
                if qp.get("kuaishou.api_st") != api_st or qp.get("ud") != uid:
                    continue
                raw_seg_list = [s.split("=", 1)[1] for s in q.split("&") if s.startswith("kuaishou.api_st=")]
                assert raw_seg_list and urllib.parse.unquote(raw_seg_list[0]) == api_st, "api_st raw mismatch"
                for seg in q.split("&"):
                    k, _, v = seg.partition("=")
                    dv = urllib.parse.unquote(v)
                    if k == "passport_account_image" and dv.startswith("VIMG_") and len(dv) > 500:
                        pai_u1 = dv
                    elif k == "cs" and len(dv) == 5:
                        cs_val = dv
                    elif k == "client_key" and len(dv) == 8:
                        ck_val = dv
                segs_by_k = {}
                for seg in q.split("&"):
                    k = seg.split("=", 1)[0]
                    if k in ex_q_keys and k not in segs_by_k:
                        segs_by_k[k] = seg
                origin = "%s://%s" % (urllib.parse.urlsplit(base).scheme, urllib.parse.urlsplit(base).netloc)
                path = "/rest/" + u.split("/rest/", 1)[1].split("?", 1)[0]
                clean_urls.append((len(segs_by_k), origin, path, segs_by_k))

    clean_urls.sort(key=lambda x: -x[0])
    assert clean_urls, "No logged-in request URLs match both recovered api_st and uid"
    best = clean_urls[0]
    segs_by_k = best[3]
    host = args.host or best[1]

    final_q_segs = []
    for k in ex_q_keys:
        if k in segs_by_k:
            final_q_segs.append(segs_by_k[k])
        else:
            dv = str(ex_q_map.get(k, ""))
            final_q_segs.append(k + "=" + urllib.parse.quote(dv, safe=""))
    query_raw_str = "&".join(final_q_segs)

    q_final = {}
    for s in final_q_segs:
        k, _, v = s.partition("=")
        q_final[k] = urllib.parse.unquote(v)
    assert q_final.get("did", "").startswith("ANDROID_") and len(q_final["did"]) == 24, "did format unexpected"
    assert q_final.get("ud") == uid, "query_raw ud must equal account_uid"
    assert q_final.get("mod") and q_final.get("sys") and q_final.get("appver"), "missing mod/sys/appver in query_raw"
    print("query_raw built: %d keys (real URL matched %d/%d; fallback keys: %s); host=%s; sample_path=%s" % (
        len(final_q_segs), best[0], len(ex_q_keys), [k for k in ex_q_keys if k not in segs_by_k], host, best[2]))

    assert cs_val and ck_val, "cs / client_key not found in matched logged-in URLs"
    vimg_for_form = pai_u1 or ""
    # passport_account_image prefers live VIMG_ seen on logged-in URLs; fallback to wcfg VIMG_ if present
    sp = json.load(open(args.sp_dump, encoding="utf-8"))
    wcfg = sp.get("wcfg.xml")
    assert isinstance(wcfg, dict), "wcfg.xml in sp_dump must be a dict"
    kaw = sp_val(wcfg.get("z_y_x_a"))
    vimg_sp = sp_val(wcfg.get("a_y_q_z"))
    assert kaw.startswith("kaw") or len(kaw) > 50, "kaw (z_y_x_a) looks invalid"
    assert vimg_sp.startswith("VIMG_") and len(vimg_sp) > 500, "VIMG_ (a_y_q_z) looks invalid"
    if not vimg_for_form:
        vimg_for_form = vimg_sp

    common_form = [
        ["cs", cs_val],
        ["client_key", ck_val],
        ["videoModelCrowdTag", ""],
        ["os", "android"],
        ["uQaTag", ""],
        ["passport_account_image", vimg_for_form],
    ]
    assert not (set(k for k, _ in common_form) - {"passport_account_image"}) & set(ex_q_keys), "common_form overlaps query_raw"

    props = {}
    with open(args.getprop, encoding="utf-8", errors="replace") as f:
        for line in f:
            m = re.match(r"^\[([^\]]+)\]:\s*\[(.*)\]\s*$", line.strip())
            if m:
                props[m.group(1)] = m.group(2)
    for req in ("ro.product.device", "ro.product.model", "ro.build.version.sdk", "ro.build.fingerprint", "ro.product.brand"):
        assert props.get(req), "getprop missing %s" % req

    build_props = {
        "MODEL": props["ro.product.model"],
        "BRAND": props["ro.product.brand"],
        "DEVICE": props["ro.product.device"],
        "PRODUCT": props["ro.product.name"],
        "MANUFACTURER": props["ro.product.manufacturer"],
        "HARDWARE": props["ro.hardware"],
        "FINGERPRINT": props["ro.build.fingerprint"],
        "BOARD": props.get("ro.product.board") or props["ro.product.device"],
        "DISPLAY": props["ro.build.display.id"],
        "ID": props["ro.build.id"],
        "TAGS": props["ro.build.tags"],
        "TYPE": props["ro.build.type"],
        "HOST": props.get("ro.build.host") or "builder",
        "USER": props.get("ro.build.user") or "builder",
        "RELEASE": props["ro.build.version.release"],
        "CODENAME": "REL",
        "SDK": str(int(props["ro.build.version.sdk"])),
    }
    sys_props = {
        "ro.build.version.sdk": str(int(props["ro.build.version.sdk"])),
        "ro.build.version.release": props["ro.build.version.release"],
        "ro.product.model": props["ro.product.model"],
        "ro.product.brand": props["ro.product.brand"],
        "ro.product.manufacturer": props["ro.product.manufacturer"],
        "ro.product.device": props["ro.product.device"],
        "ro.product.name": props["ro.product.name"],
        "ro.hardware": props["ro.hardware"],
        "ro.board.platform": props.get("ro.board.platform", ""),
        "ro.build.fingerprint": props["ro.build.fingerprint"],
        "ro.build.id": props["ro.build.id"],
        "ro.build.display.id": props["ro.build.display.id"],
        "ro.build.tags": props["ro.build.tags"],
        "ro.build.type": props["ro.build.type"],
    }

    base_headers = dict(ex.get("base_headers") or {})
    base_headers["User-Agent"] = base_headers.get("User-Agent") or "kwai-android"

    profile = {
        "host": host,
        "query_raw": query_raw_str,
        "common_form": common_form,
        "kaw": kaw,
        "base_headers": base_headers,
        "build_props": build_props,
        "sys_props": sys_props,
        "device_name": q_final.get("mod") or build_props["MODEL"],
        "init_cookies": "__NSWJ=",
    }

    tokens = {
        "kuaishou.api_st": api_st,
        "kuaishou.api_client_salt": salt,
        "kuaishou.h5_st": h5_st,
        "passToken": pass_token,
        "user": {"user_id": int(uid), "user_name": args.user_name or ""},
        "ts": int(time.time()),
    }

    region_ticket = find_region_ticket(texts, args.region_ticket)
    cookies = {
        "region_ticket": region_ticket,
        "__NSWJ": args.nswj,
        "kuaishou.api_st": api_st,
    }

    os.makedirs(args.out_dir, exist_ok=True)
    for name, obj in (("login_device_profile.json", profile), ("login_tokens.json", tokens), ("login_cookies.json", cookies)):
        p = os.path.join(args.out_dir, name)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=2)
        os.chmod(p, 0o600)
        print("wrote", name, "bytes=", os.path.getsize(p))

    # Pure offline verification: block ALL requests at transport level during build_request_any
    sys.path.insert(0, skill_scripts)
    import requests.sessions
    from ks_coins import NebulaApiClient

    def _forbid_network(*_a, **_k):
        raise AssertionError("NETWORK ACCESS FORBIDDEN during offline self-check")

    orig_req = requests.sessions.Session.request
    requests.sessions.Session.request = _forbid_network
    try:
        for k in ("KS_API_ST", "KS_API_SALT", "KS_DATA_DIR", "KS_PROFILE_PATH", "KS_TOKENS_PATH"):
            os.environ.pop(k, None)
        os.environ["KS_PROXY"] = "direct"
        os.environ["KS_DATA_DIR"] = args.out_dir

        c = NebulaApiClient(data_dir=args.out_dir)
        assert c.api_st == api_st and c.api_client_salt == salt and c.kaw == kaw
        assert c.cookies.get("__NSWJ") == args.nswj and "__NSWJ" in c.cookies
        assert c.cookies.get("region_ticket") == region_ticket
        assert c.profile.get("build_props", {}).get("MODEL") == props["ro.product.model"]

        for method, path, kw in [
            ("GET", "/rest/nebula/system/abtest/config", {}),
            ("POST", "/rest/n/encourage/unionTask", {"form": {"source": "bottom_guide_second"}}),
        ]:
            url, body, headers = c.build_request_any(method, path, **kw)
            uq = urllib.parse.urlsplit(url).query.split("&")
            qkeys = [s.split("=", 1)[0] for s in uq]
            assert len(qkeys) == len(set(qkeys)), "Duplicate query keys in built URL"
            qd = dict(urllib.parse.parse_qsl(url.split("?", 1)[1], keep_blank_values=True))
            assert len(qd.get("sig", "")) == 32
            assert len(qd.get("__NS_sig3", "")) > 0
            assert len(qd.get("__NS_xfalcon", "")) > 0
            assert len(qd.get("__NStokensig", "")) == 64
            assert qd.get("did") == q_final["did"] and qd.get("ud") == uid
            assert headers.get("kaw") == kaw and len(headers.get("kas", "")) == 34
            ch = headers.get("Cookie", "")
            assert "region_ticket=" in ch and "__NSWJ=" in ch and "kuaishou.api_st=" in ch
            print("OFFLINE build_request_any OK [%s %s]: q_keys=%d sig3_len=%d xf_len=%d tsig_len=%d kas_len=%d" % (
                method, path, len(qkeys), len(qd["__NS_sig3"]), len(qd["__NS_xfalcon"]),
                len(qd["__NStokensig"]), len(headers["kas"])))
    finally:
        requests.sessions.Session.request = orig_req

    print("ALL LOCAL CHECKS PASSED (network requests sent: 0, transport hard-blocked)")


if __name__ == "__main__":
    main()
