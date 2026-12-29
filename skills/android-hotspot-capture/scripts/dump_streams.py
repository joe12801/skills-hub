#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从 pcapng（可选 keylog）导出可读的 HTTP/1.1 与 HTTP/2 请求/响应内容。

相比只打印 headers 的做法，这里用 `tshark -T json` + 递归字段查找，处理了几个常见坑：
- `http.file_data` / `data.data` 在 JSON 里是冒号分隔的 hex 字符串（如 `7b:22:61:22`），自动转字节；
- 自动尝试 gzip / deflate 解压再按 UTF-8 输出；
- 同时支持 HTTP/1.1（http.*）和 HTTP/2（http2.headers.* / data.data）；
- 若解密后 HTTP 条数为 0 但包里有大量 TLS 记录，自动给出排查提示。

用法：
  python dump_streams.py capture.pcapng --keylog capture.keylog.txt
  python dump_streams.py capture.pcapng --keylog keylog.txt --tcp-stream 246 --out stream246.txt
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zlib


def find_tshark(custom=None):
    if custom and os.path.isfile(custom):
        return custom
    found = shutil.which("tshark")
    if found:
        return found
    for p in (r"C:\Program Files\Wireshark\tshark.exe",):
        if os.path.isfile(p):
            return p
    raise SystemExit("[!] 找不到 tshark，请用 --tshark 指定路径")


def walk(d, key, max_depth=6):
    if max_depth < 0:
        return None
    if isinstance(d, dict):
        if key in d:
            return d[key]
        for v in d.values():
            if isinstance(v, (dict, list)):
                r = walk(v, key, max_depth - 1)
                if r is not None:
                    return r
    elif isinstance(d, list):
        for item in d:
            r = walk(item, key, max_depth - 1)
            if r is not None:
                return r
    return None


def as_str(v):
    if v is None:
        return ""
    if isinstance(v, list):
        return ", ".join(as_str(x) for x in v)
    if isinstance(v, dict):
        return str(v.get("#", v.get("show", "")))
    return str(v)


def hex_to_bytes(v):
    if v is None:
        return b""
    if isinstance(v, list):
        v = v[0] if v else ""
    if isinstance(v, dict):
        v = v.get("#", v.get("show", ""))
    s = str(v).strip()
    h = s.replace(":", "").replace(" ", "").replace("\n", "").replace("\r", "")
    if h and len(h) % 2 == 0 and all(c in "0123456789abcdefABCDEF" for c in h):
        try:
            return bytes.fromhex(h)
        except Exception:
            pass
    return s.encode("utf-8", errors="replace")


def decode_body(raw_bytes, max_body):
    if not raw_bytes:
        return "", 0
    b = raw_bytes
    note = ""
    # gzip magic 1f 8b 或 deflate 头特征时尝试解压
    if len(b) >= 2 and b[:2] == b"\x1f\x8b":
        try:
            b = gzip.decompress(b)
            note = " [gunzip]"
        except Exception:
            pass
    else:
        try:
            b = zlib.decompress(b)
            note = " [inflate]"
        except Exception:
            pass
    truncated = len(b) > max_body
    out = b[:max_body].decode("utf-8", errors="replace")
    if truncated:
        out += "\n... [body 截断，仅显示前 %d 字符，共 %d 字节]" % (max_body, len(b))
    return out, note


def parse_headers_lines(v):
    s = as_str(v)
    # tshark http.request.line 可能是多行文本或含 \r\n 列表
    parts = s.replace("\\r\\n", "\n").splitlines()
    lines = [p.strip() for p in parts if p.strip()]
    return lines[:40]


