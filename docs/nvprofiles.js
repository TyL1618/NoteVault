/* NoteVault PWA · 多帳號（profile）：每個雲端帳號各自有一份獨立的本機密碼庫，可切換來看不同帳號的筆記本。
 * 與桌面版 notevault/profiles.py 同概念：「預設」那份沿用舊的儲存名稱（升級後原有資料不用搬），之後新增的帳號各用自己的名稱空間。
 * 純邏輯（不碰 DOM / IndexedDB 本身，只算名稱與維護清單），Node 與瀏覽器共用。 */
(function (root) {
  'use strict';
  const KEY = 'notevault.profiles';
  const DEFAULT_ID = '';

  /** 電子郵件 → 安全的 id（同 Python slugify：小寫、只留 a-z0-9@._+-，其他換成底線；不以點開頭） */
  function slugify(email) {
    let s = String(email == null ? '' : email).trim().toLowerCase().replace(/[^a-z0-9@._+\-]/g, '_');
    s = s.replace(/^[. ]+|[. ]+$/g, '').slice(0, 80);
    return s || 'account';
  }

  /** 某個帳號用到的所有儲存名稱。預設帳號 = 舊版名稱（不變）。 */
  function names(id) {
    const sfx = id ? '.p.' + id : '';
    return {
      vaultDb: 'notevault' + sfx,            // IndexedDB：密碼庫與筆記本密文
      lockDb: 'notevault-lock' + sfx,        // IndexedDB：快速解鎖的裝置金鑰
      lockKey: 'notevault.lock' + sfx,       // localStorage：快速解鎖設定
      syncKey: 'notevault.sync' + sfx,       // localStorage：同步進度
      authKey: 'notevault.auth' + sfx,       // localStorage：Supabase 登入狀態
    };
  }

  /** storage = { getItem, setItem }（localStorage 或測試用的假物件） */
  function createRegistry(storage) {
    let st = { active: DEFAULT_ID, ids: [], emails: {} };
    try {
      const d = JSON.parse(storage.getItem(KEY) || 'null');
      if (d && typeof d === 'object') {
        const ids = Array.isArray(d.ids) ? d.ids.filter(i => typeof i === 'string' && i && i === slugify(i)) : [];
        const emails = {};
        if (d.emails && typeof d.emails === 'object') for (const [k, v] of Object.entries(d.emails)) if ((k === DEFAULT_ID || ids.includes(k)) && typeof v === 'string') emails[k] = v;
        st = { active: typeof d.active === 'string' && (d.active === DEFAULT_ID || ids.includes(d.active)) ? d.active : DEFAULT_ID, ids, emails };
      }
    } catch (e) { /* 壞掉就當作只有預設 */ }
    const save = () => { try { storage.setItem(KEY, JSON.stringify(st)); } catch (e) { /* 無痕模式等：只在這次有效 */ } };
    const all = () => [DEFAULT_ID].concat(st.ids);
    const api = {
      DEFAULT_ID,
      active: () => st.active,
      names,
      emailOf: id => st.emails[id] || '',
      list: () => all().map(id => {
        const email = st.emails[id] || '';
        return { id, email, label: email || (id === DEFAULT_ID ? '本機（未登入雲端）' : id), active: id === st.active };
      }),
      findByEmail(email) {
        const e = String(email || '').trim().toLowerCase();
        return e ? (all().find(id => (st.emails[id] || '').trim().toLowerCase() === e) ?? null) : null;
      },
      /** 這個電子郵件該用哪個帳號 id：已經有就沿用，沒有就新的（撞名時加 ~2、~3…） */
      idFor(email) {
        const found = api.findByEmail(email); if (found !== null) return found;
        let id = slugify(email), n = 2;
        while (st.ids.includes(id)) id = slugify(email) + '~' + (n++);
        return id;
      },
      setEmail(id, email) { if (id !== DEFAULT_ID && !st.ids.includes(id)) return; st.emails[id] = String(email || ''); save(); },
      add(id, email) { if (id !== DEFAULT_ID && !st.ids.includes(id)) st.ids.push(id); if (email) st.emails[id] = email; save(); return id; },
      setActive(id) { if (id !== DEFAULT_ID && !st.ids.includes(id)) throw new Error('沒有這個帳號'); st.active = id; save(); },
      remove(id) {
        if (id === DEFAULT_ID || !st.ids.includes(id)) throw new Error('不能移除這個帳號');
        st.ids = st.ids.filter(i => i !== id); delete st.emails[id]; if (st.active === id) st.active = DEFAULT_ID; save();
      },
    };
    return api;
  }

  const api = { slugify, names, createRegistry, DEFAULT_ID };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.NVProfiles = api;
})(typeof window !== 'undefined' ? window : globalThis);
