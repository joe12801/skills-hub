---
name: oci-node-autoswap
description: 为 Oracle Cloud(OCI) 代理节点搭建"被国内封锁时自动更换 IP 和端口"的完整系统。当节点从国内访问不了、需要自动换 IP 换端口、或要把换 IP 换成可复用自动化时使用。核心策略：端口优先(+1递增)→端口用尽才换IP→换IP后从国内验证新IP是否也被封→切换后同步面板数据库(node表 offset_port_user/node_ip)与 Cloudflare A 记录。部署在国内探测节点(如飞牛NAS/国内云主机)上用 cron 定时探测。触发词: 节点被封自动换IP、被封换端口、自动换IP端口、节点不通自动切换、OCI换IP自动化、Cloudflare A记录自动更新、端口累加、代理端口被封、国内访问不了自动换。
agent_created: true
---

# OCI Node AutoSwap - 节点被封自动换 IP + 端口

## 用途

为 OCI 代理节点搭建一套**自动化容灾系统**：一台国内探测节点定时探测目标节点，一旦判定"被封"，按分层策略自动切换，并把服务器、DNS、面板数据库三处同步，客户端拉配置即可恢复，无需人工干预。

## 何时使用

- 用户说"节点被封了 / 国内访问不了 / 想自动换 IP 和端口"
- 需要把"手动换 IP+端口"变成可复用的自动化流程
- 节点端口被封但 IP 还活着，希望**先换端口**、端口全被封才换 IP
- 换 IP 后需要**验证新 IP 是否也被封**（避免换到同样被封的 IP）
- 需要 Cloudflare A 记录 + 面板数据库 node 表随切换自动更新

## 核心策略（务必理解）

```
国内探测（TCP 当前IP:当前端口，连续 N 次不通判定被封）
  │
  ├─【策略A · 换端口】优先
  │    条件: 下一端口 ≤ port_pool.end
  │    动作: SSH 改 nginx 端口 N→N+1（IP/域名不变）
  │    验证: 国内探测新端口；通→完成，不通→下轮继续+1
  │
  └─【策略B · 换IP】仅端口用尽时
       动作: OCI 换IP → 更新 CF A记录 → 端口重置到 port_pool.start
       验证: ★ 国内验证新IP:新端口
             ├─ 通 → 完成
             └─ 不通（新IP也被封）→ 再换下一个IP，最多 max_ip_swaps 个
                  全被封 → 停止并告警人工介入

  ★ 每次切换成功后：同步面板数据库 node 表的 offset_port_user + node_ip
```

**判定防误判**：连续 `fail_threshold` 次（默认 3 次，cron 每 5 分钟 ≈ 15 分钟）探测失败才触发。

## 架构与文件

```
探测节点（国内服务器，如飞牛 NAS/国内云主机）
└── <workdir>/                       # 如 /vol1/1000/node_swap
    ├── node_auto_swap.py            # 核心脚本（scripts/node_auto_swap.py）
    ├── config.json                  # 配置+凭证（assets/config.example.json 填好）
    ├── oci_key.pem                  # OCI API 私钥
    ├── state.json                   # 运行态：current_ip/port_cursor/fail_count
    ├── pylibs/                      # pip --target 装的 oci/paramiko/pymysql
    └── logs/                        # 运行日志 + cron 日志
```

Skill 内文件：
- `scripts/node_auto_swap.py` — 核心（泛化版，节点信息全从 config 读）
- `scripts/deploy_remote.py` — 部署脚本+config+密钥到探测节点
- `scripts/setup_probe.py` — 装依赖 + 配 cron + 自检
- `assets/config.example.json` — 配置模板（占位符）
- `references/oci_ip_change.md` — OCI 换 IP 原理与配额坑
- `references/dns_db_sync.md` — Cloudflare + 面板库同步细节
- `references/pitfalls.md` — 环境踩坑全集（必读）

## 完整部署流程

