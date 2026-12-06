#!/usr/bin/env python3
"""env-bootstrap: 新沙箱/新会话一键初始化云电脑环境。

从 GitHub 仓库拉取 skill 安装包并安装到 ~/.codebuddy/skills/，
可选配置第三方模型、搭建 Tailscale 桌面。

设计原则:
  - 密钥/端点绝不硬编码，全部由命令行参数或环境变量传入
  - 仓库只提供公开的安装包，敏感配置只写本地
  - 每步带重试，应对 GitHub API/raw 的 502 抖动

用法:
    python3 bootstrap.py install
    python3 bootstrap.py model --api-key KEY --url URL --model NAME
    python3 bootstrap.py desktop
    python3 bootstrap.py all --api-key KEY --url URL --model NAME

环境变量:
    THIRD_PARTY_API_KEY / THIRD_PARTY_MODEL_URL / THIRD_PARTY_MODEL_NAME
    BOOTSTRAP_REPO  覆盖仓库 slug，默认 joe12801/skills-hub
"""
import argparse
import io
import os
import subprocess
import sys
import time
import urllib.request
import zipfile

REPO = os.environ.get("BOOTSTRAP_REPO", "joe12801/skills-hub")
BRANCH = "main"
RAW = "https://raw.githubusercontent.com/%s/%s" % (REPO, BRANCH)
SKILLS_DIR = os.path.join(os.path.expanduser("~"), ".codebuddy", "skills")
CORE_SKILLS = ["third-party-model", "cloud-desktop"]


def fetch_bytes(path, tries=8, timeout=30):
    url = "%s/%s" % (RAW, path)
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "env-bootstrap"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:
            last = e
            if i < tries - 1:
                time.sleep(2)
    raise RuntimeError("下载失败 %s: %s" % (url, last))


def run(cmd, **kw):
    print("  $ " + " ".join(cmd))
    return subprocess.run(cmd, **kw)


def cmd_install(args):
    """拉取并安装 skill 安装包。"""
    print("== 安装 skill ==")
    os.makedirs(SKILLS_DIR, exist_ok=True)
    skills = args.skills.split(",") if args.skills else CORE_SKILLS
    for name in skills:
        name = name.strip()
        if not name:
            continue
        print("[*] %s" % name)
        data = fetch_bytes("dist/%s.zip" % name)
        dest = os.path.join(SKILLS_DIR, name)
        os.makedirs(dest, exist_ok=True)
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                bad = [n for n in z.namelist() if n.startswith("/") or ".." in n]
                if bad:
                    raise RuntimeError("zip 含非法路径: %s" % bad)
                z.extractall(dest)
        except zipfile.BadZipFile:
            raise RuntimeError("%s 安装包不是有效 zip" % name)
        entry = os.path.join(dest, "SKILL.md")
        if not os.path.exists(entry):
            raise RuntimeError("%s 安装后缺少 SKILL.md" % name)
        print("[OK] %s -> %s" % (name, dest))
    print("完成。已安装: %s" % ", ".join(skills))


def cmd_model(args):
    """配置第三方模型（写 config.json + models.json）。"""
    print("== 配置第三方模型 ==")
    api_key = args.api_key or os.environ.get("THIRD_PARTY_API_KEY")
    url = args.url or os.environ.get("THIRD_PARTY_MODEL_URL")
    model = args.model or os.environ.get("THIRD_PARTY_MODEL_NAME")
    if not (api_key and url and model):
        raise RuntimeError("缺少 --api-key / --url / --model（或对应环境变量）")

    skill = os.path.join(SKILLS_DIR, "third-party-model")
    cfg_path = os.path.join(skill, "scripts", "config.json")
    setup_path = os.path.join(skill, "scripts", "setup_models.py")
    if not os.path.exists(setup_path):
        raise RuntimeError("third-party-model 未安装，请先 bootstrap.py install")

    import json
    cfg = {
        "name": args.name or (model + " (第三方)"),
        "model": model,
        "url": url,
        "api_key": api_key,
        "max_tokens": 4096,
        "temperature": 0.7,
        "timeout": 120,
    }
    os.makedirs(os.path.dirname(cfg_path), exist_ok=True)
    with open(cfg_path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.chmod(cfg_path, 0o600)
    print("[OK] config.json 已写入（权限 600，密钥不回显）")

    rc = run([sys.executable, setup_path, "--verify"])
    if rc.returncode != 0:
        raise RuntimeError("模型验证失败，请检查密钥/端点/模型名")
    print("[OK] 第三方模型配置完成，新会话用 --model custom-local:%s 选中" % model)


def cmd_desktop(args):
    """首次搭建 Tailscale + VNC 桌面（新节点需用户授权一次）。"""
    print("== 搭建 Tailscale + VNC 桌面 ==")
    setup = os.path.join(SKILLS_DIR, "cloud-desktop", "scripts", "setup.sh")
    if not os.path.exists(setup):
        raise RuntimeError("cloud-desktop 未安装，请先 bootstrap.py install")
    print("[!] 新沙箱是全新的 Tailscale 节点，需要你点一次授权链接（无法免授权）")
    rc = run(["/bin/bash", setup])
    if rc.returncode != 0:
        raise RuntimeError("桌面搭建脚本返回非零，请检查日志")
    print("[OK] 搭建脚本已执行。若输出了授权链接，请把链接发给用户点击授权。")
    print("[OK] 授权成功后，运行 backup.sh 保存凭证：bash %s"
          % os.path.join(SKILLS_DIR, "cloud-desktop", "scripts", "backup.sh"))


def cmd_all(args):
    cmd_install(args)
    cmd_model(args)
    cmd_desktop(args)


def main():
    ap = argparse.ArgumentParser(description="新沙箱一键初始化")
    sub = ap.add_subparsers(dest="action", required=True)

    p1 = sub.add_parser("install", help="从 GitHub 拉取并安装 skill")
    p1.add_argument("--skills", help="逗号分隔的 skill 名，默认 %s" % ",".join(CORE_SKILLS))
    p1.set_defaults(func=cmd_install)

    p2 = sub.add_parser("model", help="配置第三方模型")
    p2.add_argument("--api-key")
    p2.add_argument("--url")
    p2.add_argument("--model")
    p2.add_argument("--name")
    p2.set_defaults(func=cmd_model)

    p3 = sub.add_parser("desktop", help="首次搭建 Tailscale + VNC 桌面")
    p3.set_defaults(func=cmd_desktop)

    p4 = sub.add_parser("all", help="全流程：install + model + desktop")
    p4.add_argument("--skills")
    p4.add_argument("--api-key")
    p4.add_argument("--url")
    p4.add_argument("--model")
    p4.add_argument("--name")
    p4.set_defaults(func=cmd_all)

    args = ap.parse_args()
    try:
        args.func(args)
    except Exception as e:
        print("初始化失败: %s" % e, file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
