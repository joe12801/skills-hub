#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
PanSou 网盘资源搜索脚本.

对接 https://github.com/fish2018/pansou 的 /api/search 接口.
默认排除磁力(magnet)和电驴(ed2k)链接, 只返回网盘分享.

用法:
    python3 search.py "关键词"
    PANSOU_ENDPOINT=http://127.0.0.1:8888 python3 search.py "三体"
    python3 search.py "三体" --disk baidu,quark --limit 5
"""

import argparse
import json
import os
import sys
import urllib.request
import urllib.parse
import urllib.error


# 用户明确要求: 不包括磁力链接, 因此 magnet / ed2k 默认排除.
ALL_DISKS = [
    "baidu", "aliyun", "quark", "guangya", "tianyi", "uc",
    "mobile", "115", "pikpak", "xunlei", "123",
]

DISK_CN = {
    "baidu": "百度网盘",
    "aliyun": "阿里云盘",
    "quark": "夸克网盘",
    "guangya": "光鸭云盘",
    "tianyi": "天翼云盘",
    "uc": "UC网盘",
    "mobile": "移动云盘",
    "115": "115网盘",
    "pikpak": "PikPak",
    "xunlei": "迅雷网盘",
    "123": "123网盘",
    "magnet": "磁力链接",
    "ed2k": "电驴链接",
}

DEFAULT_TIMEOUT = 20


def http_post_json(url, payload, token=None, timeout=DEFAULT_TIMEOUT):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, resp.read().decode("utf-8", errors="replace")


def normalize_endpoint(ep):
    if not ep:
        return ""
    return ep.rstrip("/")


def main():
    ap = argparse.ArgumentParser(description="PanSou 网盘资源搜索")
    ap.add_argument("kw", help="搜索关键词")
    ap.add_argument("--endpoint",
                    default=os.environ.get("PANSOU_ENDPOINT", "http://127.0.0.1:8888"),
                    help="PanSou 服务地址, 默认读环境变量 PANSOU_ENDPOINT, 未配置则用 http://127.0.0.1:8888")
    ap.add_argument("--token", default=os.environ.get("PANSOU_TOKEN", ""),
                    help="JWT Token, 默认读环境变量 PANSOU_TOKEN (未启用认证可留空)")
    ap.add_argument("--disk", default="",
                    help="逗号分隔的网盘类型, 默认全部网盘(排除磁力/电驴); 可选: "
                         + ",".join(ALL_DISKS))
    ap.add_argument("--limit", type=int, default=3,
                    help="每种网盘最多返回几条, 默认 3")
    ap.add_argument("--refresh", action="store_true", help="强制刷新, 不走缓存")
    ap.add_argument("--raw", action="store_true", help="打印接口原始返回")
    args = ap.parse_args()

    endpoint = normalize_endpoint(args.endpoint)
    if not endpoint:
        print(json.dumps({
            "ok": False,
            "error": "ENDPOINT_NOT_CONFIGURED",
            "message": "未配置 PanSou 服务地址. 请先部署 pansou (https://github.com/fish2018/pansou), "
                       "然后通过环境变量 PANSOU_ENDPOINT 或 --endpoint 传入, 例如: "
                       "PANSOU_ENDPOINT=http://127.0.0.1:8888",
        }, ensure_ascii=False))
        sys.exit(2)

    if args.disk.strip():
        cloud_types = [d.strip() for d in args.disk.split(",") if d.strip()]
        # 即使用户手动指定, 也强制剔除磁力/电驴 (用户硬约束)
        cloud_types = [d for d in cloud_types if d not in ("magnet", "ed2k")]
    else:
        cloud_types = list(ALL_DISKS)

    url = endpoint + "/api/search"
    payload = {
        "kw": args.kw,
        "res": "merge",
        "src": "all",
        "cloud_types": cloud_types,
    }
    if args.refresh:
        payload["refresh"] = True

    try:
        status, body = http_post_json(url, payload, token=args.token or None)
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", errors="replace")[:500]
        except Exception:
            pass
        print(json.dumps({
            "ok": False,
            "error": "HTTP_%s" % e.code,
            "message": "接口返回错误 %s: %s" % (e.code, detail),
        }, ensure_ascii=False))
        sys.exit(1)
    except Exception as e:
        print(json.dumps({
            "ok": False,
            "error": "REQUEST_FAILED",
            "message": "请求失败: %s" % e,
        }, ensure_ascii=False))
        sys.exit(1)

    if args.raw:
        print(body)
        return

    try:
        data = json.loads(body)
    except Exception:
        print(json.dumps({
            "ok": False,
            "error": "BAD_JSON",
            "message": "接口返回非 JSON: " + body[:300],
        }, ensure_ascii=False))
        sys.exit(1)

    # 兼容两种外层结构:
    #   A) 直接返回 {"merged_by_type": {...}}
    #   B) 包了一层 {"code":0,"message":"success","data":{"merged_by_type":{...}}}
    if isinstance(data.get("data"), dict) and "merged_by_type" in data["data"]:
        payload = data["data"]
    else:
        payload = data

    merged = payload.get("merged_by_type") or {}
    # 兼容 res=all 时的结构
    if not merged and isinstance(payload.get("results"), list):
        # 临时按 links.type 聚合
        bucket = {}
        for item in payload["results"]:
            for lk in item.get("links", []) or []:
                t = lk.get("type", "others")
                if t in ("magnet", "ed2k"):
                    continue
                bucket.setdefault(t, []).append({
                    "url": lk.get("url", ""),
                    "password": lk.get("password", ""),
                    "note": lk.get("work_title") or item.get("title", ""),
                    "datetime": lk.get("datetime") or item.get("datetime", ""),
                    "source": "",
                })
        merged = bucket

    def clean_dt(s):
        #  pansou 未提供时间时会返回 Go 零值 "0001-01-01T00:00:00Z"
        if not s or s.startswith("0001-01-01"):
            return ""
        return s

    groups = []
    total = 0
    for disk_type, items in merged.items():
        if disk_type in ("magnet", "ed2k"):
            continue
        if not isinstance(items, list):
            continue
        kept = []
        for it in items[: max(1, args.limit)]:
            kept.append({
                "url": it.get("url", ""),
                "password": it.get("password", "") or "",
                "note": (it.get("note") or "").strip(),
                "datetime": clean_dt(it.get("datetime", "")),
                "source": it.get("source", ""),
            })
        if kept:
            groups.append({
                "disk_type": disk_type,
                "disk_name": DISK_CN.get(disk_type, disk_type),
                "count": len(items),
                "items": kept,
            })
            total += len(kept)

    # 按网盘类型固定顺序排列
    order = {d: i for i, d in enumerate(ALL_DISKS)}
    groups.sort(key=lambda g: order.get(g["disk_type"], 999))

    print(json.dumps({
        "ok": True,
        "keyword": args.kw,
        "endpoint": endpoint,
        "total_returned": total,
        "groups": groups,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
