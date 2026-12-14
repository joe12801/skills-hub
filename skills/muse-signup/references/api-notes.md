# Muse 注册接口与响应速查

所有请求都在 `https://muse.ai`，JSON 格式。正常注册由前端自动发出，一般不需要手动调。

## 关键接口

### 1. 发送验证码
`POST /api/auth/native/send-otp`

响应 201：
```json
{"registration_state":"otp_sent","password_login_available":false,"flow":"register","has_muse_account":false}
```
说明：Muse 当前流程是纯 OTP 登录，没有密码步骤（`password_login_available:false`）。

### 2. 校验验证码
`POST /api/auth/native/confirm-otp`

响应 200（首次注册，需补生日/姓名）：
```json
{"registration_state":"completion_required","requires_name":true,"masked_contact":"a***@example.com","tos":{...}}
```
`requires_name:true` 时页面显示 "Finish creating your account"（First/Last name + 生日）。

### 3. 完成注册
`POST /api/auth/native/register-completion`

请求体（示例值为占位）：
```json
{"date_of_birth":"1990-01-01","first_name":"Alex","last_name":"Carter","tos_content_version":"ntm_create_account:default_v1_meta_account_v3+docs_v2","remember_device":true}
```

响应 200（成功）：
```json
{"redirect_to":"/","auth_meta_session":{"frl_access_token":"FRLA...","frl_account_id":"<digits>"}}
```
`frl_account_id` 即 Meta 账号 ID。成功后前端会带着登录态跳转 `/`。

## 失败响应

| HTTP | body | 触发条件（实测） |
|---|---|---|
| 403 | `{"type":"registrationBlocked","title":"Registration Blocked","detail":"Something went wrong. Please try again later.","status":403}` | 出口是 Cloudflare WARP（共享 IP），或 IP 在美国而时区不是美国时区这类明显矛盾 |
| 403 | `{"type":"underageRegistration","onboarding_failure_code":"1001","title":"Something went wrong","detail":"You aren't able to create an account based on the information you provided.","status":403}` | 生日值未生效（React 表单仍是默认当年）或未成年 |
| 200 | 正常 | 远端机直连（美国机房 IP）+ `TZ=America/New_York` + 全新 profile + 真实 18+ 生日 |

## 其他观察到接口

- `POST /api/auth/caa-events` → 202 `{"accepted":N}`（埋点）
- `POST /api/falco` → 200（埋点）
- `GET /api/consent/status` → `{"datr":"...","needs_cookie_consent":false}`
- `POST /api/auth/save-account` → 200

## 地区校验行为

- 注册完成（200）后，用直连 IP 打开 `/` → 被重定向到 `https://muse.ai/access`（等候名单页，文案 "Muse isn't available in your country or region yet"）。这说明 Oracle / 机房 IP 不在 Muse 认可的地区库里，**账号其实已经建成并登录**。
- 同一浏览器配置（同一 `--user-data-dir`，带登录 cookie）改用 `--proxy-server=http://127.0.0.1:40000`（远端机上的 WARP，`warp=on loc=US`）打开 `/` → 进入 `https://muse.ai/access/disclosure`（"Get started with Muse"）→ 点 Continue → 进入应用 `https://muse.ai/?activation_view=setup`。

## 抓包脚本（可选）

需要看接口原文时，在远端机上保存并后台运行：

```python
#!/usr/bin/env python3
"""Log Muse API requests (incl. postData) and response bodies for N seconds."""
import sys, json, time, urllib.request, websocket

DUR = int(sys.argv[1]) if len(sys.argv) > 1 else 200
OUT = '/tmp/netlog.txt'

def page_target():
    ts = json.load(urllib.request.urlopen('http://127.0.0.1:9222/json/list', timeout=10))
    for t in ts:
        if t.get('type') == 'page':
            return t
    raise SystemExit('no page target')

t = page_target()
ws = websocket.create_connection(t['webSocketDebuggerUrl'], timeout=30, suppress_origin=True)
i = 0
def send(method, params=None):
    global i
    i += 1
    ws.send(json.dumps({'id': i, 'method': method, 'params': params or {}}))
    while True:
        m = json.loads(ws.recv())
        if m.get('id') == i:
            return m.get('result', m)

send('Network.enable')
log = open(OUT, 'a', buffering=1, encoding='utf-8')
log.write('\n===== watch start %s =====\n' % time.strftime('%H:%M:%S'))
pending = {}
end = time.time() + DUR
ws.settimeout(1)
while time.time() < end:
    try:
        m = json.loads(ws.recv())
    except Exception:
        continue
    meth = m.get('method')
    if meth == 'Network.requestWillBeSent':
        p = m['params']
        url = p['request']['url']
        if '/api/' in url:
            pending[p['requestId']] = (url, p['request'].get('postData', '')[:2000])
    elif meth == 'Network.responseReceived':
        p = m['params']
        url = p['response']['url']
        rid = p['requestId']
        if '/api/' in url:
            req = pending.get(rid, ('', ''))
            try:
                body = send('Network.getResponseBody', {'requestId': rid})
                txt = body.get('body', '')[:1500]
            except Exception as e:
                txt = 'BODY_ERR %s' % e
            log.write('%s %s %s\n  POST: %s\n  RESP: %s\n' % (
                time.strftime('%H:%M:%S'), p['response']['status'], url, req[1], txt))
log.write('===== watch end =====\n')
```

用法：`setsid nohup python3 /tmp/netwatch.py 240 >/tmp/netwatch.out 2>&1 < /dev/null &`，然后 `cat /tmp/netlog.txt`。

## 临时邮箱（Cloudflare Temp Email）

- 项目：`dreamhunter2333/cloudflare_temp_email`，自建后有一个 Web 前端（本技能配置项 `mail_ui`，默认 `https://webui.joe1280.cc.cd/`，换成自己的域名即可）。
- 前端接口：`POST /api/new_address`（`{name, domain, cf_token, enableRandomSubdomain}`）、`GET /api/mails?limit=...&offset=...`、`GET /api/settings`；前端调用会附带 `x-user-token` / `Authorization: Bearer <jwt>` 等头，凭证在浏览器 localStorage。
- 因此 skill 里直接用 WorkBuddy 内置浏览器操作页面（创建新邮箱 / 刷新 / 点开最新邮件 / 读 6 位码），不手写 API 调用。
- 邮箱地址保存在该浏览器 localStorage，清除缓存会丢失；地址管理弹窗里 "地址" 页有 "切换邮箱地址 / 解绑邮箱地址"，"创建或绑定" 页可 "创建新邮箱"。
- 没有自建临时邮箱时：换用任何能在浏览器里读到邮件的临时邮箱（如 Gmail 小号 / 其他 temp-mail 服务），只需把 Step 2 的「创建邮箱 → 刷新 → 读 6 位码」换成对应页面的操作，其余步骤不变。
