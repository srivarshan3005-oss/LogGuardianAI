"""SSRF-hardened page fetcher (stdlib only, synchronous; call via asyncio.to_thread).

Controls: scheme/port allow-list, DNS resolved once and the validated literal IP
is what we connect to (DNS pinning) while TLS still verifies the *hostname*,
every redirect re-validated, bounded redirects/time/bytes, content-type allow-list,
bounded decompression, no cookies/credentials, robots.txt honoured.
"""
from __future__ import annotations

import http.client
import socket
import ssl
import time
import urllib.robotparser
import zlib
from dataclasses import dataclass, field
from typing import Callable, Optional
from urllib.parse import urljoin

from .url_guard import (DEFAULT_ALLOWED_PORTS, ParsedUrl, Resolver, UrlRejected, is_public_ip,
                        resolve_public, system_resolver, validate_url)

USER_AGENT = "LogGuardianAI-Research/1.0 (+read-only page fetcher; respects robots.txt)"
ALLOWED_CONTENT_TYPES = frozenset({"text/html", "application/xhtml+xml", "text/plain"})
REDIRECT_CODES = frozenset({301, 302, 303, 307, 308})
_CHUNK = 8192


class FetchError(Exception):
    def __init__(self, category: str, message: str = ""):
        super().__init__(message or category)
        self.category = category


@dataclass(frozen=True)
class FetchLimits:
    max_redirects: int = 4
    connect_timeout: float = 5.0
    read_timeout: float = 8.0
    total_timeout: float = 15.0
    max_bytes: int = 2_000_000          # decoded body
    max_compressed_bytes: int = 1_000_000
    allowed_ports: frozenset = DEFAULT_ALLOWED_PORTS


@dataclass
class FetchedPage:
    requested_url: str
    final_url: str
    status: int
    content_type: str
    body: bytes
    charset: str = "utf-8"
    redirects: "list[str]" = field(default_factory=list)
    retrieved_at: float = field(default_factory=time.time)
    server_date: Optional[str] = None


class _PinnedMixin:
    pinned_ip: str = ""
    connect_timeout: float = 5.0
    live_sock = None   # http.client drops conn.sock on `Connection: close`; keep our own handle


class _PinnedHTTP(_PinnedMixin, http.client.HTTPConnection):
    def connect(self):
        self.sock = self.live_sock = socket.create_connection((self.pinned_ip, self.port), self.connect_timeout)


class _PinnedHTTPS(_PinnedMixin, http.client.HTTPSConnection):
    def connect(self):
        raw = socket.create_connection((self.pinned_ip, self.port), self.connect_timeout)
        # server_hostname keeps SNI + certificate hostname verification on the NAME, not the IP.
        self.sock = self.live_sock = self._context.wrap_socket(raw, server_hostname=self.host)


def _bounded_decode(data_iter, encoding: str, max_out: int) -> bytes:
    wbits = {"gzip": 16 + zlib.MAX_WBITS, "x-gzip": 16 + zlib.MAX_WBITS, "deflate": zlib.MAX_WBITS}[encoding]
    d = zlib.decompressobj(wbits)
    out = bytearray()
    try:
        for chunk in data_iter:
            piece = d.decompress(chunk, max_out - len(out) + 1)
            out += piece
            if len(out) > max_out or d.unconsumed_tail:
                raise FetchError("response_too_large", "Decompressed body exceeds limit")
        out += d.flush()
    except zlib.error:
        raise FetchError("bad_encoding", "Response body could not be decompressed")
    if len(out) > max_out:
        raise FetchError("response_too_large", "Decompressed body exceeds limit")
    return bytes(out)


