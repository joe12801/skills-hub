# 独立设备指纹生成与免短信 quickLogin 绑定（v1.5.0）

本文说明 `scripts/ks_fingerprint.py` 与 `deploy/nas/runner.py` 中独立指纹管理命令的原理、协议依据、安全边界与使用方法。

## 0. 一句话定位与红线

- **做什么**：在纯 Python 离线生成一套**机型、分辨率、SDK、芯片平台、`Build` 属性、系统属性全部自洽**的全新虚拟安卓设备 profile（新 `did`/`oDid`/`rdid`/`egid`/`mod`），再用某个**非主号子账号已有的 `quickloginToken`** 调快手官方免短信快捷登录接口 `quickLogin`，让**服务端亲自在这台新虚拟设备指纹上签发绑定的 `api_st` / `api_client_salt` / `h5_st`**。
- **为什么不是只改 `did`**：`api_st` 在登录时与当时的设备环境/`did` 绑定，且 `did`/`mod`/`egid`/`kaw` 都参与 `sig`/`sig3`/`kas` 计算。只改 profile 里的 `did` 配旧 `api_st` 必然验签失败或判环境异常。必须先有新自洽指纹，再通过登录接口换取服务端认可的 token。
- **与 `ks_coins.py` 的边界**：
  - 任务客户端 `scripts/ks_coins.py` **不含任何登录或短信接口**。
  - 独立的 `scripts/ks_fingerprint.py` 内部硬编码请求白名单 `ALLOWED_LOGIN_PATHS`，**只允许**：
    - `POST /rest/n/user/login/refreshQuickLoginToken`
    - `POST /rest/n/user/login/quickLogin`
  - 其余任何路径（包括一切 `requestMobileCode` / `send` / `verify` 短信路径）在客户端层直接 `RuntimeError` 拒绝，**代码里根本没有实现任何短信接口，也不依赖 `cryptography`（RSA 全部纯标准库）**。
- **绝不自动做的事**：绝不主动收发短信；绝不绕过滑块/人脸/安全验证；遇 `400023`/`400016`/`400021`/`400022`/`46003` 或非空 `error_url`/`captchaUrl`/`verifyUrl` 等验证链接立即停手；`quickLogin` **最多只发 1 次，任何失败绝不重试**；绝不拿内置主号（`default`）的 token 做绑定或把主号重绑成子号。

## 1. 全新设备 profile 的自洽规则

### 1.1 机型模板（`DEVICE_TEMPLATES`，8 款）

| 模板名 | 机型 | `mod` | Android / SDK | `boardPlatform` | SoC | 分辨率 / `ddpi` | MIUI incremental 示例 |
|---|---|---|---|---|---|---|---|
| `fuxi` | 小米 13 | `Xiaomi(2211133C)` | 13 / 33 | `kalama` | Snapdragon 8 Gen 2 | 1080x2400 / 440 | `V14.0.31.0.TMCCNXM` |
| `cupid` | 小米 12 | `Xiaomi(2201123C)` | 12 / 31 | `taro` | Snapdragon 8 Gen 1 | 1080x2400 / 440 | `V13.0.42.0.SLCCNXM` |
| `mayfly` | 小米 12S | `Xiaomi(2206123SC)` | 12 / 31 | `taro` | Snapdragon 8+ Gen 1 | 1080x2400 / 440 | `V13.0.12.0.SLTCNXM` |
| `thyme` | 小米 10S | `Xiaomi(M2102J2SC)` | 11 / 30 | `kona` | Snapdragon 870 | 1080x2340 / 440 | `V12.5.16.0.RGACNXM` |
| `lisa` | 小米 Civi | `Xiaomi(2107119BC)` | 11 / 30 | `lito` | Snapdragon 778G | 1080x2400 / 440 | `V12.5.8.0.RKVCNXM` |
| `matisse` | Redmi K50 | `Redmi(22041211C)` | 12 / 31 | `mt6895` | Dimensity 8100 | 1080x2400 / 440 | `V13.0.21.0.SLNCNXM` |
| `xaga` | Redmi Note 11T Pro | `Redmi(22041216C)` | 12 / 31 | `mt6895` | Dimensity 8100 | 1080x2460 / 440 | `V13.0.13.0.SLOCNXM` |
| `mondrian` | Redmi K60 | `Redmi(23013RK75C)` | 13 / 33 | `taro` | Snapdragon 8+ Gen 1 | 1440x3200 / 526 | `V14.0.27.0.TMNCNXM` |

