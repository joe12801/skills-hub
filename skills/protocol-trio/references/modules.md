# 模块索引：什么问题读哪一份

三个模块的正文都在 `modules/<name>/MODULE.md`，**一次只读命中的那个**。本页只是导航，不是正文替代品。

## protocol-orchestrator（调度层）

| 文件 | 什么时候读 |
|---|---|
| `MODULE.md` | 判型规则、路由表、三段交付总纲、上下文隔离铁律 |
| `references/routing.md` / `routing.json` / `scripts/route.py` | 信号词表、平票规则、通用六步兜底、新增专项模板 |
| `references/case-contract.md` | 写 `scope.md`、授权状态机、熔断留痕 |
| `references/delivery.md` | 三段交付契约、验收报告模板、产物目录结构 |
| `references/delivery-modes.md` | 四种交付形态（纯协议 / 补环境 / 半自动 / 浏览器自动化）与选择 |
| `references/env-layer.md` | 离线对但线上被拒、无感风控、补环境纪律、卡点诊断表 |
| `references/evidence-labels.md` | 给结论贴标签、负结果三形、必须命中的对照 |
| `references/ai-handoff.md` | 谁必须人接管、熔断规则、会话纪律 |
| `references/recovery-loop.md` | 一个值几个壳的比对、迭代收敛、字段表交叉验证 |
| `references/intake.md` | 筛单四问、报价四块、入口风险分层、交付清单 |
| `references/mobile-entry.md` | 小程序 / APK / dex / native / Flutter / Unity 的六问判层与工具链 |
| `references/batch-pacing.md` | 批量采集的两层间隔、深度上限、三种「像风控」的真因 |
| `references/field-journal.md` | 经验回写格式（症状索引、最短复现、合并纠错） |
| `references/agent-setup.md` | 工作台三件套、装载自检三问、装载故障表 |
| `references/tool-bootstrap.md` | 能力索引、缺工具的三步处置、商业工具只给指引 |

## protocol-recovery（接口协议还原）

| 文件 | 什么时候读 |
|---|---|
| `MODULE.md` | 七步流程、检查点、七条原则、边界与合规 |
| `references/playbook.md` | 七步的详细操作清单、失败诊断表、产物交付规范 |
| `references/scenarios.md` | 六大场景（网页校验 / 接口签名 / 小程序 / APP / native / 测试探测）的接入口与技巧 |
| `references/prompts.md` | 给 AI 的提示词模板与多模型分工 |
| `references/full-prompt.md` / `full-prompt-qa.md` | 可直接复述给其它模型的工程措辞版 / 测试合规措辞版 |
| `scripts/sample_diff.py` | 样本差分：恒定字段、变化字段、字段形态统计、两两对比 |
| `scripts/sign_verify.py` | 逐字节验证与首个分歧定位（`--module algo.py:sign --field sign`） |
| `assets/protocol_client_template.py` | 纯协议客户端产出模板（会话复用、限速、重试、断言） |

## captcha-handling（人机校验对齐）

| 文件 | 什么时候读 |
|---|---|
| `MODULE.md` | 四类形态表、五步流程、三条硬边界、反模式 |
| `references/forms.md` | 录制字段清单、参数化四要点（位移 / 时长 / 轨迹 / 事件）、各形态专属陷阱、降触发清单 |
| `references/diagnostics.md` | 失败归因表、统计口径、校验类验收报告模板、降级路线、维护触发条件 |

## 常用脚本速查

```bash
python3 scripts/trio.py plan "<需求>"             # 判型 + 执行计划
python3 scripts/trio.py plan --json "<需求>"      # 机器可读
python3 scripts/trio.py plan --all "<需求>"       # 三模块全链计划
python3 scripts/trio.py list                      # 列模块
python3 scripts/trio.py check                     # 套件完整性自检

python3 modules/protocol-orchestrator/scripts/route.py "<需求>"          # 单独判型（调度模块原版）
python3 modules/protocol-recovery/scripts/sample_diff.py --group samples/ok.jsonl
python3 modules/protocol-recovery/scripts/sign_verify.py samples/ok.jsonl --module algo.py:sign --field sign
```
