#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Native Socket 收发通道追踪（用于非标准协议 / 私有长连接 / 自定义加密的通道归因）。

适用场景与边界（务必理解清楚）：
- 当 TLS keylog 解不出业务（如自定义 TLS/MMTLS、双层加密），或你怀疑流量走了长连接 socket 而非普通 HTTPS 时，
  hook `libc.so` 的 `send/sendto/write/sendmsg` 和 `recv/recvfrom/read/recvmsg`，通过 `getpeername(fd)` 关联出对端 IP:port。
- **注意**：如果 App 先加密再调 `send()`，这里看到的是「socket 上实际发出的字节」（已加密后的帧格式/包长/时序/分片边界）。
  它的核心价值是看清：进程里哪个网络通道在收发、连了哪些 IP:端口、帧头结构长什么样（前几十字节 hex）、心跳间隔、
  长链 vs 短链分工。要拿「加密前明文」，需据此顺藤摸瓜 hook App 的组包/加密函数（或 Java 层 Cipher）。
- 可选 `--force-reconnect-after N --reconnect-port 443`：在 N 秒后对指定端口的连接调用 `shutdown(fd, SHUT_RDWR)`
  强制 App 断线重连（仅显式开启才执行，用于触发重连握手/keylog，默认关闭绝不主动断网）。

用法：
  python sock_trace.py --package com.example.app --proc-name com.example.app:push --duration 30
  python sock_trace.py --pid 12345 --duration 20 --ports 443,8080,80 --out sock.jsonl
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

