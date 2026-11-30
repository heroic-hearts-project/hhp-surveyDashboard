/* Login gate: decrypts data/bundle.enc.json in the browser. Nothing is sent anywhere. */
(function (root) {
  'use strict';
  var te = new TextEncoder(), td = new TextDecoder();
  var b64 = function (s) { return Uint8Array.from(atob(s), function (c) { return c.charCodeAt(0); }); };
  var hex = function (b) { return Array.from(new Uint8Array(b)).map(function (x) { return x.toString(16).padStart(2, '0'); }).join(''); };
  async function open(pkg, email, pass) {
    var C = root.crypto.subtle;
    var id = hex(await C.digest('SHA-256', te.encode('hhp-demo|' + email.trim().toLowerCase())));
    var u = pkg.users[id]; if (!u) throw new Error('denied');
    var base = await C.importKey('raw', te.encode(pass.trim().toLowerCase()), 'PBKDF2', false, ['deriveKey']);
    var kek = await C.deriveKey({ name: 'PBKDF2', salt: b64(u.salt), iterations: pkg.iter, hash: 'SHA-256' }, base, { name: 'AES-GCM', length: 256 }, false, ['decrypt']);
    var raw = await C.decrypt({ name: 'AES-GCM', iv: b64(u.iv) }, kek, b64(u.key));
    var dk = await C.importKey('raw', raw, 'AES-GCM', false, ['decrypt']);
    return JSON.parse(td.decode(await C.decrypt({ name: 'AES-GCM', iv: b64(pkg.iv) }, dk, b64(pkg.ct))));
  }
  if (typeof module !== 'undefined' && module.exports) { module.exports = { open: open }; return; }
  var $ = function (i) { return root.document.getElementById(i); }, pkg = null;
  $('login').addEventListener('submit', async function (e) {
    e.preventDefault(); var msg = $('msg'), btn = $('go'); msg.textContent = ''; btn.disabled = true; btn.textContent = 'Checking…';
    try {
      if (!pkg) pkg = await (await fetch('data/bundle.enc.json')).json();
      var data = await open(pkg, $('email').value, $('pass').value);
      $('pass').value = ''; $('gate').hidden = true; $('app').hidden = false; root.HHP.init(data);
    } catch (err) { msg.textContent = 'That email and passphrase were not recognized.'; }
    btn.disabled = false; btn.textContent = 'Sign in';
  });
  $('out').addEventListener('click', function () { root.location.reload(); });
})(typeof window !== 'undefined' ? window : globalThis);
