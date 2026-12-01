# 夸克网盘接口侦察记录

> 全部为 2026-12 实测结果，不是推测。夸克改版后可能变。

## 一、分享态（免登录）链路

三个步骤串起来才能拿到播放地址，缺一不可。

```
① POST /share/sharepage/token      拿 stoken
② GET  /share/sharepage/detail     列文件，拿 fid + share_fid_token
③ GET  /share/sharepage/video_preview   拿 play_info.url（m3u8）
```

基址：`https://drive-pc.quark.cn/1/clouddrive`
公共查询参数：`pr=ucpro&fr=pc&uc_param_str=&__dt=<随机>&__t=<毫秒时间戳>`

### ① token

```
POST /share/sharepage/token
Body: {"pwd_id": "<分享ID>", "passcode": "<提取码，无则空串>"}
→ data.stoken
```

无提取码的分享传空串即可。这一步不需要任何 Cookie。

### ② detail

```
GET /share/sharepage/detail
  ?pwd_id=<ID>&stoken=<stoken>&pdir_fid=0&force=0&_page=1&_size=50
  &_sort=file_type:asc,updated_at:desc
→ data.list[]  items: fid / file_name / dir / size / share_fid_token
→ metadata._total
```

- `pdir_fid=0` 是根目录。进子目录把 `fid` 传进去。
- `share_fid_token` **必须一起带下去**，第三步要用。
- 分页靠 `_page` / `_size`，`metadata._total` 判断是否读完。

### ③ video_preview（核心）

```
GET /share/sharepage/video_preview
  ?pwd_id=<ID>&stoken=<stoken>&fid=<fid>&fid_token=<share_fid_token>
→ data.play_info.url         m3u8 播放地址
→ data.play_info.width/height/bitrate/size/file_format
→ data.trans_status          转码状态
→ data.preview_url           封面图（不是视频，别搞混）
```

**只对视频生效。** 文档、压缩包、音频调这个接口拿不到 `play_info`。

`data.preview_url` 是**封面图**，一开始我误以为是原画直链，实测返回的是 JPEG。

## 二、免登录做不到的事

想拿**原始文件**的 OSS 签名直链（`download_url`），全部要登录态：

| 端点 | 结果 |
|---|---|
| `POST /file/download` `{"fids":[...]}` | `401 require login [share missing]` |
| `GET /file/play` | `401 require login [guest]` |
| `GET /file/preview` | `401 require login [guest]` |
| `POST /share/sharepage/save` | `401 require login [guest]` |
| `POST /share/sharepage/download` | `404`（端点不存在，不是权限问题） |
| `GET /share/sharepage/video/play` | `404` |

也试过把 `fr=pc` 换成 `fr=third`（客态），`v2/detail` 能返回列表，但**不含任何 url 字段**，`/file/download` 依然 401。

结论：**免登录只能拿转码流。** 原画必须用自己的账号转存后调 `/file/download`。

## 三、播放流的特征（决定怎么用）

### 过期时间

`auth_key` 参数内含 `x-ttl=10800`，即 **3 小时**。过期后接口返回新的地址即可，不是永久外链。

### 请求头

实测四种组合全部 `200`：

```bash
curl -g "$URL"                                  # 带 UA + Referer，200
curl -g -H "User-Agent: Mozilla/5.0" "$URL"     # 无 Referer，       200
curl -g -H "User-Agent:" "$URL"                 # 完全裸请求，        200
```

分片同理。**所以播放器不需要配任何头**，这是 nPlayer 能直接用的前提。

实测响应：

```
m3u8 : HTTP 200  15183 bytes  application/vnd.apple.mpegurl
分片 : HTTP 200  57716 bytes  video/MP2T
```

### 转码规格

4K 原盘、1080p、2160p 转出来的流**分辨率几乎一样**（1440x780 ~ 1440x810），码率 200~2500 kbps。播放流体积 275MB ~ 2.4GB 不等，与源文件体积**不完全成正比**：

```
1.1GB 源 → 283MB 流
1.8GB 源 → 965MB 流      ← 比 6.6GB 的还大
2.2GB 源 → 275MB 流
6.6GB 源 → 1.1GB 流
```

所以选片要按 `play_info.size` 排，不能按文件 `size`。

## 四、搜索源

`https://lovebits.uk`（前端 JS 见 `m.js`）

```
POST /v/api/getDyfx    主力，一条记录里多网盘混排
POST /v/api/getJuzi    标注较清楚（会写"（夸克）"）
POST /v/api/getTTZJB   条数少但偶有独有资源
Body: name=<关键词>&token=xiaoqian
```

- 只需公开 token，**不需要登录**。缺 token 返回 `{"status":false,"msg":"此链接失效，请重新获取"}`，极具误导性。
- **不支持分页**，只吃 `name` 和 `token` 两个参数，一次最多 10 条。
- 其余端点：`getTop`/`getGirls`/`getXiaoy` 返回空；`getGang`/`getGGang` 404；`getSingle*` 需要额外 id，用不上。

返回结构：

```json
{"list":[{"id":..., "question":"标题", "answer":"正文（含多个网盘链接）", "view_count":...}]}
```

`answer` 里的换行被替换成 `<br>` 或 `↵`，需要还原。一条记录里常同时挂百度/迅雷/夸克三家链接，**各家提取码不同**，取码时必须限定在"本链接到下一个任意网盘链接"之间，否则会把迅雷的码安到夸克头上（踩过）。

## 五、踩坑清单

| 坑 | 说明 |
|---|---|
| `?pwd=` 取到迅雷的码 | 只在夸克链接**之后**找码，且不越过后面的百度/迅雷链接 |
| curl 报 `InvalidConditionExpression` | URL 里 `x-oss-process` 带 `{}`，curl 当通配符了，加 `-g` |
| `preview_url` 当直链 | 那是封面图 JPEG，真正的流在 `play_info.url` |
| 列表 API 里找 `download_url` | 分享态接口不返回，`GetFileInfo` 里该字段是空的 |
| `1/1 个` 但实际有 5 个 | `--one` 先截断后挑选导致的，必须全量探测再排 |
| 把 `--match` 没命中说成"没视频" | 要区分「本来就没视频」和「被筛选词筛掉」 |
