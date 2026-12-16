"""Weekly 'Top Stories of the Week' roll-up digest generator."""

from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from newsdigest.db.models import Article, Digest, DigestItem, Source, Summary, User, utc_now
from newsdigest.pipeline.cluster import StoryCandidate, StoryGroup, group_articles_into_stories
from newsdigest.pipeline.compose import (
    DigestEntry,
    DigestPayload,
    build_digest_entry,
    compose_digest,
)
from newsdigest.pipeline.rank import rank_stories, score_story_with_reason


@dataclass(slots=True)
class WeeklyDigestResult:
    """Outcome of generating a 7-day roll-up digest."""

    digest: Digest
    payload: DigestPayload
    item_count: int


def rollup_meta(lookback_days: int) -> tuple[str, str]:
    """Return compact (digest_type, title_prefix) for a given lookback day window."""
    if lookback_days == 1:
        return "24h", "Top Stories — Last 24 Hours"
    if lookback_days == 2:
        return "2d", "Top Stories — Last 2 Days"
    if lookback_days == 7:
        return "weekly", "Weekly Top Stories"
    if lookback_days == 30:
        return "monthly", "Monthly Top Stories"
    return f"{lookback_days}d", f"Top Stories — Last {lookback_days} Days"


def title_prefix_for_digest_type(digest_type: str) -> str:
    """Return human-readable digest header prefix for a stored digest_type."""
    mapping = {
        "24h": "Top Stories — Last 24 Hours",
        "2d": "Top Stories — Last 2 Days",
        "weekly": "Weekly Top Stories",
        "monthly": "Monthly Top Stories",
    }
    if digest_type in mapping:
        return mapping[digest_type]
    if digest_type.endswith("d") and digest_type[:-1].isdigit():
        return f"Top Stories — Last {digest_type[:-1]} Days"
    return "Personal News Digest"


def build_rollup_digest(
    session: Session,
    user: User,
    lookback_days: int = 7,
    max_items: int = 10,
    similarity_threshold: float = 0.82,
    dry_run: bool = False,
) -> WeeklyDigestResult:
    """Assemble and persist a top-stories roll-up digest for any lookback window (1d..90d)."""
    now = utc_now()
    period_start = now - timedelta(days=lookback_days)
    digest_type, title_prefix = rollup_meta(lookback_days)
    scan_limit = min(2000, max(200, lookback_days * 50))
    effective_time = func.coalesce(Article.published_at, Article.fetched_at)

    rows = session.execute(
        select(Article, Source)
        .join(Source, Article.source_id == Source.id)
        .where(
            Source.user_id == user.id,
            effective_time >= period_start,
        )
        .order_by(effective_time.desc())
        .limit(scan_limit)
    ).all()

    candidates: list[StoryCandidate] = []
    for row in rows:
        article, source = row[0], row[1]
        summary = session.scalar(
            select(Summary)
            .where(Summary.article_id == article.id, Summary.status == "ok")
            .order_by(Summary.id.desc())
        )
        if summary is None:
            continue
        candidates.append(StoryCandidate(article=article, source=source, summary=summary))

    if not candidates:
        digest = Digest(
            user_id=user.id,
            period_start=period_start,
            period_end=now,
            digest_type=digest_type,
            status="empty",
        )
        session.add(digest)
        session.flush()
        payload = compose_digest(digest.id, [], now, title_prefix=title_prefix)
        return WeeklyDigestResult(digest=digest, payload=payload, item_count=0)

    has_embeddings = all(c.article.embedding is not None for c in candidates)
    if has_embeddings and len(candidates) > 1:
        stories = group_articles_into_stories(
            session=session,
            user_id=user.id,
            candidates=candidates,
            similarity_threshold=similarity_threshold,
            time_window_hours=lookback_days * 24,
            persist_clusters=not dry_run,
        )
    else:
        stories = [StoryGroup(primary=c, members=[c]) for c in candidates]

    ranked = rank_stories(stories, max_items=max_items, user=user, now=now)
    entries: list[DigestEntry] = []
    reasons: list[str] = []
    for story in ranked:
        _, why = score_story_with_reason(story, user=user, now=now)
        reasons.append(why)
        entries.append(
            build_digest_entry(
                article=story.primary.article,
                source=story.primary.source,
                summary=story.primary.summary,
                also_covered_by=story.also_covered_by,
                cluster_id=story.cluster_id,
                why_this_item=why,
            )
        )

    digest = Digest(
        user_id=user.id,
        period_start=period_start,
        period_end=now,
        digest_type=digest_type,
        status="dry_run" if dry_run else "pending",
    )
    session.add(digest)
    session.flush()

    for pos, (story, why) in enumerate(zip(ranked, reasons, strict=True), start=1):
        for member in story.members:
            session.add(
                DigestItem(
                    digest_id=digest.id,
                    article_id=member.article.id,
                    cluster_id=story.cluster_id,
                    position=pos,
                    why_this_item=why,
                )
            )
    session.flush()

    payload = compose_digest(digest.id, entries, now, title_prefix=title_prefix)
    return WeeklyDigestResult(digest=digest, payload=payload, item_count=len(entries))


build_weekly_digest = build_rollup_digest
