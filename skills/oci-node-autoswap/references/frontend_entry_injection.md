# 把入口做进面板前端（Vite 产物注入）

后端接口注入进 fat JAR 之后，接口能用但用户「找不到按钮」。官方面板前端是 Vite 构建的
Vue 3 产物，打包在 `BOOT-INF/classes/dist/`，仓库里没有源码。本文记录如何把按钮真正
做进面板 UI —— 实测于 OCI Worker `bd3c61b`（Vue 3 + ant-design-vue）。

## 先判断值不值得

Vite 代码分割**保留组件名**，chunk 形如 `InstanceList-CrbjVw3X.js`、
`InstanceDrawerListPanel-BQFn8z08.js`。压缩只短化局部变量，结构、字符串、组件名都在。
用 prettier 解开就是可读源码，改起来是可控的。

若目标前端是 webpack + 字符串数组混淆（`_0x4a2c[17]` 这种），才需要 Wakaru/unwebpack
类工具（REA 的 `recover-javascript-sources` 就是包 Wakaru）；普通 Vite 产物不需要。

## 定位注入点

```bash
# 1) 从 JAR 抽出 dist
sudo unzip -q -o /opt/oci-worker/oci-worker.jar 'BOOT-INF/classes/dist/*' -d /tmp/x

# 2) 解开压缩代码（node 环境）
npx --yes prettier@3.3.3 --parser babel --print-width 140 \
  assets/InstanceDrawerListPanel-BQFn8z08.js > /tmp/idl.js

# 3) 按中文文案找入口（面板中文标签不会被压缩掉）
grep -n '更换IP\|终止\|SSH 连接' /tmp/idl.js
```

ant-design-vue 的 render 函数里别名固定：`h`=createVNode、`o`=createElementVNode、
`p`=createTextVNode、`e`=withCtx、`J`=MenuItem、`X`=MenuDivider。

菜单项插在分隔线 `h(X),` 之后、危险项之前：

```js
h(
  J,
  { key: `REINSTALL` },
  {
    default: e(() => [
      o(`i`, { class: `ri-restart-line`, style: { color: `#fa8c16`, "margin-right": `8px` } }, null, -1),
      p(`重装系统 `, -1),
    ]),
    _: 1,
  },
),
```

> 同一份菜单在文件里有 **3 处**（桌面 / 移动 / 虚拟表格三套布局），必须都插。
> 用正则 `h\(X\),\n(\s+)h\(\n\s+J,\n\s+\{ key: `TERMINATE`` 批量匹配并断言命中数为 3。

点击事件：抽屉组件只 `emit('menu-click', {record, key})`，真正的分发在父组件
`InstanceList` 的 `function Ji(e)` 里，加分支即可（详见仓库 `tools/reinstall/frontend/README.md`）。

## 弹窗不要用 Vue 写

在压缩产物里手写 Vue 组件（render 函数 / 模板编译）成本高且易错。正确做法是**新开一个
零依赖 ESM 文件**，用原生 DOM 构建弹窗，挂 `window.__ociReinstall`，菜单点击时调用：

- 直接用面板已有的 CSS 变量（`--primary / --bg-card / --border / --danger / --radius`），
  自动跟随明暗主题，不需要了解主题实现；
- 请求带 `Authorization: Bearer ` + `localStorage.token`（面板 axios 拦截器就是这么加的，
  但新文件不走那个实例，必须自己加）；
- 在 `index.html` 的主入口 `<script type="module">` 之前引入即可。

## 缓存必须换名

内容变了但文件名不变，浏览器命中旧缓存。改文件名 + 全量替换引用：

| 原文件 | 新文件 | 引用命中数（实测） |
|---|---|---|
| `InstanceList-CrbjVw3X.js` | `…-ocr1.js` | 4 |
| `InstanceDrawerListPanel-BQFn8z08.js` | `…-ocr1.js` | 3 |
| `index-BT4Nj1Ah.js` | `…-ocr1.js` | 119 |

替换范围要覆盖 `assets/*.js` 全部文本（`__vite__mapDeps` 数组 + 动态 `import()` 字面量）
和 `index.html` 的 script src。自己新增的文件用 `?v=ocr2` 控版本即可。

### ★ 换名后必须保留旧文件名副本（踩过一次整页白屏）

**不要删旧名**，把新内容同时写一份到旧文件名。否则任何缓存住旧 `index.html` 的客户端
会按旧名取 chunk，而这类面板对缺失的静态资源**返回 `200 application/json` + 52 字节错误体**
而不是 404 —— 浏览器拿 `application/json` 去执行 ES module，MIME 校验失败，`#app` 不挂载，
**整页纯白，登录框都没有**，控制台只有一条 MIME 错误。服务端一切正常，极易误判成后端挂了。

```bash
# 换名后立刻补旧名副本
cp index-BT4Nj1Ah-ocr1.js                  index-BT4Nj1Ah.js
cp InstanceList-CrbjVw3X-ocr1.js           InstanceList-CrbjVw3X.js
cp InstanceDrawerListPanel-BQFn8z08-ocr1.js InstanceDrawerListPanel-BQFn8z08.js
```

排查口诀：**静态资源只看状态码会误判，必须看 `Content-Type` 与字节数。**

```bash
curl -s -o /dev/null -w '%{http_code} %{content_type} %{size_download}\n' \
  http://127.0.0.1:6699/assets/index-BT4Nj1Ah.js
# 正确：200 text/javascript 272780
# 异常：200 application/json 52   ← 就是这个导致白屏
```

## 写回 JAR 的两个坑

```bash
# 坑 1：zip -u 比 mtime，同名同时间会静默跳过（改过的 index.html 没生效就是这么来的）
# 坑 2：`sudo -S cd /tmp/x && zip …` 只对 cd 提权，zip 无权限写 jar，会把 dist 删空
echo "$PW" | sudo -S bash -c '
  cd /tmp/distnew && zip -q -d /opt/oci-worker/oci-worker.jar "BOOT-INF/classes/dist/*" || true
  cd /tmp/distnew && zip -q -r /opt/oci-worker/oci-worker.jar BOOT-INF/classes/dist
'
sudo systemctl restart oci-worker
```

替换 JAR 后**必须重启**：Spring Boot 从 JAR 读静态资源，旧进程仍持有原 inode。

## 怎么验证（不靠肉眼）

免登录：用面板签名密钥 + `oci_kv` 里的 `web_account` / `web_password` 现造 token（v3 格式，
见 `inject_class_into_fatjar.md`）；或直接用账号密码走 `/api/auth/login` 拿 token。

用 puppeteer-core 连本机 Chrome（headless），流程：

1. 登录 → `#/instance` → 点第一个租户的「实例管理」→ 打开实例抽屉；
2. 点「实例操作」→ 抓 `.ant-dropdown-menu-item` 文本，断言包含「重装系统」；
3. 点它 → 断言 `.ocr-card` 出现、`.ocr-img` 数量 > 0（镜像已拉取）；
4. 点「发送验证码」→ 断言 `.ocr-code` 高度 > 0、`input` 聚焦、执行按钮仍 disabled。

第 4 步能抓出「元素没挂进容器、高度为 0」这类只看代码发现不了的错。

## 升级会覆盖

`ociworker update` 换新 JAR → 前端 dist 与注入的 class 全部丢失，需重跑后端注入 + 前端注入。
改完先把 JAR 备份成 `oci-worker.jar.bak-<标签>`，回滚就是覆盖回去 + 重启。
