# NAS / Linux 定时部署与多账号编排说明（ks-coins v1.5.0）

本目录提供生产环境验证过的 NAS 定时编排器 `runner.py` 与统一入口 `run.sh`，与 `scripts/ks_coins.py`（任务）及 `scripts/ks_fingerprint.py`（v1.5.0 独立虚拟设备指纹生成与免短信绑定）配套使用。
**v1.4.0 起支持多账号（一号一独立指纹目录 / 锁 / 日志 / 当日防重状态 / 代理出口 / 回执开关）；v1.5.0 起新增「离线生成全新自洽虚拟设备指纹 + 子号已有 `quickloginToken` 免短信 `quickLogin` 绑定」，无需每台子号都准备一台真机。默认主号路径与任务行为与旧版完全兼容。**

## 1. 目录布局

推荐 NAS 部署目录 `<BASE_DIR>`（例如 `/home/your/ks-coins/`）：

```text
<BASE_DIR>/
├── run.sh                 # 来自 deploy/nas/run.sh（chmod 755）
├── runner.py              # 来自 deploy/nas/runner.py（chmod 755）
├── README.txt             # 可选说明文档
├── scripts/               # 整个 Skill 的 scripts/ 目录（含 ks_coins.py、ks_fingerprint.py、SO、nebula_mini.apk 等）
├── venv/                  # Python 虚拟环境（需安装 requests、unicorn、pyelftools；用 socks5 代理需另装 pysocks）
├── account.json           # 【可选】默认主号的配置（一般无需创建，默认主号走环境变量即可）
├── data/                  # 【默认主号 default】login_device_profile.json、login_tokens.json、login_cookies.json
│                          #    权限 700，json 权限 600，切勿提交 Git
├── logs/                  # 【默认主号】cron.log、last_run.json、daily_extra_state.json、multi_last_run.json
├── .run.lock              # 【默认主号】写任务互斥锁文件
└── accounts/              # 【多账号扩展区】每个子账号一个子目录（建议 chmod 700）
    ├── acc2/
    │   ├── account.json   # 该子号独立配置：enabled / note / proxy / disable_receipt_tasks / account_jitter / env
    │   ├── data/          # 该子号凭证三件套（权限 700，文件 600）
    │   ├── logs/          # 该子号独立 last_run.json、daily_extra_state.json、cron.log
    │   └── .run.lock      # 该子号独立写任务锁（A 号在跑不影响 B 号）
    └── acc3/ ...
```

> 兼容说明：
> - 也可以直接在 Skill 目录原位调用 `deploy/nas/run.sh` / `runner.py`，脚本会自动向上定位 `<skill>/scripts/ks_coins.py`。
> - 子号凭证若直接放在 `accounts/<name>/` 根目录（没有 `data/` 子目录），只要 `<root>/data` 不存在也能识别；无论哪种放法，**编排器都会显式给子进程注入该号专属的 `KS_EXTRA_STATE_FILE=<该号 logs 目录>/daily_extra_state.json`**，绝不错用主号或其它号的状态文件。

## 2. 定时任务示例（crontab -e）

### 方案 A：多号共用 4 趟定时（推荐，账号串行错峰）

把 `<BASE_DIR>` 替换为你的实际部署路径：

```cron
# kuaishou-nebula-coins (ks-coins) —— --all：主号 + 所有 enabled 子号串行执行，号间默认随机错峰 60~180s
12 8 * * * <BASE_DIR>/run.sh --all daily --rounds 5 --jitter 900 >> <BASE_DIR>/logs/cron.log 2>&1
20 19 * * * <BASE_DIR>/run.sh --all daily --rounds 5 --jitter 600 >> <BASE_DIR>/logs/cron.log 2>&1
23 12 * * * <BASE_DIR>/run.sh --all extra-light --jitter 600 >> <BASE_DIR>/logs/cron.log 2>&1
17 22 * * * <BASE_DIR>/run.sh --all extra-light --jitter 600 >> <BASE_DIR>/logs/cron.log 2>&1
```

