#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""协议还原三件套（protocol-trio）统一调度脚本。

一次调用，完成「判型 -> 给出主模块 / 跨层子流程 / 全链阶段 -> 指明入口与检查点」。

用法:
    python3 scripts/trio.py plan "<需求原文>"          # 判型 + 执行计划（文本）
    python3 scripts/trio.py plan --json "<需求原文>"   # 机器可读
    python3 scripts/trio.py plan --all "<需求原文>"    # 强制三模块全链计划
    python3 scripts/trio.py list                      # 列出内置模块
    python3 scripts/trio.py check                     # 套件完整性自检（只读）

判型规则与 modules/protocol-orchestrator/scripts/route.py 保持一致：
强信号 +3，弱信号 +1，命中否决信号出局，最高分 >= threshold 才分派，
平票按 tie_break 顺序（越靠外层越优先）。
本脚本只给候选与计划，最终判断仍归调用方（见 SKILL.md「判型」一节）。
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODULES_DIR = ROOT / "modules"
ROUTING_JSON = MODULES_DIR / "protocol-orchestrator" / "references" / "routing.json"

# 三个内置模块的元数据：入口、角色、步骤、检查点
MODULES = {
    "protocol-orchestrator": {
        "display": "协议还原调度",
        "role": "调度层：归口与授权门、判型路由、三段交付契约、环境层四态、证据标签、经验回写",
        "entry": "modules/protocol-orchestrator/MODULE.md",
        "steps": [
            "归口（目标形态 / 授权范围 / 期望产物 / 时间盒，落 work/<case>/scope.md）",
            "判型（trio.py plan 打分 + 人工核对否决与跨层信号）",
            "分派（只读命中模块的正文，其余模块一律不读）",
            "兜底（无命中走通用六步；跨层则主链路优先、子流程插检查点）",
        ],
        "checkpoints": [
            "授权未 granted 时只做离线样本，不对真实目标发请求",
            "分派前不读专项正文，一次只加载一个模块正文",
            "跨模块只通过产物文件通信（scope.md / samples/ / out/ / REPORT.md）",
        ],
    },
    "protocol-recovery": {
        "display": "接口协议还原",
        "role": "接口签名 / 加密字段 / token / 防重放 -> 本地可独立运行的纯协议实现",
        "entry": "modules/protocol-recovery/MODULE.md",
        "steps": [
            "Step 0 立案",
            "Step 1 接管环境（浏览器控制 + 抓包代理 + 改包重放）",
            "Step 2 采集样本（2 次成功 + 1 次故意失败）",
            "Step 3 差分定位（多组对比 + 单变量扰动）",
            "Step 4 算法还原（前端 / 包体 / native / 黑盒四选一）",
            "Step 5 逐字节验证（离线 100% + 在线连续 >=12 轮）",
            "Step 6 纯协议固化（不依赖浏览器）",
            "Step 7 迁移复用（采集器 / 差分器 / 还原器 / 验证器）",
        ],
        "checkpoints": [
            "Step 1：能重复触发同一动作并拿到完整请求与响应",
            "Step 2：成功之间、成功与失败之间存在稳定可复现差异",
            "Step 3：写出「校验核心字段 / 输入是什么 / 输出长什么样」",
            "Step 4：任给一组输入能独立算出与服务端一致的值",
            "Step 5：离线 100% 逐字节一致 + 在线连续 N 轮成功",
            "Step 6：关掉浏览器，脚本单独跑通全流程",
        ],
    },
    "captcha-handling": {
        "display": "人机校验对齐",
        "role": "滑块 / 点选 / 字符验证码 / 无感风控 -> 判形态、录 >=3 次、参数化、对照固化",
        "entry": "modules/captcha-handling/MODULE.md",
        "steps": [
            "1 归口（授权 + 问清「每次必现还是偶发」）",
            "2 判型（滑块 / 点选 / 字符 / 无感风控；无感类转环境层）",
            "3 录一次成功交互（>=3 次，取交集）",
            "4 参数化（位移 / 时长 / 轨迹 / 事件 / 顺序）",
            "5 对照与固化（连续 >=10 次无失败才算稳）",
        ],
        "checkpoints": [
            ">=3 次成功录制，取交集而不是取一次",
            "连续 10 次生成轨迹两两不同，且都能过一次",
            "连续 >=10 次无失败才算稳，重试后成功不计入通过",
        ],
    },
}

EXEC_MODULES = ("protocol-recovery", "captcha-handling")

