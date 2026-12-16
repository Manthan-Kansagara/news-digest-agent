"""Robots-aware non-RSS web scraping fallback (CSS selector + sitemap discovery)."""

import logging
import socket
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup, Tag

from newsdigest.db.models import Source
from newsdigest.pipeline.dedupe import canonicalize_url
from newsdigest.sources.feeds import FeedEntry, FeedResult
from newsdigest.sources.url_safety import ResolverFn, UnsafeURLError, safe_get, validate_public_url

logger = logging.getLogger(__name__)


class WebScrapeError(ValueError):
    """Raised when a non-RSS site blocks crawling or yields no valid articles."""


@dataclass(slots=True)
class RobotsCheck:
    """Parsed robots.txt permissions, discovered sitemaps, and crawl delay."""

    allowed: bool
    sitemaps: list[str]
    crawl_delay: float = 0.0


def _title_from_url(url: str) -> str:
    slug = urlparse(url).path.rstrip("/").rsplit("/", 1)[-1]
    cleaned = slug.rsplit(".", 1)[0].replace("-", " ").replace("_", " ").strip()
    return cleaned.title() if cleaned else url


def _parse_lastmod(raw: str | None) -> datetime | None:
    if not raw:
        return None
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def check_robots_txt(
    target_url: str,
    http_client: httpx.Client,
    user_agent: str,
    timeout: float = 10.0,
    resolver: ResolverFn = socket.getaddrinfo,
) -> RobotsCheck:
    """Fetch `<origin>/robots.txt` via safe_get and check permission for target_url."""
    parsed = urlparse(target_url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    try:
        resp = safe_get(
            url=robots_url,
            http_client=http_client,
            user_agent=user_agent,
            timeout=min(timeout, 10.0),
            resolver=resolver,
        )
    except UnsafeURLError:
        raise
    except httpx.HTTPError:
        return RobotsCheck(allowed=True, sitemaps=[], crawl_delay=0.0)

    if resp.status_code >= 400 or not resp.text.strip():
        return RobotsCheck(allowed=True, sitemaps=[], crawl_delay=0.0)

    lines = resp.text.splitlines()
    rp = RobotFileParser()
    rp.set_url(robots_url)
    rp.parse(lines)

    sitemaps: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped.lower().startswith("sitemap:"):
            sm = stripped.split(":", 1)[1].strip()
            if sm:
                sitemaps.append(urljoin(robots_url, sm))

    allowed = rp.can_fetch(user_agent, target_url)
    delay_val = rp.crawl_delay(user_agent)
    crawl_delay = min(float(delay_val), 2.0) if delay_val is not None else 0.0
    return RobotsCheck(allowed=allowed, sitemaps=sitemaps, crawl_delay=max(0.0, crawl_delay))


def parse_sitemap_bytes(xml_bytes: bytes, limit: int = 15) -> list[FeedEntry]:
    """Parse XML `<urlset>` sitemap entries into normalized FeedEntry records."""
    soup = BeautifulSoup(xml_bytes, "xml")
    entries: list[FeedEntry] = []
    seen: set[str] = set()
    for url_tag in soup.find_all("url"):
        loc_tag = url_tag.find("loc")
        if loc_tag is None:
            continue
        raw_url = loc_tag.get_text(strip=True)
        if not raw_url.startswith(("http://", "https://")):
            continue
        canon = canonicalize_url(raw_url)
        if canon in seen:
            continue
        seen.add(canon)

        title_tag = url_tag.find("news:title") or url_tag.find("title")
        title = title_tag.get_text(strip=True) if title_tag else _title_from_url(raw_url)
        lastmod_tag = url_tag.find("lastmod") or url_tag.find("publication_date")
        pub_dt = _parse_lastmod(lastmod_tag.get_text(strip=True) if lastmod_tag else None)

        entries.append(
            FeedEntry(
                guid=canon,
                url=raw_url,
                title=title[:500] or raw_url,
                published_at=pub_dt,
            )
        )
        if len(entries) >= limit:
            break
    return entries


def extract_links_from_html(
    html: str,
    base_url: str,
    selector: str | None = None,
    limit: int = 15,
) -> list[FeedEntry]:
    """Extract article links from HTML using an explicit CSS selector or semantic defaults."""
    soup = BeautifulSoup(html, "lxml")
    base_host = (urlparse(base_url).hostname or "").lower()

    if selector and selector.strip():
        try:
            tags: list[Tag] = list(soup.select(selector.strip()))
        except Exception as exc:
            raise WebScrapeError(f"Invalid CSS selector '{selector}': {exc}") from exc
    else:
        tags = []
        for candidate_sel in (
            "article a[href]",
            "main h2 a[href]",
            "main h3 a[href]",
            "h2 a[href]",
            "h3 a[href]",
        ):
            tags = list(soup.select(candidate_sel))
            if tags:
                break

    entries: list[FeedEntry] = []
    seen: set[str] = set()
    explicit = bool(selector and selector.strip())

    for tag in tags:
        href = str(tag.get("href") or "").strip()
        if not href or href.startswith(("#", "mailto:", "javascript:")):
            continue
        full_url = urljoin(base_url, href)
        parsed = urlparse(full_url)
        if parsed.scheme not in ("http", "https"):
            continue
        if not explicit and base_host and parsed.hostname and parsed.hostname.lower() != base_host:
            continue
        if parsed.path in ("", "/"):
            continue

        text = " ".join(tag.get_text(" ", strip=True).split())
        if not text:
            text = _title_from_url(full_url)
        if not explicit and len(text) < 8:
            continue

        canon = canonicalize_url(full_url)
        if canon in seen:
            continue
        seen.add(canon)

        entries.append(
            FeedEntry(
                guid=canon,
                url=full_url,
                title=text[:500],
                published_at=None,
            )
        )
        if len(entries) >= limit:
            break
    return entries


def discover_web_source(
    page_url: str,
    html: str,
    http_client: httpx.Client,
    user_agent: str,
    timeout: float = 15.0,
    resolver: ResolverFn = socket.getaddrinfo,
    selector: str | None = None,
) -> tuple[str, str, list[FeedEntry]]:
    """Discover scrapeable article entries via HTML selectors or robots-listed sitemaps."""
    robots = check_robots_txt(
        target_url=page_url,
        http_client=http_client,
        user_agent=user_agent,
        timeout=timeout,
        resolver=resolver,
    )
    if not robots.allowed:
        raise WebScrapeError("Site disallows automated crawling in robots.txt.")

    soup = BeautifulSoup(html, "lxml")
    title_tag = soup.find("title")
    host_fallback = urlparse(page_url).hostname or page_url
    site_title = (
        title_tag.get_text(" ", strip=True)[:200] if title_tag else host_fallback
    ) or host_fallback

    html_entries = extract_links_from_html(html, base_url=page_url, selector=selector, limit=15)
    if html_entries:
        return page_url, site_title, html_entries

    if not (selector and selector.strip()):
        parsed = urlparse(page_url)
        sitemap_candidates = list(robots.sitemaps) or [
            f"{parsed.scheme}://{parsed.netloc}/sitemap.xml"
        ]
        for sm_url in sitemap_candidates:
            try:
                validate_public_url(sm_url, resolver=resolver)
                sm_resp = safe_get(
                    url=sm_url,
                    http_client=http_client,
                    user_agent=user_agent,
                    timeout=timeout,
                    resolver=resolver,
                )
            except UnsafeURLError:
                raise
            except httpx.HTTPError:
                continue
            if sm_resp.status_code >= 400:
                continue
            sm_entries = parse_sitemap_bytes(sm_resp.content, limit=15)
            if sm_entries:
                return str(sm_resp.url), site_title, sm_entries

    raise WebScrapeError("No RSS/Atom feed, sitemap, or scrapeable article links found at URL.")


def fetch_web_source(
    source: Source,
    http_client: httpx.Client,
    user_agent: str,
    timeout: float = 15.0,
    resolver: ResolverFn = socket.getaddrinfo,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> FeedResult:
    """Fetch a non-RSS `web` source respecting robots.txt, crawl delay, and conditional GET."""
    try:
        validate_public_url(source.feed_url, resolver=resolver)
        robots = check_robots_txt(
            target_url=source.feed_url,
            http_client=http_client,
            user_agent=user_agent,
            timeout=timeout,
            resolver=resolver,
        )
    except UnsafeURLError as exc:
        return FeedResult(status="error", error=str(exc))

    if not robots.allowed:
        return FeedResult(status="error", error="Blocked by site robots.txt policy.")

    if robots.crawl_delay > 0:
        sleep_fn(robots.crawl_delay)

    extra_headers: dict[str, str] = {}
    if source.etag:
        extra_headers["If-None-Match"] = source.etag
    if source.last_modified:
        extra_headers["If-Modified-Since"] = source.last_modified

    try:
        response = safe_get(
            url=source.feed_url,
            http_client=http_client,
            user_agent=user_agent,
            timeout=timeout,
            resolver=resolver,
            extra_headers=extra_headers,
        )
    except (UnsafeURLError, httpx.HTTPError) as exc:
        logger.warning("Web scrape request error for %s: %s", source.feed_url, exc)
        return FeedResult(status="error", error=str(exc))

    if response.status_code == 304:
        return FeedResult(status="not_modified")

    if response.status_code >= 400:
        return FeedResult(status="error", error=f"HTTP {response.status_code}")

    content_type = response.headers.get("Content-Type", "").lower()
    is_xml = (
        "xml" in content_type
        or response.url.path.endswith(".xml")
        or b"<urlset" in response.content[:512]
    )
    if is_xml:
        entries = parse_sitemap_bytes(response.content, limit=15)
    else:
        try:
            entries = extract_links_from_html(
                response.text,
                base_url=str(response.url),
                selector=source.scrape_selector,
                limit=15,
            )
        except WebScrapeError as exc:
            return FeedResult(status="error", error=str(exc))

    if not entries:
        return FeedResult(status="error", error="No article links matched on page.")

    return FeedResult(
        status="ok",
        entries=entries,
        etag=response.headers.get("ETag") or source.etag,
        last_modified=response.headers.get("Last-Modified") or source.last_modified,
    )
