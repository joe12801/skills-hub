'use strict';
// Persistent worker wrapping Jose VM ($encode -> __NS_sig4).
// Usage: node jose_worker.cjs /absolute/path/to/jose_sig.cjs
// Protocol: one JSON string per stdin line -> one JSON object line on stdout.
const readline = require('readline');

const cjsPath = process.argv[2];
if (!cjsPath) {
  process.stderr.write('missing jose cjs path argument\n');
  process.exit(2);
}

let Jose;
try {
  Jose = require(cjsPath);
} catch (e) {
  process.stderr.write('failed to load jose module: ' + (e && e.stack ? e.stack : String(e)) + '\n');
  process.exit(3);
}

function reply(obj) {
  process.stdout.write(JSON.stringify(obj) + '\n');
}

const rl = readline.createInterface({ input: process.stdin, terminal: false });
rl.on('line', (line) => {
  if (!line) return;
  let s;
  try {
    s = JSON.parse(line);
  } catch (e) {
    reply({ err: 'bad json line: ' + String(e) });
    return;
  }
  try {
    Jose.call('$encode', [s, {
      suc: (r) => reply({ ok: r }),
      err: (e) => reply({ err: String(e) }),
    }]);
  } catch (e) {
    reply({ err: String((e && e.stack) || e) });
  }
});
rl.on('close', () => {
  process.exit(0);
});
