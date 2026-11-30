// JS 合併必須和 Python cloudmerge.py 對同一批測試資料算出一模一樣的結果
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const M = require('../../docs/nvmerge.js');

const CASES = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'fixtures', 'merge_cases.json'), 'utf8'));
const clone = x => JSON.parse(JSON.stringify(x));
const strip = i => { const o = clone(i); delete o.settings; return o; };

for (const c of CASES) {
  test(`${c.kind}: ${c.name}`, () => {
    if (c.kind === 'notebook') {
      const got = M.mergeNotebook(clone(c.a), clone(c.b), c.now);
      assert.deepEqual(got, c.expect);
      assert.deepEqual(M.mergeNotebook(clone(c.b), clone(c.a), c.now), got);      // 可交換
      assert.deepEqual(M.mergeNotebook(got, clone(c.a), c.now), got);             // 重複套用不變
      assert.deepEqual(M.mergeNotebook(got, clone(c.b), c.now), got);
    } else if (c.kind === 'stamp') {
      const cur = clone(c.cur);
      assert.deepEqual(M.stampNotebook(c.prev ? clone(c.prev) : null, cur, c.now), c.expect);
    } else if (c.kind === 'index') {
      const got = M.mergeIndex(clone(c.a), clone(c.b));
      assert.deepEqual(got, c.expect);
      assert.deepEqual(strip(M.mergeIndex(clone(c.b), clone(c.a))), strip(got));
    } else if (c.kind === 'index-mismatch') {
      assert.throws(() => M.mergeIndex(clone(c.a), clone(c.b)), { name: 'VaultMismatch' });
    }
  });
}