- `--account-gap 90,300` 可调整账号之间的随机间隔（秒），不写则默认 `60,180`（只读命令默认 `2,5`）。
- 若某趟不想带主号，加 `--no-default`；若只想跑某几个子号，用 `--account acc2 --account acc3` 或分别写不同时间的 crontab。

### 方案 B：每个号完全独立的定时时间点（错开更明显）

```cron
12 8 * * * <BASE_DIR>/run.sh daily --rounds 5 --jitter 600 >> <BASE_DIR>/logs/cron.log 2>&1
23 8 * * * <BASE_DIR>/run.sh --account acc2 daily --rounds 5 --jitter 600 >> <BASE_DIR>/logs/cron.log 2>&1
41 8 * * * <BASE_DIR>/run.sh --account acc3 daily --rounds 5 --jitter 600 >> <BASE_DIR>/logs/cron.log 2>&1
```

### 锁与覆盖范围说明

- **锁粒度精确到账号**：写任务（`daily`/`extra-light`/`signin`/`box`/`watch`/`native-extra`/`h5-extra`/`extra`/`claim-video`）只持有当前账号自己的锁；冲突时单号输出 `{"ok":true,"skipped":"already_running"}` 退出，`--all` 模式跳过该号继续跑后面的空闲号。
- **只读命令不加写锁**：`status`、`doctor` 随时可手动执行，不会因为在跑视频计时而被锁挡住。
- **`daily`（早 / 晚）**：签到 → `native-extra`（推送签到、商城、直播多阶段、单次浏览、Kepler、纯回执）→ `h5-extra`（吃饭补贴、睡觉/起床、连续打卡）→ 看视频 `rounds` 轮 → 宝箱冷却判断 → 兜底领红包 → 结算。晚上一趟建议在 **19:20** 左右启动（抖动 `600s`），确保在 **20:00 晚饭补贴截止**前完成前置任务。
- **`extra-light`（午 / 夜）**：只跑 `extra`（`native-extra` + `h5-extra`），补领午/夜宵、盲盒第二次进度。
- **10007 熔断保护**：任一账号检测到 `result=10007`（登录失效），立即停止**该号本轮后续写任务**（跳过后续刷视频/宝箱/上报），多号模式下继续执行下一个账号，绝不自动重登或连续重试。

## 3. `account.json` 配置说明（子号）

`accounts/<name>/account.json`（权限建议 `0600`）：

```json
{
  "enabled": true,
  "note": "老妈的号（红米Note）",
  "proxy": "http://user:pass@192.168.x.x:7890",
  "disable_receipt_tasks": false,
  "account_jitter": [90, 240],
  "env": {}
}
```

| 字段 | 默认 | 说明 |
|---|---|---|
| `enabled` | `true` | `false` 时 `--all` 自动跳过该号；但手动 `--account <name>` 点名仍执行（便于调试） |
| `note` | `""` | 备注，仅展示用 |
| `proxy` | 空 | 独立出口代理：`http://...`、`https://...`、`socks5://...` 或 `direct`（强制直连忽略系统代理）。**socks5 需先在 venv 执行 `pip install pysocks`**，否则 `accounts-doctor` 会报错拦截。配置后原生与 H5 所有请求统一走此代理，并忽略外部 `HTTP_PROXY`/`HTTPS_PROXY`；代理密码绝不写入日志 |
| `disable_receipt_tasks` | `false` | `true` 时关闭该号的 `20040`/`20039` 纯回执任务（子号默认显式设 `KS_DISABLE_RECEIPT_TASKS=0`，不受外部环境变量串扰） |
| `account_jitter` | 用全局 gap | 可选 `[最小秒, 最大秒]`，覆盖该号在 `--all` 中执行前的号间错峰间隔 |
| `env` | `{}` | 额外 `KS_` 前缀环境变量（**隔离保留键会被忽略**：`KS_DATA_DIR`/`KS_PROFILE_PATH`/`KS_TOKENS_PATH`/`KS_EXTRA_STATE_FILE`/`KS_PROXY`/`KS_API_ST`/`KS_API_SALT`/`KS_DISABLE_RECEIPT_TASKS`） |

