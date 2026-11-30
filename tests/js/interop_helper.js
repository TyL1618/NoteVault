// 給 tests/test_cloudsync.py 用：用 PWA 的 JS 程式在「雲端資料檔」上建立 / 驗證，證明 Python 與 JS 能互相同步
//   node interop_helper.js create <cloud.json>   建立密碼庫 + 一筆網址 + 筆記，上傳，印出 {nbId, password}
//   node interop_helper.js verify <cloud.json>   以另一台新裝置同步並解鎖，印出 {memos:[...]}
const fs = require('node:fs');
const C = require('../../docs/nvcrypto.js');
const { Vault, MemoryStore } = require('../../docs/nvvault.js');
const { createSync } = require('../../docs/nvsync.js');

C.KDF.n = 1024;
const PW = 'test-password-123';
const [, , step, file] = process.argv;

function transport(rows, save) {
  return {
    async list() { return Object.entries(rows).map(([key, r]) => ({ key, rev: r.rev })); },
    async get(key) { return rows[key] ? { rev: rows[key].rev, payload: rows[key].payload } : null; },
    async insert(key, payload) { if (rows[key]) return { ok: false }; rows[key] = { rev: 1, payload }; save(); return { ok: true, rev: 1 }; },
    async update(key, payload, rev) { if (!rows[key] || rows[key].rev !== rev) return { ok: false }; rows[key] = { rev: rev + 1, payload }; save(); return { ok: true, rev: rev + 1 }; },
    async remove(key) { delete rows[key]; save(); },
  };
}
async function device(rows) {
  const vault = await Vault.open(new MemoryStore());
  let meta = null, last = '';
  const sync = createSync({ vault, transport: transport(rows, () => fs.writeFileSync(file, JSON.stringify(rows))),
    loadMeta: () => meta, saveMeta: m => { meta = m; }, onStatus: s => { last = s; } });
  return { vault, sync, status: () => last };
}

(async () => {
  if (step === 'create') {
    const rows = {};
    const d = await device(rows);
    await d.vault.create(PW);
    const nb = await d.vault.addNotebook('互通測試');
    const data = await d.vault.loadNotebook(nb.id);
    data.entries.push({ id: 'js1', url: 'js.example.com', memo: '來自 JS', user: '', pw: '', added: 1700000001 });
    data.notes = 'JS 的筆記';
    await d.vault.saveNotebook(nb.id, data);
    await d.sync.onSignedIn();
    if (d.status() !== 'saved') throw new Error('sync status ' + d.status());
    fs.writeFileSync(file, JSON.stringify(rows));
    console.log(JSON.stringify({ nbId: nb.id, password: PW }));
  } else if (step === 'verify') {
    const rows = JSON.parse(fs.readFileSync(file, 'utf8'));
    const d = await device(rows);
    await d.sync.onSignedIn();
    if (d.status() !== 'saved') throw new Error('sync status ' + d.status());
    await d.vault.unlock(PW);
    const nbId = d.vault.notebooks()[0].id;
    const data = await d.vault.loadNotebook(nbId);
    console.log(JSON.stringify({ memos: data.entries.map(e => e.memo) }));
  }
})().catch(e => { console.error(e); process.exit(1); });
