"""Host-side egress broker: hostname-allow-listed HTTPS for sandboxed plugins.

The sandbox has **no network stack** (empty network namespace + seccomp denies socket()).
A plugin that holds ``network:egress`` may ask the *host* to perform an HTTPS request. The
broker enforces, on the host and before any socket is opened:

* https only, port 443 only, no userinfo, no non-ASCII hostnames, bounded URL length;
* the hostname must **exactly** match one administrator-approved hostname (no wildcards);
* IP-literal hosts are refused;
* DNS is resolved once by the broker and **every** returned address must be globally
  routable (loopback, private, link-local, CGNAT, multicast, reserved and IPv4-mapped
  variants are refused); the connection is made to the vetted IP (no second lookup), so a
  DNS-rebinding answer cannot redirect the connection after the check;
* redirects are never followed (a 3xx is returned; any follow-up request is re-vetted);
* request/response sizes, header count, header charset and total call count are capped.
"""
from __future__ import annotations

import base64
import ipaddress
import re
import socket
import ssl
from typing import Callable
from urllib.parse import urlsplit

from .errors import PolicyError
from .policy import EGRESS_PORT, MAX_EGRESS_CALLS, MAX_RPC_BODY, MAX_RPC_RESPONSE

ALLOWED_METHODS = frozenset({"GET", "POST"})
ALLOWED_REQUEST_HEADERS = frozenset({"accept", "content-type", "authorization", "x-api-key"})
_HDR_VALUE_RE = re.compile(r"^[\x20-\x7e]{0,1024}$")
_HOST_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$")
MAX_URL = 2048
MAX_RESP_HEADERS = 64


class EgressDenied(PolicyError):
    code = "egress_denied"