传 `auto` 时每次用 `secrets` 随机挑一款模板。

### 1.2 字段生成与不可变参数

- `did` / `oDid` / `rdid`：各自独立生成 `ANDROID_` + 16 位小写 hex（总长 24），三者互不相同，也不同于基准 profile。
- `egid`：`DFP` + 61 位大写 hex（总长 64），全新随机（不会拿旧机 `egid`）。
- `mod` = `device_name` = `Brand(Model)`；`boardPlatform`、`socName`、`androidApiLevel`、`sys=ANDROID_<release>`、`sw`/`sh`/`ddpi`/`sbh`、`totalMemory` 全部按模板同步更新。
- `did_gt`：随机落在 2～20 天前（模拟非当天刚买新机）；`cold_launch_time_ms`：落在本次生成前 2～92 秒。
- **绝不动版本绑定键**：`appver`（`14.11.40.12202`）、`ver`（`14.11`）、`kcv`（`1647`）、`kpn`（`NEBULA`）和 `common_form` 里的 `client_key`（`2ac2a76d`）保持与基准完全一致（与随包 SO 和签名盐绑定）。
- `query_raw` 重建规则：`urllib.parse.quote(str(v), safe='')`（括号编码为 `%28`/`%29`、空格为 `%20`）；解析手写 `split('&')` + `unquote`，**禁用 `parse_qsl`/`unquote_plus`**，确保空值键和 `+` 不丢不变。已在真实基准 `query_raw` 上验证 `build_query_pairs(parse_query_pairs(q)) == q` 逐字节相等。

### 1.3 清除三处隐藏的跨号强关联（APK DEX 字节码核实）

静态核对快手极速版 14.11 APK 字节码后发现，直接复用旧手机 profile 会带出三个「跨号同串/带旧号痕迹」的强关联字段，`generate_profile` 已全部处理：

1. **移除 `pUid`**：
   - `Laea/c;->b` 中 `pUid` 取自 `p21/g.D()`，实现类 `Lcom/kwai/framework/network/access/params/e;->D()` 返回的是 `QCurrentUser.me().getPreUserId()`——**本机上一次登录的快手账号 ID**，并不是随机安装 ID。
   - 真机在 `preUserId` 为空时直接 `map.remove("pUid")`。全新虚拟设备无历史登录用户，因此**必须删除 `pUid`**，绝不能继承基准手机的 `pUid`（否则把别的快手号 ID 贴在新设备脑门上）。
2. **`passport_account_image` 写为新设备官方初始值 `"R_I_N_I"`**：
   - `Lklm/c`（super `Lhea/g`）在开关 `ugAccoutNetAddRiskParam` 开启时写入 `WeaponHI.dd(21)`；`WeaponHI` 静态字段 `img` 初始值即为 `"R_I_N_I"`，当 SP `a_y_q_z` 没有 `VIMG_` 缓存时 `dd(21)` 返回 `R_I_N_I`。
   - 旧真机 profile 里的 `VIMG_...`（长度上千字符）是该旧手机 Weapon 加密指纹缓存，内含旧机特征，跨号共用等于自报家门；新设备统一写官方冷启动占位值 `R_I_N_I`。
