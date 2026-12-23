---
name: apple-id-account
description: Apple ID 账户管理：修改邮箱、手机号、密码、密保问题，开启双重认证，查看账户安全设置。适用于管理美国区或其他地区 Apple ID 的 account.apple.com 账户设置操作。当用户要求修改 Apple ID 邮箱/手机号/密码/密保、更换 Apple ID 登录邮箱、添加或删除绑定手机号、更改安全问题、开启双重认证时使用本技能。
agent_created: true
---

# Apple ID 账户管理

通过云端浏览器（美国 IP）自动化操作 account.apple.com 完成 Apple ID 账户管理。

## 前置条件

- 远程主机连通（muse-signup 的 `remote.py`）
- 云端浏览器已启动且可访问 account.apple.com
- 脚本已上传到远端 `/tmp/` 目录

## 核心架构

采用**浏览器 + API 混合模式**，兼顾稳定性和速度：

1. **远程连接**：使用 `muse-signup/scripts/remote.py` 与远端主机通信
2. **浏览器驱动**：`scripts/apple_drv.py` 通过 CDP 协议操控浏览器
3. **操作脚本**：每个功能对应一个独立 Python 脚本

### 性能策略

| 操作 | 推荐方式 | 速度 |
|------|---------|------|
| 登录/获取 session | 浏览器 CDP | ~8 秒 |
| 查询账户状态 | 浏览器内 fetch（快速） | ~1 秒 |
| 修改邮箱/手机/密码 | 浏览器 CDP（稳定） | ~15 秒 |
| 修改密保 | 浏览器 CDP | ~12 秒 |
| 批量读取信息 | 浏览器内 fetch | ~2 秒 |

**混合模式说明**：
- 登录后在浏览器上下文里用 `fetch()` 直接调 Apple 内部 API 查询数据，比驱动 UI 快 5-8 倍
- 写操作（改密码/邮箱/密保）仍走 UI 流程，因为 Apple 的写 API 有严格 CSRF + 设备指纹检测
- `fast_query.py` 就是浏览器内 fetch 的快速查询工具

## 操作流程

### 0. 环境准备

```bash
REMOTE=<path-to>/muse-signup/scripts/remote.py
SKILL=<skill-dir>/scripts

# 检查远端连通
python "$REMOTE" --check

# 上传所有脚本
for f in apple_drv.py login.py change_email.py add_phone.py change_password.py change_secq.py setup_2fa.py fill_code.py fill_secq.py confirm_pw.py fast_query.py; do
  python "$REMOTE" --put "$SKILL/$f" "$f"
done
```

### 1. 登录 Apple ID

```bash
# 密码通过 stdin 传入，不留在命令行
python "$REMOTE" "python3 /tmp/login.py" << 'EOF'
<密码>
EOF
```

登录后若遇到密保验证，根据发货格式（朋友----工作----父母）或用户说明的对应关系填写。

### 2. 修改/更换主邮箱

流程：添加新邮箱 → 验证码确认 → 设为主邮箱 → 删除旧邮箱

```bash
python "$REMOTE" "python3 /tmp/change_email.py" <action> [email]
# action: add / set-primary / remove / status
```

分步操作时：
- **添加邮箱**：`add`，需用户提供验证码（6位）
- **设为主邮箱**：`set-primary`，需输入密码确认
- **删除旧邮箱**：`remove`，需确认

### 3. 添加手机号

```bash
python "$REMOTE" "python3 /tmp/add_phone.py" <phone> [country_code]
# 默认 country_code=CN，phone 不带 +86 前缀
```

需用户提供短信验证码（6位）。

### 4. 修改密码

```bash
python "$REMOTE" "python3 /tmp/change_password.py" << 'EOF'
<当前密码>
<新密码>
<确认新密码>
EOF
```

### 5. 修改密保问题

```bash
python "$REMOTE" "python3 /tmp/change_secq.py" << 'EOF'
<q1_answer>
<q2_answer>
<q3_answer>
EOF
```

密保问题按发货格式对应：朋友（best friend in high school）→ 工作（dream job）→ 父母（parents meet city）。
修改后需输入密码确认。

### 6. 开启双重认证

```bash
python "$REMOTE" "python3 /tmp/setup_2fa.py" <phone> [country_code]
```

⚠️ Apple 可能对部分号码拒发验证码（虚拟号/已绑定其他 Apple ID），报错 "Verification codes can't be sent to this phone number"。

### 7. 查看账户状态

```bash
# 快速查询（浏览器内 fetch，1秒内返回）
python "$REMOTE" "python3 /tmp/fast_query.py" all

# 或完整 UI 状态
python "$REMOTE" "python3 /tmp/apple_drv.py state"
```

## 关键注意事项

1. **密码安全**：密码通过 stdin 传递，不写入文件、不出现在远端命令行参数
2. **验证码**：需要用户手动查收并提供，脚本负责填写
3. **弹窗管理**：Apple 的 account.apple.com 多用模态弹窗，操作前先清理多余弹窗
4. **表单填写**：使用 `HTMLInputElement.prototype.value` setter + input/change 事件，确保框架识别
5. **按钮点击**：优先用 pointerdown/mousedown/pointerup/mouseup/click 完整事件序列
6. **区号选择**：中国手机号选 `CN`（+86），select 元素需用 `HTMLSelectElement.prototype.value` setter
7. **验证失败**：连续错误可能锁定账户，操作前确认用户提供的信息准确

## 依赖

- 远程主机连接：`~/.workbuddy/skills/muse-signup/scripts/remote.py`
- 浏览器驱动：`scripts/apple_drv.py`（CDP WebSocket）
- 远端 Python 3 环境
