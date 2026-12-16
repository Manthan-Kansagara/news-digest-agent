"""Fetch and parse RSS/Atom feeds with HTTP conditional GET."""

import calendar
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

import feedparser
import httpx

from newsdigest.db.models import Source

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class FeedEntry:
    """Normalized representation of one item from an RSS or Atom feed."""

    guid: str
    url: str
    title: str
    published_at: datetime | None
    rss_summary: str | None = None
    rss_content: str | None = None


@dataclass(slots=True)
class FeedResult:
    """Outcome of fetching one feed."""

    status: Literal["ok", "not_modified", "error"]
    entries: list[FeedEntry] = field(default_factory=list)
    etag: str | None = None
    last_modified: str | None = None
    error: str | None = None


def _parse_entry_datetime(raw_entry: Any) -> datetime | None:
    """Convert feedparser's 9-tuple UTC struct_time into an aware datetime."""
    struct_time = raw_entry.get("published_parsed") or raw_entry.get("updated_parsed")
    if struct_time is None:
        return None
    try:
        timestamp = calendar.timegm(struct_time)
        return datetime.fromtimestamp(timestamp, tz=UTC)
    except (TypeError, ValueError, OverflowError):
        return None


def _extract_rss_content(raw_entry: Any) -> str | None:
    """Pull full HTML/text from Atom/RSS `<content>` blocks if present."""
    content_list = raw_entry.get("content")
    if isinstance(content_list, list) and content_list:
        first = content_list[0]
        if isinstance(first, dict):
            value = first.get("value")
            if isinstance(value, str) and value.strip():
                return value
    return None


def parse_feed_bytes(data: bytes) -> list[FeedEntry]:
    """Parse raw RSS/Atom XML bytes into normalized FeedEntry objects."""
    parsed = feedparser.parse(data)
    if getattr(parsed, "bozo", False) and not parsed.entries:
        exc = getattr(parsed, "bozo_exception", None)
        raise ValueError(f"Unparseable feed XML: {exc}")

    entries: list[FeedEntry] = []
    for raw in parsed.entries:
        url = (raw.get("link") or "").strip()
        title = (raw.get("title") or "").strip()
        guid = (raw.get("id") or raw.get("guid") or url or title).strip()
        if not url or not guid:
            continue

        raw_summary = raw.get("summary") or raw.get("description")
        rss_summary = (
            raw_summary.strip()
            if isinstance(raw_summary, str) and raw_summary.strip()
            else None
        )

        entries.append(
            FeedEntry(
                guid=guid,
                url=url,
                title=title or url,
                published_at=_parse_entry_datetime(raw),
                rss_summary=rss_summary,
                rss_content=_extract_rss_content(raw),
            )
        )
    return entries


def fetch_feed(
    source: Source,
    http_client: httpx.Client,
    user_agent: str,
    timeout: float = 15.0,
) -> FeedResult:
    """Fetch a single Source using ETag / Last-Modified conditional GET."""
    headers: dict[str, str] = {
        "User-Agent": user_agent,
        "Accept": (
            "application/rss+xml, application/atom+xml, "
            "application/xml, text/xml;q=0.9, */*;q=0.8"
        ),
    }
    if source.etag:
        headers["If-None-Match"] = source.etag
    if source.last_modified:
        headers["If-Modified-Since"] = source.last_modified

    try:
        response = http_client.get(
            source.feed_url,
            headers=headers,
            timeout=timeout,
            follow_redirects=True,
        )
    except httpx.HTTPError as exc:
        logger.warning("Feed fetch failed for source_id=%s (%s): %s", source.id, source.name, exc)
        return FeedResult(status="error", error=str(exc))

    if response.status_code == 304:
        return FeedResult(
            status="not_modified",
            etag=source.etag,
            last_modified=source.last_modified,
        )

    if response.status_code >= 400:
        msg = f"HTTP {response.status_code} fetching {source.feed_url}"
        logger.warning("Feed HTTP error for source_id=%s: %s", source.id, msg)
        return FeedResult(status="error", error=msg)

    try:
        entries = parse_feed_bytes(response.content)
    except ValueError as exc:
        logger.warning("Feed parse error for source_id=%s: %s", source.id, exc)
        return FeedResult(status="error", error=str(exc))

    return FeedResult(
        status="ok",
        entries=entries,
        etag=response.headers.get("ETag") or source.etag,
        last_modified=response.headers.get("Last-Modified") or source.last_modified,
    )