3. **顶层 `kaw` 使用 Weapon SDK 官方默认兜底串（`WEAPON_DEFAULT_KAW`）**：
   - `WeaponHI.g(Context)` 在 SP `z_y_x_a` 无缓存时返回硬编码默认常量 `MDAgOGjoRLeHCT6xRdsOAngNH4RQOdDTY7WVEbnxKJqLVJUDnvV26jVwacDZJjYLO8UzN8PYNaiJslgA`。
   - 新虚拟设备尚未有个人加密 `kaw` 缓存，带官方默认串与真机冷启动行为一致；避免多个子号共用某一台 MI 9 导出的个体 `kaw`。
   - `accounts-doctor` 对该官方默认常量做了撞车白名单豁免（其它任何个体 `kaw` 跨号相同仍报错）。

### 1.4 与离线签名器联动（`build_props` / `sys_props`）

新 profile 额外写入：
- `build_props`：覆盖 `_KwsgJNI` 读取的全部 17 个 `android.os.Build` / `Build$VERSION` 键（`MODEL`/`BRAND`/`DEVICE`/`PRODUCT`/`MANUFACTURER`/`HARDWARE`/`FINGERPRINT`/`BOARD`/`DISPLAY`/`ID`/`TAGS`/`TYPE`/`HOST`/`USER`/`RELEASE`/`CODENAME`/`SDK`）。
  - `FINGERPRINT` 严格按标准三段格式：`brand/device/device:release/buildId/incremental:user/release-keys`（只有 2 个冒号）。
  - Android 大版本首字母自洽：`release=13` 要求 `buildId` 与 `incremental.split('.')[4]`（如 `TMCCNXM` 的 `T`）首字母为 `T`；`12` 对应 `S`，`11` 对应 `R`。
- `sys_props`：覆盖 `ro.build.version.sdk`、`ro.build.version.release`、`ro.build.fingerprint`、`ro.product.model` 等 `__system_property_get` 读取值。

`NebulaApiClient._ensure_signers()` 在 `profile` 含这两个键时传给 `KwsgSigner`/`XgsSigner`/`KasSigner`；主号 profile 没有这两个键时参数为 `None`，与旧版默认签名输出完全一致（已有固定基准哈希回归测试保护）。

## 2. 免短信 `quickLogin` 绑定协议细节

字段结构逐一对照 APK Retrofit 接口 `Lklm/a` 与调用链 `Lqlm/c0` / `Lqlm/z` / `Lqlm/y` / `LoginHelper.c` 核实：

### 2.1 请求处于「未登录态」

- 使用独立的临时数据目录（用完即删）构造 `NebulaApiClient` 包装器 `_RestrictedLoginClient`，**强制 `api_st=''`、`api_client_salt=''`**：
  - URL **不带 `__NStokensig`**；
  - Cookie **不带 `kuaishou.api_st`**，只带 `region_ticket`（若有）与 `__NSWJ=`（空值键必须存在）；
  - `trust_env=False`，环境变量与系统代理先清洗再按指定 `proxy` 设置（避免把登录请求路由到非预期出口）。
- 所有请求仍走完整的离线签名链：`sig = MD5(pt + '772867c19925')`、`__NS_sig3`、`__NS_xfalcon`、HTTP 头 `kaw` 与 `kas`（用新 `did`/`mod`/`build_props` 现算，长度正常）。
- 同时开启 `fingerprint` 环境隔离 context manager，临时清除外部 `KS_API_ST`/`KS_API_SALT`/`KS_PROFILE_PATH` 等变量，退出后恢复原环境。

### 2.2 第 1 步（可选，默认开）：刷新 `quickLoginToken`

- 路径：`POST /rest/n/user/login/refreshQuickLoginToken`
- form 仅两项（注意参数名大小写）：
  - `quickLoginToken`（**大写 L**）：源 `login_tokens.json` 里的 `quickloginToken` 值；
  - `uid`：源凭证 `user.user_id`（或 `uid`）。
