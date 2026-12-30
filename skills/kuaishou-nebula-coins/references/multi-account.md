# 多账号隔离、设备指纹与出口代理技术说明（v1.5.0）

本文记录多账号场景下的内部机制、为什么不能只手改 `did`、环境隔离细节与风控边界，供二次开发与排障查阅。v1.5.0 新增的离线虚拟设备指纹生成与免短信 `quickLogin` 绑定完整细节另见 `references/device-fingerprint.md`。

## 1. 设备指纹与签名链的真实绑定关系

`NebulaApiClient` 从 `login_device_profile.json` 加载：
- `host`、`query_raw`（URL 公共参数串，含 `did`、`oDid`、`rdid`、`egid`、`mod`、`appver`、`sys` 等约 53 个字段）、`common_form`（list of `[k, v]`，如 `cs`/`os`/`client_key` 等）、`kaw`、`base_headers`。
- 请求构造规则（`build_request_any`）：
  - GET / POST-JSON：`query_raw` 在前，`common_form` 中**不在 `query_raw` 出现过的键**才追加进 URL query；参与 `sig = md5(pt + SIG_SALT)` 的 `pt` 参数表 `both` 用 `query_raw` 优先 `setdefault`。
  - POST form-urlencoded：body 为 `biz_f + common_form`，`both` 仍是 `query_raw` 优先。
  - `sig3 = KwsgSigner.atlas_sign(path + sig)`；`kas = KasSigner.kas(path + sig3 + kaw)`；HTTP 头同时携带 `kaw` 与 `kas`。
- 登录凭证：`login_tokens.json` 的 `kuaishou.api_st`、`kuaishou.api_client_salt`（参与 `__NStokensig = sha256(sig + salt)`）与 `kuaishou.h5_st`（H5 鉴权）；`login_cookies.json` 的 `region_ticket` 与 `__NSWJ`（`__NSWJ` 即便空值键也必须出现在 Cookie 中，否则 `result=50`）。

由此得出两条硬约束：
1. **不能手改 `did`/`egid`/`mod` 去伪造「新设备」配旧 `api_st`**：服务端下发的 `egid` 由快手设备指纹服务生成，`api_st` 在登录时绑定当时环境；且 `did`/`mod`/`egid` 都在签名参数 `pt` 与 H5 `signInput` 里。改了轻则 `result=50`，重则判环境异常。
2. **离线签名器的机型属性与 `profile` 同步（v1.5.0 更新）**：
   - v1.4.0 及以前 `kwsg_offline.py` 的 `Build.MODEL` 固定为 `MI 9`、`sys_props` 默认 `sdk=30/model=MI 9/release=11`，当时只跑真机导出的小米机型 profile，因此未改签名器。
   - v1.5.0 引入多机型模板后，`KwsgSigner(rooted=True, build_props=bp, sys_props=sp)`、`XgsSigner(sys_props=sp)`、`KasSigner(sys_props=sp)` 与 `NebulaApiClient._ensure_signers()` 已支持**可选**从 `profile['build_props']` / `profile['sys_props']` 注入 `Build.MODEL/BRAND/DEVICE/FINGERPRINT/...` 与 `ro.build.version.*` 系统属性（`_KwsgJNI` 覆盖全部 17 个 Build 字段，`uninative.py` 的 `__system_property_get` 优先读实例级 `e.sys_props`）。
   - **主号零回归保证**：主号或真机导出的旧 profile 若没有 `build_props` / `sys_props` 两个键，传入签名器的参数均为 `None`，走与历史版本逐字节一致的默认分支（基准回归用例：`KwsgSigner(rooted=True).atlas_sign('/rest/n/test'+'a'*32)` 恒定输出 `27364365044b60616f6f6c6db17c533cb630261c737e7066`）。

## 2. 为什么「普通应用分身」可能体检不合格

