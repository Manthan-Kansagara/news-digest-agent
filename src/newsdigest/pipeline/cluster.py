"""Cross-source story clustering using article embeddings and published-time windows."""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import numpy as np
from sqlalchemy.orm import Session

from newsdigest.db.models import Article, Cluster, ClusterArticle, Source, Summary, utc_now
from newsdigest.llm.embeddings import EmbeddingClient, build_embedding_text


def cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    """Compute cosine similarity in [-1.0, 1.0] between two equal-length vectors."""
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    a = np.asarray(vec_a, dtype=np.float64)
    b = np.asarray(vec_b, dtype=np.float64)
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denom == 0.0:
        return 0.0
    return float(np.dot(a, b) / denom)


def _as_utc(dt: datetime | None, fallback: datetime) -> datetime:
    target = dt or fallback
    return target if target.tzinfo is not None else target.replace(tzinfo=UTC)


def ensure_article_embeddings(
    session: Session,
    articles: list[Article],
    embedder: EmbeddingClient,
) -> None:
    """Populate missing Article.embedding vectors in a single batch call."""
    missing = [art for art in articles if art.embedding is None]
    if not missing:
        return

    texts = [build_embedding_text(art.title, art.extracted_text) for art in missing]
    vectors = embedder.embed_texts(texts)
    for art, vec in zip(missing, vectors, strict=True):
        art.embedding = vec
    session.flush()


@dataclass(slots=True)
class StoryCandidate:
    """An article with its source and summary ready for clustering and ranking."""

    article: Article
    source: Source
    summary: Summary | None


@dataclass(slots=True)
class StoryGroup:
    """One digest story representing 1 or more articles covering the same event."""

    primary: StoryCandidate
    members: list[StoryCandidate] = field(default_factory=list)
    also_covered_by: list[str] = field(default_factory=list)
    cluster_id: int | None = None

    @property
    def cluster_size(self) -> int:
        return max(1, len(self.members))


def _same_story(
    cand_a: StoryCandidate,
    cand_b: StoryCandidate,
    similarity_threshold: float,
    time_window_hours: int,
) -> bool:
    """Check both cosine similarity and published-time proximity."""
    emb_a = cand_a.article.embedding
    emb_b = cand_b.article.embedding
    if not emb_a or not emb_b:
        return False

    now = utc_now()
    t_a = _as_utc(cand_a.article.published_at or cand_a.article.fetched_at, now)
    t_b = _as_utc(cand_b.article.published_at or cand_b.article.fetched_at, now)
    if abs(t_a - t_b) > timedelta(hours=time_window_hours):
        return False

    return cosine_similarity(emb_a, emb_b) >= similarity_threshold


def _pick_primary(group: list[StoryCandidate]) -> StoryCandidate:
    """Choose the best representative article inside a multi-source story cluster."""

    def sort_key(c: StoryCandidate) -> tuple[int, float, int, float]:
        is_ok = 1 if (c.summary and c.summary.status == "ok") else 0
        importance = c.summary.importance if c.summary else 1
        ts = _as_utc(c.article.published_at or c.article.fetched_at, utc_now()).timestamp()
        return (is_ok, c.source.weight, importance, ts)

    return max(group, key=sort_key)


def group_articles_into_stories(
    session: Session,
    user_id: int,
    candidates: list[StoryCandidate],
    similarity_threshold: float = 0.82,
    time_window_hours: int = 48,
    persist_clusters: bool = True,
) -> list[StoryGroup]:
    """Group articles covering the same story and optionally persist Cluster rows."""
    if not candidates:
        return []

    raw_groups: list[list[StoryCandidate]] = []
    for cand in candidates:
        placed = False
        for group in raw_groups:
            if any(
                _same_story(cand, member, similarity_threshold, time_window_hours)
                for member in group
            ):
                group.append(cand)
                placed = True
                break
        if not placed:
            raw_groups.append([cand])

    stories: list[StoryGroup] = []
    for group in raw_groups:
        primary = _pick_primary(group)
        other_sources: list[str] = []
        seen_names = {primary.source.name}
        for member in group:
            if member.article.id != primary.article.id and member.source.name not in seen_names:
                other_sources.append(member.source.name)
                seen_names.add(member.source.name)

        cluster_id: int | None = None
        if persist_clusters and len(group) > 1:
            label = (
                primary.summary.headline
                if primary.summary and primary.summary.headline
                else primary.article.title
            )[:250]
            cluster = Cluster(user_id=user_id, label=label)
            session.add(cluster)
            session.flush()
            for member in group:
                session.add(
                    ClusterArticle(
                        cluster_id=cluster.id,
                        article_id=member.article.id,
                        is_primary=(member.article.id == primary.article.id),
                    )
                )
            session.flush()
            cluster_id = cluster.id

        stories.append(
            StoryGroup(
                primary=primary,
                members=group,
                also_covered_by=other_sources,
                cluster_id=cluster_id,
            )
        )

    return stories
