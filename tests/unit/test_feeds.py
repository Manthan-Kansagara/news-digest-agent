"""Unit tests for RSS feed parsing and conditional GET fetching."""

from pathlib import Path

import httpx
import respx

from newsdigest.db.models import Source
from newsdigest.sources.feeds import fetch_feed, parse_feed_bytes

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def test_parse_feed_bytes_reads_sample_rss() -> None:
    xml_bytes = (FIXTURES / "sample_rss.xml").read_bytes()
    entries = parse_feed_bytes(xml_bytes)
    assert len(entries) == 2
    assert entries[0].guid == "item-101"
    assert entries[0].title == "Python 3.12 Improves Error Messages"
    assert entries[0].published_at is not None


@respx.mock
def test_fetch_feed_uses_conditional_get_and_handles_304() -> None:
    feed_url = "https://example.com/rss.xml"
    route = respx.get(feed_url).mock(return_value=httpx.Response(304))

    source = Source(
        name="Example",
        feed_url=feed_url,
        etag='"abc-123"',
        last_modified="Mon, 14 Dec 2026 09:00:00 GMT",
    )
    with httpx.Client() as client:
        res = fetch_feed(source, http_client=client, user_agent="TestAgent/1.0")

    assert res.status == "not_modified"
    sent_headers = route.calls[0].request.headers
    assert sent_headers["if-none-match"] == '"abc-123"'
    assert sent_headers["if-modified-since"] == "Mon, 14 Dec 2026 09:00:00 GMT"


@respx.mock
def test_fetch_feed_returns_error_on_http_500() -> None:
    feed_url = "https://broken.example.com/rss.xml"
    respx.get(feed_url).mock(return_value=httpx.Response(500))

    source = Source(name="Broken", feed_url=feed_url)
    with httpx.Client() as client:
        res = fetch_feed(source, http_client=client, user_agent="TestAgent/1.0")

    assert res.status == "error"
    assert res.error is not None and "500" in res.error
