# 签名体系、离线 Unicorn 执行与最小化 APK 原理

本文记录快手极速版（NEBULA，`14.11.40.12202`）纯 Python 离线签名的全部已验证细节，方便后续版本变化时自行复现与对拍。

## 1. 签名参数总览

每个已登录业务请求需要的签名与凭证项：

| 名称 | 位置 | 生成公式 / 来源 |
|---|---|---|
| `sig` | URL query | `md5_hex(pt + "772867c19925")`（`772867c19925` 是 App 级公开常量） |
| `__NS_sig3` | URL query | `KwsgSigner(rooted=True).atlas_sign(path + sig)`（本地 Unicorn 跑 `libkwsgmain.so` 的 `KSecurity.atlasSign` 逻辑） |
| `__NS_xfalcon` | URL query | `XgsSigner().xfalcon(path + pt)`（本地 Unicorn 跑 `libksxgs.so`），拼进 URL 时用 `urllib.parse.quote(xf, safe='')` |
| `__NStokensig` | URL query | `sha256_hex(sig + kuaishou.api_client_salt)`（仅已登录请求，salt 来自 `login_tokens.json`） |
| `kas` | HTTP Header | `KasSigner().kas(path + sig3 + kaw)`，内部调 `W.pr(99999, 2, len(oriString)*2, oriString)`，输出 34 位字符串（本地 Unicorn 跑 `libw_fixed.so`） |
| `kaw` | HTTP Header | 设备公共参数 profile 中的 `kaw`（Weapon SDK 会话缓存值） |
| Cookie | HTTP Header | 仅携带 `region_ticket`、`__NSWJ`、`kuaishou.api_st`（**空值键 `__NSWJ=` 也要保留**） |

公共请求头保留 profile 的 `base_headers`，并将 `User-Agent` 设为 `kwai-android`，`X-REQUESTID` 设为毫秒时间戳拼接 6 位随机数（非签名字段）。

## 2. `pt` 与 `common_form` 精确规则（83 条真机样本验证）

设备 profile 中的两个公共参数集合：

- `query_raw`：设备公共 query 字符串（约 53 个键，含 `did`、`oDid`、`egid`、`mod`、`appver`、`kpn=NEBULA`、`kpf`、`sys` 等；**不含 `cs` 和 `client_key`**）。
- `common_form`：公共拦截器参数列表，含 `cs='false'`、`client_key='2ac2a76d'`、`videoModelCrowdTag=''`、`pUid`、`os='android'`、`uQaTag=''`，以及只在特定场景用的 `passport_account_image`。

### 三种请求形态对照表

| 请求类型 | `common_form` 放到哪里（除 `passport_account_image`） | `pt` 的输入集合 |
|---|---|---|
| `GET` | URL query（同名键不重复追加，保留已有值） | **仅 URL query** |
| `POST` + JSON body（`Content-Type: application/json`） | **URL query**（不是 body！） | **仅 URL query**（JSON body 完全不参与 `pt`；KRN 的 `RequestConfig.mSigForJsonBody` 默认也是 `false`） |
| `POST` form-urlencoded | form body（`biz_form + common_form`） | URL query 与 form 合并成 map（同名键 **query 优先**，用 `setdefault`），并剔除 `sig`/`sig2`/`__NS*` |

### `pt` 拼串步骤（严格照做）

1. 手动按 `&` 分割字符串，再对每段按第一个 `=` 拆成 key/value（允许无 `=` 的段值为空），然后分别 `urllib.parse.unquote`（**不能用 `unquote_plus`，不能用 `parse_qsl`/`parse_qs`**，因为后者会把空值键丢掉或把 `+` 变成空格）。
2. 剔除所有以 `__NS` 开头的键，以及 `sig`、`sig2`。
3. 若属于 form 合并场景，把 form 项用 `setdefault` 合并（同名 key 保留 query 的值）。注意空字符串值（如 `uQaTag`、`videoModelCrowdTag`）**保留在 map 中**，最终拼出 `uQaTag=videoModelCrowdTag=...` 这样的连续 `k=v`。
4. 按 key 字典序（Python `sorted(keys)`）排序，**无任何分隔符**直接拼接 `k + '=' + v`。

离线验证结论：对 `golden_sign` 抓包的 83 条真机 `sign_f` 记录做离线重算，`pt == 按上述规则拼出的字符串` 且 `MD5(pt + '772867c19925') == 真机 sig` 在对应类别中 100% 吻合（JSON POST 的 `pt` 全部等于 URL query 的规范化拼接）。底层 `getFormBodyMap` 反汇编也确认只处理 `application/x-www-form-urlencoded` 的 `FormBody`，非 FormBody 不会被当 form 参与常规 `pt`。

