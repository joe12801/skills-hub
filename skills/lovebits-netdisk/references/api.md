# lovebits + 百度网盘 接口与踩坑记录

全部结论来自实测，不是文档推测。改动前先看"踩坑记录"一节。

## 一、站点接口

| 项 | 结论 |
| --- | --- |
| 登录页 | `GET {base}/app/login.php` |
| 登录提交 | `POST {base}/app/login.php`，表单 `type=login&username=&password=` |
| 登录成功判定 | 响应体含 `loadingModal.style.display`；随后首页能读到用户名 |
| 会话 | `PHPSESSID` cookie，`requests.Session()` 自动保持 |
| 搜索页 | `{base}/app/index.php?id={tenant}`，**前端渲染，不要试图抓 HTML 拿结果** |
| token | `GET {base}/v/api/gettoken` → `{"token":"...","user":["test"]}`，静态、与会话无关 |
| 结果接口 | `POST {base}/v/api/{ep}`，参数只有 `name` + `token` |
| 失效 token | 返回 `{"status":false,"msg":"此链接失效，请重新获取"}` |

`{base}` 默认 `https://lovebits.uk`，`{tenant}` 取链接里的 `id`（如 `id=test`），带什么用什么，不要猜别的 id。

### 数据源

| ep | 显示名 |
| --- | --- |
| `getTop` | 一号 |
| `getJuzi` | 四号 |
| `getDyfx` | 二号 |
| `getTTZJB` | 五号 |
| `getGirls` | 七号 |
| `getXiaoy` | 八号 |

返回结构为 `{"list": [{"question": "...", "answer": "..."}]}`，网盘链接在 `answer` 的纯文本里，可能夹在多行说明之间。

### 最关键的一条：UA 过滤

后端按 **User-Agent** 过滤。桌面 UA 对**任何关键词**都返回空数组（`list: []`），实测用「潜伏6」「三体」「流浪地球」全部为空，差点误判成站点没数据。换成 iPhone UA 后立刻有结果：

```
Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1
```

`lb.py` 已在 `build_session()` 里固定这个 UA，用 curl 手测时也要记得带 `-A`。

其它注意：

- 站内「站友分享」表在 `test` 租户下不存在，相关接口抛 `ER_NO_SUCH_TABLE`，属正常现象，忽略。
- 部分片名要按港台/豆瓣译名理解：「潜伏6」= Insidious 6 (2026)；搜不到时先试简称。

## 二、百度网盘连接器工具链

### verify → list → transfer → taskquery

| 步骤 | 工具 | 参数要点 |
| --- | --- | --- |
| 1 | `file_sharelink_verify` | `short_url` = `/s/` 后 22 位（**去掉开头的 1**）；`pwd` 传明文提取码。返回 `data.spwd` 加密串 |
| 2 | `file_sharelink_list` | `short_url` + `spwd`，`dir=""` 看第一层；进子目录用返回的目录名（如 `/ID：7942`） |
| 3 | `file_sharelink_transfer` | `fsid_list` 必须是**字符串形式的 JSON 数组**；`to_path` 绝对路径 |
| 4 | `file_sharelink_taskquery` | `task_id` 传**数字**（不要加引号）；`status=success` 且 `data.desc.list` 非空才算成功 |

`fsid_list` 的正确形态（字符串，不是数组）：

```
"[\"1000556148174132\"]"
```

### 改名 / 移动 / 分享

| 工具 | 参数 |
| --- | --- |
| `file_rename` | `filelist` 为 JSON 字符串数组，每项 `{path, dest, newname}`；`async=0`；`ondup="fail"` |
| `file_move` | 同上，`newname` 可与原名相同（只移动） |
| `file_sharelink_set` | `fsid_list` 字符串化 JSON 数组，传**目录的 `to_fs_id`**；`period` 天（默认 10）；`pwd` 4 位数字+小写字母 |
| `file_list` | `dir` + `page`，用来确认目录存在 |
| `make_dir` | `path` + `rtype`，**不要 urlencode** |
| `file_delete` | `filelist` = **纯路径字符串数组的 JSON 串**（如 `"[\"/2026/4\",\"/2026/10\"]"`），不是对象数组、不带 fsid；单次≤20；删文件夹会连内容进回收站。**工具硬性要求对话里有用户原样「确认删除」才执行**——用户已对「本 skill 新转存、满10天的影视目录」预授权直接删，但工具若据此拦截，须列清单请用户回「确认删除」后删，不可声称已绕过 |

