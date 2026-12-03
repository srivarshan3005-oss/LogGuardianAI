"""SSRF guard: URL parsing, port allow-list and public-IP classification.

Pure stdlib. Every destination must pass `validate_url` and `resolve_public`
before any socket is opened, and again after every redirect.
"""
from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass
from typing import Callable, Iterable
from urllib.parse import urlsplit

ALLOWED_SCHEMES = frozenset({"http", "https"})
DEFAULT_ALLOWED_PORTS = frozenset({80, 443})
MAX_URL_LENGTH = 2048

# Ranges Python's `is_global` may not (or not consistently) reject.
_EXTRA_BLOCKED = tuple(ipaddress.ip_network(n) for n in (
    "0.0.0.0/8", "100.64.0.0/10", "169.254.0.0/16", "192.0.0.0/24", "192.0.2.0/24",
    "198.18.0.0/15", "198.51.100.0/24", "203.0.113.0/24", "224.0.0.0/4", "240.0.0.0/4",
    "255.255.255.255/32", "::/128", "::1/128", "fc00::/7", "fe80::/10", "ff00::/8",
    "2001:db8::/32", "2001::/32",       # documentation, Teredo
    "fd00:ec2::254/128",                # AWS IPv6 metadata
))
_NAT64 = ipaddress.ip_network("64:ff9b::/96")
_SIX_TO_FOUR = ipaddress.ip_network("2002::/16")


class UrlRejected(ValueError):
    """Raised when a URL or destination is not allowed. `category` is safe to show."""

    def __init__(self, category: str, message: str):
        super().__init__(message)
        self.category = category


@dataclass(frozen=True)
class ParsedUrl:
    scheme: str
    host: str          # IDNA/ASCII, lowercase, no trailing dot
    port: int
    target: str        # path + query
    url: str           # normalised, credentials-free


def _embedded_v4(ip: ipaddress.IPv6Address):
    if ip.ipv4_mapped:
        return ip.ipv4_mapped
    if ip in _NAT64:
        return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    if ip in _SIX_TO_FOUR:
        return ipaddress.IPv4Address((int(ip) >> 80) & 0xFFFFFFFF)
    return None


def is_public_ip(value) -> bool:
    try:
        ip = ipaddress.ip_address(value) if not hasattr(value, "version") else value
    except ValueError:
        return False
    if ip.version == 6:
        inner = _embedded_v4(ip)
        if inner is not None:
            return is_public_ip(inner)
    if any(ip in net for net in _EXTRA_BLOCKED if net.version == ip.version):
        return False
    return bool(ip.is_global) and not (ip.is_multicast or ip.is_reserved or ip.is_loopback
                                       or ip.is_link_local or ip.is_unspecified or ip.is_private)


def validate_url(raw: str, *, allowed_ports: Iterable[int] = DEFAULT_ALLOWED_PORTS) -> ParsedUrl:
    if not isinstance(raw, str) or not raw.strip():
        raise UrlRejected("malformed_url", "URL is empty")
    raw = raw.strip()
    if len(raw) > MAX_URL_LENGTH or any(ord(c) < 33 or ord(c) == 127 for c in raw):
        raise UrlRejected("malformed_url", "URL is too long or contains control/space characters")
    try:
        parts = urlsplit(raw)
        port = parts.port
    except ValueError:
        raise UrlRejected("malformed_url", "URL could not be parsed")
    scheme = (parts.scheme or "").lower()
    if scheme not in ALLOWED_SCHEMES:
        raise UrlRejected("scheme_not_allowed", "Only http and https URLs are allowed")
    if parts.username is not None or parts.password is not None:
        raise UrlRejected("credentials_in_url", "URLs with embedded credentials are not allowed")
    host = (parts.hostname or "").rstrip(".").lower()
    if not host:
        raise UrlRejected("malformed_url", "URL has no host")
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError:
        raise UrlRejected("malformed_url", "Host name is invalid")
    port = port or (443 if scheme == "https" else 80)
    if port not in set(allowed_ports):
        raise UrlRejected("port_not_allowed", f"Port {port} is not allowed")
    target = parts.path or "/"
    if parts.query:
        target += "?" + parts.query
    default = 443 if scheme == "https" else 80
    netloc = f"[{host}]" if ":" in host else host
    if port != default:
        netloc += f":{port}"
    return ParsedUrl(scheme, host, port, target, f"{scheme}://{netloc}{target}")


Resolver = Callable[[str, int], "list[str]"]


def system_resolver(host: str, port: int) -> "list[str]":
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError, OSError):
        raise UrlRejected("dns_failure", "Host could not be resolved")
    return [info[4][0] for info in infos]


def resolve_public(host: str, port: int, resolver: Resolver = system_resolver,
                   public_check: Callable[[object], bool] = is_public_ip) -> "list[str]":
    """Resolve and require EVERY answer to be public (strict anti-rebinding).

    Returns de-duplicated validated IP strings; the caller connects to one of
    these literal addresses, so a second DNS lookup can never be used.
    """
    try:
        literal = ipaddress.ip_address(host.strip("[]"))
        answers = [str(literal)]
    except ValueError:
        try:
            answers = list(resolver(host, port))
        except UrlRejected:
            raise
        except Exception:
            raise UrlRejected("dns_failure", "Host could not be resolved")
    if not answers:
        raise UrlRejected("dns_failure", "Host has no addresses")
    clean: "list[str]" = []
    for addr in answers:
        try:
            ip = ipaddress.ip_address(str(addr).split("%")[0])
        except ValueError:
            raise UrlRejected("dns_invalid", "DNS returned an invalid address")
        if not public_check(ip):
            raise UrlRejected("destination_blocked", "Destination resolves to a non-public address")
        if str(ip) not in clean:
            clean.append(str(ip))
    return clean