### 前置：确认三样东西
1. **一台国内探测节点**：出口 IP 必须是国内（先验证：`curl https://api.ipify.org` 看归属地），24h 在线、有 cron、能跑 Python3。飞牛 NAS 可用 SSH 连入。
2. **目标节点的 OCI API 凭证**：tenancy/user OCID、fingerprint、私钥 PEM、private_ip_id、region。从面板数据库 `oci_user` 表或备份获取（见 references/oci_ip_change.md）。
3. **Cloudflare token + Zone ID**，以及面板 MySQL 连接信息（如需 DB 同步）。

### 步骤 1：填配置
复制 `assets/config.example.json` 为本地 `config.json`，填入真实凭证。注意：
- `domain` / `node.label` / `server.host` / `database.node_server` 指向同一节点
- `oci.key_file` 写探测节点上的**绝对路径**（部署后密钥所在位置）
- `oci.region` 必须与账号实际 region 一致
- 不需要面板同步就把 `database.enabled` 设为 false

### 步骤 2：部署
```bash
python scripts/deploy_remote.py \
  --host <探测节点IP> --port <SSH端口> --user <用户> --password <密码> \
  --workdir <绝对路径> \
  --config /本地/config.json \
  --key /本地/oci_key.pem
```
默认会上传脚本同目录的 `node_auto_swap.py`；如需指定用 `--script`。

### 步骤 3：装依赖 + 配 cron
```bash
python scripts/setup_probe.py \
  --host <探测节点IP> --port <SSH端口> --user <用户> --password <密码> \
  --workdir <绝对路径> --interval 5
```
依赖后台安装，等 `install.log` 出现 DONE 后自检通过即可。cron 幂等配置。

### 步骤 4：验证
在探测节点上依次执行（都通过再放心）：
```bash
cd <workdir> && export PYTHONPATH=<workdir>/pylibs
python3 node_auto_swap.py check       # 探测：blocked=false、端口/IP 正确
python3 node_auto_swap.py dry-run     # 决策：显示下一步会换端口还是换IP
# 如需真实验证换端口（会改端口，客户端需能拉配置）：
python3 node_auto_swap.py port        # 真实+1，验证 nginx/state/DB 三处同步
```
换端口验证后，去面板确认 node 表 `offset_port_user` 已更新、国内探测新端口通。

## 命令参考（node_auto_swap.py）

| 命令 | 作用 |
|---|---|
| `check` | 只探测一次，输出 JSON（blocked/端口池/游标/IP/下个端口） |
| `dry-run` | 演练决策，不改任何东西 |
| `run` | **cron 用**：达到阈值才按策略切换 |
| `force` | 强制走一遍决策（忽略阈值，会真改） |
| `port` | 手动强制换下一个端口（+1，不换 IP） |
| `ip` | 手动强制换 IP+DNS（端口重置到 start） |
| `reset` | 只重置 fail_count（人工修好后用） |

## 初次接入已有节点（重要）

若节点当前端口不在 port_pool.start（如现网是 23721，池从 10030 开始）：
- **不要**手动把 state 的 port_cursor 重置成 start。保留当前真实端口作为游标起点，让它自然 +1，避免端口突变导致客户端断连。
- 脚本 `load_state()` 兼容 v1 的 `last_ip/last_port` 字段，会自动迁移到 `current_ip/port_cursor`。
- 换 IP 后才会把端口重置到 `port_pool.start`。

## 安全提醒

- config.json 含 Cloudflare token、SSH 密码、OCI 凭证、DB 密码，部署后 `chmod 600`，绝不外传/提交到公开仓库。
- GitHub Token / 各类 API token 若在对话中明文出现，提醒用户事后轮换。
- 换 IP/端口期间节点短暂中断（约 10-20 秒）；`fail_threshold` 越大越防误判但响应越慢。

## 快速排障

见 `references/pitfalls.md`。最高频三条：
1. 探测 `blocked` 一直是 true 但节点实际通 → 检查探测节点出口 IP 是否国内（代理开着会变成海外出口）。
2. `check` 端口不对 → state 的 port_cursor 或 nginx.conf 实际监听端口不一致；脚本以 nginx.conf 为准改端口。
3. 依赖报 ModuleNotFoundError → 飞牛家目录不存在导致 `--user` 安装失败；必须用 `--target` + PYTHONPATH。