- 返回 `result == 1` 且带新 `quickLoginToken` 时，用新 token 替换后续登录参数；普通业务失败或网络超时按官方 `onErrorReturn` 逻辑**回退原 token 继续第 2 步**。
- **例外：若返回命中风控码或携带非空 `error_url` 等验证链接，立即终止，绝不继续发起 `quickLogin`**（总网络请求停在 1 次）。

### 2.3 第 2 步：单次 `quickLogin`（绝不重试）

- 路径：`POST /rest/n/user/login/quickLogin`
- form 参数（注意此处是**小写 l** 的 `quickloginToken`）：
  - `userId`：账号数字 ID 字符串；
  - `quickloginToken`：刷新后的 token（未刷新或刷新回退时为原 token）；
  - `raw`：当前毫秒时间戳字符串 `str(int(time.time()*1000))`（临发前现算）；
  - `secret`：纯标准库现场生成 RSA-2048 密钥对（Miller-Rabin 素数检测，`e=65537`），对 `raw` 做 `SHA256withRSA`（PKCS#1 v1.5 + SHA-256 DigestInfo）签名后标准 Base64（签名原始长度 256 字节，Base64 长度 344）；
  - 可选 `prefetchPhoneNumber`（仅显式传入非空号码时附带，对应官方 `olm/b.a`）。
- **`publicKey` 默认不附带**：APK 中 `quickLogin` 的生产分支 `Lqlm/y` / `Lqlm/z` / `Lqlm/a0` 的 Map 里没有 `publicKey`（`publicKey` 属于 `defaultLogin` 的 `e(Map)` 分支）。模块保留了 `include_public_key=False` 参数仅供以后离线排查，**绝不在失败后自动加参重试**。
- 成功判定必须同时满足：
  1. 响应 JSON `result == 1`；
  2. `kuaishou.api_st` 与 `kuaishou.api_client_salt` 非空；
  3. 响应 `user.user_id`（若有）与请求的 `uid` 一致。
- 落盘 tokens 里的 `quickloginToken` 优先保存服务端本次响应新签发的 `quickloginToken`（便于后续 `rebind-token`），无则保存本次实际使用的 token；同时保存 `api_st`、`api_client_salt`、`h5_st`（如有）、`passToken`、`sid`、`user`、`quickloginTokenExpireTime` 等；cookies 只保存 `region_ticket`/`__NSWJ`/`kuaishou.api_st`。

## 3. 安全护栏与落盘原子性

- **纯本地预检先于一切网络请求**（`runner.py bind-fingerprint`）：
  1. 源文件必须可读且含 `quickloginToken`；`common_form` 若残留非空 `token`/`api_st` 也会被 `ks_fingerprint` 预检拒绝；
  2. 目标子号 `accounts/<NAME>/` 已有 `login_tokens.json` 时，未加 `--force` 直接拒绝（退出码 2，`networkRequestsSent=0`）；
  3. 源凭证 `user_id` 若等于主号（`default`）的 `user_id`，或源 `api_st` 与主号/其它子号相同，直接拒绝（防止拿主号做试验或同一快手号重复导入）；若源 `user_id` 已属于另一个已导入子号也拒绝；
  4. 目标账号名必须是合法子账号名（1～32 位字母数字/`_`/`-`），**拒绝 `default`**；
  5. 新 profile 的 `did`/`oDid`/`rdid`/`egid` 不得与任何其它已有账号撞车（`--force` 重绑自身时排除目标自身）。
