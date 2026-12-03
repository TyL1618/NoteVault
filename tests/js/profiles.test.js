// 與桌面版 tests/test_profiles.py 同概念：帳號名稱空間隔離、預設沿用舊名稱、註冊表容錯
const test = require('node:test');
const assert = require('node:assert/strict');
const P = require('../../docs/nvprofiles.js');

const mem = () => { const m = new Map(); return { getItem: k => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), _m: m }; };

test('slugify：檔名 / 名稱安全，與 Python 版一致', () => {
  assert.equal(P.slugify('Me@Example.com'), 'me@example.com');
  assert.equal(P.slugify('a/b\\c:d*e?.com'), 'a_b_c_d_e_.com');
  assert.equal(P.slugify('..'), 'account'); assert.equal(P.slugify(''), 'account'); assert.equal(P.slugify('  . '), 'account');
  for (const evil of ['../../etc/passwd', '..\\..\\x', 'a/../b']) { const s = P.slugify(evil); assert.ok(!s.includes('/') && !s.includes('\\') && !s.startsWith('.')); }
});

test('預設帳號沿用舊版儲存名稱（升級後原有資料不用搬）', () => {
  assert.deepEqual(P.names(''), { vaultDb: 'notevault', lockDb: 'notevault-lock', lockKey: 'notevault.lock', syncKey: 'notevault.sync', authKey: 'notevault.auth' });
});

test('不同帳號的所有儲存名稱彼此不同（資料不會混在一起）', () => {
  const a = Object.values(P.names('')), b = Object.values(P.names('me@x.com')), c = Object.values(P.names('other@x.com'));
  assert.equal(new Set([...a, ...b, ...c]).size, a.length * 3);
});

test('新的註冊表只有預設；新增 / 切換 / 重開後還記得', () => {
  const s = mem(); let r = P.createRegistry(s);
  assert.equal(r.active(), ''); assert.deepEqual(r.list().map(p => p.label), ['本機（未登入雲端）']);
  const id = r.idFor('Other@Example.com'); assert.equal(id, 'other@example.com');
  r.add(id, 'Other@Example.com'); r.setActive(id);
  r = P.createRegistry(s);
  assert.equal(r.active(), id); assert.deepEqual(r.list().map(p => p.id), ['', id]); assert.equal(r.list()[1].label, 'Other@Example.com');
});

test('同一個電子郵件沿用同一個帳號（含預設那份），不分大小寫與空白', () => {
  const r = P.createRegistry(mem());
  r.setEmail('', 'home@example.com');
  assert.equal(r.idFor('  HOME@example.com '), '');
  r.add('x@y.com', 'x@y.com');
  assert.equal(r.idFor('X@Y.com'), 'x@y.com');
});

test('不同信箱消毒後撞名會加 ~2', () => {
  const r = P.createRegistry(mem());
  r.add('a_b@x.com', 'a/b@x.com');
  assert.equal(r.idFor('a?b@x.com'), 'a_b@x.com~2');
});

test('移除帳號：預設不能移除；移除目前的會退回預設', () => {
  const r = P.createRegistry(mem());
  r.add('o@x.com', 'o@x.com'); r.setActive('o@x.com');
  assert.throws(() => r.remove(''));
  r.remove('o@x.com');
  assert.equal(r.active(), ''); assert.deepEqual(r.list().map(p => p.id), ['']);
  assert.throws(() => r.setActive('o@x.com'));
});

test('註冊表壞掉或被竄改：退回預設、丟掉不安全的 id', () => {
  const s = mem(); s.setItem('notevault.profiles', '{壞掉');
  assert.equal(P.createRegistry(s).active(), '');
  s.setItem('notevault.profiles', JSON.stringify({ active: '../evil', ids: ['../evil', 'ok@x.com'], emails: { '../evil': 'x', 'ok@x.com': 'ok@x.com' } }));
  const r = P.createRegistry(s);
  assert.equal(r.active(), ''); assert.deepEqual(r.list().map(p => p.id), ['', 'ok@x.com']);
});
