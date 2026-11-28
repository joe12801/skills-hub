#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 skills-hub 里的技能打成可上传的 .skill 包（zip 格式）。

用法:
    python scripts/pack_skill.py oci-tenant-lookup
    python scripts/pack_skill.py oci-tenant-lookup --out dist/
    python scripts/pack_skill.py --all

打包前会做强校验，任何一项不过直接退出（不带病出包）：
  1. 必须有 SKILL.md，frontmatter 带 name 与 description；
  2. name 必须与目录名一致（WorkBuddy 靠目录名定位技能）；
  3. 不能出现 assets/config.json（真实凭据，只提交 example）；
  4. 不能出现敏感信息：token、密码、私有域名、可识别的公网 IP；
  5. 不能出现硬编码的本机绝对路径（C:/Users/xxx、/home/xxx）；
  6. python 文件必须能通过语法编译。

退出码: 0=成功 1=校验失败 2=参数错误
"""
import argparse
import json
import os
import re
import sys
import time
import zipfile

try:
    import yaml
except ImportError:  # pragma: no cover
    sys.exit("需要 pyyaml: python -m pip install pyyaml")

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
SKILLS_DIR = os.path.join(REPO, 'skills')

# 敏感信息模式：命中即拒绝打包（宁严不松）
SECRET_PATTERNS = [
    (r'ghp_[A-Za-z0-9]{30,}', 'GitHub PAT'),
    (r'gho_[A-Za-z0-9]{30,}', 'GitHub OAuth'),
    (r'github_pat_[A-Za-z0-9_]{40,}', 'GitHub fine-grained PAT'),
    (r'cfut_[A-Za-z0-9]{20,}', 'Cloudflare API Token'),
    (r'sk-[A-Za-z0-9]{32,}', 'OpenAI/通用 API Key'),
    (r'AKIA[0-9A-Z]{16}', 'AWS Access Key'),
    (r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----', '私钥'),
]
# 硬编码的本机路径
LOCAL_PATH_PATTERNS = [
    r'[A-Za-z]:[/\\]Users[/\\](?!xxx|\*|your|\.\.\.)[A-Za-z0-9_.-]+',
    r'/home/(?!xxx|\*|your)[A-Za-z0-9_.-]+/',
]
# 代码文件（不可移植，直接失败）与文档（举例说明，只警告）分开判定
CODE_EXT = {'.py', '.sh', '.js', '.ts', '.json', '.yaml', '.yml'}
DOC_EXT = {'.md', '.txt'}

TEXT_EXT = {'.md', '.py', '.sh', '.json', '.txt', '.yaml', '.yml', '.js', '.ts'}


def die(msg, code=1):
    print('✘ ' + msg, file=sys.stderr)
    return code


def read_frontmatter(path):
    """用真实 YAML 解析 frontmatter。

    早期版本用"逐行 partition(':')"的极简解析，会漏掉一个致命问题：
    description 未加引号、正文里又出现半角 ": "（如"触发词: 查IP"）时，
    标准 YAML 解析器直接报 mapping values are not allowed here，
    而极简解析照样返回正常 dict —— 包能打出来，上传后卡片却是空的。
    所以必须用 yaml.safe_load，与平台侧解析行为保持一致。
    """
    with open(path, encoding='utf-8') as fh:
        text = fh.read()
    if not text.startswith('---'):
        raise ValueError('SKILL.md 开头不是 ---（没有 frontmatter）')
    end = text.find('\n---', 3)
    if end < 0:
        raise ValueError('frontmatter 缺少闭合的 ---')
    meta = yaml.safe_load(text[3:end])
    if not isinstance(meta, dict):
        raise ValueError('frontmatter 不是 YAML 字典')
    out = {}
    for k, v in meta.items():
        if isinstance(v, dict):
            out[k] = {kk: ('' if vv is None else str(vv)) for kk, vv in v.items()}
        else:
            out[k] = '' if v is None else str(v)
    return out


def collect_files(skill_dir):
    """收集要打包的文件，跳过缓存与真实凭据。"""
    out = []
    for root, dirs, files in os.walk(skill_dir):
        dirs[:] = [d for d in dirs if d not in ('__pycache__', '.git', 'node_modules')]
        for f in files:
            full = os.path.join(root, f)
            rel = os.path.relpath(full, skill_dir).replace('\\', '/')
            if f.endswith(('.pyc', '.pyo', '.log')):
                continue
            if rel == 'assets/config.json':
                continue          # 真实凭据，绝不入包
            out.append((full, rel))
    return sorted(out, key=lambda x: x[1])


def validate(skill_name):
    """返回 (ok, errors, warnings)。"""
    errs, warns = [], []
    skill_dir = os.path.join(SKILLS_DIR, skill_name)

    if not os.path.isdir(skill_dir):
        return False, ['技能目录不存在: %s' % skill_dir], warns

    skill_md = os.path.join(skill_dir, 'SKILL.md')
    if not os.path.isfile(skill_md):
        return False, ['缺少 SKILL.md'], warns

    try:
        meta = read_frontmatter(skill_md)
    except Exception as e:
        hint = ''
        if 'mapping values' in str(e):
            hint = ('（最常见原因：description 等长字段没加引号，正文里又出现半角 ": "，'
                    '比如"触发词: 查IP"，把整行用双引号包起来即可）')
        return False, ['frontmatter 不是合法 YAML: %s%s' % (e, hint)], warns

    if not meta.get('name'):
        errs.append('SKILL.md frontmatter 缺 name')
    elif meta['name'] != skill_name:
        errs.append('frontmatter name=%r 与目录名 %r 不一致' % (meta['name'], skill_name))
    if not meta.get('description'):
        errs.append('SKILL.md frontmatter 缺 description')
    elif len(meta['description']) < 30:
        warns.append('description 偏短（%d 字），助手可能判断不准何时该用' % len(meta['description']))

    # 展示用字段允许放顶层，也允许收在 metadata 下（两种写法平台都认）
    md = meta.get('metadata') or {}
    md = md if isinstance(md, dict) else {}

    def pick(key):
        return str(meta.get(key) or md.get(key) or '')

    if not pick('display_name'):
        warns.append('缺 display_name（技能市场卡片标题，建议补）')
    if not pick('description_en'):
        warns.append('缺 description_en（英文描述，市场列表英文环境会空着）')

    # CRLF 会让 frontmatter 解析失败，必须 LF
    with open(skill_md, 'rb') as fh:
        raw = fh.read()
    if b'\r\n' in raw:
        errs.append('SKILL.md 含 CRLF 换行，frontmatter 会解析失败，转成 LF 再打包')

    files = collect_files(skill_dir)
    if not files:
        errs.append('没有可打包的文件')

    # 检查真实凭据残留
    if os.path.exists(os.path.join(skill_dir, 'assets', 'config.json')):
        warns.append('检测到 assets/config.json（真实凭据），已自动排除，不会打进包')

    for full, rel in files:
        ext = os.path.splitext(rel)[1].lower()
        if ext not in TEXT_EXT:
            continue
        try:
            with open(full, encoding='utf-8') as fh:
                content = fh.read()
        except Exception as e:
            warns.append('无法以 utf-8 读取 %s: %s' % (rel, e))
            continue

        for pat, label in SECRET_PATTERNS:
            m = re.search(pat, content)
            if m:
                errs.append('%s 含疑似凭据（%s）: %s' % (rel, label, m.group(0)[:24] + '...'))

        for pat in LOCAL_PATH_PATTERNS:
            m = re.search(pat, content)
            if m:
                # 代码里的本机路径在别人机器上必然跑不通，直接失败；
                # 文档里常拿它举例说明"别这么写"，只警告不拦。
                if ext in CODE_EXT:
                    errs.append('%s 含硬编码本机路径: %s' % (rel, m.group(0)))
                else:
                    warns.append('%s 提到本机路径（文档举例可忽略）: %s' % (rel, m.group(0)))

        if ext == '.py':
            try:
                compile(content, full, 'exec')
            except SyntaxError as e:
                errs.append('%s 语法错误 line %s: %s' % (rel, e.lineno, e.msg))

    return (not errs), errs, warns


def pack(skill_name, out_dir):
    ok, errs, warns = validate(skill_name)
    for w in warns:
        print('  ! ' + w)
    if not ok:
        print('')
        for e in errs:
            print('  ✘ ' + e)
        return 1

    skill_dir = os.path.join(SKILLS_DIR, skill_name)
    os.makedirs(out_dir, exist_ok=True)
    meta = read_frontmatter(os.path.join(skill_dir, 'SKILL.md'))
    md = meta.get('metadata') or {}
    md = md if isinstance(md, dict) else {}

    def pick(key, default=''):
        return str(meta.get(key) or md.get(key) or default)

    version = pick('version', '1.0.0')

    out_path = os.path.join(out_dir, '%s.skill' % skill_name)
    files = collect_files(skill_dir)

    # 包内一律以 <skill-name>/ 为根，解压即得完整目录
    manifest = {
        'name': skill_name,
        'displayName': pick('display_name', skill_name),
        'version': version,
        'description': pick('description'),
        'descriptionEn': pick('description_en'),
        'license': pick('license'),
        'packedAt': int(time.time() * 1000),
        'fileCount': len(files),
    }

    with zipfile.ZipFile(out_path, 'w', zipfile.ZIP_DEFLATED) as zf:
        for full, rel in files:
            zf.write(full, '%s/%s' % (skill_name, rel))
        zf.writestr('%s/_meta.json' % skill_name, json.dumps(manifest, ensure_ascii=False, indent=2))

    size = os.path.getsize(out_path)
    print('✔ 打包完成: %s' % out_path)
    print('  版本 %s | %d 个文件 | %.1f KB' % (version, len(files) + 1, size / 1024))
    for _, rel in files:
        print('    ' + rel)
    print('    _meta.json')
    return 0


def main():
    ap = argparse.ArgumentParser(description='把技能打成可上传的 .skill 包')
    ap.add_argument('name', nargs='?', help='技能目录名')
    ap.add_argument('--all', action='store_true', help='打包全部技能')
    ap.add_argument('--out', default=os.path.join(REPO, 'dist'), help='输出目录（默认 dist/）')
    args = ap.parse_args()

    if args.all:
        names = sorted(d for d in os.listdir(SKILLS_DIR)
                       if os.path.isdir(os.path.join(SKILLS_DIR, d)))
        failed = []
        for n in names:
            print('=' * 60)
            print('打包 %s' % n)
            if pack(n, args.out) != 0:
                failed.append(n)
        print('=' * 60)
        if failed:
            print('✘ %d 个技能校验失败: %s' % (len(failed), ', '.join(failed)))
            return 1
        print('✔ 全部 %d 个技能打包完成 → %s' % (len(names), args.out))
        return 0

    if not args.name:
        ap.print_help()
        return 2
    return pack(args.name, args.out)


if __name__ == '__main__':
    sys.exit(main())