def is_public_address(addr: str) -> bool:
    try:
        ip = ipaddress.ip_address(addr.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        elif ip.sixtofour is not None or (ip.teredo is not None):
            return False                      # tunnelled forms can smuggle private v4 targets
    return bool(ip.is_global and not ip.is_multicast and not ip.is_unspecified)


def default_transport(ip: str, port: int, host: str, request: bytes, timeout: float,
                      max_bytes: int, tls: ssl.SSLContext | None = None) -> bytes:
    ctx = tls or ssl.create_default_context()
    with socket.create_connection((ip, port), timeout=timeout) as raw:
        raw.settimeout(timeout)
        with ctx.wrap_socket(raw, server_hostname=host) as s:
            s.sendall(request)
            chunks, total = [], 0
            while True:
                data = s.recv(65536)
                if not data:
                    break
                total += len(data)
                if total > max_bytes:
                    raise EgressDenied("response too large")
                chunks.append(data)
    return b"".join(chunks)


class EgressBroker:
    def __init__(self, allowed_hosts, *, resolver: Callable | None = None,
                 transport: Callable | None = None, max_calls: int = MAX_EGRESS_CALLS,
                 timeout: float = 8.0, tls_context: ssl.SSLContext | None = None,
                 _testing_allow_non_global_ips: bool = False):
        self.allowed = frozenset(h.lower() for h in allowed_hosts)
        self.resolver = resolver or socket.getaddrinfo
        self.transport = transport or default_transport
        self.max_calls = max_calls
        self.timeout = timeout
        self.tls = tls_context
        self._allow_private = _testing_allow_non_global_ips     # tests only; never set in production code paths
        self.calls = 0
        self.audit: list[dict] = []

    # -- public entry point: never raises; always returns a frame for the plugin ----------
    def handle(self, frame: dict) -> dict:
        try:
            if self.calls >= self.max_calls:
                raise EgressDenied("egress call budget exhausted")
            self.calls += 1
            resp = self._do(frame)
            self.audit.append({"host": resp.pop("_host"), "status": resp["status"], "ok": True})
            return resp
        except EgressDenied as exc:
            self.audit.append({"host": str(frame.get("url", ""))[:80], "ok": False, "reason": str(exc)})
            return {"type": "http_error", "error": str(exc)}
        except (OSError, ssl.SSLError, UnicodeError, ValueError, KeyError, TypeError):
            self.audit.append({"host": str(frame.get("url", ""))[:80], "ok": False, "reason": "transport failure"})
            return {"type": "http_error", "error": "request failed"}

    def _vet_url(self, url) -> tuple[str, str]:
        if not isinstance(url, str) or len(url) > MAX_URL or not url.isascii() \
                or any(ord(c) < 33 or ord(c) == 127 for c in url):
            raise EgressDenied("invalid url")
        u = urlsplit(url)
        if u.scheme != "https":
            raise EgressDenied("only https is allowed")
        if u.username is not None or u.password is not None:
            raise EgressDenied("credentials in url are not allowed")
        try:
            port = u.port
        except ValueError:
            raise EgressDenied("invalid port") from None
        if port not in (None, EGRESS_PORT):
            raise EgressDenied("only port 443 is allowed")
        host = (u.hostname or "").lower()
        if not host or not _HOST_RE.fullmatch(host):
            raise EgressDenied("invalid hostname")
        try:
            ipaddress.ip_address(host)
            raise EgressDenied("IP literal hosts are not allowed")
        except ValueError:
            pass
        if host not in self.allowed:
            raise EgressDenied("hostname is not approved for this plugin")
        path = u.path or "/"
        if u.query:
            path += "?" + u.query
        return host, path

    def _resolve(self, host: str) -> str:
        infos = self.resolver(host, EGRESS_PORT, type=socket.SOCK_STREAM)
        addrs = sorted({str(i[4][0]) for i in infos})
        if not addrs:
            raise EgressDenied("hostname did not resolve")
        if not self._allow_private:
            bad = [a for a in addrs if not is_public_address(a)]
            if bad:
                raise EgressDenied("hostname resolves to a non-public address")
        return addrs[0]

    def _do(self, f: dict) -> dict:
        method = f.get("method", "GET")
        if method not in ALLOWED_METHODS:
            raise EgressDenied("method not allowed")
        host, path = self._vet_url(f.get("url"))
        headers = f.get("headers") or {}
        if not isinstance(headers, dict) or len(headers) > 16:
            raise EgressDenied("too many headers")
        lines = []
        for k, v in headers.items():
            if not isinstance(k, str) or not isinstance(v, str) or k.lower() not in ALLOWED_REQUEST_HEADERS \
                    or not _HDR_VALUE_RE.fullmatch(v):
                raise EgressDenied("header not allowed")
            lines.append(f"{k.title()}: {v}")
        body = b""
        if f.get("body_b64"):
            try:
                body = base64.b64decode(f["body_b64"], validate=True)
            except Exception:
                raise EgressDenied("invalid body encoding") from None
            if len(body) > MAX_RPC_BODY:
                raise EgressDenied("request body too large")
        if body and method != "POST":
            raise EgressDenied("body requires POST")
        ip = self._resolve(host)
        head = [f"{method} {path} HTTP/1.0", f"Host: {host}", "User-Agent: LogGuardianAI-Plugin/1",
                "Accept-Encoding: identity", *lines]
        if method == "POST":
            head.append(f"Content-Length: {len(body)}")
        req = ("\r\n".join(head) + "\r\n\r\n").encode("ascii") + body
        raw = self.transport(ip, EGRESS_PORT, host, req, self.timeout, MAX_RPC_RESPONSE + 8192, self.tls) \
            if self.tls is not None else self.transport(ip, EGRESS_PORT, host, req, self.timeout, MAX_RPC_RESPONSE + 8192)
        status, hdrs, payload = self._parse(raw)
        if len(payload) > MAX_RPC_RESPONSE:
            raise EgressDenied("response too large")
        return {"type": "http_result", "status": status, "headers": hdrs,
                "body_b64": base64.b64encode(payload).decode("ascii"), "_host": host}

    @staticmethod
    def _parse(raw: bytes):
        head, sep, body = raw.partition(b"\r\n\r\n")
        if not sep:
            raise EgressDenied("malformed response")
        lines = head.decode("latin-1").split("\r\n")
        m = re.fullmatch(r"HTTP/1\.[01] (\d{3})(?: .*)?", lines[0])
        if not m or len(lines) > MAX_RESP_HEADERS:
            raise EgressDenied("malformed response")
        hdrs: dict[str, str] = {}
        for ln in lines[1:]:
            k, s, v = ln.partition(":")
            if s and len(hdrs) < 32:
                hdrs[k.strip().lower()[:64]] = v.strip()[:512]
        return int(m.group(1)), hdrs, body
