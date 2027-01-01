# 检查项细节与判定口径

`scripts/check_skills.py` 只做**静态与冒烟**检查，全部只读。口径对齐仓库 `scripts/pack_skill.py` 与 WorkBuddy 客户端的导入校验规则（frontmatter 严格 YAML、顶层字段、LF 换行、体积与条目上限）。

## 1. 技能目录定位顺序

1. `--dir <path>`（显式指定）
2. 环境变量 `WORKBUDDY_SKILLS_DIR`
3. 环境变量 `CODEBUDDY_SKILLS_DIR`
4. `~/.workbuddy/skills`（WorkBuddy 用户级技能目录）
5. `~/.codebuddy/skills`（`install.sh` 的默认安装目录）

都没命中时脚本返回退出码 `2` 并提示用 `--dir` 或环境变量指定，不会静默判失败。

### 全量扫描 vs 显式点名

- **不传技能名（全量扫描）**：只把「根目录有 `SKILL.md` 的子目录」和「断链软链」当检查目标；没有 `SKILL.md` 的普通目录（`dist`、`tools` 等）与 `*__skillhub` 备份目录跳过，汇总行与 JSON 的 `skipped_non_skill` 会列出跳过项。
- **显式点名**：严格检查，目录不存在、缺 `SKILL.md` 都直接判 FAIL。

## 2. 检查项

| 检查项 ID | 判定 | 说明 |
|---|---|---|
| `dir` | 目录存在 / 软链可解析 | 软链断链判 FAIL；软链正常时在详情里标出指向的真实路径 |
| `skill_md` | `SKILL.md` 位于技能根目录 | 缺了后续 frontmatter / 换行检查直接跳过 |
| `frontmatter` | 见下 | 失败原因合并成一行输出 |
| `lf` | `SKILL.md` 无 `\r\n` | 客户端 frontmatter 正则按 LF 匹配，CRLF 会导致解析失败 |
| `py_syntax` | 目录内 `.py` 全部 `compile()` 通过 | 内存编译，不落盘；跳过 `__pycache__`、`.git`、`node_modules`、`dist`、`.venv` |
| `smoke` | 已登记技能的冒烟函数返回 True | 未登记则 `SKIP`，不算失败 |
| `hygiene` | 无 `__pycache__` 残留 | 有则 `WARN`，不影响 `ok` 判定 |

### frontmatter 判定

- 开头必须是 `---` 包裹的块；有 PyYAML 时按 `yaml.safe_load` 严格解析，没有时退化为「顶格 key」行解析。
- 必须有**顶层** `name`，且与目录名完全一致（平台靠目录名定位技能）。
- 必须有**顶层** `description`，非空；少于 30 字判失败（助手很难判断何时该用）。
- 平台只从顶层读取 `name` / `description` / `description_zh` / `description_en`：若 `description_zh` 或 `description_en` 只出现在 `metadata` 下，判 FAIL 并提示移到顶层。

## 3. 冒烟测试登记表

`SMOKE_TESTS` 字典在 `check_skills.py` 顶部：技能名 → `函数(skill_dir) -> (ok, detail)`。

当前登记：

| 技能 | 冒烟内容 |
|---|---|
| `protocol-orchestrator` | `scripts/route.py --help` 退出码 0；输入「滑块验证码过不去，接口签名 x-argus 对不上」输出「结论：」且判型到 `captcha-handling` |
| `protocol-trio` | `scripts/trio.py check` 退出码 0（9 项内置自检：三模块 `MODULE.md`、脚本内存编译、`route.py` / `sample_diff.py` / `sign_verify.py` 冒烟、关键资源齐全）；`plan` 示例输入输出「判型结论：」且判型到 `captcha-handling` |

新增登记的原则：**无副作用、无网络、输出可断言**（例如 `--help`、本地判型、离线校验脚本），执行时带 `PYTHONDONTWRITEBYTECODE=1` 与 30 秒超时。

## 4. 输出与退出码

- 普通输出：每个技能一段 `== <name> ==`，每条检查一行 `[PASS|FAIL|WARN|SKIP] 详情`，末尾汇总与结论。
- `--json` 输出结构：

```json
{
  "summary": {
    "skills_dir": "...",
    "skills_checked": 3,
    "passed": 17,
    "failed": 0,
    "warnings": 0,
    "failed_skills": [],
    "skipped_non_skill": [],
    "ok": true
  },
  "results": [
    {
      "name": "protocol-orchestrator",
      "path": "...",
      "ok": true,
      "checks": [{"name": "dir", "status": "PASS", "detail": "..."}]
    }
  ]
}
```

- 退出码：`0` 无 FAIL；`1` 存在 FAIL 项；`2` 参数错误或技能目录不存在。

## 5. 已知边界

- 只覆盖「文件层」：看不到平台设置页的启用开关，也无法验证模型是否真的会触发该技能——这两层要在会话里实测。
- 全量扫描只看带 `SKILL.md` 的目录；如果某个技能被装成「目录在、`SKILL.md` 丢了」的半残状态，全量扫描会把它列进跳过的非技能目录，显式点名该技能才会判 FAIL。
- 不校验压缩包与上传限制（体积、条目数、压缩比），那是 `pack_skill.py` 的职责。
