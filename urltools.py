"""網址處理：補 scheme、依「主網域」排序用的 key、批次貼上解析（純標準函式庫）。"""
from __future__ import annotations

import ipaddress
import re
from urllib.parse import urlsplit

_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*://")
# co.uk / com.tw / org.tw / edu.tw / gov.tw ... 這類「二級公共尾碼」的第二層
_SECOND_LEVEL = {"co", "com", "org", "net", "gov", "edu", "ac", "or", "ne", "go", "idv", "gob", "mil"}


def full_url(text: str) -> str:
    """沒有 scheme 就補 https://（只用在開啟 / 抓預覽 / 排序，儲存時保留使用者輸入的原樣）。"""
    t = text.strip()
    if not t:
        return ""
    return t if _SCHEME_RE.match(t) else "https://" + t


def is_http(text: str) -> bool:
    return urlsplit(full_url(text)).scheme.lower() in ("http", "https")


def host_of(text: str) -> str:
    try:
        return (urlsplit(full_url(text)).hostname or "").lower()
    except ValueError:
        return ""


def split_domain(host: str) -> tuple[str, str, str]:
    """回傳 (主網域名稱, 尾碼, 子網域)。例：mail.google.com.tw -> ("google", "com.tw", "mail")。
    IP 位址：主網域名稱 = 整個 IP、尾碼 = ""。"""
    host = host.strip(".").lower()
    try:
        ipaddress.ip_address(host)
        return host, "", ""
    except ValueError:
        pass
    labels = [x for x in host.split(".") if x]
    if len(labels) <= 1:
        return host, "", ""
    suffix_len = 1
    if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in _SECOND_LEVEL:
        suffix_len = 2
    main = labels[-(suffix_len + 1)]
    suffix = ".".join(labels[-suffix_len:])
    sub = ".".join(labels[:-(suffix_len + 1)])
    return main, suffix, sub


def sort_key(text: str) -> tuple:
    """主網域名稱 -> 尾碼 -> 子網域（www 視為沒有）-> 路徑與參數。不分大小寫。"""
    full = full_url(text)
    try:
        parts = urlsplit(full)
        host = (parts.hostname or "").lower()
        rest = (parts.path or "") + ("?" + parts.query if parts.query else "")
    except ValueError:
        host, rest = full.lower(), ""
    main, suffix, sub = split_domain(host)
    if sub == "www":
        sub = ""
    elif sub.startswith("www."):
        sub = sub[4:]
    return (main, suffix, sub, rest.rstrip("/").lower(), full.lower())


def parse_bulk(text: str) -> list[tuple[str, str]]:
    """批次貼上：一行一個網址，網址後面的文字當備註。回傳 [(url, memo)]。"""
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        # 允許「備註 網址」或「網址 備註」：找第一個像網址的 token
        tokens = line.split()
        idx = next((i for i, t in enumerate(tokens) if _looks_like_url(t)), None)
        if idx is None:
            continue
        url = tokens[idx].strip("<>(),;\"'")
        memo = " ".join(tokens[:idx] + tokens[idx + 1:]).strip(" -|:：")
        out.append((url, memo))
    return out


def _looks_like_url(tok: str) -> bool:
    tok = tok.strip("<>(),;\"'")
    if _SCHEME_RE.match(tok):
        return True
    return bool(re.match(r"^(www\.)?[A-Za-z0-9\-]+(\.[A-Za-z0-9\-]+)+(:\d+)?(/\S*)?$", tok))