JS_TEMPLATE = r"""
'use strict';
const PORTS = __PORTS__;
const FORCE_RECONN_AFTER = __FORCE_RECONN__; // -1 表示禁用
const SHUT_RDWR = 1;

function hexOf(p, n) {
  try {
    if (p.isNull() || n <= 0) return '';
    const k = Math.min(n, 256);
    const u8 = new Uint8Array(p.readByteArray(k));
    let s = '';
    for (let i = 0; i < k; i++) s += ('0' + u8[i].toString(16)).slice(-2);
    if (n > k) s += '...(+' + (n - k) + ')';
    return s;
  } catch (e) { return ''; }
}

const libc = Process.getModuleByName('libc.so');
let getpeernameFn = null, shutdownFn = null;
try { getpeernameFn = new NativeFunction(libc.getExportByName('getpeername'), 'int', ['int', 'pointer', 'pointer']); } catch (e) {}
try { shutdownFn = new NativeFunction(libc.getExportByName('shutdown'), 'int', ['int', 'int']); } catch (e) {}

const peerCache = {};
const startMs = Date.now();
const shutdownDone = {};

function getPeer(fd) {
  if (peerCache[fd] !== undefined) return peerCache[fd];
  if (!getpeernameFn) { peerCache[fd] = null; return null; }
  try {
    const sa = Memory.alloc(32);
    const sl = Memory.alloc(4);
    sl.writeU32(28);
    const r = getpeernameFn(fd, sa, sl);
    if (r === 0) {
      const fam = sa.readU16();
      if (fam === 2) {
        const port = (sa.add(2).readU8() << 8) | sa.add(3).readU8();
        const ip = [sa.add(4).readU8(), sa.add(5).readU8(), sa.add(6).readU8(), sa.add(7).readU8()].join('.');
        const info = { ip: ip, port: port };
        peerCache[fd] = info;
        return info;
      }
    }
  } catch (e) {}
  peerCache[fd] = null;
  return null;
}

function portMatch(info) {
  if (!info) return false;
  if (!PORTS || PORTS.length === 0) return true;
  return PORTS.indexOf(info.port) >= 0;
}

function hookLibc(names, dir, bufIdx, lenIdx, isSend) {
  names.forEach(function (fnName) {
    let addr = null;
    try { addr = libc.getExportByName(fnName); } catch (e) { return; }
    try {
      Interceptor.attach(addr, {
        onEnter(args) {
          try {
            const fd = args[0].toInt32();
            if (fd < 0) return;
            // read/recv 参数原型与 send 类似：fd, buf, count；sendto/recvfrom 也同样是 fd, buf, len 前三参
            const peer = getPeer(fd);
            if (!portMatch(peer)) return;
            this.fd = fd; this.peer = peer; this.buf = args[bufIdx]; this.reqLen = args[lenIdx].toInt32(); this.fn = fnName; this.dir = dir;
          } catch (e) {}
        },
        onLeave(retval) {
          try {
            if (!this.peer) return;
            const n = retval.toInt32();
            if (n <= 0) return;
            send({
              t: 'io', dir: this.dir, fn: this.fn, fd: this.fd,
              ip: this.peer.ip, port: this.peer.port, len: n,
              hex: hexOf(this.buf, n),
              ts: Date.now()
            });
            if (FORCE_RECONN_AFTER >= 0 && !shutdownDone[this.fd] && shutdownFn) {
              const elapsed = (Date.now() - startMs) / 1000.0;
              if (elapsed >= FORCE_RECONN_AFTER && PORTS.indexOf(this.peer.port) >= 0) {
                shutdownDone[this.fd] = true;
                try {
                  shutdownFn(this.fd, SHUT_RDWR);
                  send({ t: 'shutdown', fd: this.fd, ip: this.peer.ip, port: this.peer.port, afterSec: elapsed });
                } catch (e) {}
              }
            }
          } catch (e) {}
        }
      });
    } catch (e) {}
  });
}

// 方向语义：send* 是 App 发出（c2s 方向），recv* 是 App 收到（s2c 方向）
// 在 onLeave 里读 send 的 buf 安全（调用期间未释放）；read 系 buf 在 onEnter 记录、onLeave 读回已填充内容，正确。
hookLibc(['send', 'sendto', 'write'], 'send', 1, 2, true);
hookLibc(['recv', 'recvfrom', 'read'], 'recv', 1, 2, false);

// connect 也记录一下（能看到连接目标，包括 UDP connect）
try {
  const connectAddr = libc.getExportByName('connect');
  Interceptor.attach(connectAddr, {
    onEnter(args) {
      try {
        const fd = args[0].toInt32();
        const sa = args[1];
        const fam = sa.readU16();
        if (fam === 2) {
          const port = (sa.add(2).readU8() << 8) | sa.add(3).readU8();
          const ip = [sa.add(4).readU8(), sa.add(5).readU8(), sa.add(6).readU8(), sa.add(7).readU8()].join('.');
          peerCache[fd] = { ip: ip, port: port }; // 预写缓存，connect 成功后 getPeer 一致
          if (portMatch({ ip: ip, port: port })) {
            send({ t: 'connect', fd: fd, ip: ip, port: port, ts: Date.now() });
          }
        }
      } catch (e) {}
    }
  });
} catch (e) {}
"""


