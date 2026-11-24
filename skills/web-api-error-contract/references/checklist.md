# 审计与验收清单

## 全仓审计（改之前跑一遍）

```bash
sh scripts/audit.sh .                 # 或指定源码目录
```

四类命中，逐条判断：

| 命中 | 判断 | 处理 |
|---|---|---|
| Go `http.Error(` | handler 的错误分支 | 换 `jsonError` |
| Node `res.send(` / `res.status(4xx).send(` | 错误分支 | 换 `res.status(code).json({error})` |
| Python `abort(4xx)` | 抛错分支 | 用 `jsonify(error=...)` + 自定义 `errorhandler` |
| 前端 `await res.json()` | 任何 fetch 之后 | 换 `readResult` 先 text 后 parse |

前端还有两种等价写法，也要一起搜：

```bash
grep -rn "\.then(r *=> *r\.json())" --include=*.js --include=*.ts .
grep -rn "fetch(.*)\.then" --include=*.html .
```

## 最容易漏改的位置

按遗漏概率排序：

1. **限流中间件**（429）—— 独立函数，不在 handler 里，改 handler 时想不起来
2. **鉴权中间件**（401）—— 同上
3. **panic / 全局异常兜底**（500）—— 用了框架默认页面
4. **参数校验**（400）—— 往往写成 `http.Error` 一行
5. **把 `err.Error()` 直接透出** —— 是纯文本且泄露英文内部信息，双重问题
6. **CORS 预检失败** —— 浏览器直接拦掉，前端看起来也是「网络错误」，但改法不同（看 `Access-Control-Allow-*`）
7. **反向代理的 502/504** —— HTML 页，服务端改不了，靠前端兜底层

## 验收清单

- [ ] 所有错误响应 `Content-Type: application/json`（`curl -i` 逐个看）
- [ ] 成功响应结构不变（别为了统一错误把成功格式也改了，前端其他地方会挂）
- [ ] 前端控制台不再出现 `Unexpected token`
- [ ] 浏览器实际点一次失败路径，红框里是中文原因，不是「网络错误」
- [ ] 连打 6 次触发限流，429 也是 JSON
- [ ] 登录失败不区分「用户不存在 / 密码错」
- [ ] 注册撞邮箱时不回显该邮箱绑定的用户名
- [ ] 直接调接口（Postman/curl）和从页面操作，两种路径表现一致

## 回归时容易忽略的兼容性

- 老客户端可能依赖错误响应是纯文本（例如脚本 `grep "already exists"`）。改 JSON 后响应体变成 `{"error":"该邮箱已注册过，请直接登录"}`，若还有外部脚本在用，先在 `error` 里保留英文原句或加 `code` 字段：

  ```json
  {"error": "该邮箱已注册过，请直接登录", "code": "email_exists", "detail": "email already exists"}
  ```

  给机器看 `code`，给人看 `error`，两边都不吃亏。
- 前端如果多个页面各自实现 fetch 封装（`music-app.html`、`simple-app.html` 这类历史页面常各写一份），改一处不等于改完，要么统一封装，要么逐个改。

## 相关问题（同一个根因的另一种表现）

| 现象 | 真实原因 |
|---|---|
| 点了按钮没反应，也没有任何提示 | fetch 的 `.catch` 里只 `console.error`，没渲染到 UI |
| 提示「网络错误」但 Network 面板显示 400 | 就是本文的契约问题 |
| 提示「网络错误」且 Network 显示 `(failed) net::ERR_*` | 真的是网络/CORS/证书 |
| 登录成功但刷新后又回登录页 | token 没落地（localStorage/Cookie 二选一没定），与本文无关 |
| 换浏览器正常、当前浏览器不行 | 缓存了旧 JS，强刷即可 |
