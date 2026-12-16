"""Multi-stage article extraction fallback chain.

Order:
1. Fetch page HTML and run primary Extractor -> status="ok"
2. Clean RSS <content> or <summary> HTML -> status="rss_fallback"
3. Give up cleanly -> status="failed" (deliver title + link only)
"""

import logging

import httpx
from bs4 import BeautifulSoup

from newsdigest.extraction.base import ExtractionResult, Extractor

logger = logging.getLogger(__name__)

MIN_RSS_FALLBACK_CHARS = 80
MAX_HTML_BYTES = 2_000_000


def clean_html_snippet(raw_html: str | None) -> str:
    """Strip HTML tags from RSS summary/content blocks into readable plain text."""
    if not raw_html or not raw_html.strip():
        return ""
    soup = BeautifulSoup(raw_html, "lxml")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    return " ".join(soup.get_text(separator=" ", strip=True).split())


def fetch_article_html(
    url: str,
    http_client: httpx.Client,
    user_agent: str,
    timeout: float = 15.0,
) -> str | None:
    """Download an article page as text, enforcing timeout and size limits."""
    headers = {
        "User-Agent": user_agent,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    }
    try:
        response = http_client.get(
            url,
            headers=headers,
            timeout=timeout,
            follow_redirects=True,
        )
    except httpx.HTTPError as exc:
        logger.debug("Article HTML fetch failed for %s: %s", url, exc)
        return None

    if response.status_code >= 400:
        logger.debug("Article HTML HTTP %s for %s", response.status_code, url)
        return None

    content_type = response.headers.get("Content-Type", "").lower()
    if content_type and "html" not in content_type and "text/" not in content_type:
        return None

    if len(response.content) > MAX_HTML_BYTES:
        return response.content[:MAX_HTML_BYTES].decode("utf-8", errors="ignore")

    return response.text


def extract_with_fallback(
    url: str,
    title: str,
    extractor: Extractor,
    http_client: httpx.Client,
    user_agent: str,
    timeout: float = 15.0,
    rss_content: str | None = None,
    rss_summary: str | None = None,
    html_override: str | None = None,
) -> ExtractionResult:
    """Run full-text extraction first, then RSS text fallback, then failed."""
    html = html_override if html_override is not None else fetch_article_html(
        url=url,
        http_client=http_client,
        user_agent=user_agent,
        timeout=timeout,
    )

    if html:
        result = extractor.extract(url, html)
        if result.status == "ok" and result.text:
            return ExtractionResult(
                text=result.text,
                title=result.title or title,
                status="ok",
            )

    for candidate in (rss_content, rss_summary):
        cleaned = clean_html_snippet(candidate)
        if len(cleaned) >= MIN_RSS_FALLBACK_CHARS:
            return ExtractionResult(text=cleaned, title=title, status="rss_fallback")

    return ExtractionResult(text=None, title=title, status="failed")
