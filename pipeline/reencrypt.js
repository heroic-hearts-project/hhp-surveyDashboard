// Re-encrypts the bundle with the EXISTING data key so every user's current passphrase keeps working.
// usage: HHP_DATA_KEY=<base64 32 bytes> node reencrypt.js <bundle.json> <current bundle.enc.json> <out bundle.enc.json>
// Adding or removing users is a separate, manual step (build_encrypted.js on a trusted computer).
const { webcrypto: C } = require('crypto'); const fs = require('fs');
const [bundle, current, out] = process.argv.slice(2);
const b64 = u => Buffer.from(u).toString('base64');
(async () => {
  const raw = Buffer.from(process.env.HHP_DATA_KEY || '', 'base64');
  if (raw.length !== 32) { console.error('STOP: HHP_DATA_KEY missing or not 32 bytes'); process.exit(1); }
  const cur = JSON.parse(fs.readFileSync(current, 'utf8'));
  if (!cur.users || !Object.keys(cur.users).length) { console.error('STOP: current file has no users'); process.exit(1); }
  const dk = await C.subtle.importKey('raw', raw, 'AES-GCM', false, ['encrypt']);
  const iv = C.getRandomValues(new Uint8Array(12));
  const ct = await C.subtle.encrypt({ name: 'AES-GCM', iv }, dk, fs.readFileSync(bundle));
  fs.writeFileSync(out, JSON.stringify({ v: cur.v, iter: cur.iter, iv: b64(iv), ct: b64(ct), users: cur.users }));
  console.log('re-encrypted for', Object.keys(cur.users).length, 'users');
})();
