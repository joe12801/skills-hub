#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Root 安卓机 frida-server 部署、版本对齐、启动与端口转发（多设备安全，不碰别的手机）。

为什么单独写这个脚本：
- PC frida 与手机 frida-server 版本不一致会导致 attach 失败或枚举为空；
- arm64/arm/x86 架构推错 frida-server 直接跑不起来；
- 默认 frida-server 监听 0.0.0.0 在公共 Wi-Fi 下会暴露无鉴权控制口，本脚本默认绑 127.0.0.1 并走 adb forward；
- 多台手机同时在线时，固定转发 tcp:27042 会端口冲突或转发到错误手机，本脚本默认用 `adb forward tcp:0 tcp:27042`
  让 adb 自动分配空闲本地端口并返回端口号（FRIDA_ADDR=127.0.0.1:<port>）。

用法：
  # 1. 查看 Root / ABI / 版本状态（只读）
  python frida_server_ctl.py check --serial 192.168.137.51:5555

  # 2. 自动推送匹配 PC frida 版本的 frida-server、root 启动并做 adb forward（缺文件时加 --download）
  python frida_server_ctl.py start --serial 192.168.137.51:5555 --download

  # 3. 停止手机上的 frida-server
  python frida_server_ctl.py stop --serial 192.168.137.51:5555
