# NAS / Linux 定时部署说明（ks-coins）

本目录提供生产环境验证过的 NAS 定时编排器 `runner.py` 与带 `flock` 单实例锁的入口脚本 `run.sh`，与 `scripts/ks_coins.py`（v1.3.1）配套使用。

## 目录布局

推荐 NAS 部署目录 `<BASE_DIR>`（例如 `/home/your/ks-coins/`）：

```text
<BASE_DIR>/
├── run.sh                 # 来自 deploy/nas/run.sh（chmod 755）
├── runner.py              # 来自 deploy/nas/runner.py（chmod 755）
├── README.txt             # 可选说明文档
├── scripts/               # 整个 Skill 的 scripts/ 目录（含 ks_coins.py、SO、nebula_mini.apk 等）
├── venv/                  # Python 虚拟环境（需安装 requests、unicorn、pyelftools）
└── data/                  # 登录凭据目录（权限 700，login_device_profile.json 与 login_tokens.json 权限 600，切勿提交 Git）
    └── logs/ 或 <BASE_DIR>/logs/  # 日志与状态目录
```

> 也可以不复制文件，直接在 Skill 目录里原位调用 `deploy/nas/runner.py` 或 `deploy/nas/run.sh`，脚本会自动向上定位 `<skill>/scripts/ks_coins.py`（此时请通过 `KS_DATA_DIR` 指定凭据目录，日志与状态写入 `<BASE_DIR>/logs` 或 `KS_EXTRA_STATE_FILE` 指定路径）。

## 定时任务示例（crontab -e）

```cron
# kuaishou-nebula-coins (ks-coins)
12 8 * * * <BASE_DIR>/run.sh daily --rounds 5 --jitter 900 >> <BASE_DIR>/logs/cron.log 2>&1
47 19 * * * <BASE_DIR>/run.sh daily --rounds 5 --jitter 900 >> <BASE_DIR>/logs/cron.log 2>&1
23 12 * * * <BASE_DIR>/run.sh extra-light --jitter 600 >> <BASE_DIR>/logs/cron.log 2>&1
17 22 * * * <BASE_DIR>/run.sh extra-light --jitter 600 >> <BASE_DIR>/logs/cron.log 2>&1
```

把 `<BASE_DIR>` 替换为你的实际部署路径（避免把真实用户名路径硬编码进代码仓库）。若用非默认路径的凭据目录，可在 crontab 顶部加一行 `KS_DATA_DIR=/path/to/work`。

## 四趟定时各自覆盖范围

- **`daily`（08:12 / 19:47）**：签到 → `native-extra`（推送签到、商城浏览、直播多阶段 `61199`/`61244`、单次浏览 `60546`/`252`/`60221`、Kepler 内层 `60587`/`61504`/`61525`、纯回执 `20040`/`20039`）→ `h5-extra`（吃饭补贴、睡觉/起床、连续打卡每日签到）→ 看视频 `rounds` 轮与领视频红包 → 宝箱冷却判断 → 兜底领红包 → 结算状态。
- **`extra-light`（12:23 / 22:17）**：只跑 `extra`（即 `native-extra` + `h5-extra`），不跑视频轮次，补领午间/夜间餐补、盲盒第二次进度及当日剩余回执类任务。
- **单实例锁**：`run.sh` 用 `flock -n` 持有 `<BASE_DIR>/.run.lock`，上一趟未结束时后续触发会输出 `{"ok":true,"skipped":"already_running"}` 并直接退出，绝不并发叠加。

## 幂等与频控保证

- 状态文件默认 `<BASE_DIR>/logs/daily_extra_state.json`（可用 `KS_EXTRA_STATE_FILE` 覆盖），按**北京时间日期**切日，记录各单次任务当日已尝试次数（盲盒上限 2 次，其余单次任务上限 1 次，失败也不换参重试）。
- 直播多阶段每轮上报前重读实时 `widgetParams`，只有 `reportKey` 或 `targetProgress` 前进（或外层 `TASK_COMPLETED`）才继续下一阶段，阶段间至少间隔 4 秒。
- 纯回执 `20040`/`20039` 仅调用任务中心 `/rest/n/encourage/unionTask/report`（token 用 `taskIdentityToken`），**从不调用社区评论/收藏接口，账号零真实留痕**；如不希望自动跑这两项，设置环境变量 `KS_DISABLE_RECEIPT_TASKS=1` 即可关闭。
- 状态文件权限自动设为 `0600`，只存日期、次数、结果码与金币差，**不存任何 token**。
