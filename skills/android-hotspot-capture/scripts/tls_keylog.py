#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""通用 TLS keylog 采集器（配合 tshark -o tls.keylog_file:... 离线解密 HTTPS）。

特点（修复原版脚本的几个常见痛点）：
- 兼容 Frida 17（keylog.js 用 enumerateExports 而非 getGlobalExportByName）；
- 支持 spawn（冷启动抓启动期 TLS）/ attach（附加已运行 App，默认不重启不杀 App）/ auto（优先 attach 已存在进程，没有则 spawn）；
- attach 模式下每 2 秒自动发现并附加新出现的子进程（如 com.xxx:push、:patch、:remote），进程重启后新 PID 也会自动重挂；
- 流式写入 keylog 文件、自动去重，**绝不把 keylog 密钥行打印到终端**（keylog 等价于会话解密凭据）；
- 退出时默认 detach 保留 App 存活（只有显式加 --kill-on-exit 才结束由本脚本 spawn 起来的主进程）；
- 支持 --stop-file 优雅停止（与热点抓包编排器配合同时开停）。

用法示例：
  # 附加正在运行的 App 全部进程，持续 120 秒（不会杀 App）
  python tls_keylog.py --package com.example.app --out keylog.txt --duration 120

  # 冷启动 spawn 抓取启动登录阶段的 TLS 密钥（需 Root + frida-server 已就绪）
  python tls_keylog.py --package com.example.app --out keylog.txt --mode spawn --duration 60

  # 只挂指定子进程，直到 stop.flag 文件出现才停
  python tls_keylog.py --package com.example.app --proc-name com.example.app:push --stop-file stop.flag
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))


def import_frida():
    try:
        import frida  # type: ignore
        return frida
    except ImportError:
        raise SystemExit(
            "[!] 缺少 frida Python 包，请先执行: python -m pip install frida==<与手机 frida-server 相同版本>\n"
            "    提示：PC frida 与手机 frida-server 大版本与次版本必须一致（如都是 17.32.3）。"
        )


def get_device(frida, args):
    kind = args.device
    if kind == "usb":
        return frida.get_usb_device(timeout=10)
    addr = args.frida_addr or os.environ.get("FRIDA_ADDR", "127.0.0.1:27042")
    return frida.get_device_manager().add_remote_device(addr)


def match_proc(pname, package, extra_procs):
    if pname in extra_procs:
        return True
    if extra_procs:
        # 若用户显式指定了 --proc-name，则只挂指定的进程名（外加 package 主进程，除非只给了具体子进程时想精确控制）
        return False
    return pname == package or pname.startswith(package + ":")


def find_matching_pids(dev, package, extra_procs):
    res = []
    try:
        for p in dev.enumerate_processes():
            if match_proc(p.name, package, extra_procs):
                res.append((p.pid, p.name))
    except Exception as e:
        print("[!] enumerate_processes 失败: %s" % e, flush=True)
    return res


