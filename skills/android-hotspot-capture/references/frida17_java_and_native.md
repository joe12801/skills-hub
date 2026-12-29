# Frida 17 Java bridge、RPC 主动调用与 Native 加密定位指南

本文件解决两类进阶问题：
1. **Frida 17 Java 脚本怎么写、怎么编译、怎么主动调用 App 自己的加密/签名函数（RPC）**；
2. 加密不在 Java 层（在 `.so` native 层）时怎么定位和 hook。

---

## 1. 为什么 Frida 17 必须打包 Java bridge

Frida 17 起，agent 运行时不再默认注入 `Java` 全局对象。直接执行：
```js
Java.perform(function () { ... });
```
会报 `ReferenceError: 'Java' is not defined`。

正确做法：用 npm 包 **`frida-java-bridge`**（本技能固定验证过 `7.1.0`）配合 **`esbuild`**（本技能固定 `0.28.2`）把 bridge 和你的代码打包成一个自包含 IIFE JS bundle，注入时就不依赖 Frida 外部模块系统。

### 1.1 `java_agent_runner.py` 已封装的细节（排障时要知道的原理）
- 首次运行自动在缓存目录 `~/.cache/android-hotspot-capture/java_bridge_env`（可用 `--env-dir` 改）写入 `package.json`：
  ```json
  {
    "name": "ahc-java-bridge-env",
    "private": true,
    "version": "1.0.0",
    "dependencies": {
      "frida-java-bridge": "7.1.0",
      "esbuild": "0.28.2",
      "buffer": "^6.0.3"
    }
  }
  ```
  （`buffer` 是某些 bridge 内部模块在浏览器/IIFE 环境需要的 polyfill。）
- 自动找 `node` 与 `npm`（Windows 下优先 `npm.cmd` / `npm.exe`），执行 `npm install --no-audit --no-fund`；失败时自动切到 `https://registry.npmmirror.com` 重试一次。也可显式传 `--npm-registry https://registry.npmmirror.com`。
- 编译时把入口文件写入 `env_dir/entry_<uuid>.js`（**必须放在含 `node_modules` 的 `env_dir` 目录内**，否则 esbuild 解析不到 `import ... from 'frida-java-bridge'`），在 `cwd=env_dir` 下执行：
  ```bash
  node node_modules/esbuild/bin/esbuild entry_<uuid>.js --bundle --outfile=bundle_<uuid>.js
  ```
- 注意：**`--abs-working-dir` 是 esbuild 的 JS API 参数，不是 CLI 参数**，在命令行传会直接报 `Invalid build flag`；用 `cwd` + 文件名方式最稳。
- 编译产物约 **480 KB** 左右属正常现象（包含了完整 bridge）。编译后的临时入口会被清理，bundle 可用 `--out-bundle` 指定保留位置以便复用（下次用 `--bundle <路径>` 跳过编译秒加载）。

### 1.2 手写 Java agent 的硬性规则
1. 第一行写：`import Java from 'frida-java-bridge';`
2. 业务代码包在 `Java.perform(function () { ... });` 里；如果 hook 的类是懒加载（App 启动后进入某页面才加载），用 `Java.enumerateLoadedClasses` 判断或直接在定时器里重试 hook，不要假定一启动类就在。
3. **重载方法（overload）逐个 hook 并套 try/catch**：同一个方法名常有多个重载签名，某个签名参数个数写错会让整个 `overload(...)` 抛异常导致后续全没挂上。正确写法：
   ```js
   var overloads = TargetClass.targetMethod.overloads;
   for (var i = 0; i < overloads.length; i++) {
     try {
       (function (ov) {
         ov.implementation = function () {
           // 参数在 arguments[0..n-1]
           return ov.apply(this, arguments);
         };
       })(overloads[i]);
     } catch (e) {
       console.log('[hook-skip] ' + e);
     }
   }
   ```
