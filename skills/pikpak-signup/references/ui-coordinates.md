# PikPak 注册全流程 UI 坐标速查（1080x1920）

> 设备：MI 5s Plus（natrium），分辨率 1080x1920，比例 9:16。
> 其他分辨率按 `x_actual = x_ref * width / 1080` 换算。
> 截图方法：`adb -s <ip>:5555 exec-out screencap -p > shot.png`（Windows/MSYS 下前置 `MSYS_NO_PATHCONV=1`）。

## 抹机王 (com.yztc.studio.plugin)

| 位置 | 坐标 | 备注 |
|---|---|---|
| 「添加需要抹机的应用」入口 | 540, 285 | 只需勾一次 PikPak |
| 应用列表 PikPak 行 | 540, 961 | 勾选后返回 |
| 「一键抹机/一键新机」按钮 | 540, 392 | 主界面 |
| 结果页「任务结束-点击返回」 | 540, 442 | 等 12s 再点 |
| 成功标志 | — | 「任务结束」「隐藏Root-成功」「备份新机环境-成功」 |

## PikPak (com.pikcloud.pikpak) 注册流

| 位置 | 坐标 | 备注 |
|---|---|---|
| 引导页邮箱图标（信封） | 878, 1564 | 四个圆圈最右 |
| 「去注册」 | 951, 329 | 登录页右上角 |
| 邮箱输入框 | 540, 552 | input text 完整邮箱 |
| 「发送验证码」 | 932, 738 | 之后弹人机验证 |
| 人机验证「我是人类」勾选框 | 207, 1073 | 等控件渲染完再点 |
| 验证题 OK | 765, 1348 | 选完先截图核对标号 |
| 验证题刷新（换题） | 209, 1348 | 左下角环形箭头 |
| 验证码输入框 | 540, 749 | |
| 密码输入框 | 540, 947 | |
| 确认密码输入框 | 540, 1126 | |
| 收键盘 | keyevent 4 | BACK；必须收，否则注册按钮点不到 |
| 「注册」按钮 | 540, 1410 | 键盘收起后可见 |
| 「我的」标签 | 953, 1845 | 注册后验证账号名 |

## 截图核对点

| 时机 | 核对什么 |
|---|---|
| 一键新机结束 | 结果页三行成功文案 |
| 填完邮箱 | 输入框内容无错字（@ 和域名） |
| 验证题点完、OK 前 | 每个元素的 1/2/3 标号落在正确目标上 |
| 点注册前 | 验证码 6 位、两遍密码点数一致（11 点 = Ab87036181!）、注册按钮是亮蓝 |
| 注册后 | 「我的」页账号名 = 邮箱前缀，10.54 MB / 6 GB |

## adb 常用命令

```bash
adb connect <ip>:5555
adb -s <ip>:5555 shell "input tap X Y"
adb -s <ip>:5555 shell "input text '内容'"     # 不支持空格；! 等符号用单引号包住
adb -s <ip>:5555 shell "input keyevent 4"      # 收键盘 / 返回
adb -s <ip>:5555 shell "input keyevent KEYCODE_WAKEUP"
adb -s <ip>:5555 shell "monkey -p <pkg> -c android.intent.category.LAUNCHER 1"
MSYS_NO_PATHCONV=1 adb -s <ip>:5555 exec-out screencap -p > shot.png
```
