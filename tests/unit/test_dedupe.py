"""Unit tests for URL canonicalization, content hashing, and deduplication."""

from sqlalchemy.orm import Session, sessionmaker

from newsdigest.db.models import Article, Source, User, utc_now
from newsdigest.pipeline.dedupe import (
    ArticleCandidate,
    canonicalize_url,
    compute_content_hash,
    is_new,
)


def test_canonicalize_url_strips_tracking_and_fragments() -> None:
    raw = "HTTPS://Example.COM:443/news/story/?utm_source=hn&b=2&fbclid=xyz&a=1#comments"
    assert canonicalize_url(raw) == "https://example.com/news/story?a=1&b=2"


def test_compute_content_hash_normalizes_whitespace_and_case() -> None:
    h1 = compute_content_hash("Hello   World", "Some   article   text.")
    h2 = compute_content_hash("hello world", "some article text.")
    assert h1 == h2


def test_is_new_catches_guid_url_and_content_hash(
    db_session_factory: sessionmaker[Session],
) -> None:
    with db_session_factory() as session:
        session.add(User(id=1, email="u1@example.com", password_hash="hash"))
        src1 = Source(user_id=1, name="Src1", feed_url="https://a.com/rss")
        src2 = Source(user_id=1, name="Src2", feed_url="https://b.com/rss")
        session.add_all([src1, src2])
        session.flush()

        content_hash = compute_content_hash("Title A", "Body A")
        session.add(
            Article(
                source_id=src1.id,
                guid="guid-1",
                url="https://example.com/post?utm_source=a",
                canonical_url="https://example.com/post",
                title="Title A",
                fetched_at=utc_now(),
                content_hash=content_hash,
                extracted_text="Body A",
                extraction_status="ok",
            )
        )
        session.flush()

        # Same source + guid -> duplicate
        assert not is_new(
            ArticleCandidate(src1.id, "guid-1", "https://other.com/1", "otherhash"),
            session,
        )
        # Different source, same canonical_url -> duplicate
        assert not is_new(
            ArticleCandidate(src2.id, "guid-2", "https://example.com/post", "otherhash"),
            session,
        )
        # Different source + url, same content_hash -> duplicate
        assert not is_new(
            ArticleCandidate(src2.id, "guid-3", "https://mirror.com/post", content_hash),
            session,
        )
        # Completely new -> True
        assert is_new(
            ArticleCandidate(src2.id, "guid-4", "https://brandnew.com/post", "brandnewhash"),
            session,
        )
