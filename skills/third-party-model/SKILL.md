---
name: third-party-model
description: 调用用户自带的第三方模型（DeepSeek V4.1 Flash，免费额度）来处理任务，并把它配置成 CLI 自定义模型供新会话用 --model 选中，用于节省平台积分或直接按用户要求使用第三方模型。触发词：第三方模型、用第三方、让 DeepSeek 跑、省钱模式、省 token、换模型跑、外部模型、free model、添加第三方自定义模型、配置 models.json、custom-local、新会话用第三方模型。当用户要求用第三方模型、添加/配置第三方自定义模型、要求省钱/省 token、或明确指定让外部模型处理任务时使用本技能。
allowed-tools: Read, Write, Bash
---

# 第三方模型调用技能

用户提供了一个**免费的第三方模型**（DeepSeek V4.1 Flash，签到额度，不花钱）。本技能让我作为"指挥"，把适合的任务转交给这个模型处理，结果再返回给用户。这样复杂任务的推理消耗落在免费第三方上，为用户节省平台积分。

## 何时使用

- 用户说"用第三方模型""换模型跑""让 DeepSeek 处理""省钱模式""省 token"等
- 用户明确要求由外部模型完成某个写作 / 分析 / 推理 / 代码任务
- 任务推理量大，用户希望节省平台积分

**不要**在以下情况使用：
- 简单问候、闲聊、单步操作（直接答，不必调第三方）
- 需要操作本地文件、调用工具、访问沙箱环境的任务（第三方模型碰不到这些，必须由我亲自做）
- 涉及敏感信息且用户未明确同意发给第三方时

## 调用方式

脚本位置（`<skill-directory>` = 本 SKILL.md 所在目录）：

```bash
# 直接传问题
python3 <skill-directory>/scripts/ask.py "你的问题或任务"

# 长任务写入文件再传
python3 <skill-directory>/scripts/ask.py --file /path/to/task.txt

# 带系统提示（限定角色/格式）
python3 <skill-directory>/scripts/ask.py --system "你是资深Python工程师" "帮我审查这段代码"

# 查看 token 用量
python3 <skill-directory>/scripts/ask.py --show-usage "问题"
```

配置在 `<skill-directory>/scripts/config.json`（端点、密钥、模型名、超参）。如调用失败，先 `cat` 该文件确认配置，不要改代码。

## 添加第三方自定义模型（让新 CLI 会话用 `--model` 选中）

上面的 `ask.py` 是我作为"指挥"临时调用。若要在**新开的 CLI 会话**里直接用 `--model` 选中第三方模型，需要写入 `~/.codebuddy/models.json`。用 `setup_models.py` 生成，不要手写：

```bash
# 预览将写入的条目（密钥自动打码）
python3 <skill-directory>/scripts/setup_models.py --show

# 写入用户级 ~/.codebuddy/models.json 并验证端点可用
python3 <skill-directory>/scripts/setup_models.py --verify

# 写入当前项目级 <workspace>/.codebuddy/models.json（只对该项目生效）
python3 <skill-directory>/scripts/setup_models.py --project --verify

# 移除该模型（只移除本 skill 的条目，不影响其他模型）
python3 <skill-directory>/scripts/setup_models.py --remove
```

写入后新开 CLI 会话即可用：`codebuddy --model custom-local:deepseek-v4.1-flash`

**关键点：`custom-local:` 前缀不能省。** 若模型 ID 直接用内置名（如 `deepseek-v4.1-flash`），CLI 会优先走平台内置模型，导致"配了却没生效"——表现为填错 API Key 仍返回 OK。加前缀后请求强制走第三方端点（CLI 发请求时剥掉前缀），才能真省平台积分。

**验证配置是否真生效**：临时把密钥改错再跑 `--verify`，返回 401 说明请求确实打到第三方端点；若仍 OK 则说明走的是内置模型（检查 ID 是否带前缀）。验证后记得改回正确密钥并重新写入。

配置优先级：环境变量 > `config.json`。变量：`THIRD_PARTY_MODEL_URL` / `THIRD_PARTY_API_KEY` / `THIRD_PARTY_MODEL_NAME` / `THIRD_PARTY_MODEL_LABEL` / `THIRD_PARTY_MAX_INPUT_TOKENS` / `THIRD_PARTY_MAX_OUTPUT_TOKENS`。

注意：配置只在**新 CLI 会话**生效；当前对话的模型由平台控制，改 `models.json` 不会切换当前聊天界面的下拉框。手机 App 不支持自定义模型，桌面客户端支持。

## 工作模式

1. **判断任务**是否适合交给第三方（纯文本推理/写作/分析/代码生成适合；需要本地文件/工具/实时数据的不适合）。
2. **构造清晰的 prompt**：把用户意图、背景、输出要求写完整，因为第三方模型看不到我们的对话上下文。必要时用 `--system` 设定角色。
3. **调用脚本**，拿到结果。
4. **返回结果给用户**，并说明这是第三方模型产出的。如果我具备专业知识可补充，做简要润色/校验，但不要擅自改变结论。
5. 用户说"继续""再优化"时，把上一轮结果和新的要求一起再传给第三方（脚本本身无状态，需我拼接上下文）。

## 注意事项

- 第三方模型是用户签到所得的**免费额度**（API 返回里 `credit` 约 0.01/次、非 0），并非完全零成本——所以尽量把推理量大的任务一次性交给它，避免碎片化多次调用。用户要省的主要是**平台积分**。
- 密钥属于用户隐私，不要在对话中明文回显完整 API Key。
- 脚本无会话状态，多轮需我手动拼接历史。
- 如果第三方端点不可达（网络/时长），如实告知用户并回退到我自己处理。
