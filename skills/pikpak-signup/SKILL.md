---
name: pikpak-signup
description: "在已 Root + EdXposed + 抹机王的安卓设备上自动注册 PikPak 账号：抹机王一键新机换设备指纹 → 临时邮箱收验证码 → adb 模拟点击完成 PikPak 邮箱注册（含人机验证辅助）。触发词：注册 pikpak、注册 PikPak 账号、再注册几个 pikpak、批量注册 PikPak、pikpak 批量注册。当用户要求注册 / 新建 / 批量注册 PikPak 账号时使用本技能。"
description_zh: "PikPak 自动注册：抹机王一键新机 + 临时邮箱 OTP + adb 模拟点击注册全流程，产出账号档案表。"
description_en: "Automated PikPak signup on a rooted Android device with EdXposed + WipingKing: new-device fingerprint per account, temp-mail OTP retrieval, adb-driven registration UI automation."
agent_created: true
---

# PikPak 自动注册

## 产出

每次执行成功产出 1 个可用的 PikPak 账号，并追加到当前工作区的 `pikpak-accounts.md`：

| 邮箱 | 密码 | 验证码 | 注册时间 | 设备 | 状态 |
|---|---|---|---|---|---|

- 邮箱：用 **temp-mail-otp 技能**现场创建（`@joe1280.cc.cd` 或 config 里配的域名）
- 密码：默认 `Ab87036181!`（config 可改）；用户指定时按用户给的填
- 每注册一个账号前执行一次**抹机王「一键新机」**，保证设备指纹（IMEI/机型/Android ID 等）全新，避免账号关联
- 注册完成后必须进入 PikPak「我的」页确认账号名（邮箱前缀）与 6GB 免费空间，才算成功

## 架构与核心结论（必读）

```
WorkBuddy 本机                              安卓设备（adb 无线调试，1080x1920）
├─ temp-mail-otp 技能                       ├─ Magisk + Riru + EdXposed
│   └─ tempmail.py new/code                 ├─ 抹机王 (com.yztc.studio.plugin) Xposed 模块
└─ adb -s <ip>:5555 shell input tap/text    │   └─ 一键新机：清数据 + 改设备指纹 + 隐藏 Root
                                            └─ PikPak (com.pikcloud.pikpak) 邮箱注册
```

**四条铁律：**

1. **先「一键新机」再打开 PikPak**。顺序反了，注册在旧指纹下，新机白做。一键新机会清掉 PikPak 数据，所以必须在打开 PikPak 之前执行。
2. **验证码永远取最新一封**。PikPak 重发验证码会作废旧码；收码用 `tempmail.py code --wait 90`，它按 id 倒序取最新。多邮箱并行时必须带 `--address <addr>`。
3. **验证码按字符串填**。`023267` 这类前导零码一旦转 int 就废了（tempmail.py 输出的 code 字段已是字符串，直接 input text 即可）。
4. **重装抹机王后必须更新 EdXposed 的 modules.list**（见「故障排查」）。否则模块不加载，一键新机失效、设备指纹不换，批量注册全部关联。

## 前置条件（一次性准备）

1. **一台 Root + EdXposed 的安卓设备**（本文以 MI 5s Plus / Android 8–9 为例），adb 无线调试已开（`adb connect <ip>`，端口 5555）。
2. **抹机王**（`com.yztc.studio.plugin`）已安装，EdXposed 模块已勾选生效。自检：

```bash
adb -s <ip>:5555 shell "su -c 'tail -5 /data/misc/edxp_*/0/log/all.log'" | grep -i module
# 期望看到：Loading class com.yztc.studio.plugin.hook.MainHook / HideRootHook / ...
```

3. **temp-mail-otp 技能已安装并配好 config.json**（admin 密码必填，丢 jwt 时兜底）。自检：

```bash
python ~/.workbuddy/skills/temp-mail-otp/scripts/tempmail.py settings
# 期望：admin_auth = set，version = v1.6.0
```

4. **PikPak APK** 已装到设备（`com.pikcloud.pikpak`，minSdk 23，老设备装 2.7.x 没问题）。

## 执行流程

### Step 0 — 建临时邮箱（先做，省时间）

```bash
P="python ~/.workbuddy/skills/temp-mail-otp/scripts/tempmail.py"
$P new --note "PikPak #N"
# address : xxxxxxxxxxx@joe1280.cc.cd  ← 记下来，后面要填
```

网络偶发 SSL 抖动（`UNEXPECTED_EOF_WHILE_READING`），重试 3–5 次即可。

### Step 1 — 抹机王一键新机

```bash
adb -s <ip>:5555 shell "input keyevent KEYCODE_WAKEUP; sleep 1;
  am force-stop com.yztc.studio.plugin; sleep 1;
  monkey -p com.yztc.studio.plugin -c android.intent.category.LAUNCHER 1"
sleep 6
```

主界面点「一键抹机/一键新机」（1080x1920 坐标 **540, 392**），等 12 秒左右出结果页：
- 看到「任务结束-点击返回」+「隐藏Root-成功」+「备份新机环境-成功」即完成（有警告不影响）
- 点「任务结束-点击返回」（**540, 442**）关掉结果页

> 「添加需要抹机的应用」列表里**勾选 PikPak** 只需做一次，会记住。入口在主界面 (540, 285)，PikPak 行在列表约 (540, 961)，勾完返回。