> 未配置 `proxy` 的子号会清除继承的系统代理变量干净直连，并在 `accounts` 列表里显示 `(未单独配置，走默认网络出口)` 提醒你：多号若都直连 NAS 宽带出口，服务端会看到同一个公网 IP，建议有条件时按号配独立住宅/流量代理。

## 4. 新号接入标准流程（重要：按顺序做，绝不跳步）

新号接入有两条路线：
- **路线 A（真机 / 云手机 / 已隔离 `ANDROID_ID` 的模拟器导出三件套）**：适合已有独立设备环境的场景，见下方 4A。
- **路线 B（v1.5.0 新增：纯离线生成虚拟设备指纹 + 子号已有 `quickloginToken` 免短信绑定）**：不需要多台真机，只需要该**非主号子账号**已有登录态里含有效的 `quickloginToken`，见下方 4B。原理与边界详见 `references/device-fingerprint.md`。

### 4A 路线 A：真机/云手机导出三件套接入

#### 第 1 步：准备「真正独立设备指纹」的登录产物（三件套）

每个号必须在**相互隔离的真实安卓环境**（独立 `ANDROID_ID` 的不同真机、云手机实例，或明确隔离 `ANDROID_ID` 的模拟器多实例；**普通应用分身/双开往往 `ANDROID_ID`/`did` 相同，不算独立指纹**）里：
1. 用官方快手极速版 App **本人手动登录**该账号（收短信/扫码都在官方 App 内完成，本技能绝不调用任何短信/登录接口）。
2. 从该环境导出**同一时刻配套**的三个文件（不可跨设备拼合）：
   - `login_device_profile.json`（含 `query_raw`（`did`/`oDid`/`rdid`/`egid`/`mod` 等）、`common_form`、`kaw`、`base_headers`、`host`）
   - `login_tokens.json`（含 `kuaishou.api_st`、`kuaishou.api_client_salt`、`kuaishou.h5_st`、`user`）
   - `login_cookies.json`（含 `__NSWJ`、`region_ticket`；注意 `__NSWJ` 空值键也必须保留）
3. **绝不手改**现有 profile 里的 `did`/`mod` 去配旧 token：`did`/`mod`/`egid` 参与 URL/POST 参数与 `sig`、`sig3` 计算，`kaw` 参与 `kas` 签名和 H5 `signInput`，手改必报 `result=50` 或触发环境风控。脚本也绝不回写这些文件，保证同一号指纹稳定不变。
4. 请勿把凭证文件放进 Git 仓库；传输用私有 scp/U 盘，落地后权限收紧到 `600`。

### 第 2 步：一键导入 NAS（纯本地操作，零网络写请求）

把三件套放到 NAS 某临时目录（例如 `/tmp/ks_acc2`）后执行：

```bash
./run.sh init-account acc2 --from-dir /tmp/ks_acc2 --note "二号备注" --proxy "http://127.0.0.1:7892"
# 若暂不想让它进定时自动跑，先加 --disabled：
# ./run.sh init-account acc3 --from-dir /tmp/ks_acc3 --disabled
# 若希望该号不跑收藏/评论纯回执，加 --disable-receipt-tasks
```

`init-account` 会自动：创建 `accounts/acc2/{data,logs}`（0700）→ 复制凭证（0600，覆盖已存在文件需加 `--force` 且会先自动备份）→ 写 `account.json` → 跑**零网络**离线 `doctor` → 与现有全部账号做**指纹撞车与重复账号比对**。任何一项不通过都会返回退出码 `2` 并在报告中列出原因。

### 第 3 步：指纹撞车与凭证体检（零网络）

