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
    url = ""
    if tunnel:
        url = (
            f"{tunnel}/vnc.html?autoconnect=true&resize=scale"
            "&reconnect=true&reconnect_delay=2000"
        )
        if user and password:
            url += f"&username={user}&password={password}"
    return {
        "state": state,
        "url": url if state == "online" else "",
        "tunnel": tunnel if state == "online" else "",
        "basic_auth_user": user if state == "online" else "",
        "basic_auth_password": password if state == "online" else "",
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
