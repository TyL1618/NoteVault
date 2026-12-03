"""抓網站預覽資訊：標題、描述、網站名稱、縮圖（og:image）、小圖示（favicon）。不依賴 Qt。

只用標準函式庫（urllib + html.parser）。限制：只抓 http/https、逾時、大小上限，HTML 只讀前 512 KB。
抓不到的欄位就留空，呼叫端自己決定顯示什麼。
"""
from __future__ import annotations

import re
import urllib.error
import urllib.request
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from notevault.urltools import full_url, is_http

USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
MAX_HTML = 512 * 1024
MAX_IMAGE = 3 * 1024 * 1024
TIMEOUT = 8


class _HeadParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = ""
        self._in_title = False
        self.meta: dict[str, str] = {}
        self.icons: list[tuple[int, str]] = []   # (優先度, href)
        self.done = False

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "title" and not self.title:
            self._in_title = True
        elif tag == "meta":
            key = (a.get("property") or a.get("name") or "").lower()
            content = a.get("content", "").strip()
            if key and content and key not in self.meta:
                self.meta[key] = content
        elif tag == "link":
            rel = a.get("rel", "").lower().split()
            href = a.get("href", "").strip()
            if href and "icon" in rel:
                pri = 0 if "apple-touch-icon" in rel else 1
                self.icons.append((pri, href))
        elif tag == "body":
            self.done = True

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        elif tag == "head":
            self.done = True

    def handle_data(self, data):
        if self._in_title:
            self.title += data


def _open(url: str, timeout: int = TIMEOUT):
    req = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,image/*;q=0.8,*/*;q=0.5",
        "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
    })
    return urllib.request.urlopen(req, timeout=timeout)


def _decode(raw: bytes, content_type: str) -> str:
    m = re.search(r"charset=([\w\-]+)", content_type or "", re.I)
    enc = m.group(1) if m else None
    if not enc:
        m2 = re.search(rb"<meta[^>]+charset=[\"']?([\w\-]+)", raw[:4096], re.I)
        enc = m2.group(1).decode("ascii", "ignore") if m2 else "utf-8"
    for e in (enc, "utf-8", "big5", "cp1252"):
        try:
            return raw.decode(e)
        except (LookupError, UnicodeDecodeError):
            continue
    return raw.decode("utf-8", "replace")


def fetch_bytes(url: str, limit: int = MAX_IMAGE) -> bytes | None:
    if not is_http(url):
        return None
    try:
        with _open(url) as resp:
            data = resp.read(limit + 1)
        return data if 0 < len(data) <= limit else None
    except (OSError, ValueError):
        return None


def fetch_preview(url: str) -> dict:
    """回傳 dict：ok, error, final_url, status, title, description, site, image_url, icon_url。
    （圖片 bytes 另外用 fetch_bytes 抓，讓呼叫端控制快取。）"""
    result = {"ok": False, "error": "", "final_url": "", "status": 0, "title": "", "description": "",
              "site": "", "image_url": "", "icon_url": ""}
    target = full_url(url)
    if not is_http(target):
        result["error"] = "只支援 http / https 網址"
        return result
    try:
        with _open(target) as resp:
            result["status"] = getattr(resp, "status", 200)
            result["final_url"] = resp.geturl()
            ctype = resp.headers.get("Content-Type", "")
            raw = resp.read(MAX_HTML)
    except urllib.error.HTTPError as e:
        result["status"] = e.code
        result["error"] = f"網站回應 HTTP {e.code}"
        result["final_url"] = target
        _fill_icon_fallback(result)
        return result
    except (OSError, ValueError) as e:
        reason = getattr(e, "reason", e)
        result["error"] = f"無法連線：{reason}"
        result["final_url"] = target
        return result

    result["ok"] = True
    if "html" not in ctype.lower() and ctype:
        result["title"] = urlsplit(result["final_url"]).path.rsplit("/", 1)[-1] or urlsplit(result["final_url"]).netloc
        result["description"] = f"檔案類型：{ctype.split(';')[0]}"
        _fill_icon_fallback(result)
        return result

    parser = _HeadParser()
    try:
        parser.feed(_decode(raw, ctype))
    except Exception:  # 壞掉的 HTML 不要讓整個預覽失敗
        pass
    m = parser.meta
    base = result["final_url"]
    result["title"] = (m.get("og:title") or m.get("twitter:title") or parser.title).strip()
    result["title"] = re.sub(r"\s+", " ", result["title"])
    result["description"] = re.sub(r"\s+", " ", (m.get("og:description") or m.get("description")
                                                or m.get("twitter:description") or "")).strip()[:400]
    result["site"] = (m.get("og:site_name") or "").strip()
    img = m.get("og:image") or m.get("twitter:image") or m.get("twitter:image:src") or ""
    if img:
        result["image_url"] = urljoin(base, img)
    if parser.icons:
        parser.icons.sort(key=lambda t: t[0])
        result["icon_url"] = urljoin(base, parser.icons[0][1])
    else:
        _fill_icon_fallback(result)
    return result


def _fill_icon_fallback(result: dict) -> None:
    p = urlsplit(result["final_url"])
    if p.scheme and p.netloc:
        result["icon_url"] = f"{p.scheme}://{p.netloc}/favicon.ico"
