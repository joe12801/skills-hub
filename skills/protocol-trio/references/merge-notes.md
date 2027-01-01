# 合并说明：保留了什么、去重了什么、怎么同步上游

## 1. 合并方式

**单入口 + 三模块内置 + 按需加载**，不是把三份正文揉成一份。

| 做法 | 原因 |
|---|---|
| 顶层 `SKILL.md` 只写统一主流程（归口 → 判型 → 分派 → 交付 → 收尾）与公共铁律 | 一次触发就能拿到完整骨架，不用先装三个技能 |
| 三个模块完整正文放 `modules/<name>/MODULE.md` | 装这一个技能等于装三个；离线可分发 |
| 触发后只读命中的模块正文 | 保留 orchestrator 的上下文隔离铁律：全读会烧 token、带偏判断 |
| 跨层用「主模块 + 子流程」，全链用 `--all` 阶段链 | 「一次调用三个」的两种真实形态，都靠产物文件交接 |

为什么不是三合一正文：三份正文合计约 220K，全塞进一个 `SKILL.md` 会让每次触发都加载全部内容，与调度模块第 1 节「路由的价值只有一条：只有命中的那个专项进入上下文」直接冲突。

## 2. 顶层提升的内容（三模块原本各写了一遍）

| 主题 | 原位置 | 合并后 |
|---|---|---|
| 授权边界 | orchestrator「授权前提」、recovery「边界与合规」、captcha「三条硬边界」 | 顶层「公共铁律 1」+「明确不做」；细则仍在各自模块 |
| 三段交付 | orchestrator `delivery.md`、recovery Step 6、captcha 第 5 步 + `diagnostics.md` 第 4 节 | 顶层「3 统一交付」指向 `delivery.md`；captcha 的参数区间表作为校验类报告的附加项 |
| 样本优先 / 单变量 | recovery 七条原则、orchestrator `recovery-loop.md` | 顶层铁律 2、3；详版留在 recovery |
| 轮次口径 | recovery「在线 ≥12 轮」、captcha「连续 ≥10 次」 | 顶层铁律 5 并列写清，不混用 |
| 熔断 | orchestrator `ai-handoff.md` 第 3 节 | 顶层铁律 9 + `pipeline.md` 熔断节 |
| 证据标签 | orchestrator `evidence-labels.md` | 顶层铁律 8 + 收尾步骤 |
| 上下文隔离 | orchestrator「上下文隔离三条铁律」 | 顶层铁律 10；`trio.py` 的计划输出里也重复提醒 |

## 3. 模块副本与原版的差异

只有两处，其余文件逐字节一致：

1. `SKILL.md` → `MODULE.md`（改名，避免嵌套 `SKILL.md` 被技能扫描器当成独立技能重复登记）；
2. 标题后插入一行「包内路径说明」：告诉读者模块在包里的位置，以及原来写「走 protocol-recovery」「见 env-layer.md」的文件在包内去哪找。

模块 frontmatter 原样保留（`name` 仍与目录名一致），`trio.py check` 会核对。

## 4. 与单独安装三件套的关系

- 三模块各自独立安装仍然有效，与 `protocol-trio` **功能等价、可共存**；
- 同时启用四个技能时，自动触发可能出现重叠（四个 description 都覆盖同类信号）。建议只启用统一入口；是否停用原三个目录由用户决定，本技能不擅自删除；
- 只装了 `protocol-trio` 时，三件套的全部脚本与参考都在 `modules/` 下可用，不依赖外部安装。

## 5. 上游同步方法

三个模块来自 `joe12801/skills-hub` 的同名技能。上游更新后：

```bash
# 以 skills-hub 为准，重新生成 modules/（示例在仓库根目录执行）
for s in protocol-orchestrator protocol-recovery captcha-handling; do
  rm -rf protocol-trio/modules/$s
  cp -R skills/$s protocol-trio/modules/$s
  mv protocol-trio/modules/$s/SKILL.md protocol-trio/modules/$s/MODULE.md
done
# 重新插入「包内路径说明」（见第 3 节），然后自检
python3 protocol-trio/scripts/trio.py check
```

若上游改了 `routing.json` 的专项名或否决词，`trio.py` 的 `MODULES` / `CROSS_LAYER_VETO` 需要同步；`check` 里的冒烟用例（示例输入 → `captcha-handling`）会第一时间报出来。
