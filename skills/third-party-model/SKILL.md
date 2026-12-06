---
name: third-party-model
description: "调用用户自带的第三方 OpenAI 兼容模型来处理任务，把推理消耗从平台转移到用户自己的模型额度（如签到免费额度），用于省平台积分或按用户要求用外部模型。触发词：第三方模型、用第三方、让 DeepSeek 跑、省钱模式、省 token、换模型跑、外部模型、free model、自定义模型调用。当用户要求用第三方模型、要求省钱/省 token、或明确指定让外部模型处理任务时使用；需要操作本地文件/工具的任务不适用。"
license: MIT
metadata:
  version: 1.0.0
  author: joe12801
description_zh: "调用用户自带的第三方 OpenAI 兼容模型来处理任务，把推理消耗从平台转移到用户自己的模型额度（如签到免费额度），用于省平台积分或按用户要求用外部模型。触发词：第三方模型、用第三方、让 DeepSeek 跑、省钱模式、省 token、换模型跑、外部模型、free model。当用户要求用第三方模型、要求省钱/省 token、或明确指定让外部模型处理任务时使用；需要操作本地文件/工具的任务不适用。"
description_en: "Call a user-provided OpenAI-compatible third-party model to offload inference to the user own model quota (e.g. free daily credits), saving platform credits. Trigger words: third-party model, use external model,省钱模式, save token, custom model. Use when the user asks to run tasks with an external model or save tokens; not for local file/tool tasks."
---

# 第三方模型调用技能

用户自带一个 OpenAI 兼容的第三方模型（如 DeepSeek V4.1 Flash，签到免费额度）。本技能让我作为"指挥"，把适合的任务转交给这个模型处理，结果返回给用户——推理消耗落到用户自己的模型额度上，节省平台积分。

## 何时使用

- 用户说"用第三方模型""换模型跑""让 DeepSeek 处理""省钱模式""省 token"等
- 用户明确要求由外部模型完成某个写作 / 分析 / 推理 / 代码任务
- 任务推理量大，用户希望节省平台积分

**不要**在以下情况使用：
- 简单问候、闲聊、单步操作（直接答，不必调第三方）
- 需要操作本地文件、调用工具、访问沙箱环境的任务（第三方模型碰不到这些，必须由我亲自做）
- 涉及敏感信息且用户未明确同意发给第三方时

## 配置

在 `scripts/` 目录下准备配置（**真实凭据不要提交到仓库**，仓库 .gitignore 已排除 config.json）：

```bash
cp scripts/config.example.json scripts/config.json
chmod 600 scripts/config.json
# 编辑 config.json 填入真实的 url / api_key / model
```

也可以不建 config.json，直接用环境变量（脚本会自动读取）：

| 环境变量 | 对应字段 |
|---|---|
| `THIRD_PARTY_MODEL_URL` | 接口完整地址（以 /chat/completions 结尾） |
| `THIRD_PARTY_API_KEY` | API Key |
| `THIRD_PARTY_MODEL_NAME` | 模型 ID |
| `THIRD_PARTY_MAX_TOKENS` | 最大输出 token（可选，默认 4096） |

配置优先级：环境变量 > config.json。两者都没有时脚本会报清晰的配置提示。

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

如调用失败，先检查配置（环境变量或 config.json），不要改代码。

## 工作模式

1. **判断任务**是否适合交给第三方（纯文本推理/写作/分析/代码生成适合；需要本地文件/工具/实时数据的不适合）。
2. **构造清晰的 prompt**：把用户意图、背景、输出要求写完整，因为第三方模型看不到我们的对话上下文。必要时用 `--system` 设定角色。
3. **调用脚本**，拿到结果。
4. **返回结果给用户**，并说明这是第三方模型产出的。如果我具备专业知识可补充，做简要润色/校验，但不要擅自改变结论。
5. 用户说"继续""再优化"时，把上一轮结果和新的要求一起再传给第三方（脚本本身无状态，需我拼接上下文）。

## 注意事项

- 省的是**平台积分**；第三方侧即使免费额度通常也有计量（如 credit 字段），尽量把推理量大的任务一次性交给它，避免碎片化多次调用。
- 密钥属于用户隐私，不要在对话中明文回显完整 API Key。
- 脚本无会话状态，多轮需我手动拼接历史。
- 如果第三方端点不可达（网络/超时），如实告知用户并回退到我自己处理。
- API Key 必须由用户自行提供，本仓库不含任何真实凭据。