### 真机请求 `pt` 排障建议（如在别的环境对拍）

若换版本后签名不过，最省时间的办法不是盲猜，而是在已 Root 且授权的自有机型上用 Frida hook 客户端构造 `pt` 的方法（或 `mdn` 签名拦截器计算 `sig` 的位置），导出一次真实请求的 `pt` 原文，与你本地拼出的 `pt` 逐字符 diff（找第一个不同下标）。本技能脚本离线重放与真机 diff 已足够定位所有规则差异，无需高频联机试错。

## 3. 离线签名器与自带 SO 清单

`scripts/` 目录下的离线模拟运行栈（纯 Python + Unicorn ARM64 + pyelftools，不需要 Java、不需要 Android 设备、不需要 Frida）：

| 文件 | 作用 |
|---|---|
| `uninative.py` | ARM64 ELF 加载器与 Unicorn 环境（映射内存、重定位、初始化数组 `.init_array`、JNI 调用桩、虚拟文件系统 `vfiles`、zlib/AAsset 桩） |
| `jnienv.py` | 基础 JNI 运行时（jstring/jarray/jclass/jobject handle、Java 方法语义模拟） |
| `xgs_offline.py` | `XgsSigner`：加载 `libksxgs.so`，执行 `JNI_OnLoad` 注册 `GNative` 方法，执行其内置 bitcode VM 生成 `xfalcon`；初始化时会通过 `AAssetManager` 读取两个 `assets/seg_res/<uuid>` bitcode 文件（共约 54KB） |
| `kwsg_offline.py` | `KwsgSigner`：加载 `libc++_shared.so` 与 `libkwsgmain.so`（跑 `.init_array` 和 `JNI_OnLoad`），调 `doCommandNative(10412)` 初始化上下文，再调 `doCommandNative(10418)`（`atlasSign`）生成 `__NS_sig3`；`_load_cert()` 从同目录 `kwsg_cert.der` 读取 APK v2 签名证书 DER 供 `PackageManager.getPackageInfo(..., 0x40).signatures` 使用 |
| `kas_offline.py` | `KasSigner`：加载 `libw_fixed.so` 执行 `W.pr(99999, 2, len*2, oriString)` 生成 `kas`（已与 24 组真机样本逐字节对拍通过） |
| `kwsg_cert.der` | 极速版 APK 签名证书（595 字节） |
| `sos/` | `libc++_shared.so`、`libkwsgmain.so`、`libksxgs.so`、`libw_fixed.so`（约 1.86MB）与 `nebula_mini.apk`（约 1.5MB） |

### 关键实现细节（改动前必读）

1. **`KwsgSigner(rooted=True)` 必须传 `rooted=True`**：
   - 模拟器会往 `vfiles` 注入 `/system/xbin/su`、`/system/bin/su`、`/sbin/su` 等虚拟文件内容。`libkwsgmain.so` 的 env-check 线程会 `fopen` 这些 `su` 路径，并据此设置全局状态位（如 bit61），影响 `atlasSign` 输出分支。不模拟 Root 特征时生成的 `sig3` 形态与已 Root 真机不一致。
   - `KwsgSigner` 和 `XgsSigner` 默认使用确定性参数（`fake_random=b'K'*64`、固定 `currentTimeMillis`），因此同一输入的 `sig3` 可稳定复现。
2. **`libw_fixed.so` 是什么**：从手机提取的 `libw.so` 在导出过程中混入过 CRLF（`\r\n`），直接执行会异常；`libw_fixed.so` 是将 `\r\n` 还原为 `\n` 后的完整 ELF（比原始 `libw.so` 少 1006 字节，正好对应被多加的 `\r`）。Skill 里直接自带已修复的 `libw_fixed.so`，无需重新处理。
3. **stdout 噪音静默**：`uninative.py` / `kwsg_offline.py` 运行时会向 stdout 打印大量 `[RegisterNatives]...`（C 层或 Python 打印混合），且**很多 C 层打印末尾没有换行符**，会粘连到下一行 Python `print` 的行首。这会导致：
   - 直接 `subprocess` 拿 stdout 做 `json.loads` 失败；
   - 用 `grep -v RegisterNatives` 过滤日志时，把被粘连的 Python 正常输出行（包括自定义追踪标记、`VFILE REQ:` 日志）整行误删，得出错误的排查结论。
   - 本技能 `ks_coins.py` 用 `_silence_native()` 上下文管理器（`os.dup` + `os.dup2` 到 `os.devnull`）**仅在签名器初始化与单次签名调用期间**把 Python `sys.stdout` 与 OS fd 1/2 一起重定向，结束后恢复，既保证 stdout 是纯 JSON，又不会吞掉业务代码的异常 traceback。

