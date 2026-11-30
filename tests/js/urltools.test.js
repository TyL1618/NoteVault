// 和桌面版 tests/test_urltools.py 同一批案例
const test = require('node:test');
const assert = require('node:assert/strict');
const U = require('../../docs/nvurl.js');
const sorted = (urls, rev) => { const o = urls.slice().sort(U.compareUrls); return rev ? o.reverse() : o; };

test('依主網域排序（規格範例）', () => {
  const urls = ['www.haaabbbb.com', 'www.caaabbbb.com', 'www.aaaabbbd.com', 'www.aaaabbbb.com', 'www.aaaabbbc.com'];
  assert.deepEqual(sorted(urls), ['www.aaaabbbb.com', 'www.aaaabbbc.com', 'www.aaaabbbd.com', 'www.caaabbbb.com', 'www.haaabbbb.com']);
  assert.equal(sorted(urls, true)[0], 'www.haaabbbb.com');
});
test('排序忽略 scheme / www / 大小寫', () => {
  assert.deepEqual(sorted(['https://www.Beta.com/x', 'http://alpha.com', 'ALPHA.com/a', 'https://zeta.org']),
    ['http://alpha.com', 'ALPHA.com/a', 'https://www.Beta.com/x', 'https://zeta.org']);
});
test('子網域排在主網域底下', () => {
  const out = sorted(['mail.google.com', 'google.com', 'docs.google.com', 'apple.com', 'www.google.com']);
  assert.equal(out[0], 'apple.com');
  assert.deepEqual(new Set(out.slice(1, 3)), new Set(['google.com', 'www.google.com']));
  assert.deepEqual(out.slice(3), ['docs.google.com', 'mail.google.com']);
});
test('二級尾碼', () => {
  assert.deepEqual(U.splitDomain('shop.example.com.tw'), ['example', 'com.tw', 'shop']);
  assert.deepEqual(U.splitDomain('www.bbc.co.uk'), ['bbc', 'co.uk', 'www']);
  assert.deepEqual(U.splitDomain('example.org'), ['example', 'org', '']);
  assert.equal(U.splitDomain('192.168.1.1')[0], '192.168.1.1');
  assert.equal(U.splitDomain('localhost')[0], 'localhost');
});
test('full_url / is_http / host_of', () => {
  assert.equal(U.fullUrl(' example.com '), 'https://example.com');
  assert.equal(U.fullUrl('http://a.b'), 'http://a.b');
  assert.ok(U.isHttp('example.com') && U.isHttp('http://x.y'));
  assert.ok(!U.isHttp('file:///C:/x') && !U.isHttp('javascript://x'));
  assert.equal(U.hostOf('https://User@WWW.Example.com:8080/p'), 'www.example.com');
});
test('亂七八糟的輸入不會丟例外', () => {
  sorted(['', '   ', 'http://[bad', '://', '中文網址.tw', 'a b c']);
});
test('parseBulk', () => {
  const text = `
    https://github.com  程式碼倉庫
    公司後台 https://admin.example.com
    www.test.com
    這行沒有網址
    <https://wrapped.example.org>,
  `;
  assert.deepEqual(U.parseBulk(text), [
    ['https://github.com', '程式碼倉庫'], ['https://admin.example.com', '公司後台'], ['www.test.com', ''], ['https://wrapped.example.org', '']]);
});
