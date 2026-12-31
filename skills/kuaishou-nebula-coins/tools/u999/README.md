# XSpace（user 999）真机独立指纹 harness 与登录凭证恢复工具链

本目录收录在小米 HyperOS / MIUI 分身空间（XSpace，`userId=999`）官方快手极速版（`com.kuaishou.nebula`）中，使用**独立设备指纹**登录并导出与登录会话自洽的 NAS 三件套（`login_device_profile.json` / `login_tokens.json` / `login_cookies.json`）的实测工具。

## 文件说明

| 文件 | 作用 |
|---|---|
| `adb_safe.py` | 强制显式序列号的 ADB / root shell 封装（base64 管道 `su -c sh`，避免多层引号与 `$` 转义问题）。未设置 `KS_ADB_SERIAL` 时拒绝执行任何 ADB 命令，防止误连其他手机。 |
| `u999_probe_v4.py` | user 999 专用 Frida 环境守护 harness（不 spawn 主进程、不用框架级 Java hook、不 hook native inline）：纯 shell `/proc` 扫描冻结 uid 属于 `999xxxxx` 的新进程再 attach，只 hook `Watermelon.jniCommand` 等最小点位下发独立指纹；守护主号 user 0 保持 `stopped`、定期做指纹泄漏与特征扫描、提供 `127.0.0.1:18991` 进程内 RPC 桥（`ui_dump`/`ui_click`/`ui_tap`/`ui_set_text`/`self_test`）。支持写 `STOP_V4` 优雅退出并自动 `force-stop --user 999`。 |
| `fp_login_capture.py` | 独立指纹 + 直连短信登录抓包脚本（**单次硬锁防重发**：`SEND_LOCK` / `VERIFY_LOCK` 用 `O_CREAT|O_EXCL` 保证全程最多发 1 条短信、最多提交 1 次验证码；`400023`/滑块/`error_url` 等风控单次即停）。仅在你明确授权 1 条短信额度时使用。 |
| `build_nas_bundle.py` | 从恢复的 `account_login_data`（如未清空的兄弟进程 `:messagesdk` 内存 KV JSON）+ 登录后真实请求 URL（`CommonParamsCompressInterceptor` 日志）+ `wcfg.xml` 的 `kaw`/`VIMG_` + 真机 `getprop` 组装 NAS 三件套，并用 `ks_coins.NebulaApiClient.build_request_any` 做**强制阻断网络**的纯离线签名自检。 |

## 运行依赖

- PC 端 Python 包：`frida`、`requests`（及 NAS 端 `ks_coins.py` 离线签名自检所需的 `unicorn`、`elftools`）。
- 设备端：Magisk root、`su`、`base64`、对应架构的 `frida-server` 运行中（仅附加 user 999 目标 PID，绝不 `spawn('com.kuaishou.nebula')` 主号进程）。
- Frida Java bridge bundle：`u999_probe_v4.py` 默认查找自身目录下 `_moji_read/fbridge/java-bridge.bundle.js`，也可用环境变量 `KS_U999_BRIDGE_BUNDLE` 指定路径。
- 本目录脚本位于 skill 的 `tools/u999/` 下，`fp_login_capture.py` 与 `build_nas_bundle.py` 默认通过 `../../scripts` 自动定位 `ks_coins.py`（也可用 `--skill-dir` 或 `KS_SKILL_SCRIPTS` 覆盖）。

## 环境变量配置（必填/保护项）

| 环境变量 | 必填 | 说明 |
|---|---|---|
| `KS_ADB_SERIAL` | **是** | 目标手机的显式 ADB 地址或 USB 序列号（例如 `<PHONE_IP>:5555`，文档示例）。不设置则所有 ADB 调用直接拒绝执行。 |
| `KS_MAIN_UID` | 建议 | user 0 主号快手 uid（纯数字）。设置后用于 user 0 主号文件 md5 完整性监控与登录保护。 |
| `KS_MAIN_MOBILE` | 建议 | user 0 主号绑定手机号（保护名单）。`fp_login_capture.py` 拒绝该号码。 |
| `KS_FOREIGN_DIDS` | 可选 | 逗号分隔的其他已有环境 `did` 列表，用于 `u999_probe_v4.py` 网络出口泄漏扫描时防止串用已有环境指纹。 |
| `KS_U999_BRIDGE_BUNDLE` | 可选 | `java-bridge.bundle.js` 完整路径覆盖。 |
| `KS_SKILL_SCRIPTS` | 可选 | `ks_coins.py` 所在 `scripts/` 目录路径覆盖（默认自动定位 skill 内 `../../scripts`）。 |

## 使用流程概要

1. 确认目标设备与主号状态（user 0 快手 `stopped="true"`），设置好 `KS_ADB_SERIAL`、`KS_MAIN_UID` 等环境变量。
2. 启动 harness（**不要在已运行的 user 999 无 hook 主进程上裸跑**）：
   ```bash
   export KS_ADB_SERIAL="<PHONE_IP>:5555"
   export KS_MAIN_UID="<MAIN_UID>"
   python u999_probe_v4.py start --reuse-ident --no-clear
   ```
   harness 退出方式：在其工作目录创建 `STOP_V4` 空文件，它会走 `finally` 自动 `am force-stop --user 999` 并退出。
3. 在 user 999 的 App 内由本人手动完成登录验证（或在获得当前明确 1 条短信授权的前提下使用 `fp_login_capture.py`）。**绝不代点人脸/滑块/二次验证、绝不自动重发短信。**
4. 恢复会话凭证并组装三件套（推荐从 `:messagesdk` 等未被 GC 覆盖的兄弟进程内存恢复 `account_login_data`，或直接导出完整 `account_login_data` JSON 后走 `--account-json`）：
   ```bash
   python build_nas_bundle.py \
     --account-json ./local_only/account_login_data.json \
     --sp-dump ./local_only/sp_dump.json \
     --getprop ./local_only/getprop.txt \
     --log-dir ./local_only/debuglog \
     --region-ticket "<REGION_TICKET_FROM_COOKIE>" \
     --user-name "<NICKNAME>" \
     --out-dir ./local_only/bundle_out
   ```
   所有 `--out-dir` 与抓包文件都含真实 token，**只在本地受控目录留存，绝不提交 Git、绝不外发**。完成后核对控制台输出的离线自检结果（必须 `network requests sent: 0`）。

## 安全红线

- 绝不把 `login_tokens.json`、`api_st`、`api_client_salt`、`kaw`、`passToken`、内存窗口 dump 或真实 `did` 写进代码或提交到公开仓库。
- 所有 ADB 命令显式带 `-s`（由 `KS_ADB_SERIAL` 固定），杀进程/停机只针对 `--user 999` 与包名 `com.kuaishou.nebula`，绝不误伤 user 0 主号与系统服务（`analytics`、`xmsf`）。
- 导入 NAS 一律 `./run.sh init-account NAME --from-dir DIR --disabled`，先只读 `./run.sh --account NAME status` 验收；未获账号所有者明确同意，绝不 `set-enabled` 启用。
