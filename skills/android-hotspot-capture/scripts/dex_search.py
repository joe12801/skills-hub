#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""APK / DEX 字符串与反汇编检索工具（基于 androguard 4.x 的 DEX 类，无需装重型 XREF 图）。

为什么用它：
- 直接从 APK zip 里按需读 classes*.dex（不解压整个几百 MB 的 APK），支持多 split APK；
- 对内存 dump 出来 sha1/adler32 校验失败的 dex 自动修复头再解析；
- `find-string` 同时搜指令输出与解析后的字符串常量：搜 URI/参数名（如 "antireplaytoken"、"sign_key"）
  或搜方法调用点（如 "->encryptString("）都能直接命中，不用跑慢速全量 XREF 分析；
- `show` 打印类字段、静态初值、方法反汇编并把 const-string 索引还原成真实字符串。

依赖（仅本脚本需要）：
    python -m pip install androguard

用法：
  python dex_search.py find-string "sign_key" --apk base.apk --context 8 --out hits_sign.txt
  python dex_search.py find-string "->encryptString(" --apk base.apk --limit 30
  python dex_search.py show Lcom/example/SignUtil --method sign --max-ins 500 --out sign_disasm.txt
  python dex_search.py find-method encrypt --class-prefix Lcom/example/ --limit 40 --apk base.apk
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import struct
import sys
import zipfile
import zlib

from loguru import logger  # noqa: E402
logger.remove()  # 屏蔽 androguard 大量 DEBUG/INFO 日志，避免淹没结果


def natural_key(name):
    base = os.path.basename(name)
    m = re.match(r"classes(\d*)\.dex$", base)
    if not m:
        return (999999, base)
    return (int(m.group(1)) if m.group(1) else 1, base)


def fixed_header(d):
    d = bytearray(d)
    if len(d) < 32 or not d[:4] == b"dex\n":
        return bytes(d)
    d[12:32] = hashlib.sha1(bytes(d[32:])).digest()
    d[8:12] = struct.pack("<I", zlib.adler32(bytes(d[12:])) & 0xFFFFFFFF)
    return bytes(d)


def open_dex_items(args):
    """返回 [(label, bytes), ...]（惰性生成器，逐文件解析，省内存）。"""
    if not (args.apk or args.dex_dir):
        raise SystemExit("[!] 请至少提供一个输入源：--apk <apk路径> 或 --dex-dir <dex目录>（可重复传多个）。")
    for p in (args.apk or []):
        if not os.path.isfile(p):
            raise SystemExit("[!] APK 不存在: %s" % p)
        with zipfile.ZipFile(p) as zf:
            names = sorted([n for n in zf.namelist() if re.match(r"(^|/)classes\d*\.dex$", n)], key=natural_key)
            for n in names:
                raw = zf.read(n)
                yield "%s!%s" % (os.path.basename(p), n), raw
    for d in (args.dex_dir or []):
        if not os.path.isdir(d):
            raise SystemExit("[!] 目录不存在: %s" % d)
        files = sorted([os.path.join(d, f) for f in os.listdir(d) if f.endswith(".dex")], key=natural_key)
        for p in files:
            with open(p, "rb") as f:
                yield p, f.read()


def load_dex_class():
    try:
        from androguard.core.dex import DEX
        return DEX
    except ImportError:
        raise SystemExit("[!] 缺少 androguard，请执行: python -m pip install androguard")


def parse_dex(DEX, raw):
    try:
        return DEX(raw)
    except Exception:
        return DEX(fixed_header(raw))


def ins_text(ins, strings):
    try:
        out = ins.get_output()
    except Exception:
        out = "<err>"
    try:
        if ins.get_name() in ("const-string", "const-string/jumbo") and strings is not None:
            idx = ins.get_string_idx()
            if 0 <= idx < len(strings):
                out = "%s, %r" % (out.split(",")[0].strip(), strings[idx])
    except Exception:
        pass
    return out


def safe_instructions(m):
    try:
        code = m.get_code()
        if code is None:
            return []
        return list(code.get_bc().get_instructions())
    except Exception:
        return []


def method_header(c, m):
    try:
        desc = m.get_descriptor()
    except Exception:
        desc = ""
    return "%s->%s%s" % (c.get_name(), m.get_name(), desc)


