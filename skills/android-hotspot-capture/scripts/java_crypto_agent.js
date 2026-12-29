import Java from 'frida-java-bridge';

// Java 加密/签名函数追踪模板（配合 java_agent_runner.py 编译运行，适用于 Frida 17）。
// 覆盖：javax.crypto.Cipher（init/doFinal）、javax.crypto.Mac（init/update/doFinal）、java.security.MessageDigest（digest）。
// 注意：Java byte 在 JS 里是有符号整数（-128..127），转 hex 必须 & 0xff。

const MAX_HEX_BYTES = 1024;
const mapStore = {};
const mapKeys = [];
let eventSeq = 0;

function bytesToHex(arr, maxLen) {
  try {
    if (arr === null || arr === undefined) return null;
    const len = arr.length;
    const n = Math.min(len, maxLen || MAX_HEX_BYTES);
    let s = '';
    for (let i = 0; i < n; i++) {
      const b = (arr[i] & 0xff).toString(16);
      s += (b.length === 1 ? '0' : '') + b;
    }
    if (len > n) s += '...(+' + (len - n) + 'B)';
    return s;
  } catch (e) {
    return null;
  }
}

function bytesToUtf8(arr, maxLen) {
  try {
    if (!arr) return '';
    const n = Math.min(arr.length, maxLen || 256);
    let chars = [];
    let printable = 0;
    for (let i = 0; i < n; i++) {
      const b = arr[i] & 0xff;
      chars.push(String.fromCharCode(b));
      if ((b >= 32 && b < 127) || b === 10 || b === 13 || b === 9) printable++;
    }
    if (printable < n * 0.7) return ''; // 非文本二进制就不强行转字符串刷屏
    return String.fromCharCode.apply(null, chars.map(function (c) { return c.charCodeAt(0); }));
  } catch (e) {
    return '';
  }
}

function objIdentity(obj) {
  try {
    const System = Java.use('java.lang.System');
    return System.identityHashCode(obj);
  } catch (e) {
    return String(obj);
  }
}

function rememberCtx(obj, info) {
  const id = String(objIdentity(obj));
  if (!mapStore[id]) mapKeys.push(id);
  mapStore[id] = info;
  if (mapKeys.length > 512) {
    const old = mapKeys.shift();
    delete mapStore[old];
  }
}

function getCtx(obj) {
  return mapStore[String(objIdentity(obj))] || {};
}

function extractFromArgs(args) {
  const info = { keyHex: null, ivHex: null, paramClass: null };
  for (let i = 0; i < args.length; i++) {
    const a = args[i];
    if (a === null || a === undefined) continue;
    try {
      const cls = String(a.getClass().getName());
      info.paramClass = info.paramClass || cls;
      // SecretKeySpec / SecretKey 实现
      if (cls.indexOf('KeySpec') >= 0 || cls.indexOf('SecretKey') >= 0) {
        if (typeof a.getEncoded === 'function') info.keyHex = bytesToHex(a.getEncoded());
        if (info.algo == null && typeof a.getAlgorithm === 'function') {
          try { info.keyAlgo = String(a.getAlgorithm()); } catch (e) {}
        }
      } else if (cls.indexOf('IvParameterSpec') >= 0 || cls.indexOf('GCMParameterSpec') >= 0) {
        if (typeof a.getIV === 'function') info.ivHex = bytesToHex(a.getIV());
      } else if (typeof a.getEncoded === 'function' && !info.keyHex) {
        info.keyHex = bytesToHex(a.getEncoded());
      }
      // 有些 init 直接传 byte[] iv
      if (a.$className === '[B' || cls === 'byte[]') {
        if (!info.ivHex) info.ivHex = bytesToHex(a);
      }
    } catch (e) {}
  }
  return info;
}

function safeAlgo(thisObj) {
  try { return String(thisObj.getAlgorithm()); } catch (e) { return 'unknown'; }
}