4. **打印日志与主动调用都要防崩溃**：
   - 任何 hook 回调体内部整体包 `try { ... } catch (e) {}`，打印函数内部的异常绝不能往上抛回给 App 原线程，否则 App 直接闪退。
   - Java `byte[]` 转 hex 必须 `b & 0xff`（Java 的 `byte` 是有符号 -128..127，直接转字符串会出现 `-1`、`a` 等脏值）。内置 `java_crypto_agent.js` 已处理好，并只在可打印 ASCII/UTF-8 比例 ≥70% 时输出文本版，避免二进制把终端刷爆。
   - 大对象输出截断（如 hex 最多打前几百字节，完整值按需截断写文件），防止一次 hook 输出几 MB 图片字节卡死 Frida 消息通道。
5. **退出清理**：不要在脚本里调 `System.exit` 或杀进程；Python 侧 `java_agent_runner.py` 默认 `session.detach()` 让 App 带着 hook 继续活（或卸载脚本后恢复）。如果需要长期驻留 hook，用后台任务方式运行 `--duration 0` 并配合 `--stop-file`。

---

## 2. 内置 Java 加解密追踪模板说明（`java_crypto_agent.js`）

直接运行：
```bash
python "{baseDir}/scripts/java_agent_runner.py" \
  --src "{baseDir}/scripts/java_crypto_agent.js" \
  --package <包名> --mode spawn \
  --frida-addr 127.0.0.1:<端口> \
  --duration 120 --out-jsonl ./captures/crypto.jsonl
```

它 hook 的内容与输出字段：
- **`javax.crypto.Cipher`**
  - `init`：记录该 Cipher 实例（按 `java.lang.System.identityHashCode(this)` 做键）的 `algo`（如 `AES/CBC/PKCS5Padding`）、`mode`（1=ENCRYPT, 2=DECRYPT）、`keyHex`、`ivHex`。
  - `doFinal`：输出该实例对应的 `keyHex`、`ivHex`、`algo`、`inHex`/`inText`、`outHex`/`outText`。**这样即使 App 跨方法分散调用 `update`/`doFinal` 或并发多实例，也不会把 A 的 key 配到 B 的密文上。**
- **`javax.crypto.Mac`**
  - `init`：记录 `Mac` 实例的 HMAC 密钥 `keyHex` 与算法（`HmacSHA1` / `HmacSHA256` / `HmacMD5` 等）。
  - `doFinal`：输出 `algo`、`keyHex`、输入 `inHex`/`inText`、输出 `outHex`（HMAC 签名直接拿这个去 Python 复算比对）。
- **`java.security.MessageDigest`**
  - `digest`：只记录输入 ≤4096B 且输出 ≤64B 的哈希调用（过滤掉视频/图片大文件 SHA256 刷屏），输出 `algo`、输入与摘要 hex。

### 2.1 用 Python 离线复算验证（必做，防止认错了参数）
抓到一条 `Cipher` 事件（例如 `algo=AES/CBC/PKCS5Padding`、32 位 `keyHex`、32 位 `ivHex`、`inText` 是待加密参数、`outHex` 是密文）后，在工作目录临时跑一段验证（不要改技能目录）：

```python
# 需要 pip install pycryptodome（或 cryptography）
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad, unpad

key_hex = "<事件里的 keyHex>"
iv_hex = "<事件里的 ivHex>"          # ECB 模式没有 ivHex，用 AES.new(key, AES.MODE_ECB)
plain = "<事件里的 inText，或 bytes.fromhex(inHex)>".encode("utf-8") if "<事件里的 inText>" else b""

key, iv = bytes.fromhex(key_hex), bytes.fromhex(iv_hex)
ct = AES.new(key, AES.MODE_CBC, iv).encrypt(pad(plain, 16)).hex()
print("复算密文 == 抓到 outHex ? ->", ct.lower() == "<outHex>".lower())
```
注意：如果 App 在 `Cipher.doFinal` **之后**又做了一次 Base64 或 hex 编码再放进 HTTP 参数，那 HTTP 上看到的字符串是编码后的值；比较时先把 HTTP 参数做对应的 `base64.b64decode` 或 `bytes.fromhex` 还原成字节再比对。

---

## 3. RPC 主动调用 App 加密函数模板（`rpc.exports`）

当静态逆向太绕（比如签名里混了时间戳、设备 ID、随机数、多层拼接），最快且**100% 与 App 一致**的办法是：**让 App 自己的代码替我们算签名**。