`accounts-doctor` 按以下维度检测：
- **账号维度**：`login_tokens.json` 的 `user.user_id`（与 `api_st` 双重兜底）——若两个目录 `user_id` 相同，报 `duplicate_account`（同一快手号重复导入）。
- **设备维度**：`query_raw`（及 `common_form` 补充）的 `did`、`oDid`、`rdid`、`egid`，加上 profile 顶层的 `kaw`——任意一项在两个不同号间完全相同，报 `device_fingerprint_collision`。
  - **`kaw` 唯一白名单例外（v1.5.0）**：官方默认兜底 `kaw`（`WeaponHI.g(Context)` 在本地 SP `z_y_x_a` 无缓存时返回的硬编码常量，`MDAgOGjoRLeHCT6xRdsOAngNH4RQOdDTY7WVEbnxKJqLVJUDnvV26jVwacDZJjYLO8UzN8PYNaiJslgA`）不计撞车。原因：全新设备在 Weapon SDK 尚未拉取个体加密 `kaw` 前，真机请求本来携带的就是这同一个官方默认常量；反而把两台不同真机导出的同一个体加密 `kaw`（`MDJ3...`）复制给多个号才是强关联。除该官方默认常量外，任何两个账号的其它 `kaw` 相同仍照常报 `device_fingerprint_collision`。
  - 很多国产 ROM 的「应用分身/双开」只换应用包名或用户 ID，底层 `ANDROID_ID`、`did` 未变，甚至 `egid`/`kaw` 也完全一致；用这种分身导出的两个号，在本工具的体检里会直接被判撞车。
  - 真正隔离的做法：不同真机、不同云手机实例，或明确为每个实例配置独立 `ANDROID_ID`/设备序列号并重新激活快手设备指纹服务（首次启动快手 App 生成独立 `egid` 后再登录对应账号）。
  - 体检报告对 `did`/`kaw` 只给 `sha256(salt|value)[:12]` 短哈希用于跨账号核对，绝不打印完整值；`user_name`（昵称）属于非密钥展示字段，方便用户辨认每个目录对应哪个号。

## 3. 出口 IP 隔离：`KS_PROXY` 为什么一处设置就能管住全部请求

代码审计确认：
- 原生接口（`NebulaApiClient.api` → `build_request_any` → `self.http.request(...)`）走 `self.http`（`requests.Session`）。
- H5 接口（`H5EncourageClient` 与 `h5_extra_tasks.py` 里的 `hugeSignIn` 等）全部调用 `nc.http.request(...)`，同样走这同一个 Session。
- Node 子进程（`jose_worker.cjs`）只在本地计算 `__NS_sig4` 字符串，**不发任何网络请求**。

因此 `ks_coins.py` 中：
- 设置环境变量 `KS_PROXY=http://...` / `socks5://...` 时：
  - `self.http.proxies.update({'http': proxy, 'https': proxy})`
  - `self.http.trust_env = False`（忽略外部环境里的 `HTTP_PROXY`/`HTTPS_PROXY`/`ALL_PROXY` 以及 `.netrc` 代理配置，防止环境变量把某个号的请求拐到别的出口）
  - 原生 + H5 请求 **100% 统一走该代理**，不存在 H5 绕过代理直连导致同号 IP 分裂的问题。
- 设置 `KS_PROXY=direct` 时：不设 `proxies` 但 `trust_env=False`，强制直连并忽略系统代理。
- 未设置 `KS_PROXY` 时：`trust_env` 保持 requests 默认（`True`），与 v1.3.x 完全一致（保证老用户环境行为零变化）。
- 错误脱敏：`_redact()` 除原有的 `api_st`/`api_client_salt`/`kaw` 外，新增对完整 `KS_PROXY` URL、代理密码（原始/URL 编码/解码三种形态）的替换脱敏；`runner.py` 在子进程输出非 JSON 时也调用 `mask_proxy_password_in_text` 二次兜底。
- 注意：`socks5://` / `socks5h://` 依赖 `PySocks` 包（Python import 名为 `socks`）。`accounts-doctor` 会检查 `importlib.util.find_spec('socks')`，若配置 socks 代理但未装 PySocks 直接报 `errors`（退出码 2），避免运行到一半连接报错。