## 4. 最小化 APK（`nebula_mini.apk`，约 1.5MB）制作原理

完整 `nebula_base.apk` 约 **112MB**，远超 Skill 打包 20MB 上限，也不能在模拟器里随便换一个空 zip 充数。通过插桩记录 `ZipFile.read` / `open` / `getinfo` 和观察 native 虚拟文件系统日志，确定离线签名全过程只依赖以下 6 个条目：

1. `assets/video_yh_loading_icon.png`（约 49KB）
2. `assets/seg_res/2f3e68b0-9a52-4f53-9109-7ea8e9dbe89a`（33,552 字节，`XgsSigner` bitcode 1）
3. `assets/seg_res/7c4a8d3f-b9e2-4f1a-8c7d-9e5b3a2f6d18`（20,500 字节，`XgsSigner` bitcode 2）
4. `META-INF/CAOHE_KE.SF`
5. `META-INF/CAOHE_KE.RSA`
6. `META-INF/MANIFEST.MF`

用 `zipfile.ZipFile(..., 'w', ZIP_DEFLATED)` 把这 6 个条目原样写入新 zip 即得到 `scripts/sos/nebula_mini.apk`。

### 漏掉 `assets/video_yh_loading_icon.png` 的惨痛教训（完整故障链）

第一次制作 mini APK 时只放了两个 `seg_res` 和 META-INF 签名文件，结果：

1. 初始测试在 `KwsgSigner` 初始化**之后**才把 `e.apk_path` 改成 mini APK，测试通过（因为 `init 10412` 当时已经用完整 APK 跑完了）——**这是一个典型的「测试时机掩盖 init 依赖」的假阳性**。
2. 真正让 mini APK 从 `__init__` 一开始就生效后，native 在 `init 10412` 内通过 `AAssetManager_open` 打开 `video_yh_loading_icon.png`：
   - `AAsset` 候选 `assets/video_yh_loading_icon.png` 与 `video_yh_loading_icon.png` 全部 `MISS`；
   - native 回退直接 `open('/data/app/com.kuaishou.nebula-1/base.apk')` 用 ZIP 目录查找该条目仍然找不到；
   - 触发 `ExceptionProxy.nativeReport` 上报 `'Error failed to Open [video_yh_loading_icon.png]'` 并抛内部异常，`init 10412` 返回 `NULL`（句柄 `0x0`）。
3. 后续 `atlas_sign`（`doCommandNative(10418)`）因上下文未初始化而返回 NULL，`atlas_sign()` 拿到非字符串对象返回 **`None`**。
4. 外层拼 URL 直接 `f"...__NS_sig3={sig3}"` 把 `None` 拼成了字面量 `__NS_sig3=None`，服务端返回 HTTP 200 + `result=50 签名验证失败`。同时由于 `atlas_sign` 返回 None 拼出的 URL 恰好和另一个同样坏掉的实例一样，离线 diff 两个坏客户端的 URL 还会误判「两边 URL 完全一致」。

**排障方法论结论**：
- 测试精简资源时，一定要**从全新进程、对象构造（`__init__`）的第一行**就开始使用精简资源，不能 init 完再替换。
- 看到签名接口返回字符串 `"None"` 时，先查本地签名器返回值是不是 Python `None`，再去怀疑服务端或账号。
- 用落盘 JSON 记录插桩事件，别依赖 stdout 打印后再 grep（会被 C 层无换行输出粘连干扰）。

## 5. 依赖隔离说明（为什么本技能不带 `login_client.py`）

原项目 `login_client.py` 包含手机号验证码登录（RSA 加密手机号、`mobileVerifyCode` 等）与本地 RSA 私钥文件生成逻辑，而「复用已登录 token 做任务」只需要 `host`、`query_raw`、`common_form`、`kaw`、`base_headers` 和 `kuaishou.api_st` + `api_client_salt`。因此本技能的 `NebulaApiClient` 独立实现请求组装与签名，做到：

- 代码里**没有任何短信/登录 URL**，物理上杜绝误触 `send` 发短信；
- 不需要 `cryptography` 依赖，不生成私钥文件；
- 不往凭证目录写 `login_cookies.json`（Cookie 只在内存合并响应 `Set-Cookie`），不污染源项目的登录会话文件。