### 3.1 模板：`rpc_sign_agent.js`（放在你的工作目录，不要放技能目录）
下面是一个通用模板，演示如何调用一个静态签名方法 `com.example.util.SignUtil.sign(String, boolean)`（实际类名、方法名、签名用 `dex_search.py` 查到后替换）：

```js
import Java from 'frida-java-bridge';

// 把 Java byte[] 转 hex 的工具（如果需要主动调 byte[] 参数的重载）
function javaBytesToHex(bArr) {
  if (bArr === null) return "";
  var out = [];
  for (var i = 0; i < bArr.length; i++) {
    var h = (bArr[i] & 0xff).toString(16);
    out.push(h.length === 1 ? '0' + h : h);
  }
  return out.join('');
}

rpc.exports = {
  // 方法名必须全小写（Frida rpc.exports 会把下划线/大写规范化，统一用小写键最省心）
  signstr: function (text, flag) {
    return new Promise(function (resolve, reject) {
      Java.perform(function () {
        try {
          var Util = Java.use('com.example.util.SignUtil');
          // 精确指定重载参数类型，避免重载歧义：
          var ret = Util.sign.overload('java.lang.String', 'boolean').call(Util, text, flag);
          resolve(ret === null ? null : ret.toString());
        } catch (e) {
          reject(new Error('signstr failed: ' + e + '\n' + (e.stack || '')));
        }
      });
    });
  },
  encrypthex: function (hexStr) {
    return new Promise(function (resolve, reject) {
      Java.perform(function () {
        try {
          var Encryptor = Java.use('com.example.crypto.RsaEncryptor');
          // 举例：静态方法 byte[] encrypt(byte[] raw)
          // JS 构造 Java byte[]：用 org.json 或 String.getBytes 再按 hex 转；简单方式用 Java 的 Hex 工具类（若 App 有），或逐字节赋值：
          var clean = hexStr.replace(/\s+/g, '');
          var arr = Java.array('byte', (function () {
            var a = [];
            for (var i = 0; i < clean.length; i += 2) {
              var v = parseInt(clean.substr(i, 2), 16);
              a.push(v > 127 ? v - 256 : v); // Java byte 需有符号 -128..127
            }
            return a;
          })());
          var res = Encryptor.encrypt.overload('[B').call(Encryptor, arr);
          resolve(javaBytesToHex(res));
        } catch (e) {
          reject(new Error('encrypthex failed: ' + e));
        }
      });
    });
  }
};
```

### 3.2 用 `java_agent_runner.py` 调用 RPC
```bash
python "{baseDir}/scripts/java_agent_runner.py" \
  --src ./work/rpc_sign_agent.js \
  --package <包名> --mode attach \
  --frida-addr 127.0.0.1:<端口> \
  --rpc signstr --args '["hello=world", true]' \
  --rpc-retries 8 --duration 30
```
- 终端会打印 `[RPC-RESULT] ...`（含返回值或最后一次异常）。
- `--rpc-retries`（默认 5 次，每次间隔 2 秒）：**专门对付「类还没加载」**（`ClassNotFoundException` / `ClassNotFoundException: Didn't find class ...`）。很多工具类在首次进入特定页面才被 `ClassLoader` 加载，多试几次或先让用户在手机上点开对应功能页面就能调到。
- 参数通过 `--args` 传 **JSON 数组** 字符串。Windows PowerShell 里注意双引号转义（用单引号包外层：`'["hello", true]'`；bash 同理）。
- **一次 RPC 只返回一次结果**，需要批量签名时改 agent 逻辑接受数组参数循环算完一起返回，或在 Python 里循环 import 调用（自己写个 15 行 Python 脚本调 `script.exports_sync` 更灵活，见 3.4）。

### 3.3 实战案例抽象：RSA 密码加密（分块 RSA）怎么验证
很多 App 登录时密码框的 RSA 加密长这样：
- 密码 `pwd` + 服务端预下发或页面给的公钥；
- 加密前先拼 `pwd + timestamp` 或加固定前缀，再做 **PKCS#1 v1.5** RSA；
- 如果内容超长，按固定字节长度（例如 RSA 1024 对应每块 117 字节明文；RSA 2048 对应每块 245 字节明文）**分块加密再拼接**，整块输出转 hex 或 Base64。