- **失败零污染**：只要 `bind_with_quicklogin` 返回 `ok=False`（含风控 `400023`、网络异常、uid 不符、超时），`save_bound_artifacts` 直接拒绝写入；`runner.py` **既不写凭证文件也不写 `account.json`**，并输出 `credentialsWritten=false, accountJsonWritten=false, retrySuppressed=true`。
- **原子写入与备份**：写凭证用同目录临时文件 + `fsync` + `os.replace`；目录权限 `0700`、文件权限 `0600`；覆盖已有文件前自动备份到 `accounts/<NAME>/backup_fp_<时间戳>/`。
- **绑定后验证与默认不启用**：
  - 成功落盘后自动跑零网络离线 `doctor`（验证签名器与凭证就绪、`networkRequestsSent==0`）+ 只读 `status`（可用 `--no-verify` 关闭在线只读验证）。
  - 验证或撞车检查任一不通过：强制把 `account.json` 的 `enabled` 改为 `false` 并返回非零退出码（已写入的绑定凭证保留供排查，不会被 `--all` 误跑）。
  - 即使全部通过，**不加 `--enabled` 时 `enabled` 也是 `false`**，不会自动进入定时任务；确认后执行 `./run.sh set-enabled NAME on` 显式启用。
- **脱敏**：`public_view()` 剥离所有 `_` 开头内部键（含 `_artifacts` 明文）；错误文本中的 token、`api_st`、代理密码一律替换为 `***`；`error_url` 只保留 `scheme://host/path`，剥离可能含 session token 的 query。测试中有专门断言验证公开输出不含 `api_st`/`salt`/`quickloginToken`。

## 4. 命令行用法

### 4.1 NAS 编排器入口（推荐）

```bash
cd /home/<user>/ks-coins   # 或你的 <BASE_DIR>

# 1) 查看支持的机型模板（纯离线零网络）
./run.sh gen-fingerprint --list-models

# 2) 纯离线生成一个新设备 profile 到文件（不登录、不碰任何账号）
./run.sh gen-fingerprint --model fuxi --out /tmp/fuxi_profile.json
# 不加 --out 时完整 profile 在返回 JSON 的 profile 字段里（不含任何 token）

# 3) 首次给子号绑定独立指纹（先用非主号子号已有的 login_tokens.json 目录）
#    默认成功也不启用定时；先验证再手动启用更稳：
./run.sh bind-fingerprint acc2 --from-dir /path/to/sub_tokens_dir --model auto --note "二号-独立指纹"
#    如需绑定同时独立代理、关闭纯回执并启用：
# ./run.sh bind-fingerprint acc2 --from-dir /path/to/sub_tokens_dir --model mondrian \
#     --proxy 'http://user:pass@host:port' --disable-receipt-tasks --enabled

# 也可以直接指定凭证文件而非目录，或指定已离线生成好的 profile 文件：
# ./run.sh bind-fingerprint acc2 --tokens-file /path/login_tokens.json --profile /tmp/fuxi_profile.json

# 4) 查看与体检（0 撞车、0 重复账号后才考虑启用）
./run.sh accounts --pretty
./run.sh accounts-doctor --pretty --fix-permissions

# 5) 确认只读验证结果后，显式启用 / 停用子号
./run.sh set-enabled acc2 on
./run.sh set-enabled acc2 off

# 6) 日后该子号 api_st 过期（10007）但 quickloginToken 仍有效：保持 did 不变免短信刷新 token
./run.sh rebind-token acc2
# 也可指定外部新导出的同账号 login_tokens.json（uid 必须与该子号一致）：
# ./run.sh rebind-token acc2 --from-dir /path/to/fresh_sub_tokens
```

`bind-fingerprint` 常用开关一览：

