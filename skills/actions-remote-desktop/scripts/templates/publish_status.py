#!/usr/bin/env python3
"""把桌面入口状态写回仓库 latest.json，方便运行期间随时读取。"""
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request

API = "https://api.github.com"
PATH = "latest.json"


def token():
    return os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")


def headers(tok):
    return {
        "Authorization": f"Bearer {tok}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "vnc-desktop-status",
    }


def build_payload(state):
    tunnel = os.environ.get("TUNNEL", "").strip()
    user = os.environ.get("BASIC_USER", "").strip()
    password = os.environ.get("BASIC_PASS", "").strip()
    cdp_tunnel = os.environ.get("CDP_TUNNEL", "").strip()
    url = ""
    cdp_url = ""
    hint = ""
    if tunnel:
        # nginx Basic Auth 只认 HTTP 头。noVNC 的 ?username=&password= 是给
        # 「VNC 层认证」用的，本方案 VNC 为 SecurityTypes None，因此那两个参数
        # 对 Basic Auth 无效，浏览器仍会弹框。
        # 真正免弹框：把凭据写进 URL 的 userinfo 段 https://user:pass@host/
        url = (
            f"{tunnel}/vnc.html?autoconnect=true&resize=scale"
            "&reconnect=true&reconnect_delay=2000"
        )
        if user and password:
            scheme, rest = tunnel.split("://", 1)
            url = (
                f"{scheme}://{user}:{password}@{rest}/vnc.html"
                "?autoconnect=true&resize=scale&reconnect=true&reconnect_delay=2000"
            )
            hint = "浏览器若拦截带凭据链接，请手动输入 basic_auth_user / basic_auth_password"
        if cdp_tunnel and user and password:
            s2, r2 = cdp_tunnel.split("://", 1)
            cdp_url = f"{s2}://{user}:{password}@{r2}"
    return {
        "state": state,
        "url": url if state == "online" else "",
        "url_with_credentials": url if state == "online" else "",
        "auth_hint": hint,
        "tunnel": tunnel if state == "online" else "",
        "basic_auth_user": user if state == "online" else "",
        "basic_auth_password": password if state == "online" else "",
        "cdp_url": cdp_url if state == "online" else "",
        "cdp_note": "CDP 走同一套 Basic Auth，无凭据访问返回 401" if cdp_url else "",
        "resolution": os.environ.get("RES", ""),
        "duration_minutes": os.environ.get("DURATION", ""),
        "run_url": os.environ.get("RUN_URL", ""),
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }


def main():
    state = sys.argv[1] if len(sys.argv) > 1 else "online"
    repo = os.environ["REPO"]
    tok = token()
    payload = build_payload(state)
    url = f"{API}/repos/{repo}/contents/{PATH}"
    body = json.dumps(payload, ensure_ascii=False, indent=2).encode()

    sha = None
    try:
        req = urllib.request.Request(url, headers=headers(tok))
        with urllib.request.urlopen(req, timeout=30) as r:
            sha = json.load(r).get("sha")
    except urllib.error.HTTPError as e:
        if e.code != 404:
            print(f"read failed: {e.code} {e.read()[:200]}", file=sys.stderr)
    except Exception as e:
        print(f"read failed: {e}", file=sys.stderr)

    data = {
        "message": f"vnc: {state} @ {payload['updated_at']}",
        "content": base64.b64encode(body).decode(),
        "branch": "main",
    }
    if sha:
        data["sha"] = sha

    for attempt in range(3):
        try:
            req = urllib.request.Request(
                url, data=json.dumps(data).encode(), method="PUT", headers=headers(tok)
            )
            with urllib.request.urlopen(req, timeout=30) as _:
                pass
            print(f"published {state}: {payload['tunnel']}")
            return 0
        except urllib.error.HTTPError as e:
            body_txt = e.read()[:300]
            print(f"publish attempt {attempt + 1} failed: {e.code} {body_txt}", file=sys.stderr)
            if e.code == 409:
                try:
                    req = urllib.request.Request(url, headers=headers(tok))
                    with urllib.request.urlopen(req, timeout=30) as r:
                        data["sha"] = json.load(r)["sha"]
                    continue
                except Exception:
                    return 1
            return 1
        except Exception as e:
            print(f"publish failed: {e}", file=sys.stderr)
            return 1
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
