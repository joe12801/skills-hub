#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Windows 移动热点 + 抓包 + TLS keylog 一体化工具（实测验证版）。

核心经验：
1) Win10/11 的「移动热点」走的是 Microsoft Wi-Fi Direct Virtual Adapter（ICS，默认 IP 192.168.137.1），
   即使 `netsh wlan show drivers` 显示「支持的承载网络: 否」、netsh hostednetwork 不可用，系统移动热点照样能开！
   反过来，有的 USB 无线网卡（如 8188GU 配通用驱动）连热点客户端都正常但自己发不了热点。
2) 抓包必须抓「热点虚拟网卡」（192.168.137.1 所在那张），抓物理以太网或客户端 WLAN 抓不到手机流量。
3) Windows 的 InterfaceIndex（如 73）与 tshark -D 的序号（如 5）【完全不是一回事】！
   本脚本按网卡 InterfaceGuid 匹配 `\\Device\\NPF_{GUID}`，既不认错卡，也不受中文「本地连接* 13」编码问题影响。
4) 抓包时用 BPF `host <手机IP>` 过滤，文件体积小几十倍，且不会把电脑自身后台流量混进来。
5) Wireshark winget 安装报 1603 多半是 VC++ 运行库版本不足（14.40 < 14.52），装 vs/18 的 vc_redist 即可解决。

子命令：
  doctor      环境体检（tshark/npcap/wireshark/adb/winget/pktmon/无线承载能力/热点虚拟网卡状态，只读）
  find-iface  定位当前热点虚拟网卡对应的 tshark 接口（输出 \\Device\\NPF_{GUID} 和序号）
  setup-tools 用 winget 安装 Wireshark（失败自动装 vs/18 VC++ 运行库并重试；可选 --with-npcap）
  record      抓包（可并行启动 tls_keylog.py 同步导出 keylog），结束自动生成域名/SNI/HTTP 摘要
  analyze     对已有 pcapng + 可选 keylog 重新生成解密统计、SNI/Host 排行与 HTTP 请求清单
