---
name: web-api-error-contract
description: 修「前端只报网络错误 / Unexpected token ... is not valid JSON」这类前后端错误契约不一致的问题，并统一 API 错误格式。典型场景：注册、登录、保存等操作失败，界面却显示一条莫名的「网络错误」，真正原因（邮箱已注册、密码太短、被限流）被吞掉。当用户贴出 `Unexpected token` 报错、说「点了没反应只说网络错误」、或要求「统一接口错误返回」「错误提示改成中文」时使用。
agent_created: true
---

# 前后端错误契约：让失败原因显示出来

症状长这样：

```
网络错误: Unexpected token 'e', "email alre"... is not valid JSON
```

用户看到的是「网络错误」，真实原因是「邮箱已被注册」。这不是网络问题，是**服务端返回纯文本、前端拿它当 JSON 解析**。

## 何时使用

- 前端只显示「网络错误」「请求失败」，控制台是 `Unexpected token ... is not valid JSON`
- 注册/登录/表单提交失败，但看不出失败原因
- 同一条错误有时正常显示、有时变成网络错误（说明只有部分路径返回 JSON）
- 要给一个已有项目统一错误格式，或把英文错误翻成用户能懂的中文

不适用：纯后端日志排错（那要看日志，不是契约问题）；跨域被浏览器拦掉（那是 CORS / 预检，错误信息不同）。

## 三条铁律

1. **服务端所有错误都用 JSON。** 包括参数校验、鉴权失败、限流、panic 兜底。`http.Error` / `res.send("text")` / `abort(400)` 这类纯文本返回，只要前端用 `res.json()` 就会炸。
2. **客户端不要裸 `res.json()`。** 先 `text()` 再 `try JSON.parse`，解析失败就把原文当错误信息。这一层兜住的不只是自己的服务端，还有网关的 502 HTML、CDN 的错误页。
3. **错误文案面向用户，日志保留原文。** 返回给用户的是「该邮箱已注册过，请直接登录」，打到日志里的是 `email already exists`。两者不能混。

## 1 三步定位

```bash
# ① 看响应头：Content-Type 是 text/plain 就基本确定了
curl -s -i -X POST http://127.0.0.1:8080/api/xxx \
  -H 'Content-Type: application/json' -d '{...}' | head -5

# ② 看响应体：英文短语、没有花括号 = 纯文本
#    HTTP/1.1 400 Bad Request
#    Content-Type: text/plain; charset=utf-8
#    email already exists

# ③ 找前端解析处：搜 res.json() / response.json() / data.json()
```

三者对上就是契约问题。**注意**：如果只有部分失败场景变「网络错误」，说明代码里 `/api/a` 已经返回 JSON，`/api/b` 还是纯文本 —— 逐个接口看，不要只看报错的那个。

## 2 服务端：统一一个错误函数

### Go（net/http）

```go
// 统一 JSON 错误：不要再用 http.Error（它返回 text/plain）
func jsonError(w http.ResponseWriter, msg string, code int) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.WriteHeader(code)
	json.NewEncoder(w).Encode(map[string]string{"error": msg})
}
```

替换掉 handler 里所有 `http.Error(...)`。**容易漏的地方**：参数校验分支、`io.ReadAll` 失败、`json.Unmarshal` 失败、业务错误（`err.Error()` 直接透出英文）。

### Express

```js
// 统一错误响应；app.use((err, req, res, next) => ...) 里也走这个
const fail = (res, code, msg) => res.status(code).json({ error: msg });

app.post('/api/register', (req, res) => {
  const { email } = req.body;
  if (!email) return fail(res, 400, '请填写邮箱');
  if (exists(email)) return fail(res, 400, '该邮箱已注册过，请直接登录');
});
```

### Flask / FastAPI

```python
# Flask
@app.errorhandler(HTTPException)
def as_json(e):
    return jsonify(error=e.description), e.code

# FastAPI：默认就是 JSON，但校验错误的结构是 {detail: [...]}，
# 前端要统一按 error 取就得加一层 handler
```

## 3 客户端：先文本再解析