def main():
    ap = argparse.ArgumentParser(
        description="通用 Frida TLS keylog 采集器（Frida 16/17 兼容，默认退出不杀 App）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    ap.add_argument("--package", required=True, help="目标 App 包名（如 com.example.app）")
    ap.add_argument("--out", default="keylog.txt", help="keylog 输出文件路径（默认 keylog.txt）")
    ap.add_argument("--duration", type=float, default=300.0, help="持续秒数，0 表示一直运行到 Ctrl+C 或 --stop-file（默认 300）")
    ap.add_argument("--stop-file", default=None, help="一旦该文件出现就优雅停止并 detach")
    ap.add_argument("--mode", choices=["auto", "spawn", "attach"], default="auto",
                    help="auto=已有进程则附加、没有则冷启动 spawn；spawn=强制冷启动；attach=只附加已运行进程（默认 auto）")
    ap.add_argument("--proc-name", action="append", default=[],
                    help="只挂指定进程名（可多次传，如 com.example.app:push）；不指定则挂 package 及其全部 package:* 子进程")
    ap.add_argument("--module", action="append", default=[],
                    help="额外 hook 的 so 模块名关键字（小写子串匹配，可多次传；默认已匹配 ssl/cronet/conscrypt/boring/javacrypto）")
    ap.add_argument("--frida-addr", default=os.environ.get("FRIDA_ADDR", "127.0.0.1:27042"),
                    help="远程 frida-server 地址（默认读环境变量 FRIDA_ADDR 或 127.0.0.1:27042）")
    ap.add_argument("--device", choices=["remote", "usb"], default="remote", help="设备连接方式：remote(adb forward 地址) 或 usb")
    ap.add_argument("--wait", type=float, default=15.0, help="attach 模式下等待目标进程出现的最长秒数（默认 15）")
    ap.add_argument("--append", action="store_true", help="追加到已有 keylog 文件（合并多次抓包的 keylog 给 tshark 用更安全）")
    ap.add_argument("--kill-on-exit", action="store_true", help="退出时杀掉由本脚本 spawn 的主进程（默认不杀，detach 保留 App）")
    args = ap.parse_args()

    frida = import_frida()
    js_path = os.path.join(HERE, "keylog.js")
    with open(js_path, "r", encoding="utf-8") as f:
        template = f.read()
    src = template.replace("__EXTRA_KEYWORDS__", json.dumps([m.lower() for m in args.module], ensure_ascii=True))

    extra_procs = set(args.proc_name or [])
    out_abs = os.path.abspath(args.out)
    os.makedirs(os.path.dirname(out_abs) or ".", exist_ok=True)
    stop_flag = os.path.abspath(args.stop_file) if args.stop_file else None
    if stop_flag and os.path.exists(stop_flag):
        os.remove(stop_flag)

    dev = get_device(frida, args)
    f_out = open(out_abs, "a" if args.append else "w", encoding="utf-8", buffering=1)
    seen_lines = set()
    lock = threading.Lock()
    stats = {"lines": 0, "new": 0, "sessions": 0}
    sessions = {}      # pid -> session
    sess_pid = {}      # id(session) -> pid
    spawned_pids = set()
    bad_pids = set()   # 附加失败过的 pid 冷却，避免每 2 秒刷屏
    hook_hits = [0]    # 成功 hook 到 so 模块的提示次数

    def on_message(msg, data):
        if msg.get("type") == "send":
            payload = msg.get("payload") or {}
            if payload.get("type") == "keylog":
                line = payload.get("line") or ""
                line = line.strip()
                if not line:
                    return
                with lock:
                    stats["lines"] += 1
                    if line not in seen_lines:
                        seen_lines.add(line)
                        f_out.write(line + "\n")
                        stats["new"] += 1
            elif payload.get("type") == "info":
                text = payload.get("msg", "")
                if "hooked SSL_new" in text:
                    hook_hits[0] += 1
                print("  [frida] %s" % text, flush=True)
        elif msg.get("type") == "error":
            print("  [frida-error] %s" % msg.get("description", msg), flush=True)

    def on_detached_for(pid, *cb_args):
        print("  [!] pid=%d 会话已 detach (%s)，若进程重启将自动重挂新 PID" % (pid, cb_args[0] if cb_args else "unknown"), flush=True)
        sessions.pop(pid, None)

    def attach_one(pid, pname):
        if pid in sessions:
            return True
        try:
            session = dev.attach(pid)
            session.on("detached", lambda *cb_args, _pid=pid: on_detached_for(_pid, *cb_args))
            script = session.create_script(src)
            script.on("message", on_message)
            script.load()
            sessions[pid] = session
            sess_pid[id(session)] = pid
            stats["sessions"] += 1
            print("[+] 已附加并注入: %s (pid=%d)" % (pname, pid), flush=True)
            return True
        except Exception as e:
            print("  [!] 附加失败 %s (pid=%d): %s" % (pname, pid, e), flush=True)
            bad_pids.add(pid)
            return False

    spawned_main_pid = None
    t0 = time.time()

    try:
        # 1) 决定 spawn 还是直接 attach
        existing = []
        if args.mode in ("auto", "attach"):
            wait_s = args.wait if args.mode == "attach" else min(max(args.wait, 0.0), 3.0)
            deadline = time.time() + wait_s
            while True:
                existing = [(pid, pn) for pid, pn in find_matching_pids(dev, args.package, extra_procs) if pid not in bad_pids]
                if existing or time.time() >= deadline:
                    break
                time.sleep(0.5)

        did_spawn = False
        if args.mode == "spawn" or (args.mode == "auto" and not existing):
            try:
                print("[*] 冷启动 spawn %s ..." % args.package, flush=True)
                spawned_main_pid = dev.spawn([args.package])
                spawned_pids.add(spawned_main_pid)
                attach_one(spawned_main_pid, args.package + " [spawn]")
                dev.resume(spawned_main_pid)
                did_spawn = True
                print("[+] spawn 成功并已 resume: pid=%d" % spawned_main_pid, flush=True)
            except Exception as e:
                err_s = str(e)
                print("[!] spawn 失败: %s" % err_s, flush=True)
                if "front-door" in err_s or "unable to find" in err_s:
                    print("    原因提示：该 App 可能没有桌面 launcher Activity 或入口组件被隐藏。", flush=True)
                    print("    解决办法：先在手机上手动打开目标 App（或用 adb shell monkey -p %s -c android.intent.category.LAUNCHER 1），再改用 --mode attach 运行。" % args.package, flush=True)
                    if args.mode == "spawn":
                        return 1
                elif args.mode == "spawn":
                    return 1

        if not did_spawn and existing:
            print("[*] 发现运行中的进程 %d 个，开始 attach ..." % len(existing), flush=True)
            for pid, pname in existing:
                attach_one(pid, pname)
            print("[i] 注意：attach 只能抓到注入后【新建立】的 TLS 连接密钥；若长时间 keylog 为 0，请在 App 内切换页面/下拉刷新触发重连，或改用 --mode spawn 冷启动。", flush=True)

        # 2) 主循环：持续监控新出现的子进程 / 重启的新 PID，写盘与停止控制
        last_scan = 0.0
        last_report = time.time()
        while True:
            now = time.time()
            if args.duration > 0 and (now - t0) >= args.duration:
                break
            if stop_flag and os.path.exists(stop_flag):
                print("[*] 检测到 stop-file，准备停止采集...", flush=True)
                break

            if (args.mode in ("auto", "attach")) and now - last_scan >= 2.0:
                last_scan = now
                current = find_matching_pids(dev, args.package, extra_procs)
                cur_pids = {pid for pid, _ in current}
                for pid, pname in current:
                    if pid not in sessions and pid not in bad_pids:
                        attach_one(pid, pname)
                for pid in list(sessions.keys()):
                    if pid not in cur_pids and pid != spawned_main_pid:
                        # 进程消失，清理本地 session 句柄
                        s = sessions.pop(pid, None)
                        try:
                            if s is not None:
                                s.detach()
                        except Exception:
                            pass

            if now - last_report >= 10.0:
                print("  ... 运行中：已附加会话 %d 个，命中模块 hook %d 次，累计收到 %d 行 keylog（去重后 %d 行）" %
                      (len(sessions), hook_hits[0], stats["lines"], stats["new"]), flush=True)
                last_report = now
            time.sleep(0.2)
    except KeyboardInterrupt:
        print("\n[*] 收到 Ctrl+C，优雅收尾...", flush=True)
    finally:
        with lock:
            f_out.flush()
            f_out.close()
        for pid, s in list(sessions.items()):
            try:
                s.detach()
            except Exception:
                pass
        sessions.clear()
        if args.kill_on_exit and spawned_main_pid is not None:
            try:
                dev.kill(spawned_main_pid)
                print("[*] 已按 --kill-on-exit 结束本脚本 spawn 的 pid=%d" % spawned_main_pid, flush=True)
            except Exception:
                pass

    size = os.path.getsize(out_abs) if os.path.exists(out_abs) else 0
    print("\n[OK] 采集结束：本次新增去重 keylog %d 行（文件总大小 %d 字节）" % (stats["new"], size), flush=True)
    print("     文件位置: %s" % out_abs, flush=True)
    if hook_hits[0] == 0:
        print("  [!] 警告：本次没有 hook 到任何含 SSL_new/SSL_CTX_set_keylog_callback 的模块！", flush=True)
        print("      可能原因：1) 目标进程在别的子进程里（检查进程名或去掉 --proc-name 限制）；2) App 静态链接了改名/隐藏符号的 SSL 库；", flush=True)
        print("                3) 用的是自研网络栈（如自定义 TLS/MMTLS/QUIC），请改用 socket 层或加解密函数 hook。", flush=True)
    elif stats["new"] == 0:
        print("  [!] 已 hook 到 SSL 模块但 keylog 为 0：多半是 hook 前长连接已建立且未重建，请触发 App 重新建连或冷启动 spawn。", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