```bash
./run.sh accounts --pretty                  # 看所有号昵称、did 短哈希、出口、回执开关
./run.sh accounts-doctor --pretty           # 详细体检（有 ERROR 或启用账号撞车则退出码为 2）
./run.sh accounts-doctor --fix-permissions  # 顺便把所有凭证文件权限收紧到 600 / 目录 700
```

体检会检查两类撞车（所有 `did`/`egid`/`kaw`/代理密码均只显示或比对后输出 **SHA-256 短哈希**，不打印原文）：
- `device_fingerprint_collision`：两个号的 `did`/`oDid`/`rdid`/`egid`/`kaw` 任一字段相同 → **共用设备指纹**，风控关联高风险（常见于普通分身/同一模拟器未改机多开）；
- `duplicate_account`：两个目录的 `user.user_id` 或 `api_st` 相同 → **同一个快手账号重复导入**，会导致重复任务或互相顶号。

### 第 4 步：单号只读在线验证（先证明签名与 token 在该环境下被服务端认可）

```bash
./run.sh status --account acc2
./run.sh doctor --account acc2
```

确认返回 `ok=true`、能看到 `account.totalCoin`（而不是 `result=50` 签名失败或 `10007` 未登录）后，再把 `account.json` 里的 `enabled` 改为 `true`（或执行 `init-account` 时不加 `--disabled`）让它进入 `--all` 定时。

> `accounts-doctor` 撞车规则补充（v1.5.0）：`kaw` 若等于 Weapon SDK 官方冷启动默认兜底串（`MDAgOGjoRLeHCT6xRdsOAngNH4RQOdDTY7WVEbnxKJqLVJUDnvV26jVwacDZJjYLO8UzN8PYNaiJslgA`）属于白名单，不报撞车；其它任何个体 `kaw` 跨号相同仍报 `device_fingerprint_collision`。`did`/`oDid`/`rdid`/`egid` 始终不允许撞车。

### 4B 路线 B：独立虚拟设备指纹 + 免短信 quickLogin 绑定（v1.5.0）

适用前提：你手里有某个**子账号本人**（**绝不能是 NAS 主号**）已登录环境导出的 `login_tokens.json`，且里面带有未过期的 `quickloginToken`。脚本不会为它收发短信。

#### 第 1 步：把该子号现有的 `login_tokens.json`（可选带 `login_cookies.json`）放到 NAS 临时目录

例如 `/tmp/sub_acc2_tokens/login_tokens.json`（目录权限建议 700）。注意：
- 只需要这个 `login_tokens.json` 里的 `quickloginToken` 和 `user_id`，**它原来的 `login_device_profile.json` 不会拿来用**——工具会生成一套全新的虚拟设备 profile。
- 拿主号的 `login_tokens.json` 过来会被预检直接拦截（`conflictAccount='default'`，零网络请求退出码 2）。

#### 第 2 步（可选）：纯离线查看模板、生成指纹预览

```bash
./run.sh gen-fingerprint --list-models
./run.sh gen-fingerprint --model mondrian --out /tmp/mondrian_prof.json
```

内置 8 款自洽模板：`fuxi`（小米13）、`cupid`（小米12）、`mayfly`（小米12S）、`thyme`（小米10S）、`lisa`（小米Civi）、`matisse`（Redmi K50）、`xaga`（Redmi Note 11T Pro）、`mondrian`（Redmi K60），`auto` 随机挑选。

#### 第 3 步：执行免短信绑定（不发短信；最多 1 次刷新 + 1 次 quickLogin；风控立即停）

```bash
# 稳妥推荐：先不加 --enabled（绑定成功但保持 enabled=false，不进定时）
./run.sh bind-fingerprint acc2 --from-dir /tmp/sub_acc2_tokens --model auto --note "二号-独立指纹"

# 若该子号有独立出口代理，强烈建议绑定与后续任务走同一个代理：
# ./run.sh bind-fingerprint acc2 --from-dir /tmp/sub_acc2_tokens --model auto --proxy 'http://user:pass@host:port'
```

