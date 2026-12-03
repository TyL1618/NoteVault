"""網站預覽：用本機 http.server 當假網站（不連外網）。"""
import http.server
import threading

import pytest

from notevault import preview

PAGE = """<!doctype html><html><head><meta charset="utf-8">
<title>fallback title</title>
<meta property="og:title" content="漂亮的標題">
<meta property="og:description" content="這是描述">
<meta property="og:site_name" content="測試站">
<meta property="og:image" content="/img.png">
<link rel="icon" href="/fav.ico">
</head><body>hello</body></html>""".encode("utf-8")
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 50


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path == "/":
            self._send(200, "text/html; charset=utf-8", PAGE)
        elif self.path == "/plain":
            self._send(200, "text/html", b"<html><head><title>Only Title</title></head></html>")
        elif self.path == "/img.png":
            self._send(200, "image/png", PNG)
        elif self.path == "/redir":
            self.send_response(302)
            self.send_header("Location", "/")
            self.end_headers()
        else:
            self._send(404, "text/plain", b"nope")

    def _send(self, code, ctype, body):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture(scope="module")
def base():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def test_og_metadata(base):
    r = preview.fetch_preview(base + "/")
    assert r["ok"] and r["status"] == 200
    assert r["title"] == "漂亮的標題" and r["description"] == "這是描述" and r["site"] == "測試站"
    assert r["image_url"] == base + "/img.png" and r["icon_url"] == base + "/fav.ico"
    assert preview.fetch_bytes(r["image_url"]) == PNG


def test_title_only_and_redirect(base):
    assert preview.fetch_preview(base + "/plain")["title"] == "Only Title"
    r = preview.fetch_preview(base + "/redir")
    assert r["ok"] and r["final_url"].endswith("/") and r["title"] == "漂亮的標題"


def test_http_error_and_unreachable(base):
    r = preview.fetch_preview(base + "/missing")
    assert not r["ok"] and r["status"] == 404 and "404" in r["error"]
    r = preview.fetch_preview("http://127.0.0.1:1/")
    assert not r["ok"] and r["error"]


def test_rejects_non_http():
    for bad in ("file:///C:/Windows/win.ini", "ftp://x.y/z", "javascript://x"):
        r = preview.fetch_preview(bad)
        assert not r["ok"] and "http" in r["error"]
    assert preview.fetch_bytes("file:///C:/Windows/win.ini") is None
