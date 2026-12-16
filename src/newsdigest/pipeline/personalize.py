"""Explainable personalization updating source/topic weights from user feedback."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from newsdigest.db.models import Article, Feedback, Source, Summary, User

MIN_SOURCE_WEIGHT = 0.25
MAX_SOURCE_WEIGHT = 3.0
MIN_TOPIC_WEIGHT = -1.5
MAX_TOPIC_WEIGHT = 1.5
STEP_SIZE = 0.25


def recompute_user_preferences(session: Session, user: User) -> None:
    """Recompute per-source weights and user.topic_weights deterministically from Feedback rows."""
    fb_rows = session.execute(
        select(Feedback, Article, Source)
        .join(Article, Feedback.article_id == Article.id)
        .join(Source, Article.source_id == Source.id)
        .where(Feedback.user_id == user.id, Source.user_id == user.id)
    ).all()

    source_net: dict[int, int] = {}
    topic_net: dict[str, int] = {}

    for row in fb_rows:
        fb, art, src = row[0], row[1], row[2]
        source_net[src.id] = source_net.get(src.id, 0) + fb.rating

        summary = session.scalar(
            select(Summary).where(Summary.article_id == art.id).order_by(Summary.id.desc())
        )
        if summary and summary.topics:
            for topic in summary.topics:
                clean = topic.strip().lower()
                if clean:
                    topic_net[clean] = topic_net.get(clean, 0) + fb.rating

    user_sources = session.scalars(select(Source).where(Source.user_id == user.id)).all()
    for src in user_sources:
        net = source_net.get(src.id, 0)
        src.weight = max(MIN_SOURCE_WEIGHT, min(MAX_SOURCE_WEIGHT, 1.0 + STEP_SIZE * net))

    new_topic_weights: dict[str, float] = {}
    for topic, net in topic_net.items():
        w = max(MIN_TOPIC_WEIGHT, min(MAX_TOPIC_WEIGHT, STEP_SIZE * net))
        if w != 0.0:
            new_topic_weights[topic] = round(w, 4)

    user.topic_weights = new_topic_weights
    session.flush()


def get_topic_boost(user: User | None, summary: Summary | None) -> tuple[float, list[str]]:
    """Return total topic preference boost and readable matched-topic tags."""
    if user is None or not user.topic_weights or summary is None or not summary.topics:
        return 0.0, []
    total = 0.0
    reasons: list[str] = []
    for topic in summary.topics:
        w = float(user.topic_weights.get(topic.strip().lower(), 0.0))
        if w != 0.0:
            total += w
            sign = "+" if w > 0 else ""
            reasons.append(f"{topic} ({sign}{w:.2f})")
    clamped = max(MIN_TOPIC_WEIGHT, min(MAX_TOPIC_WEIGHT, total))
    return clamped, reasons


def explain_story_selection(
    importance: int,
    source_weight: float,
    cluster_size: int,
    topic_reasons: list[str],
    topic_boost: float,
) -> str:
    """Build a concise, human-readable 'why this item' explanation."""
    parts: list[str] = []
    if topic_reasons:
        verb = "Liked topics" if topic_boost > 0 else "Muted topics"
        parts.append(f"{verb}: {', '.join(topic_reasons)}")
    if source_weight > 1.05:
        parts.append(f"boosted source (weight {source_weight:.2f})")
    elif source_weight < 0.95:
        parts.append(f"downranked source (weight {source_weight:.2f})")
    if cluster_size > 1:
        parts.append(f"covered by {cluster_size} sources")
    if importance >= 4:
        parts.append(f"high importance ({importance}/5)")
    if not parts:
        parts.append(f"importance {importance}/5 · recent story")
    return "; ".join(parts)