不用死猜分块长度，直接做两件事：
1. 用 `dex_search.py` 在 APK 里搜 `Cipher;->init` 或 `RSA/ECB/PKCS1Padding`：
   ```bash
   python "{baseDir}/scripts/dex_search.py" --apk base.apk find-string "RSA/ECB/PKCS1Padding" --context 15 --out ./work/rsa_hits.txt
   ```
   顺藤摸瓜找到加密工具类（历史上常见形如 `...PwdRSAEncryptor` 之类名字）。
2. 写 RPC 主动调它的加密方法，输入 `"abc123"`（纯 ASCII 好识别）与 `"a"*300`（超长触发分块），看返回 hex 长度：
   - RSA 2048 单块输出固定 **256 字节 = 512 个 hex 字符**；如果输入 300 字节返回了 1024 或 1536 个 hex 字符，立刻确认是 **按 256 字节密文块拼接的多块 RSA**。
3. 再用 Python `cryptography.hazmat.primitives.asymmetric.rsa` + `PKCS1v15()` 用同一个公钥加密同样输入，解密或长度对比确认公钥 modulus/exponent 来源（硬编码在 APK 还是接口下发）。

### 3.4 Python 持续交互式调用 App RPC（适合写协议验证器）
当需要在一次会话里多次调用 App 加密函数时，别每次重启 `java_agent_runner.py`（编译虽可用 `--bundle` 跳过，但 attach/spawn 仍有开销）。写一个一次性 Python 脚本复用已编译好的 bundle：

```python
import frida, pathlib
addr = "127.0.0.1:12345"   # 换成 frida_server_ctl.py start 打印的地址
bundle = pathlib.Path("bundle_app_sign.js").read_text(encoding="utf-8")
dev = frida.get_device_manager().add_remote_device(addr)
# 也可 frida.get_usb_device(timeout=5) 直连 USB frida-server
session = dev.attach("com.example.app")   # 或 pid；spawn 模式需 dev.spawn -> attach -> load -> dev.resume(pid)
script = session.create_script(bundle)
script.on("message", lambda m, d: None)
script.load()
exports = getattr(script, "exports_sync", None) or script.exports
for text in ["hello", "world"]:
    print(text, "->", exports.signstr(text, True))
session.detach()   # 只 detach，不杀 App
```
- 如果是 `spawn` 模式，务必在 `script.load()` 之后再调 `dev.resume(pid)`（Frida `Session` 也有 `resume()` 但推荐用 `device.resume(pid)`），否则 App 一直停在启动前状态，后续 Java 类都还没初始化。

---

## 4. Native（`.so`）层加解密定位方法

当 `java_crypto_agent.js` 抓不到 `javax.crypto` 调用、但 DEX 里明明搜到了 native 方法声明（`public static native String encrypt(String s);`）或 `System.loadLibrary("xxx")` 时，说明加解密在 C/C++ 层。

### 4.1 第一步：确认加载了哪个 `.so`、进程里有哪些模块
用简单 Frida native 脚本（纯 native hook **不需要** Java bridge，可以直接用 `tls_keylog.py` 同款无 import 纯 JS 方式跑 `session.create_script`）：
```js
// 列出目标 so 的导出函数（看有没有带 encrypt / sign / pack / send 关键字的导出符号）
var mods = Process.enumerateModules();
for (var i = 0; i < mods.length; i++) {
  if (mods[i].name.toLowerCase().indexOf("target") >= 0) {
    console.log(mods[i].name + " @ " + mods[i].base + " size=" + mods[i].size);
    var exps = mods[i].enumerateExports();
    for (var j = 0; j < exps.length; j++) {
      if (/encrypt|sign|pack|crypt|send|jni/i.test(exps[j].name)) {
        console.log("  EXP " + exps[j].name + " @ " + exps[j].address);
      }
    }
  }
}
```
- **so 还没加载**：App 常用 `dlopen` 延迟加载 so。直接 hook 找不到模块时，先 hook `android_dlopen_ext`（`libdl.so` 导出）或 `System.loadLibrary`（Java bridge 内 hook `java.lang.System.loadLibrary`），在回调里等 `mod.base` 出现后再 attach。