"""
from __future__ import annotations

import argparse
import lzma
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import urllib.request

ABI_MAP = {
    "arm64-v8a": "android-arm64",
    "armeabi-v7a": "android-arm",
    "armeabi": "android-arm",
    "x86_64": "android-x86_64",
    "x86": "android-x86",
}


def find_adb(custom=None):
    if custom and os.path.isfile(custom):
        return custom
    found = shutil.which("adb")
    if found:
        return found
    candidates = [
        r"C:\platform-tools\adb.exe",
        r"C:\adb\adb.exe",
    ]
    lad = os.environ.get("LOCALAPPDATA")
    if lad:
        candidates.append(os.path.join(lad, "Android", "Sdk", "platform-tools", "adb.exe"))
    for c in candidates:
        if os.path.isfile(c):
            return c
    raise SystemExit("[!] 找不到 adb，请安装 platform-tools 或用 --adb 指定 adb.exe 完整路径。")


def run(cmd, timeout=30):
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)


def adb(adb_path, serial, args, timeout=30):
    full = [adb_path]
    if serial:
        full += ["-s", serial]
    full += args
    return run(full, timeout=timeout)


def resolve_serial(adb_path, serial):
    r = adb(adb_path, None, ["devices"])
    online, other = [], []
    for line in r.stdout.splitlines()[1:]:
        parts = line.strip().split()
        if len(parts) >= 2:
            if parts[1] == "device":
                online.append(parts[0])
            else:
                other.append("%s(%s)" % (parts[0], parts[1]))
    if serial:
        if serial not in online:
            print("[!] 提示：设备 %s 当前不在在线列表（在线：%s）" % (serial, ", ".join(online) or "无"), flush=True)
            if re.match(r"^\d+\.\d+\.\d+\.\d+:\d+$", serial):
                print("    若为无线设备，先执行：adb connect %s（Android 11+ 新端口可能需先 adb pair）" % serial, flush=True)
        return serial
    if len(online) == 1:
        return online[0]
    raise SystemExit(
        "[!] 当前在线设备 %d 台：%s\n    为避免操作错手机，请显式传 --serial 指定目标设备！%s"
        % (len(online), ", ".join(online) or "无", ("；其它状态设备：" + ", ".join(other)) if other else "")
    )


def su_shell(adb_path, serial, shell_cmd, timeout=30):
    # 与实测脚本一致的形式：['shell', 'su -c "<cmd>"']，内部避免使用双引号
    safe = shell_cmd.replace('"', "'")
    return adb(adb_path, serial, ["shell", 'su -c "%s"' % safe], timeout=timeout)


def get_root_uid(adb_path, serial):
    r = su_shell(adb_path, serial, "id", timeout=15)
    m = re.search(r"uid=(\d+)", r.stdout + r.stderr)
    return int(m.group(1)) if m else None


def pc_frida_version():
    try:
        import frida  # type: ignore
        return frida.__version__
    except ImportError:
        return None


def remote_fs_version(adb_path, serial):
    r = su_shell(adb_path, serial, "/data/local/tmp/frida-server --version", timeout=15)
    lines = [ln.strip() for ln in r.stdout.splitlines() if re.match(r"^\d+\.\d+\.\d+", ln.strip())]
    return lines[-1] if lines else None


def download_frida_server(ver, abi, proxy=None):
    cache = Path.home() / ".cache" / "android-hotspot-capture"
    cache.mkdir(parents=True, exist_ok=True)
    raw_out = cache / ("frida-server-%s-%s" % (ver, abi))
    if raw_out.exists() and raw_out.stat().st_size > 1000000:
        return str(raw_out)

    url = "https://github.com/frida/frida/releases/download/%s/frida-server-%s-%s.xz" % (ver, ver, abi)
    xz_path = cache / (raw_out.name + ".xz")
    print("[*] 下载 frida-server: %s" % url, flush=True)
    if proxy:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    else:
        opener = urllib.request.build_opener()  # 默认遵循 HTTP_PROXY/HTTPS_PROXY 环境变量
    with opener.open(url, timeout=120) as resp, open(xz_path, "wb") as f:
        shutil.copyfileobj(resp, f, length=1024 * 256)
    data = lzma.decompress(xz_path.read_bytes())
    raw_out.write_bytes(data)
    try:
        xz_path.unlink()
    except Exception:
        pass
    print("[OK] 下载并解压完成: %s (%d 字节)" % (raw_out, len(data)), flush=True)
    return str(raw_out)


def main():
    ap = argparse.ArgumentParser(description="Root 安卓机 frida-server 部署与端口转发", formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    for name in ("check", "start", "stop"):
        sp = sub.add_parser(name)
        sp.add_argument("--serial", "-s", default=None, help="adb 设备序列号（多台设备时必填）")
        sp.add_argument("--adb", default=None, help="adb 可执行文件路径")

    sp = sub.choices["start"]
    sp.add_argument("--download", action="store_true", help="手机缺少匹配版本时从 GitHub Releases 自动下载对应 frida-server")
    sp.add_argument("--proxy", default=None, help="GitHub 下载代理（如 http://127.0.0.1:10808）；不传则读环境变量")
    sp.add_argument("--local-port", type=int, default=0, help="PC 本地转发端口，0 表示让 adb 自动分配空闲端口（推荐多设备默认 0）")
    sp.add_argument("--remote-port", type=int, default=27042, help="手机端 frida-server 监听端口（默认 27042）")
    sp.add_argument("--bind", default="127.0.0.1", help="手机端监听地址，默认 127.0.0.1（更安全，只经 adb forward 访问）")
    sp.add_argument("--restart", action="store_true", help="若已有 frida-server 在运行则先杀掉重启")
    sp.add_argument("--permissive", action="store_true", help="临时执行 su -c setenforce 0（部分 ROM 附加/注入需要；改 SELinux 会提示）")

    sub.choices["stop"].add_argument("--remove-forward", type=int, default=None, help="同时移除指定本地端口的 adb forward")

    args = ap.parse_args()
    adb_path = find_adb(args.adb)
    serial = resolve_serial(adb_path, args.serial)
    pc_ver = pc_frida_version()

    if args.cmd == "check":
        uid = get_root_uid(adb_path, serial)
        abi_r = adb(adb_path, serial, ["shell", "getprop", "ro.product.cpu.abi"])
        se_r = adb(adb_path, serial, ["shell", "getenforce"])
        pid_r = su_shell(adb_path, serial, "pidof frida-server")
        print("adb        : %s" % adb_path)
        print("serial     : %s" % serial)
        print("root uid   : %s %s" % (uid, "(已 Root)" if uid == 0 else "(无 Root / su 未授权 —— 走非 Root 热点抓包或代理 CA 路线)"))
        print("abi        : %s -> %s" % (abi_r.stdout.strip(), ABI_MAP.get(abi_r.stdout.strip(), "未知")))
        print("selinux    : %s" % se_r.stdout.strip())
        print("pc frida   : %s" % (pc_ver or "未安装 (python -m pip install frida)"))
        print("remote fs  : version=%s, running_pid=%s" % (remote_fs_version(adb_path, serial), pid_r.stdout.strip() or "无"))
        return 0 if uid == 0 else 2

    if args.cmd == "stop":
        r = su_shell(adb_path, serial, "killall frida-server")
        if r.returncode != 0:
            su_shell(adb_path, serial, "pkill -f frida-server")
        if args.remove_forward:
            adb(adb_path, serial, ["forward", "--remove", "tcp:%d" % args.remove_forward])
        print("[OK] 已尝试停止 %s 上的 frida-server" % serial)
        return 0

    # start
    uid = get_root_uid(adb_path, serial)
    if uid != 0:
        print("[!] 手机未 Root（su -c id 返回 uid=%s），无法直接以 root 运行 frida-server。" % uid, flush=True)
        print("    替代方案：非 Root 手机可先用热点抓包看域名/时序；或用无线调试 + 可调试应用打包 frida-gadget 注入；或改走代理 CA。", flush=True)
        return 2
    if not pc_ver:
        print("[!] PC 未安装 frida：请先执行 python -m pip install frida==<版本>", flush=True)
        return 1

    abi_prop = adb(adb_path, serial, ["shell", "getprop", "ro.product.cpu.abi"]).stdout.strip()
    abi = ABI_MAP.get(abi_prop)
    if not abi:
        print("[!] 未识别的手机 ABI: %s" % abi_prop, flush=True)
        return 1

    cur_ver = remote_fs_version(adb_path, serial)
    print("[*] PC frida=%s | 手机 ABI=%s(%s) | 手机现有 frida-server=%s" % (pc_ver, abi_prop, abi, cur_ver), flush=True)

    if cur_ver != pc_ver:
        # 在手机本地缓存找一下或重新下载/推送
        local_bin = str(Path.home() / ".cache" / "android-hotspot-capture" / ("frida-server-%s-%s" % (pc_ver, abi)))
        if not os.path.isfile(local_bin) or os.path.getsize(local_bin) < 1000000:
            if not args.download:
                print("[!] 本地缓存没有匹配的 frida-server %s (%s)。" % (pc_ver, abi), flush=True)
                print("    加 --download 自动下载，或手动下载以下地址后放到该路径再重跑：", flush=True)
                print("    https://github.com/frida/frida/releases/download/%s/frida-server-%s-%s.xz" % (pc_ver, pc_ver, abi), flush=True)
                print("    离线解压 .xz 后缓存路径：" + local_bin, flush=True)
                return 1
            local_bin = download_frida_server(pc_ver, abi, proxy=args.proxy)

        push_r = adb(adb_path, serial, ["push", local_bin, "/data/local/tmp/frida-server"], timeout=120)
        if push_r.returncode != 0:
            print("[!] adb push 失败: %s" % push_r.stderr, flush=True)
            return 1
        su_shell(adb_path, serial, "chmod 755 /data/local/tmp/frida-server")
        print("[OK] 已推送 frida-server %s 到手机 /data/local/tmp/frida-server" % pc_ver, flush=True)
    else:
        su_shell(adb_path, serial, "chmod 755 /data/local/tmp/frida-server")

    pid_r = su_shell(adb_path, serial, "pidof frida-server")
    running = bool(pid_r.stdout.strip())
    if running and args.restart:
        su_shell(adb_path, serial, "killall frida-server")
        running = False

    if not running:
        if args.permissive:
            adb(adb_path, serial, ["shell", "su -c setenforce 0"])
            print("[*] 已临时将 SELinux 设为 permissive（重启手机会恢复 enforcing）", flush=True)
        cmd = "/data/local/tmp/frida-server -l %s:%d -D" % (args.bind, args.remote_port)
        su_shell(adb_path, serial, cmd, timeout=15)
        import time
        time.sleep(1.5)
        pid_r = su_shell(adb_path, serial, "pidof frida-server")
        if not pid_r.stdout.strip():
            print("[!] frida-server 启动后未检测到进程，请手动检查：adb -s %s shell su -c '/data/local/tmp/frida-server -v'" % serial, flush=True)
            return 1
        print("[OK] frida-server 已在手机运行（监听 %s:%d，pid=%s）" % (args.bind, args.remote_port, pid_r.stdout.strip()), flush=True)

    if args.bind not in ("127.0.0.1", "localhost") and not args.bind.startswith("127."):
        print("[!] 注意：你指定了非回环监听地址，同一局域网内设备可能直接连接 frida-server，请在可信网络使用。", flush=True)

    # 端口转发
    local_port = args.local_port
    fwd = adb(adb_path, serial, ["forward", "tcp:%d" % local_port, "tcp:%d" % args.remote_port])
    if fwd.returncode != 0 or local_port == 0:
        out_p = (fwd.stdout or "").strip()
        if fwd.returncode != 0:
            # 指定端口被占用时自动分配空闲端口
            fwd = adb(adb_path, serial, ["forward", "tcp:0", "tcp:%d" % args.remote_port])
            out_p = (fwd.stdout or "").strip()
        if not out_p.isdigit():
            print("[!] adb forward 失败: %s %s" % (fwd.stdout, fwd.stderr), flush=True)
            return 1
        local_port = int(out_p)

    addr = "127.0.0.1:%d" % local_port
    # 验证 Frida 能否真的枚举进程
    try:
        import frida  # type: ignore
        dev = frida.get_device_manager().add_remote_device(addr)
        n_procs = len(dev.enumerate_processes())
        print("[OK] Frida 连接验证成功（%s 可见 %d 个进程）" % (addr, n_procs), flush=True)
    except Exception as e:
        print("[!] Frida 连接验证失败: %s（请确认版本一致或检查 SELinux）" % e, flush=True)
        return 1

    print("\n下一步给 tls_keylog.py / java_agent_runner.py 使用以下地址：")
    print("  bash/PowerShell 环境变量:  FRIDA_ADDR=%s" % addr)
    print("  命令行参数:               --frida-addr %s" % addr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
