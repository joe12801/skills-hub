---
name: protocol-trio
display_name: "协议还原三件套"
description: "协议还原三件套统一入口：把 protocol-orchestrator（调度）、protocol-recovery（接口协议还原）、captcha-handling（人机校验对齐）合成一个技能，一次调用完成「归口授权 → 判型 → 分派模块 → 三段交付 → 经验回写」，三模块完整正文随包内置在 modules/ 下，装这一个等于装三个，触发后只加载命中的模块正文以保持上下文隔离。覆盖：接口签名 / 加密参数 / token / 防重放对齐与协议回放脚本，滑块 / 拖拽 / 点选 / 字符验证码 / 人机校验自动化，无感风控与环境层四态（纯算法 / 代码执行 / 补环境 / 浏览器取证），小程序 / APP / APK / dex / native 入口判层，三段交付（本地运行 / 协议回放 / 验收报告），证据四标签、授权门、批量采集节奏、交付形态与经验回写。当用户提到协议还原三件套、三件套一起上、一次跑三个、接口签名复现、参数加密对齐、验证码 / 滑块处理、接口脚本化、协议兼容、抓包差分、补环境、验收报告时使用。不适用于未授权目标、绕过访问控制、批量注册、撞库、打码平台对接。"
description_zh: "协议还原三件套统一入口：调度 + 接口协议还原 + 人机校验对齐三模块合一，一次调用完成判型、分派与三段交付，内置三模块全文、按需加载。"
description_en: "Unified entry for the protocol-recovery trio (orchestrator + protocol-recovery + captcha-handling): one invocation routes to the right module(s) and delivers local-run, replay and acceptance report."
---

# 协议还原三件套

## 这个技能是什么

把三件套合成**一个入口**：

| 模块（内置在 `modules/`） | 角色 | 正文 |
|---|---|---|
| `protocol-orchestrator` | 调度层：归口授权、判型路由、三段交付、环境层、证据标签 | `modules/protocol-orchestrator/MODULE.md` |
| `protocol-recovery` | 接口签名 / 加密字段 / token 的七步还原 | `modules/protocol-recovery/MODULE.md` |
| `captcha-handling` | 滑块 / 点选 / 字符 / 无感人机校验的五步对齐 | `modules/captcha-handling/MODULE.md` |

**一次调用，三种需求都接得住**：

- 只提了其中一类 → 判型后只读对应模块正文；
- 横跨两类（如滑块 + 签名）→ 主模块 + 子流程，一次计划里排好先后；
- 要求「三个一起上 / 全流程」→ `--all` 输出三模块全链阶段。

> 合并的是**入口与调度**，不是把三份正文揉成一份。三个模块的完整正文原样内置、**按需加载**——这是调度模块自己的上下文隔离铁律，也是「一次调用三个」能成立的前提。

## 一次调用怎么跑

### 0 归口（三模块共用，不可跳过）

从需求里抽出四件事，抽不全就问：

- 目标形态：网页接口 / 页面交互 / 小程序 / APP / native / 说不清
- 授权范围：自有、已获授权、公开靶场，还是未说明（未说明先问）
- 期望产物：算法说明 / 可运行脚本 / 自动化测试模块 / 只要结论
- 时间盒：单次实验，还是长期可维护模块

落成文件 `work/<case>/scope.md`（五字段与状态机见 `modules/protocol-orchestrator/references/case-contract.md`）。`authorization` 未 `granted` 时**只做离线准备，不发请求**。

### 1 判型（一条命令定全部）

```bash
python3 scripts/trio.py plan "<需求原文>"        # 文本计划
python3 scripts/trio.py plan --json "<需求原文>" # 机器可读
python3 scripts/trio.py plan --all "<需求原文>"  # 强制三模块全链
```

输出：信号打分、`picked`、执行模式（单模块 / 跨层 / 三件套全链 / 通用兜底 / 移动端）、执行计划（模块入口、步骤、检查点、参考文件）。

**脚本只负责候选，判断仍归你**：

- 命中否决信号或两个强信号跨层时，回 `modules/protocol-orchestrator/references/routing.md` 看规则；
- 用户已点名某个模块 → 直接分派，但要核对目标形态是否匹配，不匹配就指出并要求确认；
- 授权范围缺失 → 不问清不分派，这一条优先于所有打分。

### 2 分派（一次只读一个模块正文）

打开计划里主模块的 `MODULE.md`，按它自己的步骤与检查点执行。**其余模块正文一律不读**。

- 计划里有 `secondary`（跨层）：主链路优先，另一段作为子流程插进主模块的检查点，**不并行开两个上下文**；
- 都没命中：通用六步兜底（`modules/protocol-orchestrator/references/routing.md` 第 3 节）；
- 小程序 / APK / native：未单独建包，走 `modules/protocol-orchestrator/references/mobile-entry.md` 的六问判层。

### 3 统一交付（三段契约，三模块共用）

任何模块的产物都要落成同样三段，缺一段算未完成（模板见 `modules/protocol-orchestrator/references/delivery.md`）：

