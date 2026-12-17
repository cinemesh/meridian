"""Fetch safety for web sources: http and https only, public addresses
only, a content-type check, size caps and timeouts.

Every redirect target is checked like the first URL. The check resolves the host itself, so a DNS
answer that changes between the check and urllib's own lookup is not caught; fetch runs on the user's
PC, not a server.
"""

from __future__ import annotations

import ipaddress
import re
import socket
import urllib.request
from typing import NamedTuple
from urllib.parse import urlsplit

CAPS = {"pdf": 600 * 1024 * 1024, "html": 20 * 1024 * 1024, "text": 20 * 1024 * 1024}
TIMEOUT_S = 30
_KINDS = {
    "text/html": "html",
    "application/xhtml+xml": "html",
    "application/pdf": "pdf",
    "text/plain": "text",
    "text/markdown": "text",
}
_CHUNK = 1024 * 1024
# IPv6 prefixes whose last 32 bits are an IPv4 address that a host may route to: IPv4-compatible,
# NAT64 and IPv4-translated (::ffff:0:0/96 mapped is handled by ipv4_mapped)
_V4_INSIDE = [ipaddress.ip_network(n) for n in ("::/96", "64:ff9b::/96", "::ffff:0:0:0/96")]
# a host in the legacy numeric forms inet_aton reads: 2130706433, 0177.0.0.1, 0x7f.1, 127.1
_LEGACY_V4 = re.compile(r"(?i)^(0x[0-9a-f]+|[0-9]+)(\.(0x[0-9a-f]+|[0-9]+)){0,3}$")


class UnsafeURL(ValueError):
    """The URL or its response may not be fetched."""


class Download(NamedTuple):
    kind: str  # html | pdf | text
    content_type: str
    data: bytes
    final_url: str


def _public(ip: str) -> bool:
    addr = ipaddress.ip_address(ip.split("%", 1)[0])
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    elif isinstance(addr, ipaddress.IPv6Address) and any(addr in n for n in _V4_INSIDE):
        addr = ipaddress.IPv4Address(int(addr) & 0xFFFFFFFF)
    return addr.is_global and not addr.is_multicast


def check_url(url: str, resolve=None) -> None:
    """Raise UnsafeURL unless url is http(s), has a host and no credentials, and every address it
    resolves to is public.
    """
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as e:
        raise UnsafeURL(f"not a URL: {url!r}") from e
    if parts.scheme not in ("http", "https"):
        raise UnsafeURL(f"only http and https URLs are fetched: {url!r}")
    host = parts.hostname
    if not host:
        raise UnsafeURL(f"no host in {url!r}")
    if parts.username is not None or parts.password is not None:
        raise UnsafeURL("credentials in a URL are refused")
    try:
        ips = [str(ipaddress.ip_address(host))]
    except ValueError:
        ips = []
    if not ips and _LEGACY_V4.match(host):
        try:
            ips = [socket.inet_ntoa(socket.inet_aton(host))]
        except OSError:  # a number past 32 bits
            raise UnsafeURL(f"not a host: {host}") from None
    if not ips:
        try:
            infos = (resolve or socket.getaddrinfo)(
                host, port or (443 if parts.scheme == "https" else 80)
            )
        except (socket.gaierror, OSError) as e:
            raise UnsafeURL(f"cannot resolve {host}: {e}") from e
        ips = [str(info[4][0]) for info in infos]
    if not ips:
        raise UnsafeURL(f"cannot resolve {host}")
    for ip in ips:
        if not _public(ip):
            raise UnsafeURL(f"private or not a public address: {host} -> {ip}")


def _opener(resolve):
    class Redirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            check_url(newurl, resolve)
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    return urllib.request.build_opener(Redirect).open


def download(url: str, *, resolve=None, opener=None, timeout: float = TIMEOUT_S) -> Download:
    """Fetch url within the caps; raise UnsafeURL on a refused address, content type or size."""
    check_url(url, resolve)
    req = urllib.request.Request(url, headers={"User-Agent": "meridian-ingest/1"})
    with (opener or _opener(resolve))(req, timeout=timeout) as resp:
        final = resp.geturl() or url
        if final != url:
            check_url(final, resolve)
        ctype = (resp.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        kind = _KINDS.get(ctype)
        if kind is None:
            raise UnsafeURL(f"content type {ctype or 'missing'!r} is not fetched")
        cap = CAPS[kind]
        length = resp.headers.get("Content-Length")
        if length and length.isdigit() and int(length) > cap:
            raise UnsafeURL(f"{kind} over the {cap}-byte cap ({length} bytes declared)")
        buf = bytearray()
        while True:
            chunk = resp.read(_CHUNK)
            if not chunk:
                break
            buf += chunk
            if len(buf) > cap:
                raise UnsafeURL(f"{kind} over the {cap}-byte cap")
    if kind == "pdf" and not bytes(buf[:5]) == b"%PDF-":
        raise UnsafeURL("served as application/pdf but not a PDF")
    return Download(kind, ctype, bytes(buf), final)
