from __future__ import annotations

import ipaddress
import os
import socket
from dataclasses import dataclass
from urllib.parse import urlparse

from core.agent.credential_store import normalize_origin


class ProviderNetworkError(RuntimeError):
    pass


_NAT64_WELL_KNOWN_PREFIX = ipaddress.IPv6Network("64:ff9b::/96")


@dataclass(frozen=True)
class ProviderNetworkRoute:
    mode: str
    proxy_url: str
    proxy_origin: str
    target_origin: str
    addresses: list[str]

    def to_public_dict(self) -> dict:
        return {
            "mode": self.mode,
            "proxy_url": self.proxy_url,
            "proxy_origin": self.proxy_origin,
            "target_origin": self.target_origin,
        }

    def to_worker_dict(self) -> dict:
        route = self.to_public_dict()
        if self.mode == "direct":
            route["addresses"] = list(self.addresses)
        return route


def is_forbidden_internet_ip(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if not ip.is_global or ip.is_multicast:
        return True
    if isinstance(ip, ipaddress.IPv6Address) and ip in _NAT64_WELL_KNOWN_PREFIX:
        embedded = ipaddress.IPv4Address(ip.packed[-4:])
        return not embedded.is_global or embedded.is_multicast
    return False


def resolve_addresses(host: str, port: int, resolver=socket.getaddrinfo) -> list[str]:
    try:
        resolved = resolver(host, port, type=socket.SOCK_STREAM)
    except TypeError:
        resolved = resolver(host, port)
    except OSError as exc:
        raise ProviderNetworkError(f"provider host resolution failed: {host}") from exc
    addresses = []
    for item in resolved:
        address = item[4][0]
        if address not in addresses:
            addresses.append(address)
    if not addresses:
        raise ProviderNetworkError("provider host did not resolve")
    return addresses


def resolve_provider_route(
    base_url: str,
    network_profile: str,
    environ: dict | None = None,
    resolver=socket.getaddrinfo,
    expected_origin: str | None = None,
) -> ProviderNetworkRoute:
    parsed = urlparse(str(base_url or "").strip())
    if parsed.username or parsed.password:
        raise ProviderNetworkError("provider base_url must not include userinfo")
    if not parsed.scheme or not parsed.hostname:
        raise ProviderNetworkError("provider base_url must include scheme and hostname")
    scheme = parsed.scheme.lower()
    profile = str(network_profile or "internet")
    if profile == "internet" and scheme != "https":
        raise ProviderNetworkError("internet provider base_url must use HTTPS")
    if profile == "local" and scheme not in {"http", "https"}:
        raise ProviderNetworkError("local provider base_url must use HTTP or HTTPS")
    if profile not in {"internet", "local"}:
        raise ProviderNetworkError(f"unsupported provider network profile: {profile}")

    origin = normalize_origin(base_url)
    if expected_origin and normalize_origin(expected_origin) != origin:
        raise ProviderNetworkError("provider redirect target changed origin")
    host = parsed.hostname.lower()
    port = parsed.port or (443 if scheme == "https" else 80)

    literal_ip = _literal_ip(host)
    if profile == "internet":
        if literal_ip is not None and is_forbidden_internet_ip(str(literal_ip)):
            raise ProviderNetworkError("internet provider literal target is forbidden")
        if host == "localhost" or host.endswith(".localhost"):
            raise ProviderNetworkError("internet provider localhost target is forbidden")

    if profile == "local":
        addresses = resolve_addresses(host, port, resolver=resolver)
        for address in addresses:
            if not ipaddress.ip_address(address).is_loopback:
                raise ProviderNetworkError(f"local provider must resolve to loopback: {address}")
        return ProviderNetworkRoute("direct", "", "", origin, addresses)

    proxy_url = _proxy_url_for_scheme(scheme, environ if environ is not None else os.environ)
    if proxy_url:
        proxy_origin = _validate_loopback_proxy(proxy_url, resolver=resolver)
        return ProviderNetworkRoute("proxy", _redacted_proxy_url(proxy_url), proxy_origin, origin, [])

    addresses = resolve_addresses(host, port, resolver=resolver)
    for address in addresses:
        if is_forbidden_internet_ip(address):
            raise ProviderNetworkError(f"internet provider resolved to forbidden address: {address}")
    return ProviderNetworkRoute("direct", "", "", origin, addresses)


def _literal_ip(host: str):
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        return None


def _proxy_url_for_scheme(scheme: str, environ: dict) -> str:
    keys = ["HTTPS_PROXY", "https_proxy"] if scheme == "https" else ["HTTP_PROXY", "http_proxy"]
    for key in keys:
        value = str(environ.get(key) or "").strip()
        if value:
            return value
    return ""


def _validate_loopback_proxy(proxy_url: str, resolver=socket.getaddrinfo) -> str:
    parsed = urlparse(proxy_url)
    if parsed.scheme.lower() != "http" or not parsed.hostname:
        raise ProviderNetworkError("provider proxy must be an HTTP proxy URL")
    if parsed.username or parsed.password:
        raise ProviderNetworkError("provider proxy URL must not include credentials")
    host = parsed.hostname.lower()
    port = parsed.port or 80
    addresses = resolve_addresses(host, port, resolver=resolver)
    for address in addresses:
        if not ipaddress.ip_address(address).is_loopback:
            raise ProviderNetworkError("provider proxy must resolve to loopback")
    return normalize_origin(f"http://{_url_host(host)}:{port}")


def _redacted_proxy_url(proxy_url: str) -> str:
    parsed = urlparse(proxy_url)
    host = parsed.hostname or ""
    port = parsed.port or 80
    return f"http://{_url_host(host)}:{port}"


def _url_host(host: str) -> str:
    value = str(host or "").strip()
    if value.startswith("[") and value.endswith("]"):
        return value
    return f"[{value}]" if ":" in value else value
