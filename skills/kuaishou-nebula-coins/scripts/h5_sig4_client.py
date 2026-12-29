import json
import os
import shutil
import subprocess
import threading
import time
import urllib.parse


def resolve_node_binary(node_bin=None):
    if node_bin:
        return node_bin
    env_bin = os.environ.get("KS_NODE_BIN")
    if env_bin:
        return env_bin
    w = shutil.which("node")
    if w:
        return w
    for cand in ("/usr/bin/node", "/usr/local/bin/node"):
        if os.path.isfile(cand):
            return cand
    return None

COOKIE_WHITELIST = [
    "kpn", "kpf", "userId", "did", "c", "appver", "language", "mod", "did_tag",
    "egid", "oDid", "androidApiLevel", "newOc", "browseType", "socName", "ftt",
    "abi", "userRecoBit", "device_abi", "grant_browse_type", "iuid", "rdid",
]


def _unquote_no_plus(s):
    return urllib.parse.unquote(s, encoding="utf-8", errors="replace")


def _parse_query_raw(qraw):
    out = {}
    for part in (qraw or "").split("&"):
        if not part:
            continue
        k, _, v = part.partition("=")
        ku = _unquote_no_plus(k)
        vu = _unquote_no_plus(v)
        if ku:
            out[ku] = vu
    return out


