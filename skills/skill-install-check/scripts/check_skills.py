#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""检查本机已安装的技能是否真的装好了（只读，不修改技能目录）。

用法:
    python3 scripts/check_skills.py
    python3 scripts/check_skills.py protocol-orchestrator protocol-recovery captcha-handling
    python3 scripts/check_skills.py --dir ~/.workbuddy/skills --json

检查项:
  1. 技能目录存在（软链接需能解析到目录）
  2. SKILL.md 存在
  3. frontmatter 合法: 顶层 name 与目录名一致、顶层 description 非空
     （平台只从顶层读 name/description/description_zh/description_en）
  4. SKILL.md 为 LF 换行（CRLF 会让 frontmatter 解析失败）
  5. 目录内 .py 语法通过（内存 compile()，不往技能目录写 __pycache__）
  6. 已登记技能的冒烟测试（protocol-orchestrator 的 route.py 判型、protocol-trio 的 trio.py check）
  7. 卫生检查: 技能目录里残留 __pycache__ 只告警，不判失败

退出码: 0=全部通过, 1=有失败项, 2=参数或技能目录错误
"""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

try:
    import yaml  # 可选：有就按平台的严格 YAML 规则解析 frontmatter
except ImportError:  # pragma: no cover
    yaml = None

FM_RE = re.compile(r'^---\s*\r?\n([\s\S]*?)\r?\n---\s*(?:\r?\n|$)')
TOP_LEVEL_FIELDS = ('name', 'description', 'description_zh', 'description_en')
SKIP_DIRS = {'__pycache__', '.git', 'node_modules', 'dist', '.venv', 'venv'}
MAX_DESC_MIN = 30

# 冒烟测试登记表：技能名 -> 函数(skill_dir) -> (ok: bool, detail: str)
# 只登记确定无副作用、输出可断言的脚本；其余技能不做冒烟（SKIP）。
SMOKE_TESTS = {}


def smoke_protocol_orchestrator(skill_dir):
    """route.py --help 可跑，且示例输入判型到 captcha-handling。"""
    route = skill_dir / 'scripts' / 'route.py'
    if not route.is_file():
        return False, '缺少 scripts/route.py'
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
    base = [sys.executable, str(route)]
    try:
        r1 = subprocess.run(base + ['--help'], capture_output=True, text=True,
                            encoding='utf-8', errors='replace', timeout=30, env=env)
        if r1.returncode != 0:
            return False, '--help 退出码 %s' % r1.returncode
        r2 = subprocess.run(base + ['滑块验证码过不去，接口签名 x-argus 对不上'],
                            capture_output=True, text=True,
                            encoding='utf-8', errors='replace', timeout=30, env=env)
    except Exception as e:  # 超时、解释器异常等
        return False, '执行异常: %s' % e
    if r2.returncode != 0:
        return False, '判型退出码 %s' % r2.returncode
    lines = [l.strip() for l in (r2.stdout or '').splitlines() if '结论：' in l]
    if not lines:
        return False, '未输出「结论：」'
    if 'captcha-handling' not in lines[0]:
        return False, '判型异常: %s' % lines[0]
    return True, 'route.py 判型正常（%s）' % lines[0]


SMOKE_TESTS['protocol-orchestrator'] = smoke_protocol_orchestrator


def smoke_protocol_trio(skill_dir):
    """trio.py check 全过（9 项），且 plan 示例输入判型到 captcha-handling。"""
    trio = skill_dir / 'scripts' / 'trio.py'
    if not trio.is_file():
        return False, '缺少 scripts/trio.py'
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
    base = [sys.executable, str(trio)]
    try:
        r1 = subprocess.run(base + ['check'], capture_output=True, text=True,
                            encoding='utf-8', errors='replace', timeout=60, env=env)
        if r1.returncode != 0:
            return False, 'trio.py check 退出码 %s' % r1.returncode
        r2 = subprocess.run(base + ['plan', '滑块验证码过不去，接口签名 x-argus 对不上'],
                            capture_output=True, text=True,
                            encoding='utf-8', errors='replace', timeout=30, env=env)
    except Exception as e:  # 超时、解释器异常等
        return False, '执行异常: %s' % e
    if r2.returncode != 0:
        return False, '判型退出码 %s' % r2.returncode
    lines = [l.strip() for l in (r2.stdout or '').splitlines() if '判型结论' in l]
    if not lines:
        return False, '未输出「判型结论」'
    if 'captcha-handling' not in lines[0]:
        return False, '判型异常: %s' % lines[0]
    return True, 'trio.py 自检与判型正常（%s）' % lines[0]


SMOKE_TESTS['protocol-trio'] = smoke_protocol_trio


def resolve_skills_dir(explicit):
    """定位技能目录：--dir > 环境变量 > 常见默认目录。"""
    if explicit:
        return Path(explicit).expanduser()
    for env in ('WORKBUDDY_SKILLS_DIR', 'CODEBUDDY_SKILLS_DIR'):
        v = os.environ.get(env)
        if v:
            return Path(v).expanduser()
    home = Path.home()
    for cand in (home / '.workbuddy' / 'skills', home / '.codebuddy' / 'skills'):
        if cand.is_dir():
            return cand
    return home / '.workbuddy' / 'skills'


def read_frontmatter(skill_md):
    """返回 (meta, nested_meta, error)。优先用 yaml 严格解析，没有则用行解析兜底。"""
    text = skill_md.read_text(encoding='utf-8', errors='replace').lstrip('\ufeff')
    m = FM_RE.match(text)
    if not m:
        return None, {}, 'SKILL.md 开头不是 --- 包裹的 frontmatter'
    block = m.group(1)
    if yaml is not None:
        try:
            data = yaml.safe_load(block)
        except Exception as e:
            return None, {}, 'frontmatter 不是合法 YAML: %s' % e
        if not isinstance(data, dict):
            return None, {}, 'frontmatter 不是 YAML 字典'
        meta = {}
        nested = {}
        for k, v in data.items():
            if isinstance(v, dict):
                nested[k] = {kk: ('' if vv is None else str(vv)) for kk, vv in v.items()}
                meta[k] = nested[k]
            else:
                meta[k] = '' if v is None else str(v)
        return meta, nested, None

    # 无 pyyaml 时的轻量兜底：只认顶格 key，够判断 name/description 是否在顶层
    meta, nested, cur = {}, {}, None
    for line in block.splitlines():
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        if re.match(r'^[A-Za-z_][A-Za-z0-9_-]*:', line):
            k, _, v = line.partition(':')
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in '"\'':
                v = v[1:-1]
            meta[k] = v
            cur = k
        elif line.startswith((' ', '\t')) and cur:
            sub = line.strip().split(':', 1)
            if len(sub) == 2:
                nested.setdefault(cur, {})[sub[0].strip()] = sub[1].strip().strip('"\'')
    return meta, nested, None


def iter_py_files(skill_dir):
    for root, dirs, files in os.walk(skill_dir):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for f in sorted(files):
            if f.endswith('.py'):
                yield Path(root) / f


def count_files(skill_dir):
    n = 0
    for root, dirs, files in os.walk(skill_dir):
        dirs[:] = [d for d in dirs if d not in ('__pycache__', '.git')]
        n += len(files)
    return n


def has_pycache(skill_dir):
    for root, dirs, _ in os.walk(skill_dir):
        if '__pycache__' in dirs:
            return True
    return False


def check_skill(name, skills_dir):
    """返回 dict: name, path, ok, checks=[{name,status,detail}]"""
    skill_dir = skills_dir / name
    checks = []

    def add(cid, status, detail):
        checks.append({'name': cid, 'status': status, 'detail': detail})

    # 1) 目录存在（区分普通目录 / 软链 / 断链）
    if not os.path.lexists(skill_dir):
        add('dir', 'FAIL', '技能目录不存在: %s' % skill_dir)
        return {'name': name, 'path': str(skill_dir), 'ok': False, 'checks': checks}
    if skill_dir.is_symlink() and not skill_dir.is_dir():
        add('dir', 'FAIL', '软链接断链: %s' % skill_dir)
        return {'name': name, 'path': str(skill_dir), 'ok': False, 'checks': checks}
    if not skill_dir.is_dir():
        add('dir', 'FAIL', '不是目录: %s' % skill_dir)
        return {'name': name, 'path': str(skill_dir), 'ok': False, 'checks': checks}
    link_note = '（软链 → %s）' % skill_dir.resolve() if skill_dir.is_symlink() else ''
    add('dir', 'PASS', '目录存在，%d 个文件%s' % (count_files(skill_dir), link_note))

    # 2) SKILL.md 存在
    skill_md = skill_dir / 'SKILL.md'
    if not skill_md.is_file():
        add('skill_md', 'FAIL', '缺少 SKILL.md')
        return {'name': name, 'path': str(skill_dir), 'ok': False, 'checks': checks}
    add('skill_md', 'PASS', 'SKILL.md 存在')

    # 3) frontmatter
    meta, nested, err = read_frontmatter(skill_md)
    if err:
        add('frontmatter', 'FAIL', err)
    else:
        problems = []
        fm_name = (meta.get('name') or '').strip()
        fm_desc = (meta.get('description') or '').strip()
        if not fm_name:
            problems.append('缺顶层 name')
        elif fm_name != name:
            problems.append('name=%r 与目录名不一致' % fm_name)
        if not fm_desc:
            problems.append('缺顶层 description')
        elif len(fm_desc) < MAX_DESC_MIN:
            problems.append('description 偏短（%d 字 < %d）' % (len(fm_desc), MAX_DESC_MIN))
        md = nested.get('metadata') or {}
        for field in ('description_zh', 'description_en'):
            if not meta.get(field) and md.get(field):
                problems.append('%s 放在 metadata 下（平台只读顶层）' % field)
        if problems:
            add('frontmatter', 'FAIL', '；'.join(problems))
        else:
            add('frontmatter', 'PASS', 'frontmatter 正常（name=%s, description %d 字）'
                % (fm_name, len(fm_desc)))

    # 4) LF 换行
    raw = skill_md.read_bytes()
    if b'\r\n' in raw:
        add('lf', 'FAIL', 'SKILL.md 含 CRLF 换行，需转成 LF')
    else:
        add('lf', 'PASS', 'SKILL.md 为 LF 换行')

    # 5) Python 语法（内存 compile，不落盘）
    py_files = list(iter_py_files(skill_dir))
    if not py_files:
        add('py_syntax', 'SKIP', '目录内没有 .py 脚本')
    else:
        bad = []
        for f in py_files:
            try:
                compile(f.read_text(encoding='utf-8'), str(f), 'exec')
            except Exception as e:
                bad.append('%s: %s' % (f.relative_to(skill_dir).as_posix(), e))
        if bad:
            add('py_syntax', 'FAIL', '；'.join(bad))
        else:
            add('py_syntax', 'PASS', 'Python 语法通过（%d 个）' % len(py_files))

    # 6) 冒烟测试
    smoke = SMOKE_TESTS.get(name)
    if smoke is None:
        add('smoke', 'SKIP', '未登记冒烟测试（只做静态检查）')
    else:
        ok, detail = smoke(skill_dir)
        add('smoke', 'PASS' if ok else 'FAIL', detail)

    # 7) 卫生检查
    if has_pycache(skill_dir):
        add('hygiene', 'WARN', '目录内有 __pycache__ 残留（不影响加载，建议清理）')
    else:
        add('hygiene', 'PASS', '无 __pycache__ 残留')

    ok = all(c['status'] != 'FAIL' for c in checks)
    return {'name': name, 'path': str(skill_dir), 'ok': ok, 'checks': checks}


def scan_installed(skills_dir):
    """全量扫描：返回 (技能名列表, 跳过的非技能目录列表)。

    判定为技能目录: 子目录（或软链）根下有 SKILL.md，或软链已断链（交给检查报错）。
    其余普通目录（dist、tools、备份目录等）视为非技能目录跳过，并在汇总里列出。
    """
    targets, skipped = [], []
    for p in sorted(skills_dir.iterdir(), key=lambda x: x.name.lower()):
        if p.name.startswith('.'):
            continue
        if p.is_symlink() and not p.exists():
            targets.append(p.name)          # 断链，交给 check_skill 报 FAIL
            continue
        if not p.is_dir():
            continue
        if p.name.endswith('__skillhub'):
            skipped.append(p.name)          # 客户端备份目录
            continue
        if (p / 'SKILL.md').is_file():
            targets.append(p.name)
        else:
            skipped.append(p.name)
    return targets, skipped


def main():
    ap = argparse.ArgumentParser(
        description='检查本机已安装技能是否完整可用（只读检查，不修改技能目录）')
    ap.add_argument('skills', nargs='*', help='要检查的技能名；省略则扫描技能目录下全部技能')
    ap.add_argument('--dir', help='技能目录（默认依次取 $WORKBUDDY_SKILLS_DIR、$CODEBUDDY_SKILLS_DIR、'
                                  '~/.workbuddy/skills、~/.codebuddy/skills）')
    ap.add_argument('--json', action='store_true', help='输出机器可读 JSON')
    args = ap.parse_args()

    skills_dir = resolve_skills_dir(args.dir)
    if not skills_dir.is_dir():
        print('技能目录不存在: %s' % skills_dir, file=sys.stderr)
        print('可用 --dir 指定，或设置环境变量 WORKBUDDY_SKILLS_DIR。', file=sys.stderr)
        return 2

    skipped = []
    if args.skills:
        targets = args.skills
    else:
        targets, skipped = scan_installed(skills_dir)
    if not targets:
        print('技能目录下没有找到技能（无 SKILL.md）: %s' % skills_dir, file=sys.stderr)
        if skipped:
            print('跳过的非技能目录: %s' % '、'.join(skipped), file=sys.stderr)
        return 2

    results = [check_skill(n, skills_dir) for n in targets]

    passed = sum(1 for r in results for c in r['checks'] if c['status'] == 'PASS')
    failed = sum(1 for r in results for c in r['checks'] if c['status'] == 'FAIL')
    warned = sum(1 for r in results for c in r['checks'] if c['status'] == 'WARN')
    bad_skills = [r['name'] for r in results if not r['ok']]

    summary = {
        'skills_dir': str(skills_dir),
        'skills_checked': len(results),
        'passed': passed,
        'failed': failed,
        'warnings': warned,
        'failed_skills': bad_skills,
        'skipped_non_skill': skipped,
        'ok': failed == 0,
    }

    if args.json:
        print(json.dumps({'summary': summary, 'results': results},
                         ensure_ascii=False, indent=2))
        return 0 if failed == 0 else 1

    print('技能目录: %s' % skills_dir)
    print()
    for r in results:
        print('== %s ==' % r['name'])
        for c in r['checks']:
            print('  [%s] %s' % (c['status'], c['detail']))
        print()

    print('=' * 40)
    if skipped:
        print('跳过 %d 个非技能目录（无 SKILL.md 或为备份目录）: %s'
              % (len(skipped), '、'.join(skipped)))
    print('汇总：检查 %d 个技能，通过 %d 项，失败 %d 项，警告 %d 项'
          % (len(results), passed, failed, warned))
    if failed == 0:
        print('结论：静态检查全部通过。文件层已就绪；能否被加载请在重启后的新会话用触发语实测。')
        return 0
    print('结论：%d 个技能未通过（%s），按上面的 [FAIL] 排查。'
          % (len(bad_skills), '、'.join(bad_skills)))
    return 1


if __name__ == '__main__':
    sys.exit(main())
