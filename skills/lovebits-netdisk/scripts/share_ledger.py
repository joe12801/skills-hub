#!/usr/bin/env python3
"""分享台账：记录每条分享的网盘目录、生成日、到期日，供到期清理使用。

用法：
  python3 share_ledger.py add --path "/2026/12/13/空枪.2026" --name "空枪.2026" --days 10
  python3 share_ledger.py due                 # 列出今天已到期的条目（JSON 数组）
  python3 share_ledger.py done --path "..."   # 删除后从台账移除
  python3 share_ledger.py list                # 查看全部

同一 path 重复 add 会覆盖旧记录（保留期从最新分享日重算），避免补发链接后误删。
"""

import argparse
import json
import os
from datetime import date, timedelta

LEDGER = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "share_ledger.json",
)


def load():
    if not os.path.exists(LEDGER):
        return {"entries": []}
    with open(LEDGER, encoding="utf-8") as f:
        return json.load(f)


def save(d):
    with open(LEDGER, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)


def cmd_add(args):
    d = load()
    t = date.today()
    exp = t + timedelta(days=args.days)
    entries = [e for e in d["entries"] if e["path"] != args.path]
    entries.append({
        "path": args.path,
        "name": args.name,
        "shared_at": t.isoformat(),
        "expires_at": exp.isoformat(),
        "days": args.days,
    })
    d["entries"] = entries
    save(d)
    print(json.dumps({"ok": True, "path": args.path,
                      "shared_at": t.isoformat(),
                      "expires_at": exp.isoformat()}, ensure_ascii=False))


def cmd_due(args):
    d = load()
    t = date.today().isoformat()
    due = [e for e in d["entries"] if e["expires_at"] <= t]
    print(json.dumps(due, ensure_ascii=False))


def cmd_done(args):
    d = load()
    before = len(d["entries"])
    d["entries"] = [e for e in d["entries"] if e["path"] != args.path]
    save(d)
    print(json.dumps({"ok": True, "path": args.path,
                      "removed": before - len(d["entries"])}, ensure_ascii=False))


def cmd_list(args):
    print(json.dumps(load(), ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser(description="百度网盘分享到期台账")
    sub = ap.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("add", help="登记一条分享")
    a.add_argument("--path", required=True, help="网盘目录绝对路径")
    a.add_argument("--name", default="", help="片名备注")
    a.add_argument("--days", type=int, default=10, help="有效期天数，默认10")
    a.set_defaults(func=cmd_add)

    d = sub.add_parser("due", help="列出今天已到期的条目")
    d.set_defaults(func=cmd_due)

    x = sub.add_parser("done", help="删除后从台账移除")
    x.add_argument("--path", required=True)
    x.set_defaults(func=cmd_done)

    l = sub.add_parser("list", help="查看全部条目")
    l.set_defaults(func=cmd_list)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