Java.perform(function () {
  send({ type: 'info', msg: 'java_crypto_agent loaded, hooking Cipher/Mac/MessageDigest' });

  // 1) Cipher
  try {
    const Cipher = Java.use('javax.crypto.Cipher');
    Cipher.init.overloads.forEach(function (ov) {
      try {
        ov.implementation = function () {
          const args = Array.prototype.slice.call(arguments);
          try {
            const ext = extractFromArgs(args);
            rememberCtx(this, { algo: safeAlgo(this), keyHex: ext.keyHex, ivHex: ext.ivHex, mode: args.length ? args[0] : null });
            send({ type: 'cipher.init', algo: safeAlgo(this), mode: args[0], keyHex: ext.keyHex, ivHex: ext.ivHex });
          } catch (e) {}
          return ov.apply(this, args);
        };
      } catch (e) {}
    });

    Cipher.doFinal.overloads.forEach(function (ov) {
      try {
        ov.implementation = function () {
          const args = Array.prototype.slice.call(arguments);
          let ret = null;
          try {
            ret = ov.apply(this, args);
            const ctx = getCtx(this);
            // 参数里可能有 input byte[]，也有 offset/len；取第一个 byte[] 为输入
            let inArr = null;
            for (let i = 0; i < args.length; i++) {
              try { if (args[i] !== null && (args[i].$className === '[B' || args[i].getClass().getName() === 'byte[]')) { inArr = args[i]; break; } } catch (e) {}
            }
            eventSeq++;
            send({
              type: 'cipher.doFinal',
              seq: eventSeq,
              algo: ctx.algo || safeAlgo(this),
              mode: ctx.mode,
              keyHex: ctx.keyHex,
              ivHex: ctx.ivHex,
              inHex: bytesToHex(inArr),
              inText: bytesToUtf8(inArr),
              outHex: bytesToHex(ret),
              outText: bytesToUtf8(ret),
            });
            return ret;
          } catch (err) {
            throw err;
          }
        };
      } catch (e) {}
    });
  } catch (e) {
    send({ type: 'info', msg: 'Cipher hook failed: ' + e });
  }

  // 2) Mac（HMAC 签名最常见）
  try {
    const Mac = Java.use('javax.crypto.Mac');
    Mac.init.overloads.forEach(function (ov) {
      try {
        ov.implementation = function () {
          const args = Array.prototype.slice.call(arguments);
          try {
            let keyHex = null;
            for (let i = 0; i < args.length; i++) {
              try { if (args[i] && typeof args[i].getEncoded === 'function') { keyHex = bytesToHex(args[i].getEncoded()); break; } } catch (e) {}
            }
            rememberCtx(this, { algo: safeAlgo(this), macKeyHex: keyHex });
            send({ type: 'mac.init', algo: safeAlgo(this), keyHex: keyHex });
          } catch (e) {}
          return ov.apply(this, args);
        };
      } catch (e) {}
    });
    Mac.doFinal.overloads.forEach(function (ov) {
      try {
        ov.implementation = function () {
          const args = Array.prototype.slice.call(arguments);
          const ret = ov.apply(this, args);
          try {
            const ctx = getCtx(this);
            let inArr = null;
            for (let i = 0; i < args.length; i++) {
              try { if (args[i] && args[i].$className === '[B') { inArr = args[i]; break; } } catch (e) {}
            }
            eventSeq++;
            send({
              type: 'mac.doFinal', seq: eventSeq, algo: ctx.algo || safeAlgo(this), keyHex: ctx.macKeyHex,
              inHex: bytesToHex(inArr), inText: bytesToUtf8(inArr),
              outHex: bytesToHex(ret), outText: bytesToUtf8(ret),
            });
          } catch (e) {}
          return ret;
        };
      } catch (e) {}
    });
  } catch (e) {
    send({ type: 'info', msg: 'Mac hook failed: ' + e });
  }

  // 3) MessageDigest（MD5/SHA 加盐哈希；只记录输出 <= 64B 的 digest，避免大文件哈希刷屏）
  try {
    const MD = Java.use('java.security.MessageDigest');
    MD.digest.overloads.forEach(function (ov) {
      try {
        ov.implementation = function () {
          const args = Array.prototype.slice.call(arguments);
          const ret = ov.apply(this, args);
          try {
            if (ret && ret.length <= 64) {
              let inArr = null;
              for (let i = 0; i < args.length; i++) {
                try { if (args[i] && args[i].$className === '[B') { inArr = args[i]; break; } } catch (e) {}
              }
              const algo = safeAlgo(this);
              // 只打与常见签名长度一致或包含文本输入的摘要，减少图片/资源哈希噪音
              if (inArr !== null && inArr.length <= 4096) {
                eventSeq++;
                send({
                  type: 'digest', seq: eventSeq, algo: algo,
                  inHex: bytesToHex(inArr), inText: bytesToUtf8(inArr),
                  outHex: bytesToHex(ret),
                });
              }
            }
          } catch (e) {}
          return ret;
        };
      } catch (e) {}
    });
  } catch (e) {
    send({ type: 'info', msg: 'MessageDigest hook failed: ' + e });
  }
});
