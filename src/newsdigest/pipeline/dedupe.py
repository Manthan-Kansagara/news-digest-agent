"""URL normalization, content hashing, and article deduplication."""

import hashlib
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from newsdigest.db.models import Article

TRACKING_PARAMS = frozenset(
    {
        "utm_source",
        "utm_medium",
        "utm_campaign",
        "utm_term",
        "utm_content",
        "fbclid",
        "gclid",
        "ref",
        "source",
    }
)


def canonicalize_url(url: str) -> str:
    """Normalize a URL by stripping fragments, tracking query params, and trailing slashes."""
    parsed = urlparse(url.strip())
    scheme = parsed.scheme.lower() or "https"
    netloc = parsed.netloc.lower()
    if netloc.endswith(":80") and scheme == "http":
        netloc = netloc[:-3]
    elif netloc.endswith(":443") and scheme == "https":
        netloc = netloc[:-4]

    path = parsed.path.rstrip("/") or "/"
    filtered_query = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=True)
        if k.lower() not in TRACKING_PARAMS and not k.lower().startswith("utm_")
    ]
    filtered_query.sort()
    query = urlencode(filtered_query)
    return urlunparse((scheme, netloc, path, "", query, ""))


def compute_content_hash(title: str, text: str | None) -> str:
    """Return a SHA-256 hex digest of normalized title + extracted text."""
    body = text or ""
    normalized = f"{' '.join(title.lower().split())}\n{' '.join(body.lower().split())}"
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


@dataclass(slots=True)
class ArticleCandidate:
    """Candidate article evaluated by deduplication before saving."""

    source_id: int
    guid: str
    canonical_url: str
    content_hash: str


def is_new(article_candidate: ArticleCandidate, session: Session) -> bool:
    """Return True if no existing article matches by (source_id, guid), canonical_url, or hash."""
    by_guid = session.scalar(
        select(Article.id).where(
            Article.source_id == article_candidate.source_id,
            Article.guid == article_candidate.guid,
        )
    )
    if by_guid is not None:
        return False

    by_url = session.scalar(
        select(Article.id).where(Article.canonical_url == article_candidate.canonical_url)
    )
    if by_url is not None:
        return False

    by_hash = session.scalar(
        select(Article.id).where(Article.content_hash == article_candidate.content_hash)
    )
    return by_hash is None
