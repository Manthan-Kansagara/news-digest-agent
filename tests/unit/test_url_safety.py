"""Unit tests for SSRF URL safety, redirect checks, and RSS feed discovery."""

import socket
from pathlib import Path

import httpx
import pytest
import respx

from newsdigest.sources.discovery import FeedDiscoveryError, discover_and_preview_feed
from newsdigest.sources.url_safety import UnsafeURLError, safe_get, validate_public_url

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def _public_resolver(host: str, port: int, **_: object) -> list[object]:
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]


def _private_resolver(host: str, port: int, **_: object) -> list[object]:
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", port))]


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://127.0.0.1/admin",
        "http://169.254.169.254/latest/meta-data/",
        "http://192.168.1.10/rss",
        "http://[::1]/rss",
        "http://localhost:8000/health",
        "http://service.internal/feed",
        "file:///etc/passwd",
        "ftp://example.com/feed.xml",
        "https://user:pass@example.com/feed.xml",
    ],
)
def test_validate_public_url_blocks_unsafe_targets(bad_url: str) -> None:
    with pytest.raises(UnsafeURLError):
        validate_public_url(bad_url, resolver=_public_resolver)


def test_validate_public_url_blocks_hostname_resolving_to_private_ip() -> None:
    with pytest.raises(UnsafeURLError):
        validate_public_url("https://rebind.example.com/feed", resolver=_private_resolver)


def test_validate_public_url_allows_public_nat64_and_blocks_private_nat64() -> None:
    def nat64_public(host: str, port: int, **_: object) -> list[object]:
        return [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("64:ff9b::22d3:c6c2", port, 0, 0))]

    def nat64_loopback(host: str, port: int, **_: object) -> list[object]:
        return [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("64:ff9b::7f00:1", port, 0, 0))]

    def nat64_metadata(host: str, port: int, **_: object) -> list[object]:
        return [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("64:ff9b::a9fe:a9fe", port, 0, 0))]

    assert validate_public_url("https://example.com/rss", resolver=nat64_public) == (
        "https://example.com/rss"
    )
    with pytest.raises(UnsafeURLError):
        validate_public_url("https://example.com/rss", resolver=nat64_loopback)
    with pytest.raises(UnsafeURLError):
        validate_public_url("https://example.com/rss", resolver=nat64_metadata)


@respx.mock
def test_safe_get_blocks_redirect_to_private_ip() -> None:
    respx.get("https://public.example.com/start").mock(
        return_value=httpx.Response(
            302, headers={"Location": "http://169.254.169.254/latest/meta-data/"}
        )
    )
    with httpx.Client() as client:
        with pytest.raises(UnsafeURLError):
            safe_get(
                "https://public.example.com/start",
                http_client=client,
                user_agent="TestAgent/1.0",
                resolver=_public_resolver,
            )


@respx.mock
def test_discover_and_preview_feed_from_html_link_tag() -> None:
    rss_xml = (FIXTURES / "sample_rss.xml").read_bytes()
    html = (
        "<html><head>"
        '<link rel="alternate" type="application/rss+xml" href="/rss.xml" />'
        "</head><body>Hello</body></html>"
    )
    respx.get("https://blog.example.com/").mock(return_value=httpx.Response(200, text=html))
    respx.get("https://blog.example.com/rss.xml").mock(
        return_value=httpx.Response(200, content=rss_xml)
    )

    with httpx.Client() as client:
        preview = discover_and_preview_feed(
            raw_url="https://blog.example.com/",
            http_client=client,
            user_agent="TestAgent/1.0",
            resolver=_public_resolver,
        )

    assert preview.feed_url == "https://blog.example.com/rss.xml"
    assert preview.feed_title == "Example Tech Feed"
    assert preview.latest_titles == [
        "Python 3.12 Improves Error Messages",
        "Blocked Site Story",
    ]


@respx.mock
def test_discover_raises_when_no_feed_found() -> None:
    respx.get("https://plain.example.com/").mock(
        return_value=httpx.Response(200, text="<html><body>No feed here</body></html>")
    )
    respx.get("https://plain.example.com/robots.txt").mock(return_value=httpx.Response(404))
    respx.get("https://plain.example.com/sitemap.xml").mock(return_value=httpx.Response(404))
    with httpx.Client() as client:
        with pytest.raises(FeedDiscoveryError):
            discover_and_preview_feed(
                raw_url="https://plain.example.com/",
                http_client=client,
                user_agent="TestAgent/1.0",
                resolver=_public_resolver,
            )
