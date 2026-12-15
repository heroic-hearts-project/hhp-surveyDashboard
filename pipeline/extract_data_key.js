// ONE-TIME helper, run on a trusted computer: recovers the data key from the current bundle.enc.json using one user's login.
// usage: node extract_data_key.js <bundle.enc.json> <email> <passphrase>   -> prints the base64 key (store as GitHub secret HHP_DATA_KEY)
const { webcrypto: C } = require('crypto'); const fs = require('fs');
const [file, email, pw] = process.argv.slice(2); const enc = new TextEncoder(), un = s => Buffer.from(s, 'base64');
(async () => {
  const p = JSON.parse(fs.readFileSync(file, 'utf8'));
  const id = Buffer.from(await C.subtle.digest('SHA-256', enc.encode('hhp-demo|' + email.trim().toLowerCase()))).toString('hex');
  const u = p.users[id]; if (!u) { console.error('no such user'); process.exit(1); }
  const base = await C.subtle.importKey('raw', enc.encode(pw), 'PBKDF2', false, ['deriveKey']);
  const kek = await C.subtle.deriveKey({ name: 'PBKDF2', salt: un(u.salt), iterations: p.iter, hash: 'SHA-256' }, base, { name: 'AES-GCM', length: 256 }, false, ['decrypt']);
  console.log(Buffer.from(await C.subtle.decrypt({ name: 'AES-GCM', iv: un(u.iv) }, kek, un(u.key))).toString('base64'));
})().catch(() => { console.error('could not unlock'); process.exit(1); });
