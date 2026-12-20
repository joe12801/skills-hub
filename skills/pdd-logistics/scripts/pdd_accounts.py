# -*- coding: utf-8 -*-
"""
pdd_accounts.py —— 多账号配置解析（纯标准库，零依赖；shell / bat 也调用它）

为什么需要它：
  拼多多 H5 的登录态就是一个 PDDAccessToken Cookie，同一个 Chrome profile 同时只能登一个号。
  所以「多账号」= 每个账号一套独立环境：
      独立数据目录（cookies_export.json / pdd_fast.md / pdd_fast.json / diag）
      独立 Chrome profile（<数据目录>/profile_xdesk）
      独立 CDP 端口

目录约定（ROOT = 环境变量 PDD_HOME，默认 ~/.pdd-logistics）：
  ROOT/                        默认账号 default 的数据目录
  ROOT/accounts.json           账号注册表 {"accounts": {"<name>": {"port": 9445}}}
  ROOT/accounts/<name>/        其它账号的数据目录（首次使用时自动创建）
  ROOT/all_accounts.md|json    pdd_all.py 的合并报告

解析优先级（显式环境变量 > 账号派生）：
  PDD_ACCOUNT   账号名，空 / default = 默认账号（只能字母/数字/下划线/短横线，1-24 位）
  PDD_DATA_DIR  显式数据目录，覆盖账号目录
  PDD_CDP_PORT  显式 CDP 端口，覆盖账号端口

端口分配：default = 9444；新账号首次使用时从 9445 起取第一个未占用的端口，
写入 accounts.json 固定下来（以后始终是同一个端口）。

命令行：
  python pdd_accounts.py env [name]        # 输出 export PDD_ACCOUNT=... / PDD_DATA_DIR=... / PDD_CDP_PORT=...（供 shell eval）
  python pdd_accounts.py get port [name]   # 只输出端口号（bat 用）
  python pdd_accounts.py get dir [name]    # 只输出数据目录（bat 用）
  python pdd_accounts.py list              # 列出所有账号：端口、数据目录、登录/提取状态
"""
import json
import os
import re
import shlex
import sys
from pathlib import Path

DEFAULT_ACCOUNT = "default"
BASE_PORT = 9444
_NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,24}$")


def root_dir():
    """ROOT：默认账号的数据目录，也是账号注册表与 accounts/ 的父目录"""
    return Path(os.environ.get("PDD_HOME") or (Path.home() / ".pdd-logistics")).expanduser()


def norm_account(name=None):
    """规范化账号名：空 / default -> 'default'；其它必须是 [A-Za-z0-9_-]{1,24}"""
    if name is None:
        name = os.environ.get("PDD_ACCOUNT", "")
    name = str(name).strip()
    if not name or name.lower() == DEFAULT_ACCOUNT:
        return DEFAULT_ACCOUNT
    if not _NAME_RE.match(name):
        raise SystemExit(
            f"非法账号名 {name!r}：只允许字母/数字/下划线/短横线，长度 1-24（例如 family、acc2、work_1）"
        )
    return name


def prescan_argv(argv=None):
    """在 argparse 之前从 argv 里认领 --account <name> / --account=<name>，写入 PDD_ACCOUNT。
    必须在 import pdd_fast（它 import 时按账号算数据目录/端口）之前调用。"""
    argv = sys.argv[1:] if argv is None else list(argv)
    name = None
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--account" and i + 1 < len(argv):
            name = argv[i + 1]
            i += 1
        elif a.startswith("--account="):
            name = a.split("=", 1)[1]
        i += 1
    if name is not None:
        os.environ["PDD_ACCOUNT"] = name.strip()
    return os.environ.get("PDD_ACCOUNT", "")


def _reg_path():
    return root_dir() / "accounts.json"


def load_registry():
    p = _reg_path()
    if p.exists():
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(d, dict) and isinstance(d.get("accounts"), dict):
                return d
        except Exception:
            pass
    return {"accounts": {}}


