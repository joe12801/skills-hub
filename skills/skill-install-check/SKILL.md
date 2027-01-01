---
name: skill-install-check
display_name: "技能安装自检"
description: "检查本机已安装的 WorkBuddy / CodeBuddy 技能是否真的装好了：按「目录存在 → SKILL.md 存在 → frontmatter 合法（顶层 name 与目录名一致、description 非空、LF 换行）→ 脚本语法通过 → 冒烟可跑」逐层核验，并明确区分「文件在」「已启用」「能触发」三层状态；支持检查指定技能或全量扫描，只读不改技能目录，退出码 0/1 可直接接 CI。当用户说「确认这个技能装上了吗」「重启后怎么验证技能」「三件套装好了没」「技能列表里没有」「自检一下已安装技能」「check 一下技能」时使用。不适用于安装、卸载、修复技能本身（用 install.sh、上传 zip 或技能设置页开关）。"
description_zh: "已安装技能自检：目录、SKILL.md、frontmatter（顶层 name/description、LF）、脚本语法、冒烟逐层核验，只读不改技能目录，区分「文件在 / 已启用 / 能触发」三层，退出码可接 CI。"
description_en: "Verify installed WorkBuddy / CodeBuddy skills layer by layer: directory, SKILL.md frontmatter (top-level name/description, LF), Python syntax and smoke tests, read-only with CI-friendly exit codes."
---

# 技能安装自检

## 一句话

装完技能别靠感觉：先跑静态自检拿证据，再到新会话用触发语实测能不能加载。

## 三层判定

| 层级 | 回答的问题 | 怎么查 | 不通过的典型原因 |
|---|---|---|---|
| 文件层 | 文件在不在、格式对不对 | `scripts/check_skills.py` | 装错目录、缺 SKILL.md、frontmatter 缺字段、CRLF、脚本语法错 |
| 启用层 | 平台认不认、开没开 | 设置 → 技能 → 已安装（或让助手列出已启用技能） | 开关被关、目录不在扫描路径 |
| 触发层 | 模型能不能按它干活 | 新会话发显式触发语「用 <技能名> 帮我…」 | 会话没重启、description 没写清触发词 |

三层是递进的：**文件层全过只说明「装上了」，不等于「能触发」**。

## 用法

```bash
# 全量扫描（默认技能目录：$WORKBUDDY_SKILLS_DIR > $CODEBUDDY_SKILLS_DIR > ~/.workbuddy/skills > ~/.codebuddy/skills）
python3 scripts/check_skills.py

# 只查指定技能
python3 scripts/check_skills.py protocol-orchestrator protocol-recovery captcha-handling

# 指定技能目录 / 机器可读输出
python3 scripts/check_skills.py --dir ~/.workbuddy/skills skill-install-check
python3 scripts/check_skills.py --json
```

退出码：`0` 全部通过 / `1` 有失败项 / `2` 参数或技能目录错误。

全量扫描时，技能目录下没有 `SKILL.md` 的普通目录（如 `dist`、`tools`）与 `*__skillhub` 备份目录会被跳过并在汇总里列出；显式点名某个技能时不做跳过，缺 `SKILL.md` 直接判 FAIL。

## 检查项与判定口径

| 检查项 | PASS 条件 | FAIL 时看 |
|---|---|---|
| 目录 | 目录存在；软链能解析到目录 | 装错目录、软链断链 |
| SKILL.md | 技能根目录存在 SKILL.md | 目录不完整，重装 |
| frontmatter | 顶层 name 与目录名一致、顶层 description 非空且 ≥30 字；description_zh/en 不放在 metadata 下 | 见 `references/troubleshooting.md` |
| 换行 | SKILL.md 不含 CRLF | 转 LF 后重新打包/安装 |
| Python 语法 | 目录内 .py 全部能 compile（内存编译，不写 `__pycache__`） | 看报错文件与行号 |
| 冒烟 | 已登记技能跑通（当前登记 protocol-orchestrator 的 route.py 判型、protocol-trio 的 trio.py check） | 单独跑脚本 `--help` 定位 |
| 卫生 | 无 `__pycache__` 残留（有则 WARN，不算失败） | 清理缓存目录 |

细节与 JSON 字段说明见 `references/checks.md`；常见故障对照表见 `references/troubleshooting.md`。

## 铁律

1. **只读检查**：不往技能目录写任何文件。语法检查用内存 `compile()`；调子进程时带 `PYTHONDONTWRITEBYTECODE=1`，避免留下 `__pycache__`。
2. **不把「能列出」当「能触发」**：静态检查全过只代表文件层就绪，必须补一步「重启后的新会话 + 显式触发语」实测才算验收完成。
3. **不替用户装、卸、删技能**：发现缺失只报告并给路径——仓库 `scripts/install.sh <name>`、打包好的 zip 上传、或技能设置页的开关。
4. **报告要带证据**：贴实际命令输出、退出码与失败技能名，不凭印象说「装好了」。
5. **全量扫描要区分真假失败**：非本仓库技能、软链指向别处、第三方技能目录，失败时单独标注来源，不混为一谈。

## 文件结构

```
skill-install-check/
├── SKILL.md
├── scripts/check_skills.py        # 静态自检（纯标准库，跨平台）
├── references/checks.md           # 检查项细节、判定口径与 JSON 输出格式
├── references/troubleshooting.md  # 失败项 → 原因 → 处理 对照表
└── agents/{openai,doubao}.yaml    # 平台展示信息
```
