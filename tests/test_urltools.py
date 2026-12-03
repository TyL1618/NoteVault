from notevault import urltools as u


def sorted_urls(urls, reverse=False):
    return sorted(urls, key=u.sort_key, reverse=reverse)


def test_sort_by_main_domain_example_from_spec():
    urls = ["www.haaabbbb.com", "www.caaabbbb.com", "www.aaaabbbd.com", "www.aaaabbbb.com", "www.aaaabbbc.com"]
    assert sorted_urls(urls) == ["www.aaaabbbb.com", "www.aaaabbbc.com", "www.aaaabbbd.com",
                                 "www.caaabbbb.com", "www.haaabbbb.com"]
    assert sorted_urls(urls, reverse=True)[0] == "www.haaabbbb.com"


def test_sort_ignores_scheme_www_and_case():
    urls = ["https://www.Beta.com/x", "http://alpha.com", "ALPHA.com/a", "https://zeta.org"]
    assert sorted_urls(urls) == ["http://alpha.com", "ALPHA.com/a", "https://www.Beta.com/x", "https://zeta.org"]


def test_subdomain_sorts_under_main_domain():
    urls = ["mail.google.com", "google.com", "docs.google.com", "apple.com", "www.google.com"]
    out = sorted_urls(urls)
    assert out[0] == "apple.com"
    assert set(out[1:3]) == {"google.com", "www.google.com"}     # www 不算子網域
    assert out[3:] == ["docs.google.com", "mail.google.com"]


def test_split_domain_two_level_suffix():
    assert u.split_domain("shop.example.com.tw") == ("example", "com.tw", "shop")
    assert u.split_domain("www.bbc.co.uk") == ("bbc", "co.uk", "www")
    assert u.split_domain("example.org") == ("example", "org", "")
    assert u.split_domain("192.168.1.1")[0] == "192.168.1.1"
    assert u.split_domain("localhost")[0] == "localhost"


def test_full_url_and_http_check():
    assert u.full_url(" example.com ") == "https://example.com"
    assert u.full_url("http://a.b") == "http://a.b"
    assert u.is_http("example.com") and u.is_http("http://x.y")
    assert not u.is_http("file:///C:/x") and not u.is_http("javascript://x")
    assert u.host_of("https://User@WWW.Example.com:8080/p") == "www.example.com"


def test_sort_does_not_crash_on_garbage():
    sorted_urls(["", "   ", "http://[bad", "://", "中文網址.tw", "a b c"])


def test_parse_bulk():
    text = """
    https://github.com  程式碼倉庫
    公司後台 https://admin.example.com
    www.test.com
    這行沒有網址
    <https://wrapped.example.org>,
    """
    assert u.parse_bulk(text) == [
        ("https://github.com", "程式碼倉庫"),
        ("https://admin.example.com", "公司後台"),
        ("www.test.com", ""),
        ("https://wrapped.example.org", ""),
    ]