### 4.2 第二步：区分「JNI 动态注册」与「静态导出 JNI 函数」
很多加固/保护过的 native 方法不是标准的 `Java_com_xxx_...` 导出符号（JNI 静态命名），而是在 `JNI_OnLoad` 里调 **`RegisterNatives`** 动态绑定 Java native 方法到 C 函数地址。

- **找 JNI 静态导出**：直接看导出表 `Java_...` 名字（如 `Java_com_example_Native_sign`），直接 `Interceptor.attach(ptr, { onEnter(args) { ... }, onLeave(retval) { ... } })`。
- **抓 `RegisterNatives` 动态注册**（找动态注册目标地址的最通用办法）：
  1. 通过 `Java.perform` 拿到目标 `Class` 的 `class` 引用或直接用 Frida `Java` API 查 native 方法地址（部分 bridge 版本不支持直接给地址），更通用的 native 办法是 hook `libart.so` 里 `art::JNI::RegisterNatives` 导出（符号名带 `RegisterNatives`，在 `libart.so` 导出里搜）。
  2. `RegisterNatives` 的参数：`args[0]` = JNIEnv*，`args[1]` = jclass，`args[2]` = `const JNINativeMethod*` 数组指针，`args[3]` = 方法个数 `nMethods`（int）。
  3. 遍历 `0 .. nMethods-1`，每个结构体 3 个指针（arm64 下每个 8 字节）：
     - 偏移 `+0`：方法名 C 字符串指针（`ptr.readUtf8String()`，如 `"nativeEncrypt"`）
     - 偏移 `+8`：签名 C 字符串指针（如 `"(Ljava/lang/String;)Ljava/lang/String;"`）
     - 偏移 `+16`：**C 函数真实入口地址（fnPtr）**
  4. 匹配方法名后，直接 `Interceptor.attach(fnPtr, ...)` 即可 hook 到 native 函数。
- **JNI 函数参数怎么读（高频实用速查）**：native 函数第 1 个参数 `args[0]` 永远是 `JNIEnv*`（指向函数表指针的指针），第 2 个 `args[1]` 是 `jclass`（静态方法）或 `jobject`（实例方法），业务参数从 `args[2]` 开始：
  - `args[k]` 是 `jstring` 时，可通过 JNIEnv 调 `GetStringUTFChars` 读取，或简单点：**先在 Java 层 hook 该 native 方法的声明**（Java 方法在 ART 层同样可以被 `Java.use('...').method.implementation` hook！即使它的实现在 `.so` 里，`Java.use` hook 拿到的是 Java 层调用入参和返回值——**只要不需要改 native 内部，优先 hook Java native 方法声明，完全不用碰 JNIEnv 指针！**）。

> 重点经验：**90% 情况下不需要手写 JNIEnv 指针读取**。因为 DEX 里声明的 `native String encrypt(String s)` 在 Java 里就是一个普通方法，`java_agent_runner.py` + 一个简单 `Java.use` hook 就能直接读到它的 `String` 入参和返回值。只有需要看 so 内部多步处理、或参数是 native `byte[]` / 直接缓冲区 / 跨多个 native 函数传递时，才上 `Interceptor.attach` 读 native 内存。

### 4.3 JNIEnv 标准函数表索引（确实要在 native hook 里直接读 `jstring`/`byte[]` 时备用）
`JNIEnv*`（`args[0]`）是二级指针：先 `var tbl = ptr(envPtr).readPointer()` 得到 `JNINativeInterface` 函数表首地址，第 `N` 个标准 JNI 函数指针位于 `tbl.add(N * Process.pointerSize).readPointer()`。

标准 `JNINativeInterface` 前 4 项是 `reserved0..reserved3`（全 NULL），第 4 项是 `GetVersion`。**JNI 1.1~1.3 标准表内部的索引是跨平台固定的**（Android ART 的扩展函数追加在标准表末尾，不会改变下面列出的索引；当然如果不放心，最稳妥的方式仍是对照你手头 NDK `jni.h` 里的成员顺序数一遍）：

