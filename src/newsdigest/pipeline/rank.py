"""Story ranking combining importance, personalized weights, cluster size, and recency."""

from datetime import UTC, datetime

from newsdigest.db.models import User, utc_now
from newsdigest.pipeline.cluster import StoryGroup
from newsdigest.pipeline.personalize import explain_story_selection, get_topic_boost


def compute_recency_bonus(published_at: datetime | None, now: datetime | None = None) -> float:
    """Return a recency bonus in [0.0, 2.0] decaying linearly over 48 hours."""
    if published_at is None:
        return 0.0
    ref = now or utc_now()
    pub = published_at if published_at.tzinfo is not None else published_at.replace(tzinfo=UTC)
    age_hours = max(0.0, (ref - pub).total_seconds() / 3600.0)
    return max(0.0, 2.0 - (age_hours / 24.0))


def score_story_with_reason(
    group: StoryGroup,
    user: User | None = None,
    now: datetime | None = None,
) -> tuple[float, str]:
    """Compute personalized score = importance + source.weight + topic_boost + cluster + recency."""
    primary = group.primary
    importance = int(primary.summary.importance) if primary.summary else 1
    source_weight = float(primary.source.weight)
    cluster_size = int(group.cluster_size)
    topic_boost, topic_reasons = get_topic_boost(user, primary.summary)
    recency = compute_recency_bonus(
        primary.article.published_at or primary.article.fetched_at,
        now=now,
    )
    score = float(importance) + source_weight + topic_boost + float(cluster_size) + recency
    reason = explain_story_selection(
        importance=importance,
        source_weight=source_weight,
        cluster_size=cluster_size,
        topic_reasons=topic_reasons,
        topic_boost=topic_boost,
    )
    return score, reason


def score_story(
    group: StoryGroup,
    user: User | None = None,
    now: datetime | None = None,
) -> float:
    """Compute numeric ranking score for one StoryGroup."""
    score, _ = score_story_with_reason(group, user=user, now=now)
    return score


def rank_stories(
    groups: list[StoryGroup],
    max_items: int,
    user: User | None = None,
    now: datetime | None = None,
) -> list[StoryGroup]:
    """Sort story groups descending by personalized score and return top max_items."""
    ranked = sorted(groups, key=lambda g: score_story(g, user=user, now=now), reverse=True)
    return ranked[:max_items]
