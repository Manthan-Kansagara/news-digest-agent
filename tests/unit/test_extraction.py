"""Unit tests for article extractors and the fallback chain."""

from pathlib import Path

import httpx
import respx

from newsdigest.extraction.fallback import extract_with_fallback
from newsdigest.extraction.newspaper_extractor import NewspaperExtractor
from newsdigest.extraction.trafilatura_extractor import TrafilaturaExtractor

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def test_trafilatura_and_newspaper_extract_article_html() -> None:
    html = (FIXTURES / "sample_article.html").read_text(encoding="utf-8")
    url = "https://example.com/articles/python-312"

    traf_res = TrafilaturaExtractor().extract(url, html)
    news_res = NewspaperExtractor().extract(url, html)

    assert traf_res.status == "ok" and traf_res.text is not None
    assert "clearer error suggestions" in traf_res.text
    assert news_res.status == "ok" and news_res.text is not None
    assert "clearer error suggestions" in news_res.text


@respx.mock
def test_extract_with_fallback_uses_rss_when_http_403() -> None:
    url = "https://example.com/articles/blocked-story"
    respx.get(url).mock(return_value=httpx.Response(403))

    with httpx.Client() as client:
        res = extract_with_fallback(
            url=url,
            title="Blocked Story",
            extractor=TrafilaturaExtractor(),
            http_client=client,
            user_agent="TestAgent/1.0",
            rss_summary=(
                "<p>This RSS summary has more than eighty characters so that "
                "the RSS fallback works when full page HTML is blocked.</p>"
            ),
        )

    assert res.status == "rss_fallback"
    assert res.text is not None
    assert "<p>" not in res.text


@respx.mock
def test_extract_with_fallback_marks_failed_when_nothing_available() -> None:
    url = "https://example.com/articles/empty"
    respx.get(url).mock(return_value=httpx.Response(404))

    with httpx.Client() as client:
        res = extract_with_fallback(
            url=url,
            title="Empty Story",
            extractor=TrafilaturaExtractor(),
            http_client=client,
            user_agent="TestAgent/1.0",
            rss_summary="Too short",
        )

    assert res.status == "failed"
    assert res.text is None
