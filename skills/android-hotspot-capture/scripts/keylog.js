'use strict';
// TLS keylog 采集脚本（兼容 Frida 16 与 17，纯 native hook，不依赖 Java bridge）。
// 原理：对内置/自带 BoringSSL、OpenSSL 的模块找导出函数 SSL_new 与 SSL_CTX_set_keylog_callback，
// 在每次 SSL_new(ssl_ctx) 进入时把 keylog 回调挂到该 SSL_CTX 上。
// 注意：
// 1) Frida 17 的 Module.getGlobalExportByName 可能找不到已加载模块里的 SSL_new，
//    必须遍历 Process.enumerateModules() 并对每个模块调 enumerateExports()。
// 2) 只对 hook 之后新建立的 TLS 连接有效；hook 前已建立并复用的长连接不会吐出历史密钥。

const EXTRA_KEYWORDS = __EXTRA_KEYWORDS__; // Python 运行时替换为 JSON 字符串数组（小写关键字）
const DEFAULT_RE = /ssl|cronet|conscrypt|boring|javacrypto|openssl/i;
const hooked = {};
let cb = null;

function moduleKey(m) {
  // 同一进程可能有多个同名/匿名内存模块，mod.path 可能为空，必须拼 base 地址去重
  let baseStr = '';
  try { baseStr = m.base.toString(); } catch (e) { baseStr = String(Math.random()); }
  return m.name + '@' + baseStr;
}

function matchModule(m) {
  if (DEFAULT_RE.test(m.name)) return true;
  const lower = (m.name + ' ' + (m.path || '')).toLowerCase();
  for (let i = 0; i < EXTRA_KEYWORDS.length; i++) {
    if (EXTRA_KEYWORDS[i] && lower.indexOf(EXTRA_KEYWORDS[i]) >= 0) return true;
  }
  return false;
}

function findExport(mod, target) {
  try {
    const exps = mod.enumerateExports();
    for (let i = 0; i < exps.length; i++) {
      if (exps[i].name === target) return exps[i].address;
    }
  } catch (e) {}
  return null;
}

function ensureCb() {
  if (cb) return cb;
  cb = new NativeCallback(function (ssl, line) {
    try {
      if (!line.isNull()) {
        send({ type: 'keylog', line: line.readUtf8String() });
      }
    } catch (e) {}
  }, 'void', ['pointer', 'pointer']);
  return cb;
}

function hookModule(mod) {
  const key = moduleKey(mod);
  if (hooked[key]) return false;
  const sslNew = findExport(mod, 'SSL_new');
  const setCbAddr = findExport(mod, 'SSL_CTX_set_keylog_callback');
  if (!sslNew || !setCbAddr) return false;

  hooked[key] = true;
  const setCbFn = new NativeFunction(setCbAddr, 'void', ['pointer', 'pointer']);
  const keylogCb = ensureCb();
  Interceptor.attach(sslNew, {
    onEnter(args) {
      try {
        if (!args[0].isNull()) setCbFn(args[0], keylogCb);
      } catch (e) {}
    }
  });
  send({ type: 'info', msg: 'hooked SSL_new in ' + mod.name + ' (' + key + ')' });
  return true;
}

function scan() {
  let n = 0;
  let mods = [];
  try { mods = Process.enumerateModules(); } catch (e) { return 0; }
  for (let i = 0; i < mods.length; i++) {
    try {
      if (matchModule(mods[i]) && hookModule(mods[i])) n++;
    } catch (e) {}
  }
  return n;
}

setImmediate(function () {
  const n = scan();
  send({ type: 'info', msg: 'initial scan hooked ' + n + ' module(s); scanning every 1.5s for late-loaded ssl libs' });
  setInterval(function () { scan(); }, 1500);
});