| 参数 | 作用 |
|---|---|
| `NAME`（或 `--account NAME`） | 子账号目录名（必填，不能是 `default`） |
| `--from-dir DIR` / `--tokens-file FILE` | 源 `login_tokens.json` 所在目录或直接文件路径（二选一） |
| `--model NAME` | 机型模板名或 `auto`（默认 `auto`） |
| `--profile FILE` | 直接使用指定的已生成 profile（不再现场生成） |
| `--base-profile FILE` | 现场生成 profile 时使用的基准 profile（默认自动查找主号/包内基准） |
| `--proxy URL` / `direct` | 登录绑定请求及该子号后续任务使用的出口；不填则沿用子号原配置或直连 |
| `--enabled` | 绑定且验证全部通过后立即设为 `enabled=true` 进入 `--all`（默认 `false`） |
| `--disable-receipt-tasks` | 该子号关闭 `20040`/`20039` 纯回执任务 |
| `--note TEXT` | 子号备注 |
| `--force` | 目标子号已有 `login_tokens.json` 时允许覆盖（覆盖前自动备份旧文件；uid 撞其它号仍拒绝） |
| `--no-refresh` | 跳过 `refreshQuickLoginToken`，直接拿原 `quickloginToken` 调 `quickLogin`（总请求只有 1 次） |
| `--no-verify` | 跳过绑定后的只读 `status` 在线验证（离线 `doctor` 仍会执行） |

### 4.2 独立模块 CLI（不经 runner）

```bash
python scripts/ks_fingerprint.py templates
python scripts/ks_fingerprint.py gen --base-profile /path/login_device_profile.json --out /tmp/new_prof.json --model fuxi
# 注意：bind 子命令面向底层调试；若目标目录已有凭证需显式 --force 且会先备份。日常请优先用 runner 的 bind-fingerprint（带主号/撞车全套预检）。
python scripts/ks_fingerprint.py bind --profile /tmp/new_prof.json --from-dir /path/to/sub_tokens --out-dir /tmp/test_bind_dir --proxy direct
```

## 5. 首次真实绑定前必须了解的事实与边界

1. **截至 v1.5.0 发布时的验证状态**：
   - 纯 Python RSA-2048 签名与 X.509 编码已通过独立裸数学校验及 `cryptography` 交叉验签；
   - 全部请求构造与真实 Unicorn 离线 `sig`/`sig3`/`xfalcon`/`kas` 出签在内存桩（`FakeHttpSession`）下逐项校验通过；
   - 风控单次熔断（`400023` 只发 1 次 `quickLogin`、refresh 风控不再发 `quickLogin`）、refresh 超时回退原 token、白名单拒绝非登录路径、失败零落盘、主号保护、重复账号拒绝、`rebind-token` profile 字节不变、10007 自动禁用等均已在离线单元测试覆盖（PC 与 NAS 双端 9/9 通过，多账号回归 8/8 通过）；
   - **尚未用真实子号 `quickloginToken` 向线上发过 `quickLogin` 请求**。服务端是否允许已有 `quickloginToken` 在全新未知 `did` 上直接换取新设备会话、是否返回新设备验证/`400023` 滑块，只有拿**非主号子号本人的 `quickloginToken`** 做单次实测才能确认。
2. **为什么会「顶号」或「要求验证」**：`bind-fingerprint` 对服务端而言等价于把该快手账号登录到一台「新安卓手机」上。不同账号的设备策略不同：
   - 理想情况：签发独立的多设备会话，返回绑定新 `did` 的新 `api_st`/`h5_st` 和新轮换 `quickloginToken`；
   - 常见情况：新设备登录成功但按平台策略顶掉同账号旧设备会话（例如原手机 App 提示在其他设备登录，或反过来原手机活跃把 NAS 顶成 `10007`）；
   - 风控情况：返回 `400023` / `error_url`（要求滑块、新设备验证或人脸）。此时工具会**立即停手、绝不重试、不落盘**，该账号应回官方 App 正常使用或人工处理，不能强行刷接口。
3. **主号绝对保护**：内置主号 `default`（`data/`）无论在预检、文件写入还是 `set-enabled` 中都被硬性保护；`rebind-token` 也拒绝操作 `default`。首次实测请务必只选一个**非主号**子账号。
4. **IP 与行为关联仍然存在**：独立设备指纹解决的是「设备维度不串号」，不解决公网出口 IP 和实名提现关联。多号同跑仍建议按 `references/multi-account.md` 配置每号独立代理或独立 cron 错峰 20～40 分钟，不要 4～5 个号在同一出口秒级连轴转。