# 哪些否决词属于「跨层」：说明需求同时横跨两个模块，而不是「不需要该模块」
CROSS_LAYER_VETO = {
    "protocol-recovery": ("滑块", "拖拽", "点选", "字符验证码"),
}

MODE_LABELS = {
    "single": "单模块",
    "cross": "跨层（主模块 + 子流程）",
    "all": "三件套全链（--all）",
    "generic": "通用六步兜底",
    "mobile": "移动端/小程序未单独建包，走 mobile-entry 分支",
}


# ---------------------------------------------------------------- 判型

def load_routing(path=ROUTING_JSON):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def score(text, config):
    text = text.lower()
    rows = []
    for name, rules in config["specialties"].items():
        strong = [w for w in rules.get("strong", []) if w.lower() in text]
        weak = [w for w in rules.get("weak", []) if w.lower() in text]
        veto = [w for w in rules.get("veto", []) if w.lower() in text]
        total = 3 * len(strong) + len(weak)
        rows.append(
            {
                "specialty": name,
                "score": 0 if veto else total,
                "raw_score": total,
                "strong": strong,
                "weak": weak,
                "veto": veto,
            }
        )
    return rows


def decide(rows, config):
    order = config["tie_break"]
    alive = [r for r in rows if not r["veto"]]
    if not alive:
        return None, "全部命中否决信号，停下来向用户核实形态，不要硬塞"
    best = max(r["score"] for r in alive)
    if best < config["threshold"]:
        fallback = "generic" if any(r["specialty"] == "generic" for r in alive) else None
        return fallback, "最高分低于阈值 %d，走通用六步兜底" % config["threshold"]
    tied = [r for r in alive if r["score"] == best]
    tied.sort(key=lambda r: order.index(r["specialty"]) if r["specialty"] in order else 99)
    picked = tied[0]["specialty"]
    reason = "得分 %d" % best
    if len(tied) > 1:
        reason += "，与 %s 平票，按 tie_break 取外层优先" % "/".join(
            r["specialty"] for r in tied[1:]
        )
    return picked, reason


def analyze(text, config, force_all=False):
    """返回结构化判型结果：picked / primary / secondary / mode。"""
    rows = score(text, config)
    picked, reason = decide(rows, config)
    by = {r["specialty"]: r for r in rows}
    threshold = config["threshold"]

    result = {
        "picked": picked,
        "reason": reason,
        "rows": rows,
        "primary": None,
        "secondary": [],
        "mode": None,
        "note": "",
    }

    if force_all:
        result["mode"] = "all"
        result["primary"] = "protocol-recovery"
        result["secondary"] = [
            {"module": "protocol-orchestrator", "why": "all", "detail": "调度层（归口 / 判型 / 环境层 / 交付）"},
            {"module": "captcha-handling", "why": "all", "detail": "人机校验对齐（五步）"},
        ]
        result["note"] = "--all 强制三模块全链；某阶段确实不适用时在计划里标 N/A 并写明原因"
        return result

    if picked in EXEC_MODULES:
        result["primary"] = picked
        other = [m for m in EXEC_MODULES if m != picked][0]
        o = by.get(other)
        if o and o["raw_score"] >= threshold:
            if not o["veto"]:
                result["secondary"].append(
                    {"module": other, "why": "co-signal", "detail": "同时达到阈值（%d 分），未命中否决" % o["raw_score"]}
                )
            elif set(o["veto"]) <= set(CROSS_LAYER_VETO.get(other, ())):
                result["secondary"].append(
                    {
                        "module": other,
                        "why": "cross-veto",
                        "detail": "被跨层词 %s 否决，但自身有 %d 分信号，判定为跨层需求" % ("/".join(o["veto"]), o["raw_score"]),
                    }
                )
        result["mode"] = "cross" if result["secondary"] else "single"
    elif picked in ("miniapp-protocol", "native-verify"):
        result["mode"] = "mobile"
        result["note"] = "该专项未单独建包：按 modules/protocol-orchestrator/references/mobile-entry.md 与 routing.md 对应分支执行"
    else:
        result["mode"] = "generic"
        result["note"] = "无专项命中：按 modules/protocol-orchestrator/references/routing.md 第 3 节通用六步兜底"
    return result


# ---------------------------------------------------------------- 渲染

def _module_lines(mod, indent="     "):
    meta = MODULES[mod]
    lines = [
        "%s正文：%s（%s）" % (indent, meta["entry"], meta["display"]),
        "%s步骤：%s" % (indent, " -> ".join(meta["steps"])),
    ]
    if meta.get("checkpoints"):
        lines.append("%s检查点：" % indent)
        for c in meta["checkpoints"]:
            lines.append("%s  - %s" % (indent, c))
    return lines