| 索引 N | 函数名 | C 签名 |
|---|---|---|
| 4 | `GetVersion` | `(JNIEnv*) -> jint` |
| 6 | `FindClass` | `(JNIEnv*, const char*) -> jclass` |
| 164 | `GetStringLength` | `(JNIEnv*, jstring) -> jsize` |
| 167 | `NewStringUTF` | `(JNIEnv*, const char*) -> jstring` |
| 168 | `GetStringUTFLength` | `(JNIEnv*, jstring) -> jsize` |
| 169 | `GetStringUTFChars` | `(JNIEnv*, jstring, jboolean*) -> const char*` |
| 170 | `ReleaseStringUTFChars` | `(JNIEnv*, jstring, const char*) -> void` |
| 171 | `GetArrayLength` | `(JNIEnv*, jarray) -> jsize` |
| 176 | `NewByteArray` | `(JNIEnv*, jsize) -> jbyteArray` |
| 184 | `GetByteArrayElements` | `(JNIEnv*, jbyteArray, jboolean*) -> jbyte*` |
| 192 | `ReleaseByteArrayElements` | `(JNIEnv*, jbyteArray, jbyte*, jint mode) -> void` |

读取 JNI `onEnter` 里 `args[2]`（第 1 个 Java 业务参数，假设是 `jstring`）并**记得释放字符串**的 Frida 写法：
```js
var env = ptr(args[0]).readPointer();
function jniFn(index, retType, argTypes) {
  var fptr = env.add(index * Process.pointerSize).readPointer();
  return new NativeFunction(fptr, retType, argTypes);
}
// 在 onEnter 内：
var jstr = ptr(arguments[2]); // Frida 的 arguments[2] 即第 3 个参数（前两个是 JNIEnv* 和 jclass/jobject）
if (!jstr.isNull()) {
  var GetStringUTFChars = jniFn(169, 'pointer', ['pointer', 'pointer', 'pointer']);
  var ReleaseStringUTFChars = jniFn(170, 'void', ['pointer', 'pointer', 'pointer']);
  var cstr = GetStringUTFChars(ptr(args[0]), jstr, NULL);
  try {
    console.log('jstring = ' + cstr.readUtf8String());
  } finally {
    ReleaseStringUTFChars(ptr(args[0]), jstr, cstr); // 不释放会泄漏 native 内存
  }
}
```
注意上面写的是标准 C 调用约定函数指针，**第一个参数仍然要传 `JNIEnv*` 本身**（即 `ptr(args[0])`）。更稳妥、零 vtable 心智负担的方案依然是：**直接在 Java 层 hook 声明了该 native 方法的 Java 方法签名**。

### 4.4 内存读取与发送监听配合
- native 函数返回 `jstring` 或修改缓冲区：如果只是 native 内部函数（非 JNI 签名）接收 `uint8_t* buf, size_t len`，在 `Interceptor.attach` 的 `onEnter` 里用 `args[0].readByteArray(len)` 读 hex（长度取 `len` 整数，别乱读导致访问越界 crash），`onLeave` 里再读一次看原地修改后的密文（很多 pack 函数是原地加密 `buf`）。
- native 套接字直接发送（绕过 Java `Cipher` 的自研 C 协议栈）：用本技能 `sock_trace.py` hook `libc.so` 的 `send`/`sendto`/`write` 与 `recv`/`recvfrom`/`read`，从 socket 字节反推哪个 so 的缓冲区写入了这些字节；进一步可在 `send` 的 `onEnter` 里用 `Thread.backtrace(this.context, Backtracer.ACCURATE)` 打印调用栈，定位是哪个 `.so` 的偏移调用了 `send`：
  ```js
  var bt = Thread.backtrace(this.context, Backtracer.ACCURATE);
  for (var i = 0; i < bt.length; i++) {
    var m = Process.findModuleByAddress(bt[i]);
    if (m) console.log("  #" + i + " " + m.name + "!" + bt[i].sub(m.base).toString(16));
  }
  ```
  拿到 `模块名 + 偏移` 后，把这个偏移丢进 IDA Pro / Ghidra / radare2 反汇编，往前找调用者就是 `pack` / `encrypt` 函数。
