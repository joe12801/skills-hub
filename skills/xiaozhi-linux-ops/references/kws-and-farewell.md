# 唤醒词 / 打断词 / 告别语

三套机制互相独立，配置项、代码位置、生效条件都不同。改之前先确认改的是哪一套。

| 机制 | 触发场景 | 配置项 | 实现 |
|---|---|---|---|
| 唤醒词 | 待命中，叫醒它 | `wake_word` | `wake_words.py` + `models/kws/` |
| 打断词 | 播报中，掐断它 | `barge_in` / `barge_any_speech` / `barge_words` | `service.py::_start_barge_watch` |
| 告别语 | 对话结束 | 无配置，硬编码词表 | `farewell.py` |

## 一、打断：两种模式

`service.py::_start_barge_watch()` 里二选一：

| 配置 | 检测器 | 行为 | 日志 |
|---|---|---|---|
| `barge_any_speech: true` | `BargeDetector`（自适应 VAD） | 一开口就掐 | `打断监听已开（人声）` |
| `barge_any_speech: false` | `KwsDetector`（关键词） | 命中词才掐 | `打断监听已开（唤醒词）` |

用户嫌「一说话就被打断」→ 改成 `false` + 配 `barge_words`。

**配置只在启动时 `_load()` 一次**，改完必须 `systemctl restart xiaozhi`。

## 二、为什么打断词要独立目录

两个原因，第二个更隐蔽：

1. sherpa 的 spotter **绑死在一份 `keywords.txt`** 上，唤醒词和打断词共用 `models/kws`
   会互相覆盖；
2. `_SpotterCache` 的缓存键是「目录 + 词表内容」，**词表一变就重新加载模型**（2 秒起），
   表现是「播报开头两秒它根本没在听」。

做法：打断单独开 `models/kws-barge/`，`*.onnx` 用**软链**指回 `models/kws/`，
`keywords.txt` 各写一份。两个 spotter 各自缓存、互不干扰，内存只多几 MB（模型约 4.9MB）。

代码入口：`kws.py::barge_model_dir(models_dir)`，不支持软链的文件系统会退化成复制。

**软链目录不能进 git**：`models/kws-barge/` 里是绝对路径软链，提交后克隆必断链。
`.gitignore` 整目录忽略，运行时自动重建。

## 三、加词必须校验 tokens

每个词的拼音都要能在 `models/kws/tokens.txt` 里找到对应 token，否则 sherpa
**静默跳过——不报错、也不生效**。这是最容易白忙一场的地方。

校验方式（用项目自带的 `wake_words.py`）：

```python
from xiaozhi_linux.wake_words import pinyin_of, split_words
for w in split_words("小智,等一下,别念了"):
    py = pinyin_of(w)
    assert " " in py, f"{w} 没有拼音"
    assert len(py.split()) % 2 == 0, f"{w} token 数不是偶数: {py}"
```

正常结果形如：

```
小智    → x iǎo zh ì
等一下  → d ěng y ī x ià
别念了  → b ié n iàn l e
```

`pinyin_of()` 返回空或抛错 = 预置表里没有这个词，要先在 `wake_words.py::PRESETS`
里补一条（`Preset("词", "拼音 token 序列")`）。

**校验脚本必须在运行小智的用户下执行**：venv 的 `include-system-site-packages = true`，
numpy 只装在 `~/.local`，root 跑会 `ModuleNotFoundError`。

```bash
su <user> -c 'cd /home/<user>/xiaozhi-linux && .venv/bin/python /tmp/check.py'
```

## 四、TTS 自触发

「等一下」「停一下」「别说了」这类词，它**自己念出来**的时候麦克风会拾到
（Linux 上没有系统级回声消除），可能把自己打断。

判断：日志里出现 `kws 命中: xxx`，且时间点正好在它自己说话中间。

处理二选一：

- 从 `barge_words` 删掉口语类词，只留叫名字和喊停；
- 调高 `kws.py::keywords_threshold`（默认 `0.25`）。

低风险词：`小智`、`停`、`打住`、`暂停`、`别念了`。
高风险词：`等一下`、`等等`、`好了`、`行了`（TTS 高频）。

## 五、告别语

### 判定规则（`farewell.py::is_farewell`）

按顺序：

1. 剥掉标点、空白、符号；
2. 剥掉句首称呼和铺陈（`小智`、`我`、`好吧`、`行`…），最多 3 层；
3. **`把…` / `帮…` / `给我…` 开头的一律不算**（那是在让它操作别的应用）；
4. 只认「整句就是告别词」或「以它收尾」，且整句 ≤ 6 字；
5. 句尾语气词逐层剥，每剥一次判一遍（`挂了吧` → `挂了` → 命中）。

所以「跟他说再见这些」不触发（结尾是「这些」），「退出高德地图」也不触发。

### 两种收尾必须分开

| 说法 | 方法 | 结果 |
|---|---|---|
| 再见 / 退出 / 拜拜 / 晚安 / 先这样 | `enter_standby()` | `READY`，**唤醒词照听**，随时能叫醒 |
| 关机 / 关闭电源 / 断电 | `enter_rest()` | `ASLEEP`，麦克风全交还，需手动叫回 |

**关键约束**：`_start_wake()` 有一道硬门槛

```python
if self.client is None or not self.client.is_ready:
    return
```

唤醒词检测虽然跑在本地，却**要求 WebSocket 连接就绪**。所以任何「回待命」的路径都
**不能 abort 客户端**，否则麦克风在采、模型在跑，但永远不会听唤醒词——表现就是
「说完再见它就彻底哑了」。

`enter_standby()` 就是 `enter_rest()` 的轻量版：只收这一轮对话的东西
（上行音频、播放器、打断监听、音乐、通话），不断连接，然后
`_set_state(READY)` + `_schedule_wake(0.8)`。

服务端对空闲会话有约 67 秒的策略性断开，`on_closed` 会自己重连，
`on_ready` 里再 `_schedule_wake()` 一次，链路是自愈的。

### 想改成真退出

把 `service.py::on_speech_text` 里的 `is_farewell` 分支从 `enter_standby` 换成
`enter_rest` 即可。注意 `Restart=on-failure` 不覆盖正常退出，进程退了 systemd 不会拉起。

## 六、日志关键字速查

```bash
journalctl -u xiaozhi | grep -E 'kws 命中|唤醒词命中|播报中喊了|打断监听|告别语|待命|休眠'
```

| 日志 | 含义 |
|---|---|
| `kws 就绪 9xxxms，开始听「小智小智」` | 唤醒词监听已起 |
| `打断监听已开（唤醒词）` | 打断走关键词模式 |
| `打断监听已开（人声）` | 打断走 VAD 模式 |
| `kws 命中: 停` | 关键词识别成功 |
| `播报中喊了唤醒词: 停 state=SPEAKING` | 打断动作已执行 |
| `告别语「再见」→ 这轮说完就退出` | 命中告别判定 |

## 七、改词流程 checklist

1. 确认改哪一套（唤醒 / 打断 / 告别）
2. 新词先在 `wake_words.py::PRESETS` 补拼音（如果没有）
3. 跑 tokens 校验，确认无跳过
4. 写进 `config.json`（显式写，别依赖代码默认值）
5. `chown user:user` 配置文件
6. `systemctl restart xiaozhi`
7. 等约 9~10 秒 KWS 就绪，看日志确认模式正确
8. 实测一次，回查 `kws 命中` 日志