### Step 2 — 打开 PikPak 进注册页

```bash
adb -s <ip>:5555 shell "am force-stop com.pikcloud.pikpak; sleep 1;
  monkey -p com.pikcloud.pikpak -c android.intent.category.LAUNCHER 1"
sleep 8    # 全新数据下是引导页
```

坐标序列（1080x1920，屏幕比例 9:16；若分辨率不同按比例换算）：

| 步骤 | 坐标 | 说明 |
|---|---|---|
| 引导页点邮箱图标 | **878, 1564** | 四个圆圈图标最右的信封 |
| 登录页点「去注册」 | **951, 329** | 右上角 |
| 点邮箱输入框 | **540, 552** | 然后 `input text '<邮箱>'` |
| 点「发送验证码」 | **932, 738** | 触发人机验证 |

### Step 3 — 人机验证（hCaptcha 类）

弹窗加载 5–15 秒（机器人转圈 → 「请完成验证」→ 「我是人类」勾选框）：

1. 点勾选框 **207, 1073**（弹窗刚出来时点太快会没反应，等勾选框完整渲染再点）
2. 弹出「Select in order」按序点图标题：
   - 每题 2–3 个数字/图标，按条上从左到右的顺序点图中元素
   - 点完看每个元素上的 1/2/3 小圆标是否落在正确元素上，**确认无误再点 OK（765, 1348）**
   - 点 OK 后若题面被清空重置 = 判定失败，点左下角刷新（209, 1348）换题，或再试一次
3. **判定不稳就别硬刚**：连续 2 次失败直接把截图发给用户，请用户在设备上手动点。用户手动通过后继续 Step 4。
4. 验证通过后自动回到注册页，「重新发送 Ns」倒计时出现 = 验证码已发出。

> 经验：失败多半是把「门窗/衣柜/房子」类图标认错，或 OK 点击被弹窗重置吞掉。选完先截图核对标号再 OK。

### Step 4 — 收验证码

```bash
$P code --address <邮箱> --wait 90 --interval 8 --json
# {"code": "378320", "mail_id": 9478, "from": "noreply@accounts.mypikpak.com", ...}
```

超时（exit 2）先 `$P inbox --address <邮箱> --limit 5 --preview` 看有没有信；还没有就回设备看验证码是否真发出去了。

### Step 5 — 填表提交

| 字段 | 坐标 | 输入 |
|---|---|---|
| 验证码 | **540, 749** | `input text '<code>'` |
| 密码 | **540, 947** | `input text '<密码>'`（默认 `Ab87036181!`） |
| 确认密码 | **540, 1126** | 同上再输一遍 |

填完**必须收键盘**，否则注册按钮点不到：

```bash
adb -s <ip>:5555 shell "input keyevent 4"    # BACK 收起键盘（keyevent 111 在某些输入法下无效）
sleep 2
```

点「注册」**540, 1410**（键盘收起后按钮才露出来），等 6 秒。

### Step 6 — 验证 + 归档

注册成功直接进入 PikPak 主界面。点右下角「我的」**953, 1845** 确认：
- 顶部显示邮箱前缀账号名
- 「10.54 MB / 6 GB」免费空间

把账号写入 `pikpak-accounts.md`（格式见「产出」）。批量注册时循环 Step 0–6，每轮换新邮箱。

## 故障排查

| 现象 | 原因 / 处理 |
|---|---|
| 一键新机后设备指纹没变 | EdXposed 模块没加载。查 `all.log` 是否有 `Loading class ...yztc...`；没有则按下条处理 |
| 抹机王提示「Xposed框架未安装并激活」 | 多半是**重装过抹机王**导致 `modules.list` 里的 APK 路径失效（EdXposed-Bridge 报 `File does not exist`）。`pm path com.yztc.studio.plugin` 拿到当前路径，写进 `/data/misc/edxp_*/0/conf/modules.list`，重启 App 即生效（无需重启设备） |
| 注册按钮点不动 | 键盘没收起。`input keyevent 4` 再点；或先点输入框外空白处 |
| 人机验证一直重置 | 按序点图标题型判定挑剔。刷新换题，或请用户手动点（见 Step 3） |
| 收不到验证码 | 1) 验证码根本没发出去（设备端人机验证没过）2) 邮箱填错 3) 收码没带 `--address` 拿到别的邮箱。用 `inbox --preview` 区分 |
| `INSTALL_FAILED_USER_RESTRICTED` | MIUI 拦截 USB 安装。设备上开「开发者选项 → USB 安装（安全设置）」，或在弹出的确认框里点允许 |
| tempmail.py 报 SSL EOF | 网络抖动，重试即可；连续失败查代理环境变量 |

## 与抹机王的配合说明

- 「沙盒运行」是运行时开关，注册 PikPak **不用开**，默认关闭即可
- 一键新机一次 ≈ 10 秒 + 重启应用；结果页有 1–2 条警告（如某项 hook 跳过）通常不影响
- 抹机王界面第 2 条「Xposed框架未安装并激活」在部分 ROM 上永远显示未激活（检测怪癖），**以 EdXposed 日志和第 3 条「模块生效」为准**

## 参考

- `references/ui-coordinates.md` — 全流程坐标速查表（含截图核对点）
- 依赖技能：`temp-mail-otp`（同仓库 `skills/temp-mail-otp`）
- 同类技能：`muse-signup`（Meta Muse 注册，浏览器路线）