```js
// 任何 fetch 之后都不要直接 res.json()
async function readResult(response) {
  const text = await response.text();
  try {
    const data = JSON.parse(text);
    if (data && typeof data === 'object') return data;
  } catch (_) { /* 不是 JSON，走下面兜底 */ }
  return { error: (text || '').trim() || `请求失败（HTTP ${response.status}）` };
}

const res = await fetch('/api/register', { /* ... */ });
const result = await readResult(res);
if (res.ok) { /* 成功 */ } else { showError(result.error || '注册失败'); }
```

要点：
- 不要用 `res.ok ? res.json() : res.json()`，错误分支同样会抛
- `response.status` 要带进兜底文案，方便用户报障时提供
- 失败分支的错误提示不要写成固定的「网络错误」，那会让人误判

## 4 中间件是最容易漏的一类

接口本体改完了，请求仍可能在到达 handler 之前就被拦下，这些地方默认全是纯文本：

| 位置 | 常见写法 | 改成 |
|---|---|---|
| 限流 | `http.Error(w, "too many requests", 429)` | `jsonError(w, "操作太频繁，请稍后再试", 429)` |
| 鉴权中间件 | `http.Error(w, "Invalid or expired token", 401)` | `jsonError(w, "登录已失效，请重新登录", 401)` |
| panic recover | `http.Error(w, "Internal Server Error", 500)` | `jsonError(w, "服务开小差了，请稍后再试", 500)` |
| 404 / 405 | 框架默认纯文本 | 统一 JSON |
| 反向代理 | nginx 的 502 HTML 页 | 前端兜底那一层顶住（nginx 不用改） |

改完用 `scripts/audit.sh` 扫一遍全仓，别靠记忆。

## 5 文案怎么写

三段式：**发生了什么 + 为什么 + 下一步做什么**。

| 英文原文 | 直接透出（差） | 面向用户（好） |
|---|---|---|
| `email already exists` | email already exists | 该邮箱已注册过，请直接登录 |
| `username already exists` | username already exists | 这个用户名已被占用，换一个试试 |
| `invalid username or password` | invalid username or password | 用户名或密码错误 |
| `Password must be at least 6 characters` | Password must be at least 6 characters | 密码至少 6 位 |
| `too many requests` | too many requests | 操作太频繁，请稍后再试 |

**安全边界**：登录失败只能给「用户名或密码错误」，不要区分「用户不存在」和「密码错」——那等于给撞库的人一个用户名校验器。注册时「邮箱已注册」可以明说，但不要再回显该邮箱绑定的用户名。

## 6 顺带能修的两件事

错误能正确显示之后，通常还会暴露两个体验缺口：

1. **错误文案对应的下一步操作**。例如「该邮箱已注册过，请直接登录」后面挂一个「去登录 →」，点了切到登录表单并预填邮箱 —— 否则用户还是不知道该干嘛。
2. **登录标识放宽**。既然提示用户「去登录」，他大概率会把邮箱填进用户名框，那后端就得支持「用户名或邮箱」二选一：

   ```go
   userID, ok := us.Usernames[strings.ToLower(login)]
   if !ok {
       userID, ok = us.Emails[strings.ToLower(login)]
   }
   ```

## 7 验证矩阵

改完必须逐个打一遍，全部应为 `Content-Type: application/json` + `{"error": "..."}`：

```bash
H=http://127.0.0.1:8080
post() { curl -s -o /tmp/b -w "%{http_code} " -X POST "$H$1" -H 'Content-Type: application/json' -d "$2"; cat /tmp/b; echo; }

post /api/register '{"username":"","email":"","password":""}'        # 缺字段
post /api/register '{"username":"a","email":"a@b.c","password":"12"}' # 密码过短
post /api/register '{"username":"x","email":"已存在@b.c","password":"123456"}'  # 业务冲突
post /api/login    '{"username":"x","password":"wrong"}'             # 鉴权失败
# 再连打 6 次触发限流，看 429 是不是也是 JSON
```

最后**用浏览器实际点一次**注册页：控制台不应再出现 `Unexpected token`，红框里应是中文原因。

## 参考

- `references/checklist.md` — 全仓审计命令、验收清单、常见漏改位置
- `scripts/audit.sh` — 扫描疑似纯文本错误返回
