#!/usr/bin/env python3
"""调用用户自带的第三方 OpenAI 兼容模型并返回结果。

用法:
    python3 ask.py "你的问题或任务"
    python3 ask.py --file 任务文件.txt
    python3 ask.py --system "系统提示" "你的问题"
    python3 ask.py --show-usage "问题"

配置优先级: 环境变量 > scripts/config.json > config.example.json(占位,仅提示)
环境变量: THIRD_PARTY_MODEL_URL / THIRD_PARTY_API_KEY / THIRD_PARTY_MODEL_NAME
"""
import argparse
import json
import os
import sys
import urllib.request
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "config.json")

ENV_MAP = {
    "url": "THIRD_PARTY_MODEL_URL",
    "api_key": "THIRD_PARTY_API_KEY",
    "model": "THIRD_PARTY_MODEL_NAME",
    "max_tokens": "THIRD_PARTY_MAX_TOKENS",
}


def load_config():
    file_cfg = {}
    if os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            file_cfg = json.load(f)

    cfg = dict(file_cfg)
    for key, env_name in ENV_MAP.items():
        if os.environ.get(env_name):
            cfg[key] = os.environ[env_name]
    if "max_tokens" in cfg:
        cfg["max_tokens"] = int(cfg["max_tokens"])

    missing = [k for k in ("url", "api_key", "model") if not cfg.get(k)]
    if missing:
        raise RuntimeError(
            "配置不完整，缺少: %s。请复制 scripts/config.example.json 为 "
            "scripts/config.json 并填入真实值，或设置环境变量 %s。"
            % (", ".join(missing), ", ".join(ENV_MAP.values()))
        )
    return cfg


def build_messages(prompt, system):
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    return messages


def call_model(cfg, messages):
    payload = {
        "model": cfg["model"],
        "messages": messages,
        "max_tokens": cfg.get("max_tokens", 4096),
        "temperature": cfg.get("temperature", 0.7),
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
    timeout = int(cfg.get("timeout", 120))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            result = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")
        raise RuntimeError("HTTP %s: %s" % (e.code, detail[:500]))
    except urllib.error.URLError as e:
        raise RuntimeError("网络错误: %s" % e.reason)

    if "error" in result:
        raise RuntimeError("API 错误: %s" % json.dumps(result["error"], ensure_ascii=False))
    choices = result.get("choices", [])
    if not choices:
        raise RuntimeError("无返回内容: %s" % json.dumps(result, ensure_ascii=False)[:500])
    return choices[0]["message"]["content"], result.get("usage", {})


def main():
    parser = argparse.ArgumentParser(description="调用第三方模型")
    parser.add_argument("prompt", nargs="?", help="问题或任务内容")
    parser.add_argument("--file", help="从文件读取任务内容")
    parser.add_argument("--system", help="系统提示词")
    parser.add_argument("--show-usage", action="store_true", help="打印 token 用量")
    args = parser.parse_args()

    if args.file:
        with open(args.file, "r", encoding="utf-8") as f:
            prompt = f.read()
    elif args.prompt:
        prompt = args.prompt
    else:
        parser.error("请提供问题内容或 --file")

    cfg = load_config()
    messages = build_messages(prompt, args.system)
    answer, usage = call_model(cfg, messages)
    print(answer)
    if args.show_usage:
        print("\n[usage] " + json.dumps(usage, ensure_ascii=False), file=sys.stderr)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("调用失败: %s" % e, file=sys.stderr)
        sys.exit(1)
