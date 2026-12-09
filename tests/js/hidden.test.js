// v0.4.1：隱藏筆記本 + 行程表系統筆記本（和桌面版 vault.py 行為一致，tests/test_vault.py 有對應的測試）
const test = require('node:test');
const assert = require('node:assert/strict');
const C = require('../../docs/nvcrypto.js');
const { Vault, MemoryStore, SCHEDULE_ID } = require('../../docs/nvvault.js');

C.KDF.n = 1024;
const PW = 'test-password-123';
async function fresh() { const v = await Vault.open(new MemoryStore()); await v.create(PW); return v; }
const names = (v, o) => v.notebooks(o).map(n => n.name);

test('隱藏（可多本）：預設連名稱都不回傳；取消隱藏回來；旗標有存檔', async () => {
  const v = await fresh();
  const [a, b, c] = [await v.addNotebook('A'), await v.addNotebook('B'), await v.addNotebook('C')];
  await v.setNotebooksHidden([a.id, c.id], true);
  assert.deepEqual(names(v), ['B']);
  assert.deepEqual(names(v, { includeHidden: true }), ['A', 'B', 'C']);
  const again = await Vault.open(v.store);
  assert.deepEqual(names(again), ['B']);
  await v.setNotebooksHidden([a.id], false);
  assert.deepEqual(names(v), ['A', 'B']);
  assert.ok(!('hidden' in v.notebooks({ includeHidden: true })[0]));
});

test('隱藏會更新 nu（和改名一樣會同步）；沒變就不動', async () => {
  const v = await fresh(), a = await v.addNotebook('A');
  await new Promise(r => setTimeout(r, 3));
  await v.setNotebooksHidden([a.id], true);
  const nu = v.notebooks({ includeHidden: true })[0].nu;
  assert.ok(nu > a.nu);
  await v.setNotebooksHidden([a.id], true);
  assert.equal(v.notebooks({ includeHidden: true })[0].nu, nu);
});

test('暫時顯示（showHidden）只在記憶體，鎖定就恢復隱藏', async () => {
  const v = await fresh(), a = await v.addNotebook('A');
  await v.setNotebooksHidden([a.id], true);
  v.showHidden = true;
  assert.deepEqual(names(v), ['A']);
  assert.equal((await Vault.open(v.store)).showHidden, false);
  v.lock();
  assert.equal(v.showHidden, false);
  assert.deepEqual(names(v), []);
});

test('重新排序：沒列出的（被隱藏的）留在原位', async () => {
  const v = await fresh();
  const [a, b, c, d] = [await v.addNotebook('A'), await v.addNotebook('B'), await v.addNotebook('C'), await v.addNotebook('D')];
  await v.setNotebooksHidden([b.id], true);
  await v.reorderNotebooks([d.id, c.id, a.id]);
  assert.deepEqual(names(v, { includeHidden: true }), ['D', 'B', 'C', 'A']);
});

test('行程表系統筆記本：不在清單、延遲建立、不能被隱藏、可存取、會列入同步的密文清單', async () => {
  const v = await fresh();
  await v.addNotebook('A');
  assert.equal(await v.scheduleNotebook(false), null);
  const nb = await v.scheduleNotebook(true);
  assert.equal(nb.id, SCHEDULE_ID);
  assert.equal((await v.scheduleNotebook(true)).id, SCHEDULE_ID);
  assert.deepEqual(names(v), ['A']);
  await v.setNotebooksHidden([SCHEDULE_ID], true);
  assert.ok(!(await v.scheduleNotebook(false)).hidden);
  const d = await v.loadNotebook(SCHEDULE_ID);
  d.entries.push({ id: 'e1', kind: 'event', text: 'x', date: '2026-12-10', url: '' });
  await v.saveNotebook(SCHEDULE_ID, d);
  assert.equal((await v.loadNotebook(SCHEDULE_ID)).entries[0].id, 'e1');
  assert.ok(v.blobIds().includes(SCHEDULE_ID));
});
