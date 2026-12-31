#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""通过 adb 只读检查 Android 是否把 ESP32-S3 识别成「真触屏」。

只读取 `dumpsys input` 与 `getevent -pl`，不注入任何输入事件；
点击/按键/触摸仍由 ESP32 通过 BLE HID 执行（见 hidctl.py）。

用法:
  python verify_hid.py                       # adb 当前唯一在线设备
  python verify_hid.py --serial 192.168.1.5:5555
  python verify_hid.py --name ESP32S3-HID --adb /path/to/adb
  python verify_hid.py --dump                # 额外打印设备块原文

退出码: 0=全部通过 1=有检查项未通过 2=adb 不可用/找不到设备
"""
import argparse
import os
import re
import subprocess
import sys


def adb_run(adb, serial, *args):
    cmd = [adb]
    if serial:
        cmd += ["-s", serial]
    cmd += list(args)
    try:
        r = subprocess.run(cmd, capture_output=True)
    except FileNotFoundError:
        return "", 127
    return r.stdout.decode("utf-8", "replace"), r.returncode


def pick_serial(adb):
    out, rc = adb_run(adb, None, "devices")
    if rc != 0:
        return None
    for line in out.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device":
            return parts[0]
    return None


def dumpsys_block(text, name):
    """从 dumpsys input 里截出名字匹配的 Device 块。"""
    lines = text.splitlines()
    start = None
    for i, ln in enumerate(lines):
        m = re.match(r"^\s*Device \d+:\s*(.+?)\s*$", ln)
        if m and name.lower() in m.group(1).lower():
            start = i
            break
    if start is None:
        return ""
    out = []
    for ln in lines[start:]:
        if out and re.match(r"^\s*Device \d+:", ln):
            break
        out.append(ln)
    return "\n".join(out)


def getevent_block(text, name):
    """从 getevent -pl 里截出 name 匹配的设备块。"""
    lines = text.splitlines()
    start = None
    for i, ln in enumerate(lines):
        if re.match(r"^\s*add device \d+:", ln):
            block = []
            for ln2 in lines[i + 1:]:
                if re.match(r"^\s*add device \d+:", ln2):
                    break
                block.append(ln2)
            if any(name.lower() in b.lower() and b.strip().startswith("name:") for b in block):
                start = i
                break
    if start is None:
        return ""
    out = []
    for ln in lines[start:]:
        if out and re.match(r"^\s*add device \d+:", ln):
            break
        out.append(ln)
    return "\n".join(out)


def check(dump, ev):
    """返回 [(项, 是否通过, 说明)]。"""
    checks = []

    # 1) 设备被系统识别
    checks.append(("设备已识别", bool(dump or ev), "dumpsys input / getevent 里出现该名字"))

    # 2) Classes 含 TOUCH 与 TOUCH_MT（hid-multitouch 驱动绑定）
    m = re.search(r"^\s*Classes:\s*(.+)$", dump, re.M)
    classes = m.group(1) if m else ""
    has_touch = bool(re.search(r"\bTOUCH\b", classes))
    has_mt = "TOUCH_MT" in classes
    checks.append(("Classes 含 TOUCH", has_touch, "实际: %s" % (classes or "未找到 Classes 行")))
    checks.append(("Classes 含 TOUCH_MT", has_mt, "出现 TOUCH_MT 说明绑定的是 hid-multitouch 而非 hid-input"))

    # 3) Touch Input Mapper 处于 DIRECT 模式（INPUT_PROP_DIRECT）
    direct = bool(re.search(r"mode\s*[-:=]\s*DIRECT", dump, re.I)) or "INPUT_PROP_DIRECT" in dump or "INPUT_PROP_DIRECT" in ev
    checks.append(("绝对坐标直触 (DIRECT)", direct, "期望 mode - DIRECT 或 INPUT_PROP_DIRECT"))

    # 4) DeviceType: TOUCH_SCREEN
    dt = re.search(r"DeviceType:\s*(\S+)", dump)
    dtv = dt.group(1) if dt else ""
    checks.append(("DeviceType 为 TOUCH_SCREEN", dtv.upper() == "TOUCH_SCREEN", "实际: %s" % (dtv or "未找到")))

    # 5) 触摸坐标轴存在（getevent -pl）
    if ev:
        for axis in ("ABS_MT_POSITION_X", "ABS_MT_POSITION_Y"):
            checks.append((axis, axis in ev, "getevent -pl 的 events 列表"))
        checks.append(("BTN_TOUCH", "BTN_TOUCH" in ev, "按下/抬起事件"))
    else:
        checks.append(("getevent -pl", False, "读不到设备列表（部分机型 shell 无权限，可忽略此项）"))

    return checks


def main():
    ap = argparse.ArgumentParser(description="adb 只读检查 Android 是否把 ESP32-S3 识别为真触屏")
    ap.add_argument("--serial", default=os.environ.get("PHONE", ""), help="adb 设备序列号（默认取唯一在线设备）")
    ap.add_argument("--name", default="ESP32S3-HID", help="BLE 广播名（默认 ESP32S3-HID）")
    ap.add_argument("--adb", default=os.environ.get("ADB", "adb"), help="adb 可执行文件路径")
    ap.add_argument("--dump", action="store_true", help="打印命中的设备块原文")
    args = ap.parse_args()

    adb = args.adb
    serial = args.serial or pick_serial(adb)
    if not serial:
        print("[ERR] adb 不可用或没有在线设备：%s" % adb)
        print("      先确认 `adb devices` 有 device，或设置 ADB / PHONE 环境变量")
        return 2

    dump_all, rc = adb_run(adb, serial, "shell", "dumpsys", "input")
    if rc != 0 or not dump_all.strip():
        print("[ERR] dumpsys input 读取失败 (rc=%s)" % rc)
        return 2
    dump = dumpsys_block(dump_all, args.name)

    ev = ""
    ev_all, rc2 = adb_run(adb, serial, "shell", "getevent", "-pl")
    if rc2 == 0 and ev_all.strip():
        ev = getevent_block(ev_all, args.name)

    if args.dump:
        print("---- dumpsys input block ----")
        print(dump or "(未找到)")
        print("---- getevent -pl block ----")
        print(ev or "(未找到)")
        print("-----------------------------")

    checks = check(dump, ev)
    ok = True
    for label, passed, note in checks:
        mark = "PASS" if passed else "FAIL"
        if not passed and label != "getevent -pl":
            ok = False
        print("[%s] %-28s %s" % (mark, label, note))

    if ok:
        print("\n结论: Android 已把 %r 识别为绝对坐标触摸屏 (TOUCH_SCREEN / DIRECT)。" % args.name)
        print("      可继续用 `python hidctl.py touch 540 1200` 验证点击落点。")
        return 0

    print("\n结论: 尚未被识别为真触屏，按 references/troubleshooting.md 的「触摸无效」一节排查：")
    print("  1) 描述符是否为 Touch Screen (0x0D:0x04) + Contact ID (0x0D:0x51) + Generic Desktop X/Y；")
    print("  2) 刷入新描述符后是否在手机蓝牙设置里「取消配对」再重新配对；")
    print("  3) 固件 STATUS 里 touch=1 且串口打印 phone ready。")
    return 1


if __name__ == "__main__":
    sys.exit(main())
