"""SSRF-safe RSS/Atom feed discovery and 3-item preview."""

import socket
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urljoin, urlparse

import feedparser
import httpx
from bs4 import BeautifulSoup

from newsdigest.sources.feeds import parse_feed_bytes
from newsdigest.sources.url_safety import ResolverFn, UnsafeURLError, safe_get
from newsdigest.sources.web_scraper import WebScrapeError, discover_web_source, parse_sitemap_bytes

FEED_MIME_TYPES = (
    "application/rss+xml",
    "application/atom+xml",
    "application/xml",
    "text/xml",
    "application/rdf+xml",
)


class FeedDiscoveryError(ValueError):
    """Raised when no valid RSS/Atom feed can be found or parsed at a URL."""


@dataclass(slots=True)
class FeedPreview:
    """Discovered feed metadata and sample titles shown before user confirmation."""

    site_url: str
    feed_url: str
    feed_title: str
    latest_titles: list[str]
    source_type: Literal["rss", "web"] = "rss"
    scrape_selector: str | None = None


def _normalize_input_url(raw_url: str) -> str:
    cleaned = raw_url.strip()
    if "://" not in cleaned:
        cleaned = f"https://{cleaned}"
    return cleaned


def _find_feed_links_in_html(html: str, base_url: str) -> list[str]:
    """Extract candidate feed URLs from `<link rel="alternate">` tags."""
    soup = BeautifulSoup(html, "lxml")
    candidates: list[str] = []
    for link in soup.find_all("link"):
        rel = [r.lower() for r in (link.get("rel") or [])]
        link_type = str(link.get("type") or "").lower()
        href = str(link.get("href") or "").strip()
        if not href or "alternate" not in rel:
            continue
        if any(mime in link_type for mime in FEED_MIME_TYPES):
            candidates.append(urljoin(base_url, href))
    return candidates


def _try_parse_feed(data: bytes, fallback_title: str) -> tuple[str, list[str]] | None:
    """Return (feed_title, latest_titles[:3]) if bytes represent a valid feed."""
    parsed = feedparser.parse(data)
    if getattr(parsed, "bozo", False) and not parsed.entries:
        return None
    try:
        entries = parse_feed_bytes(data)
    except ValueError:
        return None
    if not entries:
        return None

    feed_meta = getattr(parsed, "feed", None)
    raw_title = feed_meta.get("title") if feed_meta else None
    title = str(raw_title).strip() if raw_title else fallback_title
    latest = [entry.title for entry in entries[:3]]
    return title or fallback_title, latest


def discover_and_preview_feed(
    raw_url: str,
    http_client: httpx.Client,
    user_agent: str,
    timeout: float = 15.0,
    resolver: ResolverFn = socket.getaddrinfo,
    scrape_selector: str | None = None,
    allow_web_fallback: bool = True,
) -> FeedPreview:
    """Validate URL safety, discover an RSS/Atom feed (or robots-safe web scrape fallback)."""
    target_url = _normalize_input_url(raw_url)
    try:
        response = safe_get(
            url=target_url,
            http_client=http_client,
            user_agent=user_agent,
            timeout=timeout,
            resolver=resolver,
        )
    except httpx.HTTPError as exc:
        raise FeedDiscoveryError(f"Could not fetch URL: {exc}") from exc

    if response.status_code >= 400:
        raise FeedDiscoveryError(f"Site returned HTTP {response.status_code}.")

    final_url = str(response.url)
    host_fallback = urlparse(final_url).hostname or final_url

    # Case 1: User pasted a direct RSS/Atom feed URL (unless explicit scrape selector requested)
    if not (scrape_selector and scrape_selector.strip()):
        direct = _try_parse_feed(response.content, fallback_title=host_fallback)
        if direct is not None:
            feed_title, latest = direct
            return FeedPreview(
                site_url=f"{urlparse(final_url).scheme}://{urlparse(final_url).netloc}",
                feed_url=final_url,
                feed_title=feed_title,
                latest_titles=latest,
                source_type="rss",
            )

        # Direct XML sitemap pasted
        if b"<urlset" in response.content[:512]:
            sm_entries = parse_sitemap_bytes(response.content, limit=15)
            if sm_entries:
                return FeedPreview(
                    site_url=f"{urlparse(final_url).scheme}://{urlparse(final_url).netloc}",
                    feed_url=final_url,
                    feed_title=f"{host_fallback} (Sitemap)",
                    latest_titles=[e.title for e in sm_entries[:3]],
                    source_type="web",
                )

    # Case 2: User pasted an HTML homepage/blog -> inspect <link rel="alternate">
    if not (scrape_selector and scrape_selector.strip()):
        candidates = _find_feed_links_in_html(response.text, base_url=final_url)
        for feed_url in candidates:
            try:
                feed_resp = safe_get(
                    url=feed_url,
                    http_client=http_client,
                    user_agent=user_agent,
                    timeout=timeout,
                    resolver=resolver,
                )
            except UnsafeURLError:
                raise
            except httpx.HTTPError:
                continue

            if feed_resp.status_code >= 400:
                continue
            parsed_feed = _try_parse_feed(feed_resp.content, fallback_title=host_fallback)
            if parsed_feed is not None:
                feed_title, latest = parsed_feed
                return FeedPreview(
                    site_url=final_url,
                    feed_url=str(feed_resp.url),
                    feed_title=feed_title,
                    latest_titles=latest,
                    source_type="rss",
                )

    # Case 3: Robots-aware non-RSS scraping fallback (selector, links, or sitemap)
    if allow_web_fallback:
        try:
            scrape_url, site_title, web_entries = discover_web_source(
                page_url=final_url,
                html=response.text,
                http_client=http_client,
                user_agent=user_agent,
                timeout=timeout,
                resolver=resolver,
                selector=scrape_selector,
            )
            clean_sel = (
                scrape_selector.strip()
                if scrape_selector and scrape_selector.strip()
                else None
            )
            return FeedPreview(
                site_url=f"{urlparse(final_url).scheme}://{urlparse(final_url).netloc}",
                feed_url=scrape_url,
                feed_title=site_title,
                latest_titles=[e.title for e in web_entries[:3]],
                source_type="web",
                scrape_selector=clean_sel,
            )
        except WebScrapeError as exc:
            raise FeedDiscoveryError(str(exc)) from exc

    raise FeedDiscoveryError("No valid RSS or Atom feed was found at that URL.")
