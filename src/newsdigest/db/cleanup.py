"""PostgreSQL-safe and SQLite-safe user deletion cleanup helpers."""

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from newsdigest.db.models import (
    ApprovalCheckpoint,
    Article,
    Cluster,
    ClusterArticle,
    Delivery,
    Digest,
    DigestItem,
    Feedback,
    JobRun,
    RefreshToken,
    Source,
    Summary,
    User,
)


def delete_user_tree(session: Session, user_id: int) -> None:
    """Delete a user and all dependent records in strict FK-safe order."""
    digest_ids = select(Digest.id).where(Digest.user_id == user_id)
    cluster_ids = select(Cluster.id).where(Cluster.user_id == user_id)
    source_ids = select(Source.id).where(Source.user_id == user_id)
    article_ids = select(Article.id).where(Article.source_id.in_(source_ids))

    session.execute(delete(ApprovalCheckpoint).where(ApprovalCheckpoint.user_id == user_id))
    session.execute(delete(JobRun).where(JobRun.user_id == user_id))
    session.execute(delete(Feedback).where(Feedback.user_id == user_id))
    session.execute(delete(Delivery).where(Delivery.digest_id.in_(digest_ids)))
    session.execute(delete(DigestItem).where(DigestItem.digest_id.in_(digest_ids)))
    session.execute(delete(DigestItem).where(DigestItem.article_id.in_(article_ids)))
    session.execute(delete(Digest).where(Digest.user_id == user_id))
    session.execute(delete(ClusterArticle).where(ClusterArticle.cluster_id.in_(cluster_ids)))
    session.execute(delete(ClusterArticle).where(ClusterArticle.article_id.in_(article_ids)))
    session.execute(delete(Cluster).where(Cluster.user_id == user_id))
    session.execute(delete(Summary).where(Summary.article_id.in_(article_ids)))
    session.execute(delete(Article).where(Article.source_id.in_(source_ids)))
    session.execute(delete(Source).where(Source.user_id == user_id))
    session.execute(delete(RefreshToken).where(RefreshToken.user_id == user_id))
    session.execute(delete(User).where(User.id == user_id))
    session.flush()