执行流程与安全保护：
1. **先零网络预检**：检查目标子号是否已有凭证（已有则需 `--force`，覆盖前自动备份旧文件到 `accounts/acc2/backup_fp_<ts>/`）、源凭证是否属于主号或已导入子号、源 `api_st` 是否重复、新 `did`/`oDid`/`rdid`/`egid` 是否与现有账号撞车。预检不过直接退出码 2，**一个网络包都不发**。
2. **新指纹 profile 自动清理关联源**：`did`/`oDid`/`rdid`/`egid`/`mod` 全部新生成，`build_props`/`sys_props` 同步给离线签名器；`kaw` 用官方默认兜底串，`passport_account_image` 用新设备初始值 `R_I_N_I`，**移除 `pUid`**（它其实是旧机上次登录的 `preUserId`）。
3. **免短信登录请求**（未登录态：不带旧 `api_st` Cookie、不带 `__NStokensig`、保留 `__NSWJ=`）：
   - 默认先调 `refreshQuickLoginToken`（参数 `quickLoginToken` 大写 L + `uid`）；普通失败回退原 token；**若 refresh 阶段就返回风控码/验证链接，直接停止，不再调 quickLogin**。
   - 再调 `quickLogin`（参数 `userId` + `quickloginToken` 小写 l + `raw` 毫秒时间戳 + `secret` 纯 Python RSA-2048 `SHA256withRSA` 签名），**只发 1 次，任何失败绝不重试**。
   - 遇到 `400023`、滑块、`error_url` 等安全验证立即停止并返回脱敏报告（验证 URL 会剥掉 query 防泄漏）。
4. **绑定失败零落盘**：只要 `quickLogin` 未成功，不写凭证也不写 `account.json`。
5. **绑定成功后的自动验证**：原子写入 `accounts/acc2/data/` 三件套（权限 600）→ 写 `account.json`（记录 `fingerprintTemplate`、`bindMethod='quickLogin'`）→ 跑零网络离线 `doctor` + 在线只读 `status`。任一验证失败或发现撞车，**自动把 `enabled` 设为 `false`** 并返回非零退出码。

#### 第 4 步：人工确认后启用，及后续免短信续期

```bash
./run.sh accounts-doctor --pretty        # 确认 0 撞车、0 重复账号
./run.sh --account acc2 status           # 手动再只读看一眼余额/签名是否正常
./run.sh set-enabled acc2 on             # 显式启用，让它进入 --all 定时
# 日后 api_st 过期（10007）但 quickloginToken 仍有效：保持 did/profile 不变刷新 token
./run.sh rebind-token acc2
```

- `rebind-token` **绝不改变**该子号 `login_device_profile.json` 的一个字节（`did`/`egid`/`mod`/`kaw` 完全不变），只更新 `login_tokens.json` 和 `login_cookies.json`（同样先自动备份），且默认保持原 `enabled` 状态（若在线只读 `status` 验证失败会自动改为 `enabled=false`）。`rebind-token` 同样拒绝操作主号 `default`。
- 重要提醒：`quickLogin` 对服务端等同于「这台新手机登录了该账号」，**可能按账号设备策略顶掉该子号在其它设备上的旧会话**；首次线上绑定效果（是否直接放行、是否返回滑块）需用非主号子号凭证实测确认，遇滑块工具会停手而不是硬闯。

## 5. 多号日常管理与常用命令

```bash
# 查全部号当前余额（串行只读，号间轻间隔，直接给出每个号的 totalCoin）
./run.sh --all status

# 手动单独给某个号跑一趟日常（输出原始命令结果；指定单个子号时不套多号汇总壳）
./run.sh --account acc2 daily --rounds 5 --jitter 120

# 多号模式汇总结果同时写入 <BASE_DIR>/logs/multi_last_run.json（权限 0600，不含 token）
```

所有账号均遵循同一红线：**绝不发短信、日常任务绝不自动登录/重登、不滑块/人脸绕过（遇验证即停）、不拿主号做指纹绑定试验、不投币/押注/提现、不伪造计时、纯回执零社区接口调用**。