def render_plan(text, res, config):
    out = []
    out.append("协议还原三件套 · 执行计划")
    snippet = text.strip().replace("\n", " ")
    if len(snippet) > 90:
        snippet = snippet[:90] + "..."
    out.append("需求：%s" % snippet)
    out.append("")
    out.append("一、信号打分（阈值 %d，强 +3 / 弱 +1 / 否决出局）" % config["threshold"])
    for r in sorted(res["rows"], key=lambda r: -r["raw_score"]):
        veto = ("  否决=" + ",".join(r["veto"])) if r["veto"] else ""
        out.append(
            "  %-20s %2d  强 %-24s 弱 %-16s%s"
            % (r["specialty"], r["raw_score"], ",".join(r["strong"]) or "-", ",".join(r["weak"]) or "-", veto)
        )
    out.append("判型结论：%s（%s）" % (res["picked"] or "不分派", res["reason"]))
    out.append("执行模式：%s" % MODE_LABELS[res["mode"]])
    if res["note"]:
        out.append("说明：%s" % res["note"])
    out.append("")
    out.append("二、执行计划")

    # 0 归口（所有模式共用）
    out.append("  0. 归口与授权门（三模块共用，不可跳过）")
    out.append("     写 work/<case>/scope.md（target / owner / authorization / allowed_actions / window）")
    out.append("     authorization 未 granted 只做离线样本，不对真实目标发请求")
    out.append("     参考：modules/protocol-orchestrator/references/case-contract.md")

    if res["mode"] == "all":
        out.append("  A. [调度] protocol-orchestrator（协议还原调度）")
        out += _module_lines("protocol-orchestrator", indent="       ")
        out.append("  B. [还原] protocol-recovery（接口协议还原）")
        out += _module_lines("protocol-recovery", indent="       ")
        out.append("  C. [校验] captcha-handling（人机校验对齐）")
        out += _module_lines("captcha-handling", indent="       ")
        out.append("     B/C 先后按依赖定：校验 token 是签名输入 -> C 先 B 后；签名是校验参数 -> B 先 C 后；")
        out.append("     互不依赖 -> 主链路优先，另一段作为子流程插进检查点；某段不适用标 N/A 并写原因")
    elif res["mode"] in ("single", "cross"):
        primary = res["primary"]
        out.append("  1. [主模块] %s（%s）" % (primary, MODULES[primary]["display"]))
        out += _module_lines(primary, indent="       ")
        step_no = 2
        for sec in res["secondary"]:
            mod = sec["module"]
            label = "调度层" if mod == "protocol-orchestrator" else "子流程"
            out.append("  %d. [%s] %s（%s）-- %s" % (step_no, label, mod, MODULES[mod]["display"], sec["detail"]))
            out.append("       按「主链路优先，另一段插进检查点」：不并行开两个上下文，靠产物文件交接")
            out += _module_lines(mod, indent="       ")
            step_no += 1
    elif res["mode"] == "mobile":
        out.append("  1. [未建专项] 按移动端入口判层（六问）与四形态选交付")
        out.append("     参考：modules/protocol-orchestrator/references/mobile-entry.md")
        out.append("     判层后行为若落在接口签名/校验，再转 modules/protocol-recovery/MODULE.md 的对应分支")
    else:
        out.append("  1. [通用六步兜底] 归口 -> 采集 -> 差分 -> 定位 -> 复现 -> 对齐并固化")
        out.append("     参考：modules/protocol-orchestrator/references/routing.md 第 3 节")
        out.append("     需要细节时再打开 modules/protocol-recovery/MODULE.md（通用六步与其七步同构）")

    n = 2 if res["mode"] in ("single", "cross") else 1
    out.append("  %d. 统一交付（三段契约，三模块共用，缺一段算未完成）" % (n + 1))
    out.append("     第一段 本地运行（不依赖浏览器） -> 第二段 协议回放（限速 / 重试 / 自检） -> 第三段 验收报告")
    out.append("     参考：modules/protocol-orchestrator/references/delivery.md")
    out.append("  %d. 收尾：证据四标签 + journal 回写" % (n + 2))
    out.append("     参考：modules/protocol-orchestrator/references/evidence-labels.md、field-journal.md")
    out.append("")
    out.append("三、铁律提醒")
    out.append("  - 一次只读一个模块正文；跨模块只通过产物文件通信，不靠对话记忆")
    out.append("  - 先离线后在线；一次通过不算通过；熔断优先于完成度（连续 403 / 限制登录 / 实名 -> 立即停机）")
    out.append("  - 每个结论贴证据标签（已观测 / 已推断 / 未验证 / 未知），不把「跑过」写成「验证过」")
    return "\n".join(out)


