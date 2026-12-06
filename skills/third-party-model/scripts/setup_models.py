#!/usr/bin/env python3
"""把第三方 OpenAI 兼容模型写入 CodeBuddy CLI 的 models.json，
让新 CLI 会话可以用 --model custom-local:<模型名> 选中它。

为什么加 custom-local: 前缀？
  CLI 会优先使用平台内置的同名模型，导致"配了却仍走内置"的假配置。
  加前缀后请求会强制走自定义端点（CLI 内部会剥掉前缀再发给 API），
  从而确保真正调用第三方。

用法:
    python3 setup_models.py                 # 用同目录 config.json 写入用户级 models.json
    python3 setup_models.py --verify        # 写入后调用 API 验证可用性
    python3 setup_models.py --project       # 写到当前项目 .codebuddy/models.json
    python3 setup_models.py --show          # 只预览将写入的条目（密钥打码）
    python3 setup_models.py --remove        # 移除该模型配置

配置优先级: 环境变量 > config.json
  THIRD_PARTY_MODEL_URL / THIRD_PARTY_API_KEY / THIRD_PARTY_MODEL_NAME
  THIRD_PARTY_MODEL_LABEL / THIRD_PARTY_MAX_INPUT_TOKENS / THIRD_PARTY_MAX_OUTPUT_TOKENS
"""
import argparse
import json
import os
import sys
import urllib.request
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "config.json")
PREFIX = "custom-local:"

ENV_MAP = {
    "url": "THIRD_PARTY_MODEL_URL",
    "api_key": "THIRD_PARTY_API_KEY",
    "model": "THIRD_PARTY_MODEL_NAME",
    "name": "THIRD_PARTY_MODEL_LABEL",
    "maxInputTokens": "THIRD_PARTY_MAX_INPUT_TOKENS",
    "maxOutputTokens": "THIRD_PARTY_MAX_OUTPUT_TOKENS",
}


def load_config():
    cfg = {}
    if os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg = json.load(f)
    for key, env in ENV_MAP.items():
        val = os.environ.get(env)
        if val:
            cfg[key] = int(val) if key.startswith("max") else val
    return cfg


def model_id(cfg):
    raw = cfg.get("model", "")
    return raw if raw.startswith(PREFIX) else PREFIX + raw


def build_entry(cfg):
    return {
        "id": model_id(cfg),
        "name": cfg.get("name") or (cfg.get("model", "") + " (第三方)"),
        "vendor": cfg.get("vendor", "Custom"),
        "url": cfg["url"],
        "apiKey": cfg["api_key"],
        "maxInputTokens": int(cfg.get("maxInputTokens", 128000)),
        "maxOutputTokens": int(cfg.get("maxOutputTokens", 8192)),
        "supportsToolCall": bool(cfg.get("supportsToolCall", True)),
        "supportsImages": bool(cfg.get("supportsImages", False)),
    }


def target_path(project):
    if project:
        return os.path.join(os.getcwd(), ".codebuddy", "models.json")
    return os.path.join(os.path.expanduser("~"), ".codebuddy", "models.json")


def read_models(path):
    if not os.path.exists(path):
        return {"models": [], "availableModels": []}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def verify(cfg):
    """直接调用第三方端点验证配置是否可用。"""
    payload = {
        "model": cfg["model"],
        "messages": [{"role": "user", "content": "只回复 OK"}],
        "max_tokens": 16,
    }
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        cfg["url"],
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + cfg["api_key"],
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=cfg.get("timeout", 120)) as r:
        result = json.loads(r.read().decode("utf-8"))
    if "error" in result:
        raise RuntimeError(json.dumps(result["error"], ensure_ascii=False))
    return result.get("usage", {})


def main():
    ap = argparse.ArgumentParser(description="配置 CLI 第三方自定义模型")
    ap.add_argument("--project", action="store_true", help="写到项目级 .codebuddy/models.json")
    ap.add_argument("--verify", action="store_true", help="写入后调用 API 验证可用性")
    ap.add_argument("--remove", action="store_true", help="移除该模型配置")
    ap.add_argument("--show", action="store_true", help="只预览将写入的条目（密钥打码）")
    args = ap.parse_args()

    cfg = load_config()
    if not cfg.get("url") or not cfg.get("api_key") or not cfg.get("model"):
        ap.error("config.json 或环境变量缺少 url / api_key / model")

    mid = model_id(cfg)
    path = target_path(args.project)

    if args.show:
        entry = build_entry(cfg)
        entry["apiKey"] = "***" + entry["apiKey"][-4:]
        print("目标: " + path)
        print(json.dumps(entry, ensure_ascii=False, indent=2))
        return

    data = read_models(path)
    models = [m for m in data.get("models", []) if m.get("id") != mid]
    avail = [x for x in data.get("availableModels", []) if x != mid]
    if not args.remove:
        models.append(build_entry(cfg))
        avail.append(mid)
    data["models"] = models
    data["availableModels"] = avail

    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    print(("已移除" if args.remove else "已写入") + ": " + path)
    print("模型 ID: " + mid + "   (新会话用 --model " + mid + " 选中)")
    if not args.remove:
        print("提示: 当前对话的模型由平台控制，需新开 CLI 会话才会生效。")

    if args.verify and not args.remove:
        try:
            usage = verify(cfg)
            print("验证通过, usage=" + json.dumps(usage, ensure_ascii=False))
        except Exception as e:
            print("验证失败: " + str(e), file=sys.stderr)
            sys.exit(1)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("配置失败: " + str(e), file=sys.stderr)
        sys.exit(1)