def save_registry(reg):
    p = _reg_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(reg, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")


def _alloc_port(reg, name):
    """给新账号分配一个未占用的端口（从 9445 起），写进注册表"""
    accts = reg.setdefault("accounts", {})
    used = {BASE_PORT}
    for v in accts.values():
        if isinstance(v, dict) and isinstance(v.get("port"), int):
            used.add(v["port"])
    port = BASE_PORT + 1
    while port in used:
        port += 1
    accts.setdefault(name, {})["port"] = port
    return port


def resolve(name=None):
    """解析账号 -> dict(account, root, data_dir, port, cdp_url)"""
    acct = norm_account(name)
    root = root_dir()
    reg = load_registry()

    env_dir = (os.environ.get("PDD_DATA_DIR") or "").strip()
    if env_dir:
        data_dir = Path(env_dir).expanduser()
    elif acct == DEFAULT_ACCOUNT:
        data_dir = root
    else:
        data_dir = root / "accounts" / acct

    env_port = (os.environ.get("PDD_CDP_PORT") or "").strip()
    if env_port.isdigit():
        port = int(env_port)
    elif acct == DEFAULT_ACCOUNT:
        port = BASE_PORT
    else:
        entry = reg.get("accounts", {}).get(acct)
        if isinstance(entry, dict) and isinstance(entry.get("port"), int):
            port = entry["port"]
        else:
            port = _alloc_port(reg, acct)
            reg["accounts"][acct]["dataDir"] = str(data_dir)
            save_registry(reg)

    return {
        "account": acct,
        "root": root,
        "data_dir": data_dir,
        "port": port,
        "cdp_url": f"http://127.0.0.1:{port}",
    }


def list_accounts():
    """所有账号：default + 注册表里的 + accounts/ 下已有的目录（未注册的会自动分配端口）"""
    root = root_dir()
    names = [DEFAULT_ACCOUNT]
    reg = load_registry()
    for k in reg.get("accounts", {}):
        if isinstance(k, str) and _NAME_RE.match(k) and k not in names:
            names.append(k)
    adir = root / "accounts"
    if adir.is_dir():
        for d in sorted(adir.iterdir()):
            if d.is_dir() and _NAME_RE.match(d.name) and d.name not in names:
                names.append(d.name)
    return [resolve(n) for n in names]


def account_status(data_dir):
    """粗略状态：Cookie 是否在、是否提取过、uid/单数/时间"""
    d = Path(data_dir)
    has_tok = False
    cf = d / "cookies_export.json"
    if cf.exists():
        try:
            has_tok = any(c.get("name") == "PDDAccessToken" for c in json.loads(cf.read_text(encoding="utf-8")))
        except Exception:
            pass
    st = {"hasToken": has_tok, "fetchedAt": None, "uid": None, "orders": None, "express": None}
    jf = d / "pdd_fast.json"
    if jf.exists():
        try:
            r = json.loads(jf.read_text(encoding="utf-8"))
            st["fetchedAt"] = r.get("fetchedAt")
            st["uid"] = r.get("uid")
            st["orders"] = len(r.get("orders") or [])
            st["express"] = len(r.get("express") or [])
        except Exception:
            pass
    return st


# ---------------- CLI ----------------

def _cmd_env(args):
    name = args[0] if args else None
    r = resolve(name)
    q = shlex.quote
    print(f"export PDD_ACCOUNT={q(r['account'])}")
    print(f"export PDD_DATA_DIR={q(str(r['data_dir']))}")
    print(f"export PDD_CDP_PORT={q(str(r['port']))}")


def _cmd_get(args):
    what = args[0] if args else "port"
    name = args[1] if len(args) > 1 else None
    r = resolve(name)
    if what == "port":
        print(r["port"])
    elif what == "dir":
        print(r["data_dir"])
    elif what == "account":
        print(r["account"])
    else:
        raise SystemExit("用法: pdd_accounts.py get port|dir|account [name]")


def _cmd_list(_args):
    rows = []
    for r in list_accounts():
        st = account_status(r["data_dir"])
        if st["fetchedAt"]:
            state = f"已提取 {st['fetchedAt']} | uid={st['uid']} | {st['orders']}单/{st['express']}物流"
        elif st["hasToken"]:
            state = "有 Cookie，尚未提取"
        else:
            state = "未登录（无 Cookie）"
        rows.append((r["account"], str(r["port"]), str(r["data_dir"]), state))
    w0 = max(len("账号"), *(len(x[0]) for x in rows))
    w1 = max(len("端口"), *(len(x[1]) for x in rows))
    w2 = max(len("数据目录"), *(len(x[2]) for x in rows))
    print(f"{'账号':<{w0}}  {'端口':<{w1}}  {'数据目录':<{w2}}  状态")
    for a, p, d, s in rows:
        print(f"{a:<{w0}}  {p:<{w1}}  {d:<{w2}}  {s}")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__)
        return
    cmd, rest = argv[0], argv[1:]
    if cmd == "env":
        _cmd_env(rest)
    elif cmd == "get":
        _cmd_get(rest)
    elif cmd == "list":
        _cmd_list(rest)
    else:
        raise SystemExit(f"未知子命令 {cmd!r}（可用：env / get / list）")


if __name__ == "__main__":
    main()
