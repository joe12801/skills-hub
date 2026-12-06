---
name: env-bootstrap
description: 在新的空白沙箱/新会话里一键初始化云电脑环境：从 GitHub 仓库 joe12801/skills-hub 拉取并安装所有自定义 skill、配置第三方模型、搭建 Tailscale + VNC 桌面。当用户在新会话/新任务说'初始化云电脑环境''这个新沙箱装一下环境''把 skill 拉过来''重装环境''bootstrap environment'时使用。适用于沙箱是全新空环境（没有备份凭证、没有密钥）的场景。
allowed-tools: Read, Write, Bash
license: MIT
metadata:
  version: 1.0.0
  author: joe12801
description_zh: "在空白沙箱里一键初始化云电脑环境：从 GitHub 拉取所有 skill、配置第三方模型、搭建 Tailscale 桌面。触发词：初始化云电脑环境、重装环境、拉 skill、bootstrap。"
description_en: "Bootstrap a fresh sandbox: pull skills from GitHub, configure third-party model, set up Tailscale VNC desktop. Trigger: bootstrap environment, init cloud desktop."
---

# 新沙箱环境一键初始化

## 新会话第一件事（最重要）

如果你在一个**全新空沙箱**里看到这份文档，环境还没初始化。第一件事就是自举 —— 把 `bootstrap.py` 从 GitHub raw 拉下来，它自包含、不依赖任何预装文件：

```bash
curl -fsSL https://raw.githubusercontent.com/joe12801/skills-hub/main/skills/env-bootstrap/scripts/bootstrap.py -o /tmp/bootstrap.py && python3 /tmp/bootstrap.py install
```

**触发语**：用户说"初始化云电脑环境""从 skills-hub 初始化""重装环境""新沙箱装一下"时，先跑上面这条 self-bootstrap，再按下面的流程继续。不要假设本地已经有 skill。

## 背景：为什么需要这个

WorkBuddy 云端每个任务/会话的沙箱是**相互隔离**的。新建任务拿到的是一个**全新空沙箱**：没有之前装的 skill、没有 `models.json`、没有 Tailscale 凭证、`/workspace` 是空的。本 skill 用于在这种空环境里快速恢复整套"云电脑 + 第三方模型"工作流。

## 数据源

所有 skill 的公开安装包在 GitHub 仓库 `joe12801/skills-hub` 的 `dist/` 下（如 `dist/cloud-desktop.zip`、`dist/third-party-model.zip`）。仓库是公开的，用 raw URL 下载：

```
https://raw.githubusercontent.com/joe12801/skills-hub/main/dist/<skill名>.zip
```

**密钥、端点、Tailscale 凭证从不进仓库**。密钥由用户提供，通过参数传入；Tailscale 在新沙箱是全新节点，必须用户点一次授权。

## 前置：新会话如何拿到 bootstrap.py

本 skill 自己也在仓库里。新沙箱首次使用时，`~/.codebuddy/skills/env-bootstrap/` 还没装。两种入口：

1. **用户上传**：把本 skill 目录的文件随任务上传。
2. **直接拉取脚本**：从仓库 raw 下载 `skills/env-bootstrap/scripts/bootstrap.py` 到沙箱任意路径即可运行（它自包含，不依赖本地其他文件）。

```bash
curl -fsSL https://raw.githubusercontent.com/joe12801/skills-hub/main/skills/env-bootstrap/scripts/bootstrap.py -o /tmp/bootstrap.py
python3 /tmp/bootstrap.py install
```

## 工作流程

### 第 0 步：确认是空沙箱

检查 `~/.codebuddy/skills/` 和 `/workspace`。若已有环境，可能不需要重装。

### 第 1 步：拉取并安装 skill

```bash
python3 <bootstrap.py> install
```

从仓库下载 `dist/*.zip`，解压到 `~/.codebuddy/skills/<name>/`，校验 `SKILL.md` 存在。带 8 次重试应对 502 抖动。默认安装 `third-party-model` 和 `cloud-desktop`，可用 `--skills` 指定其他。

### 第 2 步：配置第三方模型

**需要用户提供**端点 URL、API Key、模型名（这些是用户私有的，仓库里没有）：

```bash
python3 <bootstrap.py> model \
  --url "https://provider.example.com/v1/chat/completions" \
  --api-key "用户的密钥" \
  --model "deepseek-v4.1-flash"
```

脚本写 `config.json`（权限 600，密钥不回显）并调用 `setup_models.py --verify` 验证。配置只在**新 CLI 会话**用 `--model custom-local:<模型名>` 生效。

### 第 3 步：搭建 Tailscale + VNC 桌面

```bash
python3 <bootstrap.py> desktop
```

**新沙箱是全新 Tailscale 节点，无法免授权。** 脚本会输出一个授权链接，**必须把链接完整发给用户点击**。用户授权后，运行 `cloud-desktop/scripts/backup.sh` 保存凭证，以后本沙箱休眠可免授权恢复。

### 全流程

```bash
python3 <bootstrap.py> all --url URL --api-key KEY --model NAME
```

## 关键知识（踩过的坑）

1. **沙箱隔离**：每个任务/会话是独立沙箱，文件、skill、配置、凭证都不共享。唯一跨沙箱的是 GitHub 仓库和用户自己的账号。
2. **密钥不进仓库**：公开仓库只放安装包和 `config.example.json`，真实密钥本地保存、权限 600。
3. **Tailscale 必须重新授权**：新节点身份不同，旧沙箱的 `tailscaled.state` 用不了。授权等待进程不能杀（详见 cloud-desktop skill）。
4. **GitHub 502 抖动**：raw/API 常返回 502，脚本内置 8 次重试 + 2 秒间隔。
5. **下载 zip 而非 git clone**：这个环境 `git push`/git protocol 常 502，用 raw 下载 zip 最稳。

## 发布/更新

本 skill 发布到 `joe12801/skills-hub`：
- `skills/env-bootstrap/SKILL.md`
- `skills/env-bootstrap/scripts/bootstrap.py`
- `dist/env-bootstrap.zip`
- 更新 `skills.json`（count +1，files 列表加脚本）

用 GitHub API Git Data 提交（curl blob/tree/commit/ref，带重试），`git push` 在此环境不可靠。