1. **本地运行**：不依赖浏览器跑通主链路（纯算法优先，补环境是退路）
2. **协议回放**：固化成可重复执行的客户端 / 测试模块，带限速、重试、自检
3. **验收报告**：通过率、失败原因、常量出处、维护提示，一页看完

第一段跑不通只有两种原因：离线对齐 100% 仍被拒 → **环境问题，不要改算法**，按 `env-layer.md` 四态阶梯走（纯算法 → 代码执行 → 补环境 → 浏览器取证）。

### 4 收尾

- 每个结论贴证据标签：`已观测` / `已推断` / `未验证` / `未知`（`evidence-labels.md`）；下「不存在」前必须有必须命中的对照；
- 回写一条 journal：现象、根因、改法、最短复现、耗时（`field-journal.md`）；没有最短复现的条目不收。

## 三模块分工（路由表）

| 需求信号 | 去哪 | 核心流程 |
|---|---|---|
| 接口参数、签名、token、加密字段、防重放、协议兼容 | `protocol-recovery` | 七步：立案 → 接管 → 采样 → 差分 → 还原 → 逐字节验证 → 纯协议固化 → 迁移 |
| 滑块、拖拽、点选、字符验证码、人机校验 | `captcha-handling` | 五步：归口 → 判型 → 录 ≥3 次 → 参数化 → 对照固化 |
| 无感风控、环境层四态、交付形态、批量节奏、证据标签、授权门 | `protocol-orchestrator` 的 references | 调度四步 + 对应专题文件 |
| 跨层（滑块 + 签名、验证码 + 接口） | 主模块 + 子流程 | 主链路优先，子流程插检查点 |
| 小程序 / APK / dex / native / Flutter / Unity | 未建专项 | `mobile-entry.md` 六问判层 + 四形态选交付 |
| 只有输入输出、拿不到任何代码 | `protocol-recovery` 黑盒分支 | 固定其余输入只改一个变量，拟合算法族 |
| 都匹配不上 | 通用六步 | `routing.md` 第 3 节 |

## 公共铁律（三模块合并去重）

1. **授权前提不可跳过**：目标归属、测试账号、允许范围，说不清就停；不碰未授权目标。
2. **样本优先于猜测**：没抓到可比对样本，不许开始写代码。
3. **单变量扰动 > 通读全部代码**：能改一个字段看反应，就不要硬啃 bundle。
4. **逐字节一致 > 看起来对**：差一个字符，线上就是 100% 失败。
5. **先离线后在线**：离线 100% 才发真实请求；在线连续 N 轮才算完成（还原 ≥12 轮，校验 ≥10 次）。
6. **纯协议优先**：补环境是退路不是首选；浏览器只用于取证与取自己的会话，交付形态不得依赖浏览器。
7. **一次通过不算通过**：重试后成功不计入通过率；轨迹必须次次不同。
8. **证据四标签**：不把「跑过」写成「验证过」，不把「读不到」当成「不存在」。
9. **熔断优先于完成度**：连续 403、限制登录、实名 / 扫脸 → 立即停机报告，不重试、不换凭证、不换账号。
10. **上下文隔离**：一次只加载一个模块正文；跨模块只通过产物文件通信（`scope.md` / `samples/` / `out/` / `REPORT.md`），不靠对话记忆。
11. **经验回写**：每个案例结束（含失败）回写一条 journal。

## 明确不做

未授权目标、绕过访问控制、批量注册、撞库、薅羊毛、数据窃取、破解商业软件授权、打码平台对接、代过人机校验服务、生产环境压测、采集真实用户个人信息。

## 三件套全链模式（--all）

需求确实横跨两层以上（如：滑块 + 签名 + 环境层），或用户明确要求「三个一起上」时：

```bash
python3 scripts/trio.py plan --all "<需求原文>"
```

阶段链与交接物见 `references/pipeline.md`：
**A 调度层**（归口 / 判型 / 环境层判定）→ **B 还原**（recovery 七步）→ **C 校验**（captcha 五步）→ **D 交付**（三段契约）→ **E 收尾**。
B / C 先后按依赖定：校验 token 是签名输入 → C 先 B 后；签名是校验参数 → B 先 C 后；互不依赖 → 主链路优先。某阶段确实不适用时在计划里标 `N/A` 并写明原因，不要硬跑。

## 资源

- `scripts/trio.py` — 统一调度：`plan`（判型 + 计划，`--json` / `--all`）/ `list`（列模块）/ `check`（套件完整性自检）
- `references/pipeline.md` — 三模块全链阶段链、阶段间交接物、合并检查点清单、降级路线
- `references/modules.md` — 模块索引：每个模块有哪些参考文件、什么问题该读哪一份
- `references/merge-notes.md` — 合并说明：保留 / 去重 / 与单独安装三件套的关系 / 上游同步方法
- `modules/protocol-orchestrator/` — 调度层全文（15 份 references + `route.py`）
- `modules/protocol-recovery/` — 七步还原全文（`sample_diff.py` / `sign_verify.py` / 客户端模板）
- `modules/captcha-handling/` — 人机校验全文（`forms.md` / `diagnostics.md`）