def build_json(text, res, config):
    plan = [
        {"stage": "0", "module": None, "title": "归口与授权门", "ref": "modules/protocol-orchestrator/references/case-contract.md"},
    ]
    if res["mode"] == "all":
        for tag, mod in (("A", "protocol-orchestrator"), ("B", "protocol-recovery"), ("C", "captcha-handling")):
            plan.append({"stage": tag, "module": mod, "title": MODULES[mod]["display"], "entry": MODULES[mod]["entry"],
                         "steps": MODULES[mod]["steps"], "checkpoints": MODULES[mod].get("checkpoints", [])})
    elif res["mode"] in ("single", "cross"):
        plan.append({"stage": "1", "module": res["primary"], "title": MODULES[res["primary"]]["display"],
                     "entry": MODULES[res["primary"]]["entry"], "steps": MODULES[res["primary"]]["steps"],
                     "checkpoints": MODULES[res["primary"]].get("checkpoints", [])})
        for i, sec in enumerate(res["secondary"], start=2):
            mod = sec["module"]
            plan.append({"stage": str(i), "module": mod, "title": MODULES[mod]["display"],
                         "entry": MODULES[mod]["entry"], "steps": MODULES[mod]["steps"],
                         "checkpoints": MODULES[mod].get("checkpoints", []), "why": sec["why"], "detail": sec["detail"]})
    elif res["mode"] == "mobile":
        plan.append({"stage": "1", "module": None, "title": "移动端入口判层",
                     "ref": "modules/protocol-orchestrator/references/mobile-entry.md"})
    else:
        plan.append({"stage": "1", "module": None, "title": "通用六步兜底",
                     "ref": "modules/protocol-orchestrator/references/routing.md"})
    plan.append({"stage": "D", "module": None, "title": "统一交付（三段契约）",
                 "ref": "modules/protocol-orchestrator/references/delivery.md"})
    return {
        "text": text,
        "picked": res["picked"],
        "reason": res["reason"],
        "mode": res["mode"],
        "primary": res["primary"],
        "secondary": res["secondary"],
        "note": res["note"],
        "rows": res["rows"],
        "plan": plan,
        "root": str(ROOT),
    }


# ---------------------------------------------------------------- 命令

def cmd_plan(argv):
    as_json = "--json" in argv
    force_all = "--all" in argv
    args = [a for a in argv if a not in ("--json", "--all")]
    if "--file" in args:
        i = args.index("--file")
        text = Path(args[i + 1]).read_text(encoding="utf-8")
    else:
        text = " ".join(args) if args else sys.stdin.read()
    if not text.strip():
        print("需要一段需求原文（命令行参数、--file 或 stdin）", file=sys.stderr)
        return 2
    config = load_routing()
    res = analyze(text, config, force_all=force_all)
    if as_json:
        print(json.dumps(build_json(text, res, config), ensure_ascii=False, indent=2))
    else:
        print(render_plan(text, res, config))
    return 0


def cmd_list():
    print("内置模块（%s）" % MODULES_DIR)
    for name, meta in MODULES.items():
        d = MODULES_DIR / name
        n = sum(1 for _ in d.rglob("*") if _.is_file()) if d.is_dir() else 0
        print("  %-22s %-8s %2d 个文件  %s" % (name, meta["display"], n, meta["entry"]))
        print("      %s" % meta["role"])
    print("  %-22s %-8s        %s" % ("(generic)", "通用兜底", "modules/protocol-orchestrator/references/routing.md 第 3 节"))
    return 0