def main():
    ap = argparse.ArgumentParser(
        description="Frida libc socket 层收发追踪（通道归因与帧格式观察）",
        formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__,
    )
    tgt = ap.add_mutually_exclusive_group(required=True)
    tgt.add_argument("--pid", type=int, help="目标进程 PID（直接 attach）")
    tgt.add_argument("--package", help="App 包名（配合 --proc-name 选子进程或 --mode spawn）")
    ap.add_argument("--proc-name", default=None, help="附加到指定进程名（如 com.example.app:push），不填默认挂 --package 主进程")
    ap.add_argument("--mode", choices=["attach", "spawn"], default="attach", help="attach 已运行进程（默认）或 spawn 冷启动")
    ap.add_argument("--duration", type=float, default=30.0, help="持续秒数（默认 30）")
    ap.add_argument("--ports", default="80,443,8080,8443", help="只关注的目标端口（逗号分隔，传空字符串 '' 表示全部端口）")
    ap.add_argument("--frida-addr", default=os.environ.get("FRIDA_ADDR", "127.0.0.1:27042"), help="Frida 远程地址")
    ap.add_argument("--out", default=None, help="JSONL 输出文件路径（不传则只打印到终端）")
    ap.add_argument("--max-hex-preview", type=int, default=80, help="终端 hex 预览字符数（默认 80；文件里保留完整 256B hex）")
    ap.add_argument("--force-reconnect-after", type=float, default=-1.0,
                    help="危险/可选：N 秒后强制 shutdown 命中端口的 socket 触发重连（默认 -1 关闭）")
    args = ap.parse_args()

    try:
        import frida  # type: ignore
    except ImportError:
        raise SystemExit("[!] 缺少 frida: python -m pip install frida")

    ports = [int(p.strip()) for p in args.ports.split(",") if p.strip()] if args.ports else []
    src = (JS_TEMPLATE
           .replace("__PORTS__", json.dumps(ports))
           .replace("__FORCE_RECONN__", str(float(args.force_reconnect_after))))

    dev = frida.get_device_manager().add_remote_device(args.frida_addr)
    sessions = []
    f_out = open(args.out, "w", encoding="utf-8") if args.out else None
    counts = {"send_bytes": 0, "recv_bytes": 0, "msgs": 0}
    peers = {}

    def on_message(msg, data):
        if msg.get("type") == "send":
            p = msg.get("payload") or {}
            t = p.get("t")
            counts["msgs"] += 1
            if f_out:
                f_out.write(json.dumps(p, ensure_ascii=False) + "\n")
                f_out.flush()
            if t == "io":
                if p.get("dir") == "send":
                    counts["send_bytes"] += p.get("len", 0)
                else:
                    counts["recv_bytes"] += p.get("len", 0)
                key = "%s:%s" % (p.get("ip"), p.get("port"))
                peers[key] = peers.get(key, 0) + p.get("len", 0)
                arrow = ">>> C2S" if p.get("dir") == "send" else "<<< S2C"
                hex_s = (p.get("hex") or "")[:args.max_hex_preview]
                print("[%s] %s %-5s:%-5d %-6dB %s" % (p.get("fn"), arrow, p.get("ip"), p.get("port"), p.get("len"), hex_s), flush=True)
            elif t == "connect":
                print("[connect] fd=%d -> %s:%s" % (p.get("fd"), p.get("ip"), p.get("port")), flush=True)
            elif t == "shutdown":
                print("[!] 已强制 shutdown fd=%d %s:%s 触发重连" % (p.get("fd"), p.get("ip"), p.get("port")), flush=True)
        elif msg.get("type") == "error":
            print("[script-error] %s" % msg.get("description"), flush=True)

    try:
        if args.pid:
            s = dev.attach(args.pid)
            sc = s.create_script(src)
            sc.on("message", on_message)
            sc.load()
            sessions.append((s, sc))
            print("[+] 已附加 pid=%d，追踪 %d 秒..." % (args.pid, args.duration), flush=True)
        else:
            targets = []
            if args.mode == "spawn":
                pid = dev.spawn([args.package])
                targets = [(pid, args.package)]
            else:
                want_name = args.proc_name or args.package
                for p in dev.enumerate_processes():
                    if p.name == want_name:
                        targets.append((p.pid, p.name))
                if not targets:
                    raise SystemExit("[!] 未找到进程 %s，请确认 App 已启动（或用 --mode spawn）。" % want_name)
            for pid, name in targets:
                s = dev.attach(pid)
                sc = s.create_script(src)
                sc.on("message", on_message)
                sc.load()
                sessions.append((s, sc))
                if args.mode == "spawn":
                    dev.resume(pid)
                print("[+] 已附加 %s (pid=%d)，追踪 %d 秒..." % (name, pid, args.duration), flush=True)

        time.sleep(max(0.0, args.duration))
    except KeyboardInterrupt:
        print("\n[*] Ctrl+C 停止...")
    finally:
        for s, sc in sessions:
            try:
                sc.unload()
            except Exception:
                pass
            try:
                s.detach()
            except Exception:
                pass
        if f_out:
            f_out.close()

    print("\n=== Socket 追踪汇总 ===")
    print("事件数 %d | App 发出 %d 字节 | App 收到 %d 字节" % (counts["msgs"], counts["send_bytes"], counts["recv_bytes"]))
    print("按对端流量排行（前 20）：")
    for k, v in sorted(peers.items(), key=lambda x: -x[1])[:20]:
        print("  %-24s %d B" % (k, v))
    if f_out:
        print("完整 JSONL 已保存: %s" % os.path.abspath(args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
