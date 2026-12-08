/* NoteVault · 無狀態合併（和桌面版 cloudmerge.py 逐行對應，行為必須完全一致；
 * tests/fixtures/merge_cases.json 由 Python 產生，兩邊的測試都要通過）。
 * 規則說明見 cloudmerge.py 開頭。 */
(function (root) {
  'use strict';
  const DAY_MS = 86400000, TOMB_KEEP_MS = 180 * DAY_MS;
  const IGNORED = ['u', 'p', 'meta'];
  const NOTES_MARK = '\n\n──── 衝突備份（另一台的筆記版本）────\n';
  const CONFLICT_TAG = '【衝突備份】';

  class VaultMismatch extends Error { constructor(m) { super(m || '兩邊是不同的密碼庫'); this.name = 'VaultMismatch'; } }

  const isObj = x => x !== null && typeof x === 'object' && !Array.isArray(x);
  function stable(x) {
    if (Array.isArray(x)) return '[' + x.map(stable).join(',') + ']';
    if (isObj(x)) return '{' + Object.keys(x).filter(k => x[k] !== undefined).sort().map(k => JSON.stringify(k) + ':' + stable(x[k])).join(',') + '}';
    return JSON.stringify(x);
  }
  const clone = x => (x === undefined ? undefined : JSON.parse(JSON.stringify(x)));
  const content = e => { const o = {}; for (const k of Object.keys(e)) if (!IGNORED.includes(k)) o[k] = e[k]; return stable(o); };
  const U = (x, key) => Number((x && x[key || 'u']) || 0);
  const by = (arr, key) => { const m = new Map(); for (const x of arr || []) if (x && x[key] !== undefined) m.set(x[key], x); return m; };
  const cmp = (a, b) => (a < b ? -1 : a > b ? 1 : 0);

  function newer(a, b, key) {
    const ua = U(a, key), ub = U(b, key);
    if (ua !== ub) return ua > ub ? [a, b] : [b, a];
    return stable(a) >= stable(b) ? [a, b] : [b, a];
  }

  /* ───────── 蓋時間戳（本機修改時；就地修改 cur） ───────── */
  function stampNotebook(prev, cur, now) {
    prev = prev || {};
    const pe = by(prev.entries, 'id');
    const tombs = new Map((prev.tomb || []).filter(t => t && t.id !== undefined).map(t => [t.id, Object.assign({}, t)]));
    const curIds = new Set();
    for (const e of cur.entries || []) {
      curIds.add(e.id);
      const old = pe.get(e.id);
      if (!old) {
        if (!U(e)) { e.u = now; e.p = 0; }
        tombs.delete(e.id);
      } else if (content(e) === content(old)) {
        e.u = U(old); e.p = U(old, 'p');
      } else {
        e.p = U(old); e.u = Math.max(now, U(old) + 1);
      }
    }
    for (const [id, old] of pe) if (!curIds.has(id)) tombs.set(id, { id, u: Math.max(now, U(old) + 1), p: U(old) });
    cur.tomb = [...tombs.values()].sort((x, y) => cmp(x.id, y.id));

    const notes = cur.notes || '';
    if (notes !== (prev.notes || '')) { cur.notes_p = U(prev, 'notes_u'); cur.notes_u = Math.max(now, U(prev, 'notes_u') + 1); }
    else { cur.notes_u = U(prev, 'notes_u'); cur.notes_p = U(prev, 'notes_p'); }
    const sort = cur.sort || 'asc';
    const hasPrev = Object.keys(prev).length > 0;
    cur.sort_u = (sort !== (prev.sort || 'asc') && hasPrev) ? now : U(prev, 'sort_u');
    return cur;
  }

  /* ───────── 合併：筆記本內容 ───────── */
  function mergeNotebook(a, b, now) {
    const out = { version: Math.max(Number(a.version || 1), Number(b.version || 1)) };
    const la = by(a.entries, 'id'), lb = by(b.entries, 'id'), ta = by(a.tomb, 'id'), tb = by(b.tomb, 'id');
    const ids = [...new Set([...la.keys(), ...lb.keys(), ...ta.keys(), ...tb.keys()])].sort(cmp);
    const entries = [], tombs = [], allIds = new Set(ids);
    for (const id of ids) {
      const lives = [la.get(id), lb.get(id)].filter(Boolean);
      const dead = [ta.get(id), tb.get(id)].filter(Boolean);
      let tomb = null;
      if (dead.length) tomb = dead.reduce((m, t) => (U(t) > U(m) || (U(t) === U(m) && stable(t) > stable(m)) ? t : m));
      if (lives.length) {
        const [nw, old] = lives.length === 2 ? newer(lives[0], lives[1]) : [lives[0], null];
        if (tomb && U(nw) <= U(tomb, 'p')) { tombs.push(clone(tomb)); continue; }
        entries.push(clone(nw));
        const dupId = old ? `${old.id}~c${U(old)}` : null;
        if (old && content(old) !== content(nw) && U(nw, 'p') < U(old) && old.kind !== 'item' && old.kind !== 'event' && !allIds.has(dupId)) {   // 清單項目 / 行程不生衝突副本（那是給網址的）
          const dup = clone(old);
          dup.id = dupId;
          dup.memo = CONFLICT_TAG + (old.memo || '');
          dup.p = 0;
          entries.push(dup);
        }
      } else if (tomb) tombs.push(clone(tomb));
    }
    out.entries = entries.sort((x, y) => (Number(x.added || 0) - Number(y.added || 0)) || cmp(x.id, y.id));
    out.tomb = tombs.sort((x, y) => cmp(x.id, y.id)).filter(t => U(t) >= now - TOMB_KEEP_MS);

    const na = a.notes || '', nb = b.notes || '';
    if (na === nb) {
      out.notes = na;
      out.notes_u = Math.max(U(a, 'notes_u'), U(b, 'notes_u'));
      out.notes_p = U(newer(a, b, 'notes_u')[0], 'notes_p');
    } else {
      const [nw, old] = U(a, 'notes_u') !== U(b, 'notes_u') ? newer(a, b, 'notes_u') : (na >= nb ? [a, b] : [b, a]);
      out.notes_u = U(nw, 'notes_u');
      if ((old.notes || '') && U(nw, 'notes_p') < U(old, 'notes_u') && !(nw.notes || '').includes(old.notes || '')) {
        out.notes = (nw.notes || '') + NOTES_MARK + old.notes;
        out.notes_p = Math.max(U(nw, 'notes_p'), U(old, 'notes_u'));
      } else { out.notes = nw.notes || ''; out.notes_p = U(nw, 'notes_p'); }
    }

    const sa = a.sort || 'asc', sb = b.sort || 'asc';
    if (sa === sb) { out.sort = sa; out.sort_u = Math.max(U(a, 'sort_u'), U(b, 'sort_u')); }
    else {
      const w = U(a, 'sort_u') !== U(b, 'sort_u') ? (U(a, 'sort_u') > U(b, 'sort_u') ? a : b) : (sa >= sb ? a : b);
      out.sort = w.sort || 'asc'; out.sort_u = U(w, 'sort_u');
    }
    return out;
  }

  /* ───────── 合併：索引（vault.json） ───────── */
  function mergeIndex(a, b) {
    if (a.vault_id && b.vault_id && a.vault_id !== b.vault_id) throw new VaultMismatch();
    const out = {};
    for (const [k, v] of Object.entries(Object.assign({}, b, a))) if (k !== 'notebooks' && k !== 'deleted_nbs') out[k] = clone(v);
    out.vault_id = a.vault_id || b.vault_id;
    if (!out.vault_id) delete out.vault_id;
    out.version = Math.max(Number(a.version || 1), Number(b.version || 1));
    const cs = [a.created, b.created].filter(x => x !== undefined && x !== null);
    if (cs.length) out.created = Math.min(...cs);
    for (const [name, group] of [['pw_u', ['pw_kdf', 'pw_wrap']], ['rec_u', ['rec_kdf', 'rec_wrap']]]) {
      const ga = {}, gb = {};
      for (const k of group) { if (k in a) ga[k] = a[k]; if (k in b) gb[k] = b[k]; }
      const ua = U(a, name), ub = U(b, name);
      let w, uw;
      if (ua !== ub) [w, uw] = ua > ub ? [ga, ua] : [gb, ub];
      else [w, uw] = stable(ga) >= stable(gb) ? [ga, ua] : [gb, ub];
      for (const k of group) if (k in w) out[k] = clone(w[k]);
      out[name] = uw;
    }
    const dead = Object.assign({}, a.deleted_nbs || {});
    for (const [k, v] of Object.entries(b.deleted_nbs || {})) dead[k] = Math.max(Number(v), Number(dead[k] || 0));
    out.deleted_nbs = {};
    for (const k of Object.keys(dead).sort()) out.deleted_nbs[k] = dead[k];
    const na = by(a.notebooks, 'id'), nb = by(b.notebooks, 'id'), merged = new Map();
    for (const id of new Set([...na.keys(), ...nb.keys()])) {
      if (id in dead) continue;
      const x = na.get(id), y = nb.get(id);
      if (!x || !y) { merged.set(id, clone(x || y)); continue; }
      const w = clone(newer(x, y, 'nu')[0]);
      const cr = Math.min(Number(x.created || 0), Number(y.created || 0));
      w.created = cr || w.created;
      w.updated = Math.max(Number(x.updated || 0), Number(y.updated || 0));
      merged.set(id, w);
    }
    const oa = U(a, 'order_u'), ob = U(b, 'order_u');
    let first;
    if (oa !== ob) first = oa > ob ? a : b;
    else {
      const ia = (a.notebooks || []).map(n => n.id), ib = (b.notebooks || []).map(n => n.id);
      first = pyListGe(ia, ib) ? a : b;
    }
    const seq = (first.notebooks || []).map(n => n.id).filter(i => merged.has(i));
    const rest = [...merged.keys()].filter(i => !seq.includes(i)).sort((i, j) => (Number(merged.get(i).created || 0) - Number(merged.get(j).created || 0)) || cmp(i, j));
    out.notebooks = [...seq, ...rest].map(i => merged.get(i));
    out.order_u = Math.max(oa, ob);
    return out;
  }
  /** Python 的 list >= list（逐元素比較字串，前綴較短者較小） */
  function pyListGe(x, y) {
    const n = Math.min(x.length, y.length);
    for (let i = 0; i < n; i++) if (x[i] !== y[i]) return x[i] > y[i];
    return x.length >= y.length;
  }

  const api = { stable, stampNotebook, mergeNotebook, mergeIndex, VaultMismatch, NOTES_MARK, CONFLICT_TAG, TOMB_KEEP_MS };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.NVMerge = api;
})(typeof window !== 'undefined' ? window : globalThis);