def _read_frontmatter(path):
    try:
        raw = path.read_text(encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        return None, "读取失败: %s" % e
    if not raw.startswith("---"):
        return None, "开头不是 --- 包裹的 frontmatter"
    m = re.match(r"^---\s*\n([\s\S]*?)\n---\s*(?:\n|$)", raw)
    if not m:
        return None, "frontmatter 未闭合"
    meta = {}
    for line in m.group(1).split("\n"):
        if ":" in line and not line.startswith((" ", "\t")):
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip().strip('"').strip("'")
    return meta, None


def cmd_check():
    results = []

    def add(name, ok, detail):
        results.append((name, ok, detail))
        print("[%s] %s: %s" % ("PASS" if ok else "FAIL", name, detail))

    # 1. 顶层 SKILL.md
    meta, err = _read_frontmatter(ROOT / "SKILL.md")
    if meta is None:
        add("SKILL.md", False, err)
    else:
        ok = meta.get("name") == "protocol-trio" and len(meta.get("description", "")) >= 30
        add("SKILL.md", ok, "name=%s, description %d 字" % (meta.get("name"), len(meta.get("description", ""))))

    # 2. 三个模块
    for name in MODULES:
        d = MODULES_DIR / name
        entry = d / "MODULE.md"
        if not entry.is_file():
            add("module:%s" % name, False, "缺少 %s" % entry.relative_to(ROOT))
            continue
        m, e = _read_frontmatter(entry)
        if m is None:
            add("module:%s" % name, False, e)
        else:
            ok = m.get("name") == name
            add("module:%s" % name, ok, "MODULE.md name=%s, 文件 %d 个" % (m.get("name"), sum(1 for _ in d.rglob("*") if _.is_file())))

    # 3. 脚本内存编译（不落 __pycache__）
    bad = []
    count = 0
    for p in sorted(MODULES_DIR.rglob("*.py")) + [ROOT / "scripts" / "trio.py"]:
        count += 1
        try:
            compile(p.read_text(encoding="utf-8"), str(p), "exec")
        except Exception as e:  # noqa: BLE001
            bad.append("%s: %s" % (p.relative_to(ROOT), e))
    add("compile", not bad, "%d 个 .py 语法通过" % count if not bad else "; ".join(bad))

    # 4. 关键脚本冒烟（子进程只读，禁止写字节码）
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")

    def run(script, args, timeout=30):
        return subprocess.run(
            [sys.executable, str(script)] + args,
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, env=env,
        )

    try:
        r = run(MODULES_DIR / "protocol-orchestrator" / "scripts" / "route.py", ["滑块验证码过不去，接口签名 x-argus 对不上"])
        ok = r.returncode == 0 and "captcha-handling" in r.stdout
        add("smoke:route.py", ok, "示例输入判型 " + ("captcha-handling" if ok else "异常: " + (r.stdout or r.stderr).strip()[:80]))
    except Exception as e:  # noqa: BLE001
        add("smoke:route.py", False, "执行异常: %s" % e)

    for rel in ("protocol-recovery/scripts/sample_diff.py", "protocol-recovery/scripts/sign_verify.py"):
        p = MODULES_DIR / rel
        try:
            r = run(p, ["--help"])
            add("smoke:%s" % Path(rel).name, r.returncode == 0, "--help 退出码 %s" % r.returncode)
        except Exception as e:  # noqa: BLE001
            add("smoke:%s" % Path(rel).name, False, "执行异常: %s" % e)

    # 5. 关键资源存在
    must_exist = [
        "modules/protocol-recovery/assets/protocol_client_template.py",
        "modules/captcha-handling/references/forms.md",
        "modules/captcha-handling/references/diagnostics.md",
        "modules/protocol-orchestrator/references/routing.json",
        "modules/protocol-orchestrator/references/delivery.md",
        "modules/protocol-orchestrator/references/env-layer.md",
        "modules/protocol-orchestrator/references/case-contract.md",
        "modules/protocol-orchestrator/references/evidence-labels.md",
        "modules/protocol-orchestrator/references/field-journal.md",
        "references/pipeline.md",
        "references/modules.md",
    ]
    missing = [m for m in must_exist if not (ROOT / m).is_file()]
    add("assets", not missing, "关键资源齐全" if not missing else "缺少: " + ", ".join(missing))

    # 6. 缓存卫生（只告警不判失败）
    pycache = [p for p in ROOT.rglob("__pycache__") if p.is_dir()]
    if pycache:
        print("[WARN] 残留 __pycache__: %s" % ", ".join(str(p.relative_to(ROOT)) for p in pycache))

    failed = sum(1 for _, ok, _ in results if not ok)
    print("=" * 48)
    print("汇总：%d 项通过，%d 项失败" % (len(results) - failed, failed))
    return 0 if failed == 0 else 1


def main(argv):
    if len(argv) < 2 or argv[1] in ("-h", "--help"):
        print(__doc__.strip())
        return 0
    cmd = argv[1]
    if cmd == "plan":
        return cmd_plan(argv[2:])
    if cmd == "list":
        return cmd_list()
    if cmd == "check":
        return cmd_check()
    print("未知子命令: %s（可用: plan / list / check）" % cmd, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