### 转存失败码

| code | 含义 |
| --- | --- |
| `13003` | 提取码错误 |
| `13004` | 分享已失效 |
| `13045` | 不能转存自己的分享 |
| `13071` | 已有转存任务在跑 |
| `13072` / `13073` | 超出数量上限 |

## 三、分享短链换算

`file_sharelink_set` 返回 `https://pan.baidu.com/netdisk/share?surl=XXX`，这种格式在手机（微信、百度网盘 App 的链接识别）里常常点不动。必须改写成：

```
https://pan.baidu.com/s/1<surl>?pwd=<pwd>
```

`surl` 是 22 位，前面补一个 `1`。这个 `1+surl` 也正是 `file_sharelink_verify` 要的 `short_url` 去掉那个 `1` 的来源，两者是同一串。

## 四、踩坑记录（按踩到顺序）

1. **桌面 UA 返回空数组**。见上文，最容易误判的一条。
2. **`make_dir` 不要 urlencode**。传 `/2027/11/23` 正常（自动建父级）；传 `%2F2027%2F11%2F23` 会建出名字就是编码串的怪目录。
3. **`make_dir` 的 `rtype=1` 会静默改名**。目录已存在时不报冲突，直接建成 `<名字>_20261123_144022`。建目录前先 `file_list` 确认，或改用 `rtype=0` 让冲突显式失败。（早期记录的"连接器无删除能力"已过时：`file_delete` 现可用，见上文。）
4. **`file_list` 列表滞后**。刚创建的目录可能不在返回里，不要用它判断建目录是否成功，以 `make_dir` 的 `errno` 为准。
5. **转存是异步的**。`task_id` 只代表"已提交"；15.7 GB 的转存跑了 20 多秒，第一次 `taskquery` 返回 `running`，需等 20 秒再查。
6. **移动/改名不影响已建分享**。分享绑的是 fsid，换目录或改名后链接照常有效、显示名自动更新。所以"放错目录"随时可补救，不用重建分享。
7. **改外挂字幕名要与主视频同名**（只换扩展名），否则播放器不会自动加载。
8. **连接器会中途掉线**。它是远程 MCP（`mcp-pan.baidu.com`），掉线后工具从索引里消失，`workbuddy_request_mcp_connection` 可能返回空结果、实际没重连。此时先重试 `ToolSearch`，等几分钟工具会自己恢复；**工具缺失时绝不能说"已保存"**。

## 五、能力边界

| 需求 | 能否做 |
| --- | --- |
| 改文件名 / 目录名 | ✅ `file_rename` / `file_move` |
| 删文件 | ✅ `file_delete`（`filelist` 为纯路径字符串数组，单次≤20；工具要求用户原样「确认删除」才执行） |
| 分享到期自动清理 | ✅ `share_ledger.py` 台账记录每条分享的到期日，`due` 列出满10天条目 → `file_delete` 删 → `done` 销账 |
| 读音轨判断是否日语原声 | ❌ `file_meta` 只回 size/md5；只能靠发布命名推断（`WEB-DL.H.264.AAC2.0-XXX` + 独立中文 srt = 原声+外挂中字；出现「国语/中配/台配」才是配音版） |
| 画面烧录水印/片头广告 | ❌ 需下载 → `ffmpeg delogo` 重编码 → 重新上传，会降画质且耗时；下载通道还限制在 `/apps/bdpan/` 下，够不到普通目录。遇到这种需求如实说明，不要承诺 |
