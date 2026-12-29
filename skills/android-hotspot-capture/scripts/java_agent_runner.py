#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Frida 17 Java 层脚本打包与运行器（frida-java-bridge 7 + esbuild 自动构建缓存环境）。

为什么 Frida 17 必须走这一步：
- Frida 17 把 Java/ObjC 桥从默认 JS 运行时拆出去了，直接写 `Java.perform(...)` 会报 `'Java' is not defined`。
- 实测可用方案：源码顶部写 `import Java from 'frida-java-bridge';`，
  在含 `frida-java-bridge@7.1.0`、`esbuild`、`buffer` 依赖的目录中，
  用 `node esbuild/bin/esbuild entry.js --bundle --outfile=bundle.js` 打成 IIFE bundle 后，再用 session.create_script(bundle) 加载。

本脚本把这套构建环境缓存到 `~/.cache/android-hotspot-capture/java_bridge_env`（不污染 skill 目录、不反复下载），
提供三种模式：
1) 运行普通 agent（--src agent.js 或 --bundle bundle.js）：捕获 send()/console.log 输出到终端/JSONL 文件；
2) RPC 主动调用（--src agent_rpc.js --rpc encryptString --args '["hello", false]'）：
   agent 里用 `rpc.exports = { encryptString: function(s, flag) { ... return ...; } }` 暴露方法，
   本脚本自动调用一次（或多次循环压测）并把返回值打印成 JSON。
   用途：在真机上直接调用 App 自己的加密/签名函数，与 Python 复算结果逐字节比对！

依赖：
  - PC 已安装 Node.js（含 npm）
  - PC 已安装 `python -m pip install frida`（17.x）
  - 手机 frida-server 已启动并可通过 --frida-addr 连接（用同目录 frida_server_ctl.py start 部署）

示例：
  # 1) 运行加密追踪模板（已内置同目录 java_crypto_agent.js）
  python java_agent_runner.py --src java_crypto_agent.js --package com.example.app --mode auto --duration 60 --out-jsonl crypto.jsonl

  # 2) 用 rpc.exports 主动调用真机加密方法
  python java_agent_runner.py --src my_rpc.js --package com.example.app --mode spawn --rpc encryptString --args '["123456", false]'
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import uuid

HERE = Path(__file__).resolve().parent


def find_tool(names):
    for n in names:
        p = shutil.which(n)
        if p:
            return p
    return None


def ensure_java_bridge_env(env_dir: Path, npm_registry=None):
    env_dir.mkdir(parents=True, exist_ok=True)
    node = find_tool(["node", "node.exe"])
    npm = find_tool(["npm.cmd", "npm.exe", "npm"])
    esbuild_bin = env_dir / "node_modules" / "esbuild" / "bin" / "esbuild"
    bridge_pkg = env_dir / "node_modules" / "frida-java-bridge" / "package.json"

    if node and esbuild_bin.is_file() and bridge_pkg.is_file():
        return node, esbuild_bin
    if not node or not npm:
        raise SystemExit("[!] 需要 Node.js 与 npm（构建 frida-java-bridge 用），请先安装 Node.js 并确认在 PATH 中。")

    pkg_json = {
        "name": "ahc-java-bridge-env",
        "private": True,
        "version": "1.0.0",
        "dependencies": {
            "frida-java-bridge": "7.1.0",
            "esbuild": "0.28.2",
            "buffer": "^6.0.3",
        },
    }
    (env_dir / "package.json").write_text(json.dumps(pkg_json, indent=2), encoding="utf-8")

    def run_npm(reg):
        cmd = [npm, "install", "--no-audit", "--no-fund", "--loglevel=error"]
        if reg:
            cmd += ["--registry", reg]
        print("[*] 安装 Java bridge 构建依赖到缓存目录 %s%s" % (env_dir, ("（registry=" + reg + "）") if reg else ""), flush=True)
        return subprocess.run(cmd, cwd=str(env_dir), timeout=600)

    r = run_npm(npm_registry)
    if r.returncode != 0 and not npm_registry:
        print("[!] 默认 npm 源安装失败，自动换国内镜像 https://registry.npmmirror.com 重试一次...", flush=True)
        r = run_npm("https://registry.npmmirror.com")

    if r.returncode != 0 or not esbuild_bin.is_file() or not bridge_pkg.is_file():
        raise SystemExit("[!] Java bridge 构建依赖安装失败（rc=%s）。请检查网络/代理后重试。" % r.returncode)
    return node, esbuild_bin