## 4. 子进程环境变量清洗与状态隔离矩阵

多号最大的隐患不是代码逻辑，而是**环境变量泄漏导致 A 号拿了 B 号的 token 或状态文件**。

`runner.py` 为子账号构造 `build_env()` 时：
1. 先 `pop` 掉全部继承自父进程（shell 或 crontab）的覆盖键：`KS_DATA_DIR`、`KS_PROFILE_PATH`、`KS_TOKENS_PATH`、`KS_EXTRA_STATE_FILE`、`KS_PROXY`、`KS_API_ST`、`KS_API_SALT`、`KS_DISABLE_RECEIPT_TASKS`；
2. 精确写入当前子号自己的：
   - `KS_DATA_DIR = <账号 data_dir>`
   - `KS_EXTRA_STATE_FILE = <账号根目录>/logs/daily_extra_state.json`（即使账号采用无 `data/` 子目录的扁平布局，也不会退化成父目录共享的 `logs/daily_extra_state.json`）
   - `KS_DISABLE_RECEIPT_TASKS = '1'`（配置开启）或 `'0'`（默认），明确不受外部环境变量影响
   - `KS_PROXY = <account.json 的 proxy>`（若配置）；未配置时额外清除 `HTTP_PROXY`/`HTTPS_PROXY`/`ALL_PROXY`（含小写）确保干净直连
3. CLI 层再传 `--data-dir <acct.data_dir>`（`ks_coins.py` 中 CLI 优先级高于环境变量），双保险。

默认主号（未指定 `--account` 或 `--account default`）：
- 保留原有环境变量继承行为，仅把 `KS_DATA_DIR` 设为 `<BASE_DIR>/data`（若外部未显式设 `KS_DATA_DIR`）和 `KS_EXTRA_STATE_FILE` 设为 `<BASE_DIR>/logs/daily_extra_state.json`（与旧版 `dirname(data_dir)/logs/daily_extra_state.json` 计算结果完全一致）。
- `last_run.json` 写在 `<BASE_DIR>/logs/last_run.json`，写锁文件为 `<BASE_DIR>/.run.lock`——老脚本和监控若读这些位置完全无感。

## 5. 行为层风控建议（代码已内建支持，配置取舍在用户）

- **串行不并发**：`--all` 严格串行，账号之间默认随机 sleep `60~180` 秒（`--account-gap MIN,MAX` 可调，或 `account.json` 的 `account_jitter` 按号覆盖），杜绝多号同一秒齐发任务。建议每个号通过错峰或独立 cron 时间保持自然间隔，而非几十秒一模一样连续跑完。
- **同一时刻不互踢**：`login_device_profile.json`、`login_tokens.json` 只读使用，Cookie 只在进程内存维护，不写回磁盘；多进程跑不同账号不会互相覆盖 token。但同一个号若在别处频繁手动重登，会把 NAS 上的 `api_st` 顶失效（触发 `10007`）。一旦出现 `10007`，编排器立即熔断该号后续写任务。子号若持有有效 `quickloginToken`，可手动执行 `./run.sh rebind-token NAME` 在**不改变 `did`/`profile`** 的前提下免短信刷新 token（脚本绝不自动触发重登、绝不重试轰炸）；否则需在原登录环境重新登录后更新凭证三件套。
- **高回报但敏感的任务按号开关**：直播多阶段（约 20 秒内连续上报 4 个累计时长阶段）与纯回执（`20040`/`20039`）在单号低频下已验证有效；多号矩阵若担心服务端策略收紧，可在个别号或全部子号的 `account.json` 设 `"disable_receipt_tasks": true`（或后续自行扩展开关），不把鸡蛋放在同一个行为特征里。
- **实名与提现隔离**：金币每日 0 点自动兑换现金没问题，但提现接口（`137`）脚本永不触碰；多账号绑定同一微信/支付宝实名提现属于平台重点打击的关联维度，与设备指纹无关，需用户本人知悉。
