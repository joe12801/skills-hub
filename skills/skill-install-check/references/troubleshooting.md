# 失败项 → 原因 → 处理 对照表

先看 `check_skills.py` 输出的 `[FAIL]` 行，按检查项 ID 对照本表。

## dir

| 输出 | 可能原因 | 处理 |
|---|---|---|
| `技能目录不存在` | 装到了别的目录（`~/.workbuddy/skills` 与 `~/.codebuddy/skills` 混用）；技能名拼错 | `--dir` 指定正确目录，或设 `WORKBUDDY_SKILLS_DIR`；从仓库重装：`./scripts/install.sh <name>` |
| `软链接断链` | 软链指向的源目录被移动/删除 | 删掉断链后重装，或用 `install.sh --link` 重建 |
| `不是目录` | 同名文件占位 | 删除同名文件后重装 |

## skill_md

| 输出 | 可能原因 | 处理 |
|---|---|---|
| `缺少 SKILL.md` | 复制/解压不完整；目录只是普通文件夹 | 重新安装或重新解压 zip（包内根目录应为 `<技能名>/SKILL.md`） |

## frontmatter

| 输出 | 可能原因 | 处理 |
|---|---|---|
| `开头不是 --- 包裹的 frontmatter` | 文件开头有空行、BOM 之外的说明文字 | 确保第一行就是 `---` |
| `不是合法 YAML` | 长字段值里出现半角 `: ` 却没加引号 | 整行值用英文双引号包起来 |
| `缺顶层 name` / `缺顶层 description` | 字段写在 `metadata` 下或被删 | 移到顶层，name 与目录名保持一致 |
| `name=... 与目录名不一致` | 目录被改名 | 目录名改回与 name 一致，或改 frontmatter 的 name |
| `description 偏短` | 只写了功能简介，没写触发条件 | 补「用户说哪些话时用 / 什么情况下别用」 |
| `description_zh 放在 metadata 下` | 平台只读顶层字段 | 把 `description_zh` / `description_en` 移到顶层 |

## lf

| 输出 | 可能原因 | 处理 |
|---|---|---|
| `含 CRLF 换行` | 在 Windows 编辑器里保存过 | 转成 LF 再重新打包上传；仓库侧可加 `.gitattributes` 固定 `eol=lf` |

## py_syntax

| 输出 | 可能原因 | 处理 |
|---|---|---|
| `SyntaxError` / 其它编译错误 | 脚本本身语法错、文件截断、编码非 UTF-8 | 按报错的文件与行号修；单独跑 `python <脚本> --help` 复核 |

## smoke

| 输出 | 可能原因 | 处理 |
|---|---|---|
| `缺少 scripts/route.py` | 技能不完整 | 重新安装 `protocol-orchestrator` |
| `缺少 scripts/trio.py` | 统一入口技能不完整 | 重新安装 `protocol-trio` |
| `trio.py check 退出码 N` | 包内模块缺失或被改动、子脚本不可跑 | 进入技能目录单独运行 `python scripts/trio.py check` 看 `[FAIL]` 行与 traceback；确认 `modules/` 完整 |
| `--help 退出码 N` / `判型异常` | 依赖缺失、脚本被改动、`references/routing.json` 丢失 | 进入技能目录单独运行 `python scripts/route.py --help` 看 traceback；确认 `references/` 完整 |
| `执行异常: Timeout` | 机器卡顿或脚本阻塞等待输入 | 手动运行确认是否卡在交互式提示 |

## hygiene（WARN，不算失败）

| 输出 | 可能原因 | 处理 |
|---|---|---|
| `目录内有 __pycache__ 残留` | 曾直接 `python -m py_compile` 或 import 过技能内模块 | 删掉各技能目录下的 `__pycache__` 目录即可；注意在环境变量很大的终端里 `find -exec rm` 可能报 `environment is too large for exec()`，改用 `find ... -name __pycache__ | while read d; do rm -rf "$d"; done` |

## 静态检查全过，但会话里还是看不到技能

1. 确认**重启了会话/客户端**（新技能通常要重启后才进入可用技能列表）。
2. 打开 设置 → 技能 → 已安装，确认该技能开关是开启状态。
3. 在重启后的新会话里发**显式触发语**：「用 `<技能名>` 技能帮我……」，看回复是否按该技能的流程走。
4. 仍不行时，检查客户端实际扫描的技能目录是否就是 `--dir` 指向的那个（`~/.workbuddy/skills` 与 `~/.codebuddy/skills` 不要混用）。