"""
from __future__ import annotations

import argparse
from collections import Counter
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.request

HERE = Path(__file__).resolve().parent


def decode_mixed(raw):
    for enc in ("utf-8", "mbcs", "gbk"):
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode("utf-8", errors="replace")


def find_tool(name, extra_paths=None):
    found = shutil.which(name)
    if found:
        return found
    for p in (extra_paths or []):
        if os.path.isfile(p):
            return p
    return None


def find_tshark(custom=None):
    if custom and os.path.isfile(custom):
        return custom
    return find_tool("tshark", [r"C:\Program Files\Wireshark\tshark.exe"])


def find_adb(custom=None):
    if custom and os.path.isfile(custom):
        return custom
    paths = [r"C:\platform-tools\adb.exe", r"C:\adb\adb.exe"]
    lad = os.environ.get("LOCALAPPDATA")
    if lad:
        paths.append(os.path.join(lad, "Android", "Sdk", "platform-tools", "adb.exe"))
    return find_tool("adb", paths)


def ps_json(script, timeout=30):
    full = (
        "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;"
        "$OutputEncoding=[System.Text.Encoding]::UTF8;"
        "$ErrorActionPreference='SilentlyContinue';"
        + script
    )
    r = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", full],
        capture_output=True, timeout=timeout,
    )
    txt = r.stdout.decode("utf-8", errors="replace").strip()
    if not txt:
        return None
    # 截取首个 JSON 括号到末尾括号，兼容偶发的 PowerShell 进度条/提示文本
    starts = [i for i in (txt.find("["), txt.find("{")) if i >= 0]
    if not starts:
        return None
    s = min(starts)
    e = max(txt.rfind("]"), txt.rfind("}"))
    if e < s:
        return None
    try:
        return json.loads(txt[s:e + 1])
    except Exception:
        return None


def get_adapters():
    script = (
        "$ips = @(Get-NetIPAddress -AddressFamily IPv4);"
        "$ads = @(Get-NetAdapter);"
        "$res = @();"
        "foreach ($ip in $ips) {"
        "  if ($ip.IPAddress -eq '127.0.0.1') { continue };"
        "  $ad = $ads | Where-Object { $_.InterfaceIndex -eq $ip.InterfaceIndex } | Select-Object -First 1;"
        "  if ($ad -ne $null) {"
        "    $res += [PSCustomObject]@{ Name=$ad.Name; InterfaceIndex=$ip.InterfaceIndex; IPAddress=$ip.IPAddress;"
        "      InterfaceDescription=$ad.InterfaceDescription; InterfaceGuid=$ad.InterfaceGuid; Status=$ad.Status }"
        "  }"
        "};"
        "ConvertTo-Json -InputObject @($res) -Compress"
    )
    obj = ps_json(script)
    if obj is None:
        return []
    if isinstance(obj, dict):
        return [obj]
    return obj


def norm_guid(g):
    if not g:
        return ""
    s = str(g).strip().upper()
    if not s.startswith("{"):
        s = "{" + s
    if not s.endswith("}"):
        s = s + "}"
    return s


def tshark_interfaces(tshark):
    r = subprocess.run([tshark, "-D"], capture_output=True, timeout=30)
    out = decode_mixed(r.stdout)
    items = []
    for line in out.splitlines():
        m = re.match(r"^\s*(\d+)\.\s+(\S+)(?:\s+\((.*)\))?\s*$", line)
        if m:
            idx = int(m.group(1))
            dev = m.group(2)
            label = m.group(3) or ""
            gm = re.search(r"\{[0-9A-Fa-f-]+\}", dev)
            items.append({
                "index": idx,
                "device": dev,
                "label": label,
                "guid": norm_guid(gm.group(0)) if gm else "",
            })
    return items


def pick_hotspot_adapter(gateway_ip=None):
    adapters = get_adapters()
    chosen = None
    if gateway_ip:
        for a in adapters:
            if a.get("IPAddress") == gateway_ip:
                chosen = a
                break
    if chosen is None:
        for a in adapters:
            if a.get("IPAddress") == "192.168.137.1":
                chosen = a
                break
    if chosen is None:
        for a in adapters:
            desc = (a.get("InterfaceDescription") or "")
            ip = (a.get("IPAddress") or "")
            if ("Wi-Fi Direct" in desc or "Hosted Network" in desc or "Wi-Fi Direct" in (a.get("Name") or "")) and a.get("Status") == "Up":
                chosen = a
                break
            if ip.startswith("192.168.137.") and not ip.endswith(".1"):
                continue
    return chosen, adapters


def resolve_tshark_iface(tshark, gateway_ip=None, manual_iface=None):
    tifs = tshark_interfaces(tshark)
    if manual_iface:
        m_str = str(manual_iface).strip()
        for t in tifs:
            if t["device"].lower() == m_str.lower() or str(t["index"]) == m_str or t["label"] == m_str:
                return {
                    "tshark_iface": t["device"],
                    "tshark_index": t["index"],
                    "label": t["label"],
                    "match": "manual_iface",
                }, tifs
        return {"tshark_iface": m_str, "tshark_index": None, "label": m_str, "match": "manual_raw"}, tifs

    ad, _ = pick_hotspot_adapter(gateway_ip)
    if not ad:
        return None, tifs
    ag = norm_guid(ad.get("InterfaceGuid"))
    for t in tifs:
        if ag and t["guid"] == ag:
            return {
                "tshark_iface": t["device"],
                "tshark_index": t["index"],
                "label": t["label"],
                "windows_alias": ad.get("Name"),
                "ipv4": ad.get("IPAddress"),
                "description": ad.get("InterfaceDescription"),
                "windows_interface_index": ad.get("InterfaceIndex"),
                "match": "InterfaceGuid",
            }, tifs
    return None, tifs


def cmd_doctor(args):
    tshark = find_tshark(args.tshark)
    adb_path = find_adb(args.adb)
    winget = find_tool("winget")
    pktmon = find_tool("pktmon", [r"C:\Windows\System32\pktmon.exe"])
    dumpcap = find_tool("dumpcap", [r"C:\Program Files\Wireshark\dumpcap.exe"])

    print("=== 1. 工具可用性 ===")
    print("tshark  :", tshark or "未找到（可跑 setup-tools 自动安装，或临时用 pktmon）")
    print("dumpcap :", dumpcap or "未找到")
    print("adb     :", adb_path or "未找到（请装 platform-tools）")
    print("winget  :", winget or "未找到")
    print("pktmon  :", pktmon or "未找到")

    npcap_dir = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "Npcap"
    print("npcap   :", "目录存在" if npcap_dir.is_dir() else "未检测到 System32\\Npcap（Wireshark 抓本机网卡通常需要 Npcap）")

    print("\n=== 2. 无线网卡承载能力 (netsh wlan show drivers) ===")
    r = subprocess.run(["netsh", "wlan", "show", "drivers"], capture_output=True)
    out = decode_mixed(r.stdout)
    for line in out.splitlines():
        if any(k in line for k in ("接口名称", "Interface name", "驱动程序", "Driver", "支持的承载网络", "Hosted network", "支持的无线电类型", "Radio types")):
            print(" ", line.strip())
    print("  [提示] 即使「支持的承载网络: 否」，Win10/11 系统「移动热点」走 Wi-Fi Direct 虚拟适配器仍可能开启成功，以实测为准。")

    print("\n=== 3. 当前 IPv4 网卡与热点虚拟网卡 ===")
    adapters = get_adapters()
    for a in adapters:
        mark = "  <== 当前疑似热点网关(ICS)" if a.get("IPAddress") == "192.168.137.1" else ""
        print("  %-14s idx=%-4s ip=%-16s desc=%s%s" % (
            str(a.get("Name"))[:14], a.get("InterfaceIndex"), a.get("IPAddress"), a.get("InterfaceDescription"), mark))

    print("\n=== 4. tshark 接口列表 (-D) ===")
    if tshark:
        for t in tshark_interfaces(tshark):
            print("  %2d. %s (%s)" % (t["index"], t["device"], t["label"]))
        info, _ = resolve_tshark_iface(tshark, args.gateway_ip)
        if info:
            print("\n[OK] 当前可直接用于热点抓包的接口：%s（tshark 序号 %s，对应 Windows 别名 %s，IP %s）" %
                  (info["tshark_iface"], info["tshark_index"], info.get("windows_alias"), info.get("ipv4")))
        else:
            print("\n[i] 当前未匹配到 %s 热点接口：热点可能未开启，或 IP 段不是 192.168.137.1（可用 --gateway-ip 指定）。" % (args.gateway_ip or "192.168.137.1"))
    return 0


def cmd_find_iface(args):
    tshark = find_tshark(args.tshark)
    if not tshark:
        print("[!] 找不到 tshark，请先 setup-tools 或用 --tshark 指定路径", file=sys.stderr)
        return 1
    info, _ = resolve_tshark_iface(tshark, args.gateway_ip, args.iface)
    if not info:
        ad, adapters = pick_hotspot_adapter(args.gateway_ip)
        print("[!] 未找到热点虚拟网卡（目标 IP=%s）。" % (args.gateway_ip or "192.168.137.1"), file=sys.stderr)
        print("    当前活动 IPv4 网卡：", file=sys.stderr)
        for a in adapters:
            print("      %s | %s | %s" % (a.get("Name"), a.get("IPAddress"), a.get("InterfaceDescription")), file=sys.stderr)
        print("    请先开启 Windows 设置 -> 网络和 Internet -> 移动热点，并让手机连上该热点。", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(info, ensure_ascii=False))
    else:
        print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


def run_winget_install(winget, pkg_id):
    cmd = [
        winget, "install", "--id", pkg_id, "-e", "--source", "winget",
        "--accept-source-agreements", "--accept-package-agreements", "--disable-interactivity",
    ]
    print("[*] 执行：%s" % " ".join(cmd), flush=True)
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
    print(r.stdout[-1500:])
    if r.returncode != 0:
        print(r.stderr[-1000:])
    return r.returncode


def install_vc_redist(proxy=None):
    url = "https://aka.ms/vs/18/release/vc_redist.x64.exe"
    dst = os.path.join(tempfile.gettempdir(), "vc_redist.x64.exe")
    print("[*] 下载 VC++ 14.52+ 运行库（vs/18 通道，vs/17 的 14.44 不够）: %s" % url, flush=True)
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({"http": proxy, "https": proxy})
    ) if proxy else urllib.request.build_opener()
    with opener.open(url, timeout=120) as resp, open(dst, "wb") as f:
        shutil.copyfileobj(resp, f, length=1024 * 256)
    print("[*] 静默安装 VC++ Redist（若权限不足请用管理员终端运行）：%s /install /quiet /norestart" % dst, flush=True)
    r = subprocess.run([dst, "/install", "/quiet", "/norestart"], timeout=600)
    # 0 = 成功，3010 = 成功但建议重启，1638 = 已安装更高版本
    if r.returncode in (0, 3010, 1638):
        print("[OK] VC++ 运行库安装返回码 %d" % r.returncode, flush=True)
        return True
    print("[!] VC++ 运行库安装返回码 %d（1603/1625/5 常见为缺少管理员权限或系统服务限制）" % r.returncode, flush=True)
    return False


def cmd_setup_tools(args):
    winget = find_tool("winget")
    if not winget:
        print("[!] 未找到 winget（App Installer）。备选：手动下载安装 Wireshark，或使用系统自带 pktmon 抓包（见 SKILL.md）。")
        return 1

    if args.with_npcap and not (Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "Npcap").is_dir():
        rc = run_winget_install(winget, "Insecure.Npcap")
        print("[i] Npcap 安装返回码 %d（Npcap 驱动安装有时会弹窗确认，请留意桌面弹窗；Wireshark 自带 Npcap 也可后续补装）" % rc, flush=True)

    if find_tshark(args.tshark) and not args.force:
        print("[OK] 检测到 tshark 已存在：%s（如需重装加 --force）" % find_tshark(args.tshark))
    else:
        rc = run_winget_install(winget, "WiresharkFoundation.Wireshark")
        if rc != 0:
            print("[!] Wireshark winget 首次安装失败（rc=%d）。若遇 1603 多为 VC++ 运行库 14.40 < 14.52 要求，尝试自动安装 vc_redist..." % rc, flush=True)
            if install_vc_redist(proxy=args.proxy):
                rc = run_winget_install(winget, "WiresharkFoundation.Wireshark")
        if rc != 0:
            print("[!] Wireshark 仍安装失败。请检查：1) 是否以管理员身份运行终端；2) 公司设备策略限制 MSI；")
            print("    也可以先用 Windows 自带 pktmon 抓 ETL 再转 pcapng（见 references/troubleshooting.md）。")
            return rc or 1

    tshark = find_tshark(args.tshark)
    if tshark:
        r = subprocess.run([tshark, "--version"], capture_output=True, text=True, timeout=20)
        print("[OK] tshark 就绪：%s" % r.stdout.splitlines()[0] if r.stdout else tshark)
        return 0
    print("[!] 安装后仍未找到 tshark，默认路径 C:\\Program Files\\Wireshark\\tshark.exe，请用 --tshark 指定")
    return 1


def query_phone_ipv4(adb_path, serial):
    r = subprocess.run([adb_path, "-s", serial, "shell", "ip", "-4", "-o", "addr", "show", "wlan0"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15)
    ips = []
    for m in re.finditer(r"\binet\s+(\d+\.\d+\.\d+\.\d+)", r.stdout):
        ip = m.group(1)
        if not ip.startswith("127.") and not ip.startswith("169.254."):
            ips.append(ip)
    return ips


def stop_process_gracefully(proc, timeout=6.0):
    if proc is None or proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            try:
                import ctypes
                # 子进程用 CREATE_NEW_PROCESS_GROUP 启动，可独立收 Ctrl+C 事件
                ctypes.windll.kernel32.GenerateConsoleCtrlEvent(0, proc.pid)
            except Exception:
                pass
        else:
            proc.send_signal(signal.SIGINT)
        proc.wait(timeout=timeout)
    except Exception:
        pass
    if proc.poll() is None:
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except Exception:
            pass


def analyze_pcap(tshark, pcap, keylog=None):
    pcap_path = Path(pcap)
    stem = pcap_path.with_suffix("")
    keylog_opt = []
    kl_usable = bool(keylog and os.path.isfile(keylog) and os.path.getsize(keylog) > 0)
    if kl_usable:
        keylog_opt = ["-o", "tls.keylog_file:" + os.path.abspath(keylog)]

    # 1) 协议分层统计
    phs_path = str(stem) + ".phs.txt"
    try:
        r = subprocess.run([tshark, "-r", str(pcap_path)] + keylog_opt + ["-q", "-z", "io,phs"],
                           capture_output=True, timeout=180)
        phs_txt = decode_mixed(r.stdout)
        Path(phs_path).write_text(phs_txt, encoding="utf-8")
    except Exception as e:
        phs_txt = "io,phs failed: %s" % e
        Path(phs_path).write_text(phs_txt, encoding="utf-8")

    # 2) SNI / Host 域名聚合（无需解密即可看域名；解密后还能看到 http host）
    sni_counts = Counter()
    try:
        r = subprocess.run(
            [tshark, "-r", str(pcap_path)] + keylog_opt +
            ["-Y", "tls.handshake.extensions_server_name || http.host || http2.headers.authority",
             "-T", "fields", "-e", "tls.handshake.extensions_server_name", "-e", "http.host", "-e", "http2.headers.authority"],
            capture_output=True, timeout=180,
        )
        for line in decode_mixed(r.stdout).splitlines():
            for col in line.split("\t"):
                for v in col.split(","):
                    d = v.strip().lower().rstrip(".")
                    if d and re.match(r"^[a-z0-9*._-]+$", d):
                        sni_counts[d] += 1
    except Exception:
        pass

    sni_path = str(stem) + ".domains.txt"
    sni_lines = ["# SNI / HTTP Host / HTTP2 authority 出现频次排行（含未解密的 TLS 握手中的 SNI）"]
    for dom, cnt in sni_counts.most_common(120):
        sni_lines.append("%6d  %s" % (cnt, dom))
    Path(sni_path).write_text("\n".join(sni_lines) + "\n", encoding="utf-8")

    # 3) 解密后的 HTTP/1.1 与 HTTP/2 请求/状态行
    http_path = str(stem) + ".http_summary.txt"
    h1_lines, h2_lines = [], []
    try:
        r1 = subprocess.run(
            [tshark, "-r", str(pcap_path)] + keylog_opt +
            ["-Y", "http.request || http.response", "-T", "fields",
             "-e", "frame.number", "-e", "tcp.stream",
             "-e", "http.request.method", "-e", "http.host", "-e", "http.request.uri", "-e", "http.response.code"],
            capture_output=True, timeout=180,
        )
        for line in decode_mixed(r1.stdout).splitlines():
            c = (line.split("\t") + [""] * 6)[:6]
            if c[2]:
                h1_lines.append("[#%s stream=%s] >>> %s http://%s%s" % (c[0], c[1], c[2], c[3], c[4]))
            elif c[5]:
                h1_lines.append("[#%s stream=%s] <<< HTTP status %s" % (c[0], c[1], c[5]))
    except Exception as e:
        h1_lines.append("http1 query error: %s" % e)

    try:
        r2 = subprocess.run(
            [tshark, "-r", str(pcap_path)] + keylog_opt +
            ["-Y", "http2.headers.method || http2.headers.status", "-T", "fields",
             "-e", "frame.number", "-e", "http2.streamid",
             "-e", "http2.headers.method", "-e", "http2.headers.authority", "-e", "http2.headers.path", "-e", "http2.headers.status"],
            capture_output=True, timeout=180,
        )
        for line in decode_mixed(r2.stdout).splitlines():
            c = (line.split("\t") + [""] * 6)[:6]
            if c[2]:
                h2_lines.append("[#%s h2stream=%s] >>> %s https://%s%s" % (c[0], c[1], c[2], c[3], c[4]))
            elif c[5]:
                h2_lines.append("[#%s h2stream=%s] <<< HTTP/2 status %s" % (c[0], c[1], c[5]))
    except Exception as e:
        h2_lines.append("http2 query error: %s" % e)

    out_lines = [
        "pcap: %s (%.2f MB)" % (pcap_path, (pcap_path.stat().st_size / 1048576.0) if pcap_path.exists() else 0),
        "keylog: %s (usable=%s)" % (keylog or "未提供", kl_usable),
        "HTTP/1.1 消息条数: %d | HTTP/2 帧事件条数: %d" % (len(h1_lines), len(h2_lines)),
        "",
        "=== HTTP/1.1 ===",
    ] + (h1_lines[:2000] or ["(无解密出的 HTTP/1.1)"]) + [
        "",
        "=== HTTP/2（按帧列出请求头与状态）===",
    ] + (h2_lines[:2000] or ["(无解密出的 HTTP/2 请求头)"])
    Path(http_path).write_text("\n".join(out_lines) + "\n", encoding="utf-8")

    print("\n=== 抓包分析摘要 ===")
    print("输出文件：")
    print("  pcapng      : %s" % pcap_path)
    if keylog:
        print("  keylog      : %s (%s)" % (keylog, "可用" if kl_usable else "为空/未生成"))
    print("  协议统计    : %s" % phs_path)
    print("  域名/SNI 榜 : %s（共 %d 个不同域名，前 25 如下）" % (sni_path, len(sni_counts)))
    for dom, cnt in sni_counts.most_common(25):
        print("    %6d  %s" % (cnt, dom))
    print("  HTTP 摘要   : %s" % http_path)
    print("  统计：HTTP/1.1 事件 %d 条，HTTP/2 请求头/状态事件 %d 条" % (len(h1_lines), len(h2_lines)))
    if kl_usable and len(h1_lines) + len(h2_lines) == 0 and sni_counts:
        print("\n[!] 提示：有 SNI/流量但解密出 0 条 HTTP，常见原因：")
        print("    1) hook 前 TLS 长连接已建立，没拿到 keylog（触发重连或用 --keylog-mode spawn 冷启动重抓）；")
        print("    2) App 网络跑在别的子进程或用了自带 so 且模块名未匹配（加 --module 指定 so 名关键字）；")
        print("    3) 协议是 QUIC（UDP 443，tshark 需额外配置且 libssl keylog 对 QUIC 支持不同）或自定义二进制协议（如私有 TCP）；")
        print("    4) TLS 内层还有一层自有加密（如私有 pack/加密协议），即使解开 TLS 也看不到明文 HTTP，需 hook 加解密函数。")
    return 0


def cmd_record(args):
    tshark = find_tshark(args.tshark)
    if not tshark:
        print("[!] 找不到 tshark，先执行 setup-tools 安装，或用 --tshark 指定。", file=sys.stderr)
        return 1

    info, _ = resolve_tshark_iface(tshark, args.gateway_ip, args.iface)
    if not info:
        print("[!] 未能定位热点虚拟网卡（默认找 IP 192.168.137.1）。请先开启移动热点并确认手机已连接，或手动传 --iface <序号或\\Device\\NPF_{GUID}>", file=sys.stderr)
        return 2

    iface_spec = info["tshark_iface"]
    print("[*] 抓包接口：%s (tshark 序号 %s，名称 %s，IP %s)" % (iface_spec, info.get("tshark_index"), info.get("label") or info.get("windows_alias"), info.get("ipv4")))

    # 收集手机 IP
    ips = set()
    for item in (args.phone_ip or []):
        for s in str(item).split(","):
            s = s.strip()
            if s:
                try:
                    ips.add(str(ipaddress.ip_address(s)))
                except ValueError:
                    print("[!] 忽略非法 IP: %s" % s, file=sys.stderr)
    if args.serial:
        adb_path = find_adb(args.adb)
        if adb_path:
            try:
                for ip in query_phone_ipv4(adb_path, args.serial):
                    ips.add(ip)
            except Exception as e:
                print("[!] 通过 adb 查询手机 wlan0 IP 失败：%s（将继续按网段过滤或提示）" % e, file=sys.stderr)

    bpf_parts = []
    if ips:
        host_expr = " or ".join("host %s" % ip for ip in sorted(ips))
        bpf_parts.append("(" + host_expr + ")")
    elif args.allow_all_traffic:
        pass
    else:
        # 用热点接口所在 /24 网段过滤，至少不混入电脑自己走外网的流量
        gw_ip = info.get("ipv4") or args.gateway_ip or "192.168.137.1"
        net = str(ipaddress.ip_network(gw_ip + "/24", strict=False))
        bpf_parts.append("net " + net)
        print("[!] 未指定手机 IP：默认用热点网段过滤 `%s`，建议加 --phone-ip 或 --serial 精确过滤到单台手机。" % net)

    if args.extra_bpf:
        bpf_parts.append("(" + args.extra_bpf + ")")
    bpf = " and ".join(bpf_parts) if bpf_parts else ""

    # 输出路径
    stamp = time.strftime("%Y%m%d_%H%M%S")
    tag = re.sub(r"[^A-Za-z0-9_.-]", "_", args.package or "hotspot")
    out_pcap = Path(args.out or os.path.join(args.work_dir, "%s_%s.pcapng" % (tag, stamp))).resolve()
    out_pcap.parent.mkdir(parents=True, exist_ok=True)
    keylog_path = Path(args.keylog_out or (str(out_pcap.with_suffix("")) + ".keylog.txt")).resolve()
    stop_file = Path(str(out_pcap.with_suffix("")) + ".stop.flag").resolve()
    tshark_log = str(out_pcap.with_suffix("")) + ".tshark.log"
    if stop_file.exists():
        stop_file.unlink()

    tshark_cmd = [tshark, "-n", "-i", iface_spec, "-w", str(out_pcap), "-s", "0"]
    if bpf:
        tshark_cmd += ["-f", bpf]
    if args.duration and args.duration > 0:
        tshark_cmd += ["-a", "duration:%g" % args.duration]

    print("[*] BPF 过滤：%s" % (bpf or "无（全部流量）"))
    print("[*] 输出 pcapng：%s" % out_pcap)
    print("[!] 安全提示：抓包与 keylog 含登录态/会话密钥，请勿提交进 git 仓库或发给他人。")

    creationflags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    log_fh = open(tshark_log, "wb")
    tshark_proc = None
    keylog_proc = None

    try:
        tshark_proc = subprocess.Popen(tshark_cmd, stdout=subprocess.DEVNULL, stderr=log_fh, creationflags=creationflags)
        print("[OK] tshark 已启动 pid=%d" % tshark_proc.pid, flush=True)

        if args.keylog:
            if not args.package:
                raise SystemExit("[!] --keylog 需要同时提供 --package <App包名>")
            kl_script = HERE / "tls_keylog.py"
            kl_cmd = [
                sys.executable, str(kl_script),
                "--package", args.package,
                "--out", str(keylog_path),
                "--duration", "0",
                "--stop-file", str(stop_file),
                "--mode", args.keylog_mode,
            ]
            if args.frida_addr:
                kl_cmd += ["--frida-addr", args.frida_addr]
            for m in (args.module or []):
                kl_cmd += ["--module", m]
            print("[*] 同时启动 TLS keylog 子进程（mode=%s）..." % args.keylog_mode, flush=True)
            keylog_proc = subprocess.Popen(kl_cmd)
            time.sleep(2.0 if args.keylog_mode != "spawn" else 0.5)

        print("\n>>> 现在开始抓包！请在手机上执行目标操作（进入页面、下拉刷新、触发接口）。", flush=True)
        if args.duration and args.duration > 0:
            print(">>> 计划时长 %.1f 秒；也可随时创建文件 %s 提前优雅结束。" % (args.duration, stop_file), flush=True)
        else:
            print(">>> 持续抓包直到 Ctrl+C 或创建文件 %s 停止。" % stop_file, flush=True)

        while True:
            if args.stop_file and os.path.exists(args.stop_file):
                stop_file.write_text("stop\n", encoding="utf-8")
                break
            if stop_file.exists():
                break
            rc = tshark_proc.poll()
            if rc is not None:
                print("[i] tshark 已自行结束（rc=%d）" % rc, flush=True)
                break
            if args.keylog and keylog_proc is not None and keylog_proc.poll() is not None:
                print("[!] keylog 子进程提前退出（rc=%s），抓包继续按原定时长进行或按 stop.flag 停止" % keylog_proc.returncode, flush=True)
                # 只提示一次，不重复刷：把 keylog_proc 置为非 None 哨兵或记录标记
                keylog_exited_reported = getattr(args, "_kl_reported", False)
                if not keylog_exited_reported:
                    args._kl_reported = True
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\n[*] 收到 Ctrl+C，开始优雅收尾...", flush=True)
    finally:
        # 通知 keylog 子进程先停（detach 保活 App）
        try:
            stop_file.write_text("stop\n", encoding="utf-8")
        except Exception:
            pass
        if keylog_proc is not None and keylog_proc.poll() is None:
            try:
                keylog_proc.wait(timeout=25)
            except Exception:
                pass
        stop_process_gracefully(tshark_proc)
        log_fh.close()

    if not out_pcap.exists() or out_pcap.stat().st_size == 0:
        print("[!] pcapng 文件为空或不存在，请查看 tshark 日志: %s" % tshark_log, file=sys.stderr)
        return 1

    if args.no_analyze:
        print("[OK] 抓包结束（跳过自动分析）：%s" % out_pcap)
        return 0
    return analyze_pcap(tshark, str(out_pcap), str(keylog_path) if (args.keylog and keylog_path.exists()) else None)


def cmd_analyze(args):
    tshark = find_tshark(args.tshark)
    if not tshark:
        print("[!] 找不到 tshark", file=sys.stderr)
        return 1
    if not os.path.isfile(args.pcap):
        print("[!] pcap 文件不存在: %s" % args.pcap, file=sys.stderr)
        return 1
    return analyze_pcap(tshark, args.pcap, args.keylog)


def build_parser():
    ap = argparse.ArgumentParser(
        description="Windows 移动热点抓包与 TLS keylog 一体化工具",
        formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__,
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("doctor", help="环境体检（只读）")
    sp.add_argument("--tshark", default=None)
    sp.add_argument("--adb", default=None)
    sp.add_argument("--gateway-ip", default=None, help="热点网关 IP，默认自动匹配 192.168.137.1")
    sp.set_defaults(fn=cmd_doctor)

    sp = sub.add_parser("find-iface", help="定位热点虚拟网卡对应的 tshark 接口")
    sp.add_argument("--tshark", default=None)
    sp.add_argument("--gateway-ip", default=None)
    sp.add_argument("--iface", default=None, help="手动指定 tshark 序号、设备名或接口别名")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(fn=cmd_find_iface)

    sp = sub.add_parser("setup-tools", help="安装 Wireshark（自动处理 1603 VC++ 依赖）")
    sp.add_argument("--tshark", default=None)
    sp.add_argument("--force", action="store_true")
    sp.add_argument("--with-npcap", action="store_true", help="同时安装 Npcap（Insecure.Npcap）")
    sp.add_argument("--proxy", default=None, help="下载 VC++ 安装包使用的代理地址")
    sp.set_defaults(fn=cmd_setup_tools)

    sp = sub.add_parser("record", help="抓包并可并行采集 TLS keylog，结束后自动出摘要")
    sp.add_argument("--out", default=None, help="输出 .pcapng 路径（默认 ./captures/<包名或hotspot>_<时间>.pcapng）")
    sp.add_argument("--work-dir", default="captures", help="默认输出目录（默认 captures）")
    sp.add_argument("--iface", default=None, help="手动指定 tshark 接口（序号、\\Device\\NPF_{GUID} 或别名），不传自动找热点虚拟网卡")
    sp.add_argument("--gateway-ip", default=None, help="热点网关 IP（默认自动匹配 192.168.137.1）")
    sp.add_argument("--phone-ip", action="append", default=None, help="手机在热点上的 IPv4（可多次或逗号分隔）")
    sp.add_argument("--serial", default=None, help="通过 adb -s <serial> 自动查手机 wlan0 IP 做过滤")
    sp.add_argument("--adb", default=None)
    sp.add_argument("--tshark", default=None)
    sp.add_argument("--duration", type=float, default=60.0, help="抓包秒数（tshark -a duration 自动干净退出），0 表示直到 stop-file 或 Ctrl+C（默认 60）")
    sp.add_argument("--stop-file", default=None, help="额外监听的外部 stop 文件路径（出现后提前结束）")
    sp.add_argument("--extra-bpf", default=None, help="追加 BPF 过滤条件，如 'tcp port 443' 或 'not udp port 443'（过滤掉 QUIC 强制走 TCP）")
    sp.add_argument("--allow-all-traffic", action="store_true", help="未给手机 IP 时不过滤网段、抓全部流量（慎用，文件会很大）")
    sp.add_argument("--keylog", action="store_true", help="同时启动 tls_keylog.py 采集 TLS 密钥（需 Root + frida-server）")
    sp.add_argument("--package", default=None, help="目标 App 包名（--keylog 时必填，也用于命名输出文件）")
    sp.add_argument("--keylog-out", default=None, help="keylog 输出路径（默认 <pcap同名>.keylog.txt）")
    sp.add_argument("--keylog-mode", choices=["auto", "spawn", "attach"], default="auto", help="keylog 注入模式（默认 auto）")
    sp.add_argument("--frida-addr", default=None, help="Frida 远程地址（如 127.0.0.1:27042，默认读环境变量 FRIDA_ADDR）")
    sp.add_argument("--module", action="append", default=[], help="额外 hook 的 so 模块名关键字（传给 tls_keylog.py）")
    sp.add_argument("--no-analyze", action="store_true", help="抓完不自动运行 tshark 摘要分析")
    sp.set_defaults(fn=cmd_record)

    sp = sub.add_parser("analyze", help="对已有 pcapng 重新跑摘要（可补新 keylog 再解一次）")
    sp.add_argument("--pcap", required=True)
    sp.add_argument("--keylog", default=None)
    sp.add_argument("--tshark", default=None)
    sp.set_defaults(fn=cmd_analyze)
    return ap


def main():
    ap = build_parser()
    args = ap.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
