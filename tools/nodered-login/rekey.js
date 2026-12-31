// stdin: {old, new, cred}. stdout: cred encrypted with the new key. Same format as Node-RED: aes-256-ctr, sha256(key), hex iv + base64.
const c = require('crypto'), k = s => c.createHash('sha256').update(s).digest();
const { old, new: next, cred } = JSON.parse(require('fs').readFileSync(0, 'utf8')), v = cred.$;
const open = (s, key) => { const x = c.createDecipheriv('aes-256-ctr', k(key), Buffer.from(s.slice(0, 32), 'hex')); return JSON.parse(x.update(s.slice(32), 'base64', 'utf8') + x.final('utf8')); };
const plain = open(v, old), iv = c.randomBytes(16), e = c.createCipheriv('aes-256-ctr', k(next), iv);
const out = iv.toString('hex') + e.update(JSON.stringify(plain), 'utf8', 'base64') + e.final('base64');
if (JSON.stringify(open(out, next)) !== JSON.stringify(plain)) process.exit(1);
process.stdout.write(JSON.stringify({ n: Object.keys(plain).length, cred: { $: out } }));
