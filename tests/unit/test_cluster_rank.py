"""Unit tests for embedding story clustering, ranking, and budget control."""

from datetime import timedelta

from sqlalchemy.orm import Session, sessionmaker

from newsdigest.db.models import Article, Source, Summary, User, utc_now
from newsdigest.pipeline.cluster import (
    StoryCandidate,
    cosine_similarity,
    ensure_article_embeddings,
    group_articles_into_stories,
)
from newsdigest.pipeline.rank import rank_stories


class _FakeEmbedder:
    model_name = "fake-embed"

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for t in texts:
            low = t.lower()
            if "repo rate" in low or "rbi" in low:
                vectors.append([0.99, 0.10, 0.0])
            else:
                vectors.append([0.0, 0.10, 0.99])
        return vectors


def test_cosine_similarity_bounds() -> None:
    assert cosine_similarity([1.0, 0.0], [1.0, 0.0]) == 1.0
    assert cosine_similarity([1.0, 0.0], [0.0, 1.0]) == 0.0
    assert cosine_similarity([], []) == 0.0


def test_clustering_groups_same_story_and_ranks_higher(
    db_session_factory: sessionmaker[Session],
) -> None:
    now = utc_now()
    with db_session_factory() as session:
        user = User(id=1, email="c@example.com", password_hash="h")
        session.add(user)
        session.flush()

        s1 = Source(user_id=1, name="Mint", feed_url="https://mint.example/rss", weight=1.0)
        s2 = Source(user_id=1, name="ET", feed_url="https://et.example/rss", weight=1.5)
        s3 = Source(user_id=1, name="HN", feed_url="https://hn.example/rss", weight=1.0)
        session.add_all([s1, s2, s3])
        session.flush()

        a1 = Article(
            source_id=s1.id,
            guid="1",
            url="https://mint.example/1",
            canonical_url="https://mint.example/1",
            title="RBI keeps repo rate at 6.25%",
            published_at=now - timedelta(hours=2),
            fetched_at=now,
            content_hash="h1",
            extracted_text="RBI held repo rate steady.",
            extraction_status="ok",
        )
        a2 = Article(
            source_id=s2.id,
            guid="2",
            url="https://et.example/2",
            canonical_url="https://et.example/2",
            title="RBI leaves repo rate unchanged",
            published_at=now - timedelta(hours=1),
            fetched_at=now,
            content_hash="h2",
            extracted_text="Central bank kept repo rate at 6.25%.",
            extraction_status="ok",
        )
        a3 = Article(
            source_id=s3.id,
            guid="3",
            url="https://hn.example/3",
            canonical_url="https://hn.example/3",
            title="SQLite 3.47 speeds up joins",
            published_at=now - timedelta(hours=10),
            fetched_at=now,
            content_hash="h3",
            extracted_text="SQLite planner gets faster.",
            extraction_status="ok",
        )
        session.add_all([a1, a2, a3])
        session.flush()

        sum1 = Summary(
            article_id=a1.id,
            model="m",
            prompt_version="v2",
            headline="RBI holds repo rate",
            bullets=["Rate steady."],
            status="ok",
            importance=3,
        )
        sum2 = Summary(
            article_id=a2.id,
            model="m",
            prompt_version="v2",
            headline="RBI holds rate at 6.25%",
            bullets=["Rate unchanged."],
            status="ok",
            importance=4,
        )
        sum3 = Summary(
            article_id=a3.id,
            model="m",
            prompt_version="v2",
            headline="SQLite 3.47 faster",
            bullets=["28% faster."],
            status="ok",
            importance=2,
        )
        session.add_all([sum1, sum2, sum3])
        session.flush()

        ensure_article_embeddings(session, [a1, a2, a3], embedder=_FakeEmbedder())
        groups = group_articles_into_stories(
            session=session,
            user_id=1,
            candidates=[
                StoryCandidate(a1, s1, sum1),
                StoryCandidate(a2, s2, sum2),
                StoryCandidate(a3, s3, sum3),
            ],
            similarity_threshold=0.82,
            time_window_hours=48,
        )

        assert len(groups) == 2
        ranked = rank_stories(groups, max_items=5, now=now)
        # Clustered RBI story has higher importance + weight + cluster_size=2 + recency
        assert ranked[0].primary.article.id == a2.id
        assert ranked[0].also_covered_by == ["Mint"]
        assert ranked[0].cluster_id is not None
        assert ranked[1].primary.article.id == a3.id