class JoseRunner:
    """Persistent Node.js subprocess wrapping the Jose KsGuard VM ($encode -> __NS_sig4)."""

    def __init__(self, cjs_path, worker_path=None, node_bin=None):
        self.cjs_path = os.path.abspath(cjs_path)
        self.node_bin = resolve_node_binary(node_bin)
        if not self.node_bin:
            raise RuntimeError("node binary not found (set KS_NODE_BIN)")
        if worker_path is None:
            worker_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "jose_worker.cjs")
            if not os.path.isfile(worker_path):
                worker_path = os.path.join(os.path.dirname(self.cjs_path), "jose_worker.cjs")
        self.worker_path = os.path.abspath(worker_path)
        self._lock = threading.Lock()
        self._start()

    def _start(self):
        self.proc = subprocess.Popen(
            [self.node_bin, self.worker_path, self.cjs_path],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        # Give node a brief moment to fail fast on syntax/require errors
        time.sleep(0.15)
        if self.proc.poll() is not None:
            err = self.proc.stderr.read() if self.proc.stderr else ""
            raise RuntimeError("Jose node worker exited early (code=%s): %s" % (self.proc.returncode, err))

    def sign(self, text):
        with self._lock:
            if self.proc.poll() is not None:
                err = self.proc.stderr.read() if self.proc.stderr else ""
                raise RuntimeError("Jose node process closed: %s" % err)
            self.proc.stdin.write(json.dumps(text, ensure_ascii=False) + "\n")
            self.proc.stdin.flush()
            line = self.proc.stdout.readline()
            if not line:
                err = ""
                try:
                    err = self.proc.stderr.read()
                except Exception:
                    pass
                raise RuntimeError("Jose node process closed unexpectedly: %s" % err)
            obj = json.loads(line)
            if "ok" not in obj:
                raise RuntimeError("Jose sign error: %s" % obj.get("err"))
            return obj["ok"]

    def close(self):
        try:
            self.proc.terminate()
        except Exception:
            pass


def make_sign_string(d):
    parts = []
    for k, v in d.items():
        if str(k).startswith("__NS"):
            continue
        parts.append((str(k), "" if v is None else str(v)))
    parts.sort(key=lambda kv: kv[0])
    return "".join("%s=%s" % (k, v) for k, v in parts)


class H5EncourageClient:
    """Signed H5 client for encourage.kuaishou.com (/rest/wd, /rest/ug-regular)."""

    def __init__(self, native_client, jose_cjs_path, h5_host="https://encourage.kuaishou.com", worker_path=None, node_bin=None):
        self.nc = native_client
        self.host = h5_host.rstrip("/")
        self.runner = JoseRunner(jose_cjs_path, worker_path=worker_path, node_bin=node_bin)
        tokens_path = getattr(native_client, "tokens_path", "") or ""
        tokens = {}
        if tokens_path and os.path.isfile(tokens_path):
            tokens = json.load(open(tokens_path, encoding="utf-8")) or {}
        self.h5_st = tokens.get("kuaishou.h5_st", "")
        if not self.h5_st and tokens_path:
            ck_file = os.path.join(os.path.dirname(tokens_path), "login_cookies.json")
            if os.path.isfile(ck_file):
                try:
                    raw_ck = json.load(open(ck_file, encoding="utf-8")) or {}
                    self.h5_st = raw_ck.get("kuaishou.h5_st", "")
                except Exception:
                    pass

        # Merge query_raw (URL-decoded once, raw values for cookies) and common_form
        common = _parse_query_raw(getattr(native_client, "query_raw", "") or "")
        for k, v in getattr(native_client, "common_form", []):
            common[str(k)] = str(v)
        self.common = common

        import re
        clean_re = re.compile(r"^[A-Za-z0-9._~-]+$")
        self.wl_cookies = {}
        for k in COOKIE_WHITELIST:
            v = common.get(k)
            # Cookie values with spaces/parens may be dropped or truncated by server cookie parsers;
            # only include clean token values so Cookie header and signInput match byte-for-byte.
            if v and clean_re.match(str(v)):
                self.wl_cookies[k] = str(v)

        # Extra auth cookies needed by H5 endpoints
        self.auth_cookies = {}
        for k in ("kuaishou.api_st", "kuaishou.h5_st", "token", "userId", "did", "__NSWJ", "region_ticket", "kpn", "kpf"):
            if k in self.nc.cookies and self.nc.cookies[k]:
                self.auth_cookies[k] = self.nc.cookies[k]
        if self.h5_st:
            self.auth_cookies["kuaishou.h5_st"] = self.h5_st

    @staticmethod
    def _ue(s):
        """JS encodeURIComponent (does not encode - _ . ! ~ * ' ( ))."""
        return urllib.parse.quote(str(s), safe="-_.!~*'()")

    @staticmethod
    def _ne(v):
        """JS ne$2: string->str, bool->'true'/'false', finite number->str, else ''."""
        if v is None:
            return ""
        if isinstance(v, bool):
            return "true" if v else "false"
        if isinstance(v, str):
            return v
        if isinstance(v, (int, float)):
            return str(v)
        return ""

    def _oe2(self, variables):
        """JS oe$2 form/url query encoder."""
        out = []
        for k, v in (variables or {}).items():
            n = self._ue(self._ne(k)) + "="
            if isinstance(v, list):
                out.append("&".join(n + self._ue(self._ne(x)) for x in v))
            else:
                out.append(n + self._ue(self._ne(v)))
        return "&".join(out)

    def build(self, method, path, variables=None, content_type="application/json",
              body_raw=None, extra_headers=None):
        """Exact replica of H5 G$3 -> De$1 -> patchFetchForSig4 pipeline."""
        method_u = (method or "GET").upper()
        is_get = method_u in ("GET", "HEAD")
        ct = content_type
        body_str = None

        # Split path into pathname and pre-existing query (if caller passed full path?query)
        if "?" in path:
            pathname, pre_qs = path.split("?", 1)
        else:
            pathname, pre_qs = path, ""

        url_qs = pre_qs
        if body_raw is not None:
            body_str = body_raw
            if is_get:
                body_str = None
        elif variables is not None:
            if ct == "application/x-www-form-urlencoded":
                s = self._oe2(variables)
            else:
                s = json.dumps(variables, ensure_ascii=False, separators=(",", ":"))
            if is_get:
                if ct == "application/x-www-form-urlencoded" and s:
                    url_qs = (url_qs + "&" + s) if url_qs else s
                body_str = None
            else:
                body_str = s

        # Now emulate getUrlSearchParams(u) -> SearchParams
        sp_query = {}
        if url_qs:
            for pair in url_qs.split("&"):
                parts = pair.split("=")
                raw_k = parts[0]
                raw_v = parts[1] if len(parts) > 1 else ""
                if not raw_k:
                    continue
                sp_k = self._ue(raw_k).replace("%20", "+")
                sp_v = self._ue(raw_v).replace("%20", "+")
                sp_query[sp_k] = sp_v

        sig_input_dict = {"sigCatVer": 1}
        sig_input_dict.update(self.wl_cookies)
        sig_input_dict.update(sp_query)

        # rewardUrlsNeedNormalize handling
        norm_path = "/rest/wd/encourage/unionTask/reward"
        if pathname == norm_path:
            norm_q = {}
            ck_const = set(COOKIE_WHITELIST) | {"sigCatVer"}
            for k, v in sp_query.items():
                if k in ck_const or not isinstance(v, str):
                    norm_q[k] = v
                else:
                    # safeDecode(safeDecode(v))
                    dv = urllib.parse.unquote(urllib.parse.unquote(v))
                    norm_q[k] = dv
            sig_input_dict = {"sigCatVer": 1}
            sig_input_dict.update(self.wl_cookies)
            sig_input_dict.update(norm_q)

        base_str = make_sign_string(sig_input_dict)
        sign_input = base_str if is_get else (base_str + (body_str or ""))
        sig4 = self.runner.sign(sign_input)

        final_qs = (url_qs + "&" if url_qs else "") + "__NS_sig4=%s&sigCatVer=1" % sig4
        url = self.host + pathname + "?" + final_qs

        body_bytes = body_str.encode("utf-8") if body_str is not None else None
        headers = {
            "User-Agent": self.nc.base_headers.get("User-Agent", "Mozilla/5.0"),
            "Accept": "application/json, text/plain, */*",
            "Origin": self.host,
            "Referer": self.host + "/",
        }
        # Match De$1 content-type header behavior
        if ct == "application/x-www-form-urlencoded":
            headers["Content-Type"] = "application/x-www-form-urlencoded;charset=UTF-8"
        elif ct:
            headers["Content-Type"] = ct

        cookie_pairs = {}
        cookie_pairs.update(self.auth_cookies)
        cookie_pairs.update(self.nc.cookies)
        cookie_pairs.update(self.wl_cookies)  # exact match with signInput
        if self.h5_st:
            cookie_pairs["kuaishou.h5_st"] = self.h5_st
        ck_str = "; ".join("%s=%s" % (k, v) for k, v in cookie_pairs.items() if v is not None and v != "")
        headers["Cookie"] = ck_str
        if extra_headers:
            headers.update(extra_headers)
        return url, body_bytes, headers, sign_input

    def api(self, method="GET", path="/", variables=None, content_type="application/json",
            query=None, form=None, json_body=None, body_raw=None,
            extra_headers=None, **kwargs):
        # Backward-compatible convenience arguments
        if variables is None:
            if json_body is not None:
                variables = json_body
                content_type = "application/json"
            elif form is not None:
                variables = form
                content_type = "application/x-www-form-urlencoded"
            elif query is not None:
                variables = query
                if method.upper() in ("GET", "HEAD"):
                    content_type = "application/x-www-form-urlencoded"
                else:
                    content_type = "application/json"

        url, body, headers, _ = self.build(
            method, path, variables=variables, content_type=content_type,
            body_raw=body_raw, extra_headers=extra_headers,
        )
        r = self.nc.http.request(method.upper(), url, data=body, headers=headers, timeout=30)
        for k, v in r.cookies.items():
            self.nc.cookies[k] = v
        self.nc.http.cookies.clear()
        try:
            j = r.json()
        except Exception:
            j = {"_http_status": r.status_code, "_raw": r.text[:500]}
        return r.status_code, j

    def close(self):
        self.runner.close()
