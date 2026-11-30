/* NoteVault · 網址處理（對應桌面版 urltools.py）：補 scheme、依「主網域」排序、批次貼上解析 */
(function (root) {
  'use strict';
  const SCHEME_RE = /^[A-Za-z][A-Za-z0-9+.\-]*:\/\//;
  const SECOND_LEVEL = new Set(['co', 'com', 'org', 'net', 'gov', 'edu', 'ac', 'or', 'ne', 'go', 'idv', 'gob', 'mil']);

  const fullUrl = text => { const t = String(text || '').trim(); return !t ? '' : (SCHEME_RE.test(t) ? t : 'https://' + t); };
  function parse(text) { try { return new URL(fullUrl(text)); } catch (e) { return null; } }
  const hostOf = text => { const u = parse(text); return u ? u.hostname.toLowerCase().replace(/^\[|\]$/g, '') : ''; };
  const isHttp = text => { const u = parse(text); return !!u && (u.protocol === 'http:' || u.protocol === 'https:'); };
  const isIp = h => /^\d{1,3}(\.\d{1,3}){3}$/.test(h) || h.includes(':');

  /** [主網域名稱, 尾碼, 子網域]；例：mail.google.com.tw → ['google','com.tw','mail'] */
  function splitDomain(host) {
    host = String(host).replace(/^\.+|\.+$/g, '').toLowerCase();
    if (isIp(host)) return [host, '', ''];
    const labels = host.split('.').filter(Boolean);
    if (labels.length <= 1) return [host, '', ''];
    let n = 1;
    if (labels.length >= 3 && labels[labels.length - 1].length === 2 && SECOND_LEVEL.has(labels[labels.length - 2])) n = 2;
    return [labels[labels.length - n - 1], labels.slice(-n).join('.'), labels.slice(0, -(n + 1)).join('.')];
  }

  /** 排序用的 key（字串陣列）：主網域 → 尾碼 → 子網域（www 視為沒有）→ 路徑與參數 → 全文 */
  function sortKey(text) {
    const full = fullUrl(text), u = parse(text);
    let host, rest;
    if (u) { host = u.hostname.toLowerCase().replace(/^\[|\]$/g, ''); rest = (u.pathname === '/' ? '' : u.pathname) + (u.search || ''); }
    else { host = full.toLowerCase(); rest = ''; }
    let [main, suffix, sub] = splitDomain(host);
    if (sub === 'www') sub = ''; else if (sub.startsWith('www.')) sub = sub.slice(4);
    return [main, suffix, sub, rest.replace(/\/+$/, '').toLowerCase(), full.toLowerCase()];
  }
  function compareKeys(a, b) {
    for (let i = 0; i < a.length; i++) { if (a[i] < b[i]) return -1; if (a[i] > b[i]) return 1; }
    return 0;
  }
  const compareUrls = (x, y) => compareKeys(sortKey(x), sortKey(y));

  const looksLikeUrl = tok => {
    tok = tok.replace(/^[<>(),;"']+|[<>(),;"']+$/g, '');
    return SCHEME_RE.test(tok) || /^(www\.)?[A-Za-z0-9\-]+(\.[A-Za-z0-9\-]+)+(:\d+)?(\/\S*)?$/.test(tok);
  };
  /** 批次貼上：一行一個網址，網址前後的文字當備註。回傳 [[url, memo]] */
  function parseBulk(text) {
    const out = [];
    for (let line of String(text).split(/\r?\n/)) {
      line = line.trim(); if (!line) continue;
      const tokens = line.split(/\s+/);
      const idx = tokens.findIndex(looksLikeUrl);
      if (idx < 0) continue;
      const url = tokens[idx].replace(/^[<>(),;"']+|[<>(),;"']+$/g, '');
      const memo = [...tokens.slice(0, idx), ...tokens.slice(idx + 1)].join(' ').trim().replace(/^[\s\-|:：]+|[\s\-|:：]+$/g, '');
      out.push([url, memo]);
    }
    return out;
  }

  const api = { fullUrl, hostOf, isHttp, splitDomain, sortKey, compareUrls, parseBulk };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.NVUrl = api;
})(typeof window !== 'undefined' ? window : globalThis);
