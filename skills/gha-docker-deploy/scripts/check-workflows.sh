#!/usr/bin/env bash
# 自检 .github/workflows：YAML 能否解析、触发条件、job/step 结构，以及几条关键防护项。
#
#   sh check-workflows.sh                  # 默认检查 .github/workflows
#   sh check-workflows.sh path/to/workflows
#
# 依赖：python3 + pyyaml（pip install pyyaml）
set -euo pipefail

DIR="${1:-.github/workflows}"
[ -d "$DIR" ] || { echo "找不到目录：$DIR"; exit 1; }

python3 - "$DIR" <<'PY'
import sys, os, glob

try:
    import yaml
except ImportError:
    print("需要 pyyaml：pip install pyyaml")
    sys.exit(2)

d = sys.argv[1]
files = sorted(glob.glob(os.path.join(d, '*.yml')) + glob.glob(os.path.join(d, '*.yaml')))
if not files:
    print(f"{d} 下没有 workflow 文件")
    sys.exit(1)

problems = []

for f in files:
    name = os.path.basename(f)
    print(f"\n=== {name} ===")
    try:
        wf = yaml.safe_load(open(f, encoding='utf-8'))
    except Exception as e:
        print(f"  ❌ YAML 解析失败: {e}")
        problems.append(f"{name}: YAML 语法错误")
        continue
    if not isinstance(wf, dict):
        print("  ❌ 不是合法的 workflow 结构")
        problems.append(f"{name}: 结构异常")
        continue

    # 注意：YAML 1.1 会把裸 on 解析成布尔 True
    triggers = wf.get('on', wf.get(True, {}))
    if isinstance(triggers, str):
        tlist, tdict = [triggers], {}
    elif isinstance(triggers, list):
        tlist, tdict = triggers, {}
    elif isinstance(triggers, dict):
        tlist, tdict = list(triggers.keys()), triggers
    else:
        tlist, tdict = [], {}
    print("  触发:", ", ".join(tlist) or "未声明")

    conc = wf.get('concurrency')
    if isinstance(conc, dict):
        print(f"  并发组: {conc.get('group')} (cancel-in-progress={conc.get('cancel-in-progress')})")
    elif conc:
        print(f"  并发组: {conc}")

    if 'push' in tlist:
        push = tdict.get('push') or {}
        ig = push.get('paths-ignore') or []
        if '.github/**' not in ig:
            print("  · paths-ignore 未包含 .github/**（改 CI 会白跑一次镜像构建）")

    for job_name, job in (wf.get('jobs') or {}).items():
        steps = job.get('steps') or []
        print(f"  job {job_name}: runs-on={job.get('runs-on')} steps={len(steps)}")
        if job.get('timeout-minutes') is None:
            problems.append(f"{name}:{job_name} 没设 timeout-minutes（runner 卡住会占满 6 小时）")
        for s in steps:
            if not isinstance(s, dict):
                continue
            if str(s.get('uses', '')).startswith('actions/checkout'):
                if s.get('timeout-minutes'):
                    print(f"    ✓ checkout 有 timeout-minutes={s['timeout-minutes']}")
                else:
                    print("    · checkout 未设 timeout-minutes（网络抽风时会干等 6 分钟以上）")

print()
if problems:
    print("需要处理：")
    for p in problems:
        print(" -", p)
    sys.exit(1)

print("✅ 全部 workflow 解析通过")
PY
