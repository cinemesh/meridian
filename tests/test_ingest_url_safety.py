"""scripts/ingest/url_safety.py: fetch safety (schemes, private addresses, content type,
caps).

No network: every host is resolved by a fake resolver and every response comes from a fake opener.
"""

import io
import socket

import pytest

from scripts.ingest.url_safety import CAPS, UnsafeURL, check_url, download


def _resolver(table):
    def resolve(host, port, *a, **k):
        if host not in table:
            raise socket.gaierror("unknown host")
        fam = socket.AF_INET6 if ":" in table[host] else socket.AF_INET
        return [(fam, socket.SOCK_STREAM, 6, "", (table[host], port))]

    return resolve


PUBLIC = _resolver(
    {
        "example.com": "93.184.215.14",
        "intranet.example": "10.0.0.7",
        "rebind.example": "127.0.0.1",
        "v6.example": "fd00::1",
        "mapped.example": "::ffff:192.168.1.1",
    }
)


PRIVATE_URLS = [
    "http://127.0.0.1/",
    "http://10.1.2.3/x",
    "http://192.168.0.10:8080/a",
    "http://172.16.5.5/",
    "http://169.254.169.254/latest/",  # the cloud metadata address
    "http://[::1]/",
    "http://[fd00::1]/",
    "http://0.0.0.0/",
    "http://100.64.0.1/",
    "http://intranet.example/doc",
    "http://rebind.example/",
    "https://v6.example/",
    "http://mapped.example/",
]
REFUSED_URLS = [
    "file:///C:/Windows/win.ini",
    "ftp://example.com/x",
    "javascript:alert(1)",
    "//example.com/x",
    "example.com/page",
    "http:///nohost",
    "http://user:pw@example.com/",
]


@pytest.mark.parametrize("url", PRIVATE_URLS)
def test_private_address_refused(url):
    with pytest.raises(UnsafeURL, match="private|not a public"):
        check_url(url, resolve=PUBLIC)


@pytest.mark.parametrize("url", REFUSED_URLS)
def test_scheme_host_and_credentials_refused(url):
    with pytest.raises(UnsafeURL):
        check_url(url, resolve=PUBLIC)


def test_public_https_allowed():
    check_url("https://example.com/manual.pdf", resolve=PUBLIC)


def test_unresolvable_host_refused():
    with pytest.raises(UnsafeURL, match="resolve"):
        check_url("https://nowhere.example/", resolve=PUBLIC)


class _Resp(io.BytesIO):
    def __init__(self, body, ctype, url, length=None):
        super().__init__(body)
        self.headers = {"Content-Type": ctype}
        if length is not None:
            self.headers["Content-Length"] = str(length)
        self._url = url

    def geturl(self):
        return self._url

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def _opener(body, ctype, final=None, length=None):
    seen = {}

    def open_(req, timeout):
        seen["url"], seen["timeout"] = req.full_url, timeout
        return _Resp(body, ctype, final or req.full_url, length)

    open_.seen = seen
    return open_


def test_download_html_kind_and_timeout():
    op = _opener(b"<html><p>hi</p></html>", "text/html; charset=utf-8")
    d = download("https://example.com/a", resolve=PUBLIC, opener=op, timeout=7)
    assert (d.kind, d.data, op.seen["timeout"]) == ("html", b"<html><p>hi</p></html>", 7)


def test_download_pdf_needs_pdf_magic():
    with pytest.raises(UnsafeURL, match="not a PDF"):
        download(
            "https://example.com/a.pdf",
            resolve=PUBLIC,
            opener=_opener(b"<html>", "application/pdf"),
        )
    d = download(
        "https://example.com/a.pdf",
        resolve=PUBLIC,
        opener=_opener(b"%PDF-1.4\n...", "application/pdf"),
    )
    assert d.kind == "pdf"


@pytest.mark.parametrize("ctype", ["application/octet-stream", "image/png", "application/zip", ""])
def test_content_type_refused(ctype):
    with pytest.raises(UnsafeURL, match="content type"):
        download("https://example.com/x", resolve=PUBLIC, opener=_opener(b"data", ctype))


def test_size_caps(monkeypatch):
    assert CAPS == {"pdf": 600 * 1024 * 1024, "html": 20 * 1024 * 1024, "text": 20 * 1024 * 1024}
    monkeypatch.setitem(CAPS, "html", 10)
    with pytest.raises(UnsafeURL, match="cap"):
        download(
            "https://example.com/x", resolve=PUBLIC, opener=_opener(b"<p>" + b"x" * 20, "text/html")
        )
    with pytest.raises(UnsafeURL, match="cap"):  # refused on the declared length, before reading
        download(
            "https://example.com/x", resolve=PUBLIC, opener=_opener(b"", "text/html", length=11)
        )


def test_redirect_to_private_address_refused():
    op = _opener(b"<p>x</p>", "text/html", final="http://169.254.169.254/latest/")
    with pytest.raises(UnsafeURL, match="private"):
        download("https://example.com/r", resolve=PUBLIC, opener=op)


# ---- Legacy IPv4 forms, IPv6 forms that embed an IPv4 address, the real redirect
# handler. The resolver is the fake one, so a host that only a real resolver would turn into an
# address must be caught by check_url itself.

LEGACY_IPV4 = ["2130706433", "0177.0.0.1", "0x7f.1", "127.1", "0x7f000001", "017700000001"]
# IPv4-compatible, NAT64 and IPv4-translated forms of 127.0.0.1, 10.0.0.1 and 192.168.0.1
EMBEDDED_V4 = [
    "::127.0.0.1",
    "64:ff9b::7f00:1",
    "::ffff:0:7f00:1",
    "64:ff9b::a00:1",
    "::ffff:0:c0a8:1",
]


@pytest.mark.parametrize("host", LEGACY_IPV4)
def test_decimal_octal_and_hex_hosts_refused(host):
    with pytest.raises(UnsafeURL, match="private|not a public"):
        check_url(f"http://{host}/", resolve=PUBLIC)


@pytest.mark.parametrize("ip", EMBEDDED_V4)
def test_ipv6_forms_holding_a_private_ipv4_refused(ip):
    with pytest.raises(UnsafeURL, match="private|not a public"):
        check_url(f"http://[{ip}]/", resolve=PUBLIC)


def test_ipv6_form_holding_a_public_ipv4_allowed():
    check_url("http://[64:ff9b::808:808]/", resolve=PUBLIC)


def _redirect_handler():
    from scripts.ingest.url_safety import _opener

    handlers = _opener(PUBLIC).__self__.handlers
    return next(h for h in handlers if type(h).__name__ == "Redirect")


@pytest.mark.parametrize(
    "target", ["http://169.254.169.254/latest/", "file:///C:/Windows/win.ini", "http://2130706433/"]
)
def test_real_redirect_handler_refuses_unsafe_targets(target):
    import urllib.request

    req = urllib.request.Request("https://example.com/r")
    with pytest.raises(UnsafeURL):
        _redirect_handler().redirect_request(req, None, 302, "Found", {}, target)


def test_real_redirect_handler_follows_a_public_target():
    import urllib.request

    req = urllib.request.Request("https://example.com/r")
    new = _redirect_handler().redirect_request(req, None, 302, "Found", {}, "https://example.com/b")
    assert new.full_url == "https://example.com/b"


def test_numeric_host_past_32_bits_refused():
    with pytest.raises(UnsafeURL, match="not a host"):
        check_url("http://99999999999/", resolve=PUBLIC)
