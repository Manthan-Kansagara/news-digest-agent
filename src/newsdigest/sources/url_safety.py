"""SSRF protection for user-supplied URLs and HTTP redirects."""

import ipaddress
import socket
from collections.abc import Callable
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx

ResolverFn = Callable[..., list[Any]]
NAT64_PREFIX = ipaddress.IPv6Network("64:ff9b::/96")

BLOCKED_HOSTNAMES = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "metadata.google.internal",
        "metadata",
    }
)


class UnsafeURLError(ValueError):
    """Raised when a URL fails SSRF safety checks."""


def _is_blocked_ip(ip_str: str) -> bool:
    """Return True if an IP address belongs to any private, loopback, or metadata range."""
    addr = ipaddress.ip_address(ip_str)
    if isinstance(addr, ipaddress.IPv6Address):
        if addr.ipv4_mapped is not None:
            addr = addr.ipv4_mapped
        elif addr in NAT64_PREFIX:
            # Unwrap RFC 6052 NAT64 addresses (e.g. Jio/Airtel DNS64) and check the embedded IPv4.
            addr = ipaddress.IPv4Address(addr.packed[-4:])

    return (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
    )


def validate_public_url(
    url: str,
    resolver: ResolverFn = socket.getaddrinfo,
) -> str:
    """Validate that a URL is http/https and resolves only to public IP addresses."""
    cleaned = url.strip()
    parsed = urlparse(cleaned)
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"}:
        raise UnsafeURLError("Only http and https URLs are allowed.")

    if parsed.username or parsed.password:
        raise UnsafeURLError("URLs with embedded credentials are not allowed.")

    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise UnsafeURLError("URL must include a valid hostname.")

    if hostname in BLOCKED_HOSTNAMES or hostname.endswith((".local", ".internal", ".localhost")):
        raise UnsafeURLError(f"Blocked internal hostname: {hostname}")

    port = parsed.port or (443 if scheme == "https" else 80)

    # Direct IP literal check before DNS lookup
    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        pass
    else:
        if _is_blocked_ip(hostname):
            raise UnsafeURLError(f"Blocked non-public IP address: {hostname}")
        return cleaned

    try:
        addr_infos = resolver(hostname, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise UnsafeURLError(f"Could not resolve hostname '{hostname}': {exc}") from exc

    if not addr_infos:
        raise UnsafeURLError(f"No DNS records found for hostname '{hostname}'.")

    for info in addr_infos:
        sockaddr = info[4]
        if not sockaddr:
            continue
        ip_str = str(sockaddr[0]).split("%")[0]
        try:
            blocked = _is_blocked_ip(ip_str)
        except ValueError as exc:
            raise UnsafeURLError(f"Invalid resolved IP '{ip_str}': {exc}") from exc
        if blocked:
            raise UnsafeURLError(
                f"Blocked URL resolving to non-public IP address ({ip_str})."
            )

    return cleaned


def safe_get(
    url: str,
    http_client: httpx.Client,
    user_agent: str,
    timeout: float = 15.0,
    max_redirects: int = 5,
    max_bytes: int = 2_000_000,
    extra_headers: dict[str, str] | None = None,
    resolver: ResolverFn = socket.getaddrinfo,
) -> httpx.Response:
    """Perform an HTTP GET while validating the initial URL and every redirect hop."""
    current_url = validate_public_url(url, resolver=resolver)
    headers = {"User-Agent": user_agent}
    if extra_headers:
        headers.update(extra_headers)

    for _ in range(max_redirects + 1):
        response = http_client.get(
            current_url,
            headers=headers,
            timeout=timeout,
            follow_redirects=False,
        )
        if response.is_redirect:
            location = response.headers.get("Location")
            if not location:
                raise UnsafeURLError("Redirect response missing Location header.")
            next_url = urljoin(current_url, location)
            current_url = validate_public_url(next_url, resolver=resolver)
            continue

        if len(response.content) > max_bytes:
            raise UnsafeURLError(f"Response exceeded maximum allowed size ({max_bytes} bytes).")
        return response

    raise UnsafeURLError(f"Too many redirects (more than {max_redirects}).")