class SafeFetcher:
    def __init__(self, *, limits: FetchLimits = FetchLimits(), resolver: Resolver = system_resolver,
                 ssl_context: Optional[ssl.SSLContext] = None,
                 _public_check: Callable[[object], bool] = is_public_ip,
                 clock: Callable[[], float] = time.monotonic):
        # `_public_check` exists ONLY so tests can reach a loopback fixture server.
        # It is never read from configuration or request data.
        self.limits, self.resolver, self._public_check, self._clock = limits, resolver, _public_check, clock
        self._ssl = ssl_context or ssl.create_default_context()

    def _validate(self, url: str) -> "tuple[ParsedUrl, str]":
        try:
            parsed = validate_url(url, allowed_ports=self.limits.allowed_ports)
            ips = resolve_public(parsed.host, parsed.port, self.resolver, self._public_check)
        except UrlRejected as exc:
            raise FetchError(exc.category, str(exc))
        return parsed, ips[0]

    def _request_once(self, parsed: ParsedUrl, ip: str, deadline: float):
        cls = _PinnedHTTPS if parsed.scheme == "https" else _PinnedHTTP
        remaining = deadline - self._clock()
        if remaining <= 0:
            raise FetchError("timeout", "Total time limit exceeded")
        kw = {"context": self._ssl} if parsed.scheme == "https" else {}
        conn = cls(parsed.host, parsed.port, timeout=min(self.limits.read_timeout, remaining), **kw)
        conn.pinned_ip, conn.connect_timeout = ip, min(self.limits.connect_timeout, remaining)
        try:
            # Minimal fixed headers: never any cookies, Authorization or app credentials.
            conn.request("GET", parsed.target, headers={
                "User-Agent": USER_AGENT, "Accept": "text/html,text/plain;q=0.9",
                "Accept-Encoding": "gzip, deflate", "Connection": "close"})
            return conn, conn.getresponse()
        except ssl.SSLError:
            conn.close(); raise FetchError("tls_error", "TLS verification failed")
        except (socket.timeout, TimeoutError):
            conn.close(); raise FetchError("timeout", "Connection timed out")
        except (OSError, http.client.HTTPException):
            conn.close(); raise FetchError("connection_failed", "Could not connect")

    def _read_body(self, resp, conn, deadline: float) -> bytes:
        enc = (resp.getheader("Content-Encoding") or "identity").strip().lower()
        if enc not in ("identity", "gzip", "x-gzip", "deflate"):
            raise FetchError("bad_encoding", "Unsupported content encoding")
        declared = resp.getheader("Content-Length")
        cap = self.limits.max_bytes if enc == "identity" else self.limits.max_compressed_bytes
        if declared and declared.isdigit() and int(declared) > cap:
            raise FetchError("response_too_large", "Declared size exceeds limit")

        def chunks():
            total = 0
            while True:
                left = deadline - self._clock()
                if left <= 0:
                    raise FetchError("timeout", "Total time limit exceeded")
                if conn.live_sock is not None:
                    conn.live_sock.settimeout(min(self.limits.read_timeout, left))
                try:
                    data = resp.read1(_CHUNK)   # read1: one recv, so the deadline is re-checked per packet (slow-drip defence)
                except (socket.timeout, TimeoutError):
                    raise FetchError("timeout", "Read timed out")
                except (OSError, http.client.HTTPException):
                    raise FetchError("connection_failed", "Connection dropped")
                if not data:
                    return
                total += len(data)
                if total > cap:
                    raise FetchError("response_too_large", "Response exceeds size limit")
                yield data
        if enc == "identity":
            return b"".join(chunks())
        return _bounded_decode(chunks(), enc, self.limits.max_bytes)

    def fetch(self, url: str, *, check_robots: bool = False) -> FetchedPage:
        deadline = self._clock() + self.limits.total_timeout
        current, seen, hops = url, set(), []
        for _ in range(self.limits.max_redirects + 1):
            parsed, ip = self._validate(current)           # re-validated on EVERY hop
            if parsed.url in seen:
                raise FetchError("redirect_loop", "Redirect loop detected")
            seen.add(parsed.url)
            if check_robots and not self._robots_allows(parsed, deadline):
                raise FetchError("robots_disallowed", "Fetching is disallowed by robots.txt")
            conn, resp = self._request_once(parsed, ip, deadline)
            try:
                if resp.status in REDIRECT_CODES:
                    loc = resp.getheader("Location")
                    if not loc or len(loc) > 2048:
                        raise FetchError("bad_redirect", "Redirect had no valid Location")
                    current = urljoin(parsed.url, loc.strip())
                    hops.append(current)
                    continue
                if not 200 <= resp.status < 300:
                    raise FetchError("http_error", f"Server returned HTTP {resp.status}")
                ctype_hdr = resp.getheader("Content-Type") or ""
                ctype = ctype_hdr.split(";")[0].strip().lower()
                if ctype not in ALLOWED_CONTENT_TYPES:
                    raise FetchError("content_type_blocked", "Content type is not allowed")
                charset = "utf-8"
                for part in ctype_hdr.split(";")[1:]:
                    k, _, v = part.partition("=")
                    if k.strip().lower() == "charset" and v.strip():
                        charset = v.strip().strip('"\'').lower()
                body = self._read_body(resp, conn, deadline)
                return FetchedPage(url, parsed.url, resp.status, ctype, body, charset, hops,
                                   server_date=resp.getheader("Date"))
            finally:
                conn.close()
        raise FetchError("too_many_redirects", "Too many redirects")

    def _robots_allows(self, parsed: ParsedUrl, deadline: float) -> bool:
        robots_url = f"{parsed.scheme}://{parsed.host}" + ("" if parsed.port in (80, 443) else f":{parsed.port}") + "/robots.txt"
        try:
            sub = SafeFetcher(limits=FetchLimits(max_redirects=2, total_timeout=max(1.0, min(5.0, deadline - self._clock())),
                              max_bytes=200_000, allowed_ports=self.limits.allowed_ports),
                              resolver=self.resolver, ssl_context=self._ssl, _public_check=self._public_check, clock=self._clock)
            page = sub.fetch(robots_url)            # same SSRF protections apply
        except FetchError:
            return True                              # unreachable robots.txt => no restriction (RFC 9309)
        rp = urllib.robotparser.RobotFileParser()
        rp.parse(page.body.decode("utf-8", "replace").splitlines())
        return rp.can_fetch(USER_AGENT, parsed.url)