def cmd_find_string(args):
    DEX = load_dex_class()
    needle = args.needle
    out_fh = open(args.out, "w", encoding="utf-8") if args.out else None
    hits = 0
    scanned_methods = 0
    try:
        for label, raw in open_dex_items(args):
            try:
                dex = parse_dex(DEX, raw)
            except Exception as e:
                print("[!] 解析 DEX 失败 %s: %r" % (label, e), file=sys.stderr)
                continue
            strings = None
            try:
                strings = list(dex.get_strings())
            except Exception:
                pass
            classes = [c for c in dex.get_classes() if not args.class_prefix or c.get_name().startswith(args.class_prefix)]
            for c in classes:
                for m in c.get_methods():
                    scanned_methods += 1
                    if scanned_methods % 10000 == 0:
                        print("  ... 已扫描 %d 个方法，命中 %d 个 ..." % (scanned_methods, hits), file=sys.stderr, flush=True)
                    insns = safe_instructions(m)
                    for idx, ins in enumerate(insns):
                        txt = ins_text(ins, strings)
                        if needle in txt:
                            hits += 1
                            header = "[%s] %s   (insn #%d: %s)" % (label, method_header(c, m), idx, txt[:160])
                            body_lines = [header]
                            lo = max(0, idx - args.context)
                            hi = min(len(insns), idx + args.context + 1)
                            for j in range(lo, hi):
                                mark = ">>" if j == idx else "  "
                                body_lines.append("  %s %5d: %-24s %s" % (mark, j, insns[j].get_name(), ins_text(insns[j], strings)))
                            chunk = "\n".join(body_lines)
                            if out_fh:
                                out_fh.write(chunk + "\n" + "-" * 80 + "\n")
                            # 终端默认精简打印，避免一次刷爆上下文
                            if hits <= args.limit:
                                print("\n".join(body_lines[:min(len(body_lines), 2 * args.context + 3)]))
                                print("-" * 80, flush=True)
                            elif hits == args.limit + 1:
                                print("[*] 命中数超过 --limit %d，其余完整结果继续写入 --out 文件（若指定），不再刷屏。" % args.limit, flush=True)
                            break  # 每个方法只记一次主命中，控制噪音（不同上下文位置可用 show 细看）
    finally:
        if out_fh:
            out_fh.close()
    print("\n[OK] 扫描完成：共扫描 %d 个方法，命中 %d 个方法%s。" % (
        scanned_methods, hits, ("，完整上下文已写入 " + args.out) if args.out else "（可加 --out FILE 保存完整上下文）"))
    return 0


def cmd_show(args):
    DEX = load_dex_class()
    found = []
    lines = []
    norm_desc = (args.descriptor or "").replace(" ", "")

    for label, raw in open_dex_items(args):
        try:
            dex = parse_dex(DEX, raw)
        except Exception as e:
            print("[!] 解析 DEX 失败 %s: %r" % (label, e), file=sys.stderr)
            continue
        strings = None
        try:
            strings = list(dex.get_strings())
        except Exception:
            pass
        for c in dex.get_classes():
            if c.get_name() != args.class_name:
                continue
            found.append(c)
            lines.append("=" * 90)
            lines.append("CLASS %s  (来自 %s)" % (c.get_name(), label))
            try:
                sup = c.get_superclassname()
                lines.append("SUPER  %s" % sup)
            except Exception:
                pass
            if args.fields or not args.method:
                lines.append("--- FIELDS ---")
                for f in c.get_fields():
                    try:
                        flags = f.get_access_flags_string()
                    except Exception:
                        flags = ""
                    lines.append("  %-20s %-30s %s" % (flags, f.get_name(), f.get_descriptor()))
            if args.static_values:
                try:
                    sv = c.get_static_values()
                    if sv:
                        lines.append("--- STATIC VALUES ---")
                        for k, v in (sv.items() if isinstance(sv, dict) else []):
                            lines.append("  %s = %r" % (k, v))
                except Exception as e:
                    lines.append("static_values error: %r" % e)
            methods = c.get_methods()
            if args.method:
                methods = [m for m in methods if args.method == "*" or m.get_name() == args.method or m.get_name() == ("<" + args.method + ">")]
            for m in methods:
                mdesc = (m.get_descriptor() or "").replace(" ", "")
                if norm_desc and mdesc != norm_desc:
                    continue
                lines.append("\n--- METHOD %s %s ---" % (m.get_name(), m.get_descriptor()))
                insns = safe_instructions(m)
                if not insns:
                    lines.append("  (no code / abstract / native)")
                for j, ins in enumerate(insns[:args.max_ins]):
                    lines.append("  %5d: %-24s %s" % (j, ins.get_name(), ins_text(ins, strings)))
                if len(insns) > args.max_ins:
                    lines.append("  ... [截断：共 %d 条指令，可加 --max-ins 调大]" % len(insns))

    text = "\n".join(lines)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
        print("[OK] 匹配类数 %d，完整输出已写入 %s（共 %d 行）" % (len(found), args.out, len(lines)))
    else:
        print(text)
    return 0 if found else 1


