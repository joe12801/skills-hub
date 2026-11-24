# skills-hub

一个轻量的 CodeBuddy 技能仓库：把跑通过的真实工作流固化成技能，随取随用。

每个技能都是一个自包含目录，包含 `SKILL.md`（触发条件 + 流程）、`scripts/`（可直接执行的代码）、`references/`（接口与规范细节）。安装后由 CodeBuddy 按上下文自动加载。

## 已收录技能

| 技能 | 版本 | 能力 | 依赖 |
|---|---|---|---|
| [sspanel-purchase](skills/sspanel-purchase/SKILL.md) | 1.0.0 | SSPanel-UIM 面板登录、查余额套餐、充值下单出二维码（微信/支付宝）、轮询到账、扣余额买套餐 | `python3`、`requests` |
| [lovebits-netdisk](skills/lovebits-netdisk/SKILL.md) | 1.0.0 | lovebits.uk 资源站登录、按片名搜索百度网盘链接，转存到本人网盘、清洗推广文件名、生成手机可识别的分享短链 | `python3`、`requests`、百度网盘连接器 |

## 安装

本仓库为**私有**，两条获取路径：

**路径一：有仓库权限（协作者）**

```bash
git clone <repo-url> skills-hub && cd skills-hub

./scripts/install.sh                    # 安装全部技能（复制到 ~/.codebuddy/skills）
./scripts/install.sh sspanel-purchase   # 只装某个
./scripts/install.sh --link             # 软链安装：改源码即时生效
./scripts/install.sh --list             # 列出仓库内技能
./scripts/install.sh --force            # 覆盖同名旧版本
```

**路径二：拿到 zip 包（无仓库权限）**

```bash
unzip skills-hub.zip -d skills-hub && cd skills-hub
CODEBUDDY_SKILLS_DIR=~/.workbuddy/skills ./scripts/install.sh
```

或者更直接：把 `skills/<技能名>/` 整个目录复制到 `~/.workbuddy/skills/`（WorkBuddy）
或 `~/.codebuddy/skills/`（CodeBuddy）下，效果相同。

自定义安装目录：`CODEBUDDY_SKILLS_DIR=/path/to/skills ./scripts/install.sh`。
装完把 `config.example.json` 复制成 `config.json` 填凭据；`requests` 需自行 `pip install`。
安装完成后通常需要重启会话，技能才会出现在可用列表中。

## sspanel-purchase 速览

```bash
cd ~/.codebuddy/skills/sspanel-purchase/scripts

python3 panel.py login --email you@example.com --password '******'
python3 panel.py info                          # 余额 / 等级 / 到期
python3 panel.py plans                         # 套餐 id、价格、流量、周期
python3 panel.py recharge --amount 20 --type weixin --qr ./qr.png
python3 panel.py wait --order 2026... --timeout 120
python3 panel.py buy --shop 1
```

设计要点：

- **纯 HTTP，不点按钮**。面板前端会间歇性卡死、点击不跳转，接口层始终可用。
- **到账以面板余额为准**。支付网关的查询接口会滞后，不能作为唯一判据。
- **二维码 5 分钟过期**，过期即重新下单；二维码金额可能带对账尾数，必须按页面金额支付。
- **内置重试**。站点存在随机 TLS 握手超时，默认 3 次指数退避（`SSPANEL_RETRIES` / `SSPANEL_TIMEOUT` 可调）。

接口细节与踩坑记录见 [skills/sspanel-purchase/references/api.md](skills/sspanel-purchase/references/api.md)。

## lovebits-netdisk 速览

```bash
cd ~/.codebuddy/skills/lovebits-netdisk
cp config.example.json config.json     # 填站点账号密码（config.json 已被 .gitignore 排除）

cd scripts
python3 lb.py login                    # 验证登录
python3 lb.py search 潜伏6             # 打印网盘链接 + 提取码
python3 lb.py search 英雄 --json       # 机器可读，便于逐条比对
```

之后由 Agent 走连接器完成转存 → 改名 → 分享。设计要点：

- **搜索必须用移动端 UA**。后端按 UA 过滤，桌面 UA 对任何关键词都返回空数组，极易误判成"站点没数据"。
- **转存是异步的**。拿到 `task_id` 只能报"已提交"，必须 `taskquery` 到 `status=success`。
- **分享前必须清洗文件名**。资源站文件普遍带 `【微博@xxx】`「更多请关注公众号：xxx」这类推广标签。
- **只发 `/s/1...?pwd=` 短链**。`netdisk/share?surl=` 那版在手机微信/网盘 App 里点不动。

接口清单、错误码与踩坑记录见 [skills/lovebits-netdisk/references/api.md](skills/lovebits-netdisk/references/api.md)。

## 仓库结构

```
skills-hub/
├── skills.json                 # 机器可读索引（名称/版本/触发词/依赖）
├── skills/
│   ├── sspanel-purchase/
│   │   ├── SKILL.md
│   │   ├── scripts/panel.py
│   │   └── references/api.md
│   └── lovebits-netdisk/
│       ├── SKILL.md
│       ├── config.example.json
│       ├── scripts/lb.py
│       └── references/api.md
├── scripts/
│   └── install.sh              # 安装 / 软链 / 列表 / 覆盖
└── README.md
```

> 安装目录默认 `~/.codebuddy/skills`。WorkBuddy 的用户级技能目录是 `~/.workbuddy/skills`，
> 用 `CODEBUDDY_SKILLS_DIR=~/.workbuddy/skills ./scripts/install.sh` 即可装到那边。

## 新增技能

1. 建目录 `skills/<skill-name>/`，写 `SKILL.md`，frontmatter 必须含 `name` 与 `description`（description 要写清楚**何时触发**）。
2. 可执行逻辑放 `scripts/`，接口细节放 `references/`，不要把长文档塞进 SKILL.md。
3. 在 `skills.json` 与本文表格中登记。
4. `./scripts/install.sh --link <skill-name>` 自测，验证通过后提交。

## License

MIT
