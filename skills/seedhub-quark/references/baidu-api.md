# 百度网盘直链接口记录

实测时间：2026-12-02　账号：`joe12807`（bdpan CLI 登录态）

## 一句话结论

bdpan CLI 的 access_token 可以取到**原画直链**，而且能真正播放。
唯一必须记住的一条：**dlink 末尾要追加 `&access_token=<token>`**，否则 403。

## 一、token 存在哪、怎么解

```
~/.config/bdpan/config.json
  auth.access_token = "enc:v1:" + base64(nonce[12] || ciphertext)
  auth.refresh_token = 同上
  auth.expires_at    = ISO 时间，实测约 30 天
~/.config/bdpan/.token_key = 64 位 hex 字符串（AES-GCM 密钥）
```

解密（Python，`cryptography` 库）：

```python
key = bytes.fromhex(open(".token_key").read().strip())
raw = base64.b64decode(enc[len("enc:v1:"):])
token = AESGCM(key).decrypt(raw[:12], raw[12:], None).decode()
```

token 形如 `121.bd0c02c9....xanOjQ`，4 段、83 字符。

`bdpan whoami` 能看剩余有效期；过期后跑 skill 目录下的 `scripts/login.sh` 重新授权
（**不要**直接 `bdpan login`，官方 skill 明确禁止）。

## 二、取直链

```
GET https://pan.baidu.com/rest/2.0/xpan/multimedia
    ?method=filemetas&access_token=<T>
    &dlink=1&fsids=[69909477819234]
```

返回：

```json
{"errno":0,"list":[{
  "filename":"1.mp4",
  "fs_id":69909477819234,
  "size":1909689631,
  "category":1,
  "dlink":"https://d.pcs.baidu.com/file/aaa0d22f...&expires=8h&vuk=1100658129029&origin_appid=122156727&file_type=0"
}]}
```

注意：`filemetas` 的字段是 `filename`，`file/list` 的是 `server_filename`。
`expires=8h` 写在 URL 参数里，**8 小时有效**。

## 三、下载：关键那一步

| 请求方式 | 结果 |
|---|---|
| `GET dlink` | ❌ `403 {"error_code":31045,"error_msg":"user not exists"}` |
| `GET dlink` + `Referer: https://pan.baidu.com/` | ❌ 同样 403 |
| `GET dlink` 换 host `pcs.baidu.com` | ❌ 同样 403 |
| `GET dlink` 改 `chkbd=1` | ❌ 同样 403 |
| **`GET dlink + "&access_token=<T>"`** | ✅ **206 + `video/mp4`** |

追加后的真实链路：

```
d.pcs.baidu.com  →  302  →  bdbl-cm00.baidupcs.com (CDN)
                          →  206 Partial Content, video/mp4
```

实测取 256KB 数据块，首 12 字节 `00 00 00 28 66 74 79 70 4D 34 56 20`
= `....ftypM4V `，是合法 MP4 头，不是错误页。

## 四、播放器 UA 兼容性

同一链接只改 UA（`Range: bytes=0-99`）：

| UA | 无 Range | Range 206 |
|---|---|---|
| `pan.baidu.com` | 200 ✅ | 206 ✅ |
| `VLC/3.0.20 LibVLC/3.0.20` | 200 ✅ | 206 ✅ |
| `nPlayer/2.0` | 200 ✅ | 206 ✅ |
| `okhttp/4.9.0` | 200 ✅ | 206 ✅ |
| `Mozilla/5.0 (iPhone; CPU iPhone OS 17_0)` | ❌ 403 `31326` | ❌ 403 `31326` |

`31326 user is not authorized, hitcode:119` 是防盗链。
播放器 UA 全部通过，只有伪装成 iPhone Safari 的会被拦 —— **别用浏览器验证**。

## 五、官方 API 边界（实测，含几个"看起来能用其实不能用"的）

| 接口 | 结论 |
|---|---|
| `xpan/file?method=list` | ✅ 可列全盘任意目录（含 `/apps/bdpan` 之外） |
| `xpan/nas?method=uinfo` | ✅ |
| `xpan/multimedia?method=filemetas&dlink=1` | ✅ 出 dlink，8h |
| `xpan/file?method=streaming&type=M3U8_AUTO_1080` | ❌ `errno 2` |
| `xpan/file?method=streaming&type=M3U8_AUTO_720` | ❌ `errno 133` + `adTime`/`adToken`（要会员） |
| `xpan/file?method=streaming&type=M3U8_MP4_1080` | ❌ `31023` |
| `xpan/share?method=list&shorturl=` | ⚠️ 端点存在，但提取码校验过不去：`-9 提取码验证失败`，`pwd`/`passwd`/`spwd` 三种参数都无效 |
| `xpan/share?method=transfer` | ❌ `errno 2` |
| `xpan/share?method=info` / `method=save` | ❌ 404 |
| `pcs/file?method=download` | ❌ 404，已下线 |

**结论**：官方这条路只管自己账号里的文件。别人的分享过不去 —— 要处理百度分享，
只能用转存（bdpan CLI `download <分享链接>`、或 MCP 连接器 `file_sharelink_*`）。

## 六、MCP 连接器 ≠ bdpan CLI

| | bdpan CLI | MCP 连接器 |
|---|---|---|
| 账号 | `joe12807` | `joe12808`（实测是另一个号） |
| 凭证位置 | 本地加密文件，可解密 | 服务端 `mcp-pan.baidu.com/sse`，本地无痕 |
| 能出直链 | ✅ 本文方法 | ❌ `file_meta` 不返回 dlink |
| 能看分享 | 需转存 | ✅ 直接列、直接转存 |

连接器是 `auth.mode = server-side`，本地 `~/.workbuddy/mcp.json` 里没有它的任何配置，
**拿不到凭证，不能当 cookie 用**。它是"代你操作"，不是"给你钥匙"。

## 七、踩坑清单

1. **dlink 不加 `access_token` 一定 403** —— 最耗时的一错。
2. `filemetas` 用 `filename`，`file/list` 用 `server_filename`。
3. Windows Git Bash 会把 `/` 参数改写成 `C:/Program Files/Git`，导致 `errno -7`；
   加 `MSYS_NO_PATHCONV=1`。
4. 直链 **8 小时**、token **30 天**，别搞混。
5. 这条链接里含 token，**等于账号凭证** —— 谁拿到都能读整个网盘，别随手外发。
6. `filemetas` 传不属于当前账号的 fsid 时，返回的是 `errno:0` + `list:[]`，
   不是报错。要判断 `list` 是否为空。