def cmd_find_method(args):
    DEX = load_dex_class()
    hits = []
    for label, raw in open_dex_items(args):
        try:
            dex = parse_dex(DEX, raw)
        except Exception as e:
            print("[!] 解析 DEX 失败 %s: %r" % (label, e), file=sys.stderr)
            continue
        for c in dex.get_classes():
            if args.class_prefix and not c.get_name().startswith(args.class_prefix):
                continue
            for m in c.get_methods():
                if args.name in m.get_name():
                    hits.append((label, method_header(c, m)))
                    if len(hits) >= args.limit:
                        break
            if len(hits) >= args.limit:
                break
        if len(hits) >= args.limit:
            break
    for label, h in hits:
        print("%s\t%s" % (label, h))
    print("\n[OK] 共显示 %d 条（上限 --limit %d）" % (len(hits), args.limit))
    return 0


def main():
    ap = argparse.ArgumentParser(
        description="APK / DEX 字符串与反汇编检索（androguard 4.x）",
        formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__,
    )
    ap.add_argument("--apk", action="append", default=[], help="APK 文件路径（可多次传以包含 split APK）")
    ap.add_argument("--dex-dir", action="append", default=[], help="包含 .dex 文件的目录（可多次传）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("find-string", help="按字符串/指令片段找引用方法")
    sp.add_argument("needle", help="搜索子串（搜调用点用 '->methodName('，搜参数名直接写 'sign_key'）")
    sp.add_argument("--context", type=int, default=10, help="前后上下文指令条数（默认 10）")
    sp.add_argument("--limit", type=int, default=15, help="终端最多完整打印多少个命中方法（默认 15，完整结果写 --out）")
    sp.add_argument("--class-prefix", default=None, help="只搜指定包名前缀的类，如 Lcom/example/（大幅提速）")
    sp.add_argument("--out", default=None, help="把所有命中的完整上下文写入该文本文件")
    sp.set_defaults(fn=cmd_find_string)

    sp = sub.add_parser("show", help="查看某个类的方法反汇编与字段")
    sp.add_argument("class_name", help="Dalvik 类描述符，如 Lcom/example/SignUtil;（或 --method 省略）")
    sp.add_argument("--method", default=None, help="方法名（默认全部；用 clinit 看静态代码块；* 看全部）")
    sp.add_argument("--descriptor", default=None, help="可选：精确匹配方法签名，如 (Ljava/lang/String;)Ljava/lang/String;")
    sp.add_argument("--max-ins", type=int, default=800, help="单方法最多打印指令数（默认 800）")
    sp.add_argument("--fields", action="store_true", help="强制打印字段列表（默认在未指定 --method 时打印）")
    sp.add_argument("--static-values", action="store_true", help="打印静态字段编码初值（可能含数组/常量表）")
    sp.add_argument("--out", default=None, help="写入输出文件（推荐，长方法不刷屏）")
    sp.set_defaults(fn=cmd_show)

    sp = sub.add_parser("find-method", help="按方法名关键字列方法")
    sp.add_argument("name", help="方法名子串，如 encrypt / sign / doSign")
    sp.add_argument("--class-prefix", default=None, help="类名前缀过滤，如 Lcom/example/")
    sp.add_argument("--limit", type=int, default=60, help="最多返回条数（默认 60）")
    sp.set_defaults(fn=cmd_find_method)

    args = ap.parse_args()
    # 位置参数 --apk / --dex-dir 放在子命令后也允许：argparse 顶层选项默认只能在子命令前，做个兼容解析
    return args.fn(args)


if __name__ == "__main__":
    # 允许 `--apk` 写在子命令后面（很多用户习惯 `dex_search.py find-string x --apk a.apk`），
    # 在调用 argparse 前把全局输入参数提取到 argv 最前面。
    argv = sys.argv[1:]
    moved = []
    rest = []
    i = 0
    while i < len(argv):
        if argv[i] in ("--apk", "--dex-dir") and i + 1 < len(argv):
            moved.extend([argv[i], argv[i + 1]])
            i += 2
        else:
            rest.append(argv[i])
            i += 1
    sys.argv = [sys.argv[0]] + moved + rest
    sys.exit(main())