def main():
    ap = argparse.ArgumentParser(description="导出 pcapng 解密后的 HTTP/1.1 与 HTTP/2 明文内容")
    ap.add_argument("pcap", help="pcap / pcapng 文件路径")
    ap.add_argument("--keylog", default=None, help="NSS keylog 文件（含 CLIENT_RANDOM 行）")
    ap.add_argument("--tshark", default=None, help="tshark 路径")
    ap.add_argument("--tcp-stream", default=None, help="只导出指定 tcp.stream 编号")
    ap.add_argument("--filter", default=None, help="自定义 tshark 显示过滤器（默认抓 HTTP/1.1 和 HTTP/2 关键帧）")
    ap.add_argument("--out", default=None, help="输出文本路径（默认 <pcap>.http_dump.txt）")
    ap.add_argument("--max-body", type=int, default=20000, help="每条 body 最大输出字符数（默认 20000）")
    args = ap.parse_args()

    tshark = find_tshark(args.tshark)
    pcap_path = Path(args.pcap)
    out_path = Path(args.out or str(pcap_path.with_suffix("")) + ".http_dump.txt")

    cmd = [tshark, "-r", str(pcap_path), "-T", "json"]
    if args.keylog:
        cmd += ["-o", "tls.keylog_file:" + os.path.abspath(args.keylog)]
    if args.tcp_stream is not None:
        disp = "tcp.stream==%s" % args.tcp_stream
        if args.filter:
            disp = "(%s) && (%s)" % (disp, args.filter)
    else:
        disp = args.filter or "(http.request || http.response || http2.headers.method || http2.headers.status || (http2.type == 0))"
    cmd += ["-Y", disp]

    r = subprocess.run(cmd, capture_output=True, timeout=300)
    raw_out = r.stdout.decode("utf-8", errors="replace")
    try:
        pkts = json.loads(raw_out) if raw_out.strip() else []
    except json.JSONDecodeError as e:
        print("[!] 解析 tshark JSON 失败: %s（stderr 尾部：%s）" % (e, r.stderr.decode("utf-8", errors="replace")[-300:]), file=sys.stderr)
        return 1

    # 若没指定 --tcp-stream，过滤掉只有 data 而完全没带 http 上下文的非 HTTP 噪音（由 filter 已限制，基本已干净）
    lines = []
    stats = {"http1_req": 0, "http1_resp": 0, "h2_hdr": 0, "h2_data": 0}

    for p in pkts:
        L = (p.get("_source") or {}).get("layers") or {}
        num = as_str(L.get("frame.number") or L.get("frame", {}).get("frame.number"))
        tcp_stream = as_str(L.get("tcp", {}).get("tcp.stream")) if isinstance(L.get("tcp"), dict) else as_str(walk(L, "tcp.stream", 3))

        http_layer = L.get("http")
        if isinstance(http_layer, list):
            # 同一帧多个 HTTP 消息时 tshark 会把 http 放成列表
            pass

        method = as_str(walk(http_layer if http_layer is not None else L, "http.request.method"))
        code = as_str(walk(http_layer if http_layer is not None else L, "http.response.code"))
        h2_method = as_str(walk(L, "http2.headers.method"))
        h2_status = as_str(walk(L, "http2.headers.status"))

        if method:
            stats["http1_req"] += 1
            uri = as_str(walk(http_layer or L, "http.request.uri"))
            host = as_str(walk(http_layer or L, "http.host"))
            lines.append("\n" + "=" * 90)
            lines.append("[#%s tcp.stream=%s] >>> %s http://%s%s" % (num, tcp_stream, method, host, uri))
            for hl in parse_headers_lines(walk(http_layer or L, "http.request.line")):
                lines.append("  " + hl)
            body_bytes = hex_to_bytes(walk(http_layer or L, "http.file_data"))
            txt, note = decode_body(body_bytes, args.max_body)
            if txt:
                lines.append("  -- body (%dB%s) --" % (len(body_bytes), note))
                lines.append("  " + txt.replace("\n", "\n  "))
        elif code:
            stats["http1_resp"] += 1
            lines.append("\n  [#%s tcp.stream=%s] <<< HTTP %s" % (num, tcp_stream, code))
            for hl in parse_headers_lines(walk(http_layer or L, "http.response.line")):
                lines.append("    " + hl)
            body_bytes = hex_to_bytes(walk(http_layer or L, "http.file_data"))
            txt, note = decode_body(body_bytes, args.max_body)
            if txt:
                lines.append("  -- resp body (%dB%s) --" % (len(body_bytes), note))
                lines.append("  " + txt.replace("\n", "\n  "))
        elif h2_method or h2_status:
            stats["h2_hdr"] += 1
            sid = as_str(walk(L, "http2.streamid"))
            authority = as_str(walk(L, "http2.headers.authority"))
            path = as_str(walk(L, "http2.headers.path"))
            if h2_method:
                lines.append("\n[#%s h2.stream=%s] >>> %s https://%s%s" % (num, sid, h2_method, authority, path))
            else:
                lines.append("  [#%s h2.stream=%s] <<< HTTP/2 %s" % (num, sid, h2_status))
        else:
            # http2 DATA 帧（仅当指定了 --tcp-stream 或 filter 时输出内容，避免全量导出时刷屏）
            data_bytes = hex_to_bytes(walk(L, "data.data"))
            if data_bytes and args.tcp_stream is not None:
                stats["h2_data"] += 1
                txt, note = decode_body(data_bytes, min(args.max_body, 4000))
                lines.append("  [#%s h2stream=%s] [DATA %dB%s] %s" % (num, tcp_stream, len(data_bytes), note, txt[:500]))

    header = [
        "文件: %s" % pcap_path,
        "keylog: %s" % (args.keylog or "未使用"),
        "显示过滤器: %s" % disp,
        "统计: HTTP/1.1 请求 %d / 响应 %d；HTTP/2 请求/状态头事件 %d；HTTP/2 DATA 输出 %d" %
        (stats["http1_req"], stats["http1_resp"], stats["h2_hdr"], stats["h2_data"]),
        "",
    ]
    out_path.write_text("\n".join(header + lines) + "\n", encoding="utf-8")
    print("\n".join(header))
    print("[OK] 已写出到: %s" % out_path)
    if stats["http1_req"] + stats["http1_resp"] + stats["h2_hdr"] == 0:
        print("[!] 未解出 HTTP 消息。请检查：1) keylog 是否非空且与本次会话匹配（多次抓包 keylog 可合并到一个文件再 -o 传入）；")
        print("    2) 是不是 QUIC（UDP 443）或纯自定义 TCP 二进制协议（非 HTTP）；3) 是否业务在 TLS 内又做了自定义加密。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