def compile_agent(src_path: Path, env_dir: Path, out_bundle=None, npm_registry=None):
    node, esbuild_bin = ensure_java_bridge_env(env_dir, npm_registry=npm_registry)
    tag = uuid.uuid4().hex[:8]
    # 入口文件必须放在 env_dir 内，esbuild 才能沿目录向上找到 node_modules/frida-java-bridge
    entry = env_dir / ("entry_%s.js" % tag)
    bundle = Path(out_bundle).resolve() if out_bundle else (env_dir / ("bundle_%s.js" % tag))
    entry.write_text(src_path.read_text(encoding="utf-8"), encoding="utf-8")
    try:
        bundle.parent.mkdir(parents=True, exist_ok=True)
        cmd = [node, str(esbuild_bin), entry.name, "--bundle", "--outfile=" + bundle.as_posix()]
        print("[*] esbuild 打包中：%s" % " ".join(cmd), flush=True)
        r = subprocess.run(cmd, cwd=str(env_dir), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        if r.returncode != 0:
            print(r.stdout, file=sys.stderr)
            print(r.stderr, file=sys.stderr)
            raise SystemExit("[!] esbuild 打包失败（检查 import 语法与依赖路径）。")
        text = bundle.read_text(encoding="utf-8")
        print("[OK] 打包完成：%s（%d 字节）" % (bundle, len(text)), flush=True)
        return text
    finally:
        try:
            entry.unlink()
        except Exception:
            pass


def get_device(frida, args):
    if args.device == "usb":
        return frida.get_usb_device(timeout=10)
    addr = args.frida_addr or os.environ.get("FRIDA_ADDR", "127.0.0.1:27042")
    return frida.get_device_manager().add_remote_device(addr)


def main():
    ap = argparse.ArgumentParser(
        description="Frida 17 Java agent 打包与运行器（含 RPC 主动调用）",
        formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__,
    )
    src_grp = ap.add_mutually_exclusive_group(required=True)
    src_grp.add_argument("--src", help="Java agent 源码 .js 路径（用 import Java from 'frida-java-bridge'）")
    src_grp.add_argument("--bundle", help="已经打包好的 bundle.js 路径（跳过编译）")
    ap.add_argument("--out-bundle", default=None, help="保存编译产物的路径（不填则放缓存目录临时文件）")
    ap.add_argument("--env-dir", default=str(Path.home() / ".cache" / "android-hotspot-capture" / "java_bridge_env"),
                    help="npm 构建缓存目录（默认 ~/.cache/android-hotspot-capture/java_bridge_env）")
    ap.add_argument("--npm-registry", default=None, help="指定 npm registry（如 https://registry.npmmirror.com）")

    target_grp = ap.add_mutually_exclusive_group(required=True)
    target_grp.add_argument("--package", help="目标 App 包名")
    target_grp.add_argument("--pid", type=int, help="直接附加指定 PID 的已运行进程")

    ap.add_argument("--mode", choices=["auto", "spawn", "attach"], default="auto", help="注入模式（仅 --package 时生效，默认 auto）")
    ap.add_argument("--proc-name", default=None, help="attach 模式下匹配特定进程名（如 com.example.app:push），默认匹配包名及其子进程")
    ap.add_argument("--frida-addr", default=os.environ.get("FRIDA_ADDR", "127.0.0.1:27042"), help="frida-server 地址（默认 127.0.0.1:27042 或环境变量 FRIDA_ADDR）")
    ap.add_argument("--device", choices=["remote", "usb"], default="remote", help="连接方式")
    ap.add_argument("--duration", type=float, default=60.0, help="脚本加载后运行秒数（默认 60；<=0 表示持续到 stop-file 或 Ctrl+C）")
    ap.add_argument("--stop-file", default=None, help="检测到该文件出现即提前停止")

    ap.add_argument("--rpc", default=None, help="脚本加载完成后调用的 rpc.exports 方法名（自动用 exports/exports_sync）")
    ap.add_argument("--args", default="[]", help="RPC 参数 JSON 数组字符串（默认 '[]'），如 '[\"hello\", false]'")
    ap.add_argument("--rpc-retries", type=int, default=5, help="RPC 失败（如类还没加载好）重试次数（默认 5，每次间隔 2s）")

    ap.add_argument("--match", default=None, help="只打印消息 JSON 序列化后匹配该正则的消息（用于过滤日志噪音）")
    ap.add_argument("--max-events", type=int, default=500, help="最多打印多少条 send 消息（默认 500，防止刷屏）")
    ap.add_argument("--out-jsonl", default=None, help="把所有收到的消息 payload 追加/写入到 JSONL 文件")
    ap.add_argument("--kill-on-exit", action="store_true", help="退出时杀掉本脚本 spawn 的进程（默认 detach 保留 App 存活）")
    args = ap.parse_args()

    import re
    try:
        import frida  # type: ignore
    except ImportError:
        raise SystemExit("[!] 请先安装 frida: python -m pip install frida")

    if args.bundle:
        src_text = Path(args.bundle).read_text(encoding="utf-8")
        print("[*] 使用现成 bundle：%s（%d 字节）" % (args.bundle, len(src_text)), flush=True)
    else:
        src_text = compile_agent(
            Path(args.src).resolve(), Path(args.env_dir).resolve(),
            out_bundle=args.out_bundle, npm_registry=args.npm_registry,
        )

    rpc_args = json.loads(args.args)
    if not isinstance(rpc_args, list):
        raise SystemExit("[!] --args 必须是 JSON 数组，如 '[\"abc\", true]'")

    match_re = re.compile(args.match, re.I) if args.match else None
    out_fh = open(args.out_jsonl, "w", encoding="utf-8") if args.out_jsonl else None
    state = {"events": 0, "shown": 0, "rpc_done": False, "spawn_pid": None, "detached": False}

    def on_message(msg, data):
        if msg.get("type") == "send":
            payload = msg.get("payload")
            state["events"] += 1
            if out_fh is not None:
                out_fh.write(json.dumps(payload, ensure_ascii=False) + "\n")
                out_fh.flush()
            line = json.dumps(payload, ensure_ascii=False)
            if match_re and not match_re.search(line):
                return
            if state["shown"] < args.max_events:
                print("[send] %s" % line, flush=True)
                state["shown"] += 1
            elif state["shown"] == args.max_events:
                print("[*] 已达 --max-events %d，后续消息只写 --out-jsonl 文件（如有）。" % args.max_events, flush=True)
                state["shown"] += 1
        elif msg.get("type") == "error":
            err = msg.get("description", "") + "\n" + (msg.get("stack") or "")
            print("[script-error] %s" % err.strip(), flush=True)
        else:
            print("[msg] %s" % json.dumps(msg, ensure_ascii=False)[:500], flush=True)

    dev = get_device(frida, args)
    session = None
    spawned_pid = None
    script = None

    try:
        if args.pid:
            session = dev.attach(args.pid)
            print("[+] 已附加 PID %d" % args.pid, flush=True)
        else:
            mode = args.mode
            attached = False
            if mode in ("auto", "attach"):
                deadline = time.time() + (15.0 if mode == "attach" else 3.0)
                targets = []
                while time.time() < deadline:
                    try:
                        for p in dev.enumerate_processes():
                            ok = (p.name == args.proc_name) if args.proc_name else (p.name == args.package or p.name.startswith(args.package + ":"))
                            if ok:
                                targets.append((p.pid, p.name))
                    except Exception:
                        pass
                    if targets:
                        break
                    time.sleep(0.5)
                if targets:
                    # RPC 调用一次时只附加第一个目标；监听模式全部附加由调用方脚本内多进程自行注意
                    if args.rpc:
                        targets = targets[:1]
                    for pid, name in targets:
                        session = dev.attach(pid)
                        script = session.create_script(src_text)
                        script.on("message", on_message)
                        script.load()
                        print("[+] 已 attach 并加载脚本: %s (pid=%d)" % (name, pid), flush=True)
                        attached = True
                        break  # 单 session 足够覆盖模板里自选进程的写法；多进程场景请逐个 --pid 跑
                    attached = True
            if not attached:
                if mode == "attach":
                    raise SystemExit("[!] attach 模式未找到运行中的目标进程，请先启动 App 再运行。")
                spawned_pid = dev.spawn([args.package])
                state["spawn_pid"] = spawned_pid
                session = dev.attach(spawned_pid)
                script = session.create_script(src_text)
                script.on("message", on_message)
                script.load()
                dev.resume(spawned_pid)
                print("[+] spawn 并加载脚本成功：%s pid=%d" % (args.package, spawned_pid), flush=True)

        if args.rpc:
            last_err = None
            for attempt in range(args.rpc_retries + 1):
                try:
                    # Frida 17 Python 中 script.exports 是同步代理（指向 exports_sync）；兼容旧版写法用 getattr 回退
                    exports = getattr(script, "exports_sync", None) or script.exports
                    fn = getattr(exports, args.rpc)
                    res = fn(*rpc_args)
                    state["rpc_done"] = True
                    print("[RPC-RESULT] %s(%s) => %s" % (
                        args.rpc, ", ".join(json.dumps(a, ensure_ascii=False) for a in rpc_args),
                        json.dumps(res, ensure_ascii=False),), flush=True)
                    break
                except Exception as e:
                    last_err = e
                    print("[*] RPC 第 %d 次尝试尚未成功：%s（2s 后重试）" % (attempt + 1, e), flush=True)
                    time.sleep(2.0)
            if not state["rpc_done"]:
                print("[!] RPC 最终失败：%s" % last_err, flush=True)
                return 3
            # RPC 完成后给用户留短暂时间看异步 send 回调
            time.sleep(min(3.0, max(0.5, args.duration)))

        t0 = time.time()
        stop_path = os.path.abspath(args.stop_file) if args.stop_file else None
        while args.duration <= 0 or (time.time() - t0) < args.duration:
            if stop_path and os.path.exists(stop_path):
                print("[*] 检测到 stop-file，结束监听。")
                break
            time.sleep(0.3)
    except KeyboardInterrupt:
        print("\n[*] Ctrl+C 收到，收尾...")
    finally:
        if script is not None:
            try:
                script.unload()
            except Exception:
                pass
        if session is not None:
            try:
                session.detach()
            except Exception:
                pass
        if out_fh is not None:
            out_fh.close()
        if args.kill_on_exit and spawned_pid is not None:
            try:
                dev.kill(spawned_pid)
            except Exception:
                pass

    print("[OK] 结束。共收到 send 消息 %d 条%s。" % (state["events"], ("，已保存到 " + args.out_jsonl) if args.out_jsonl else ""))
    return 0 if (not args.rpc or state["rpc_done"]) else 3


if __name__ == "__main__":
    sys.exit(main())
