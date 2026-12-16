"""SQLAlchemy 2.x ORM models."""

from datetime import UTC, datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator


def utc_now() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(UTC)


class EmbeddingVector(TypeDecorator[list[float]]):
    """Uses pgvector Vector(dim) on PostgreSQL and JSON float arrays on SQLite."""

    impl = JSON
    cache_ok = True

    def __init__(self, dim: int = 1536) -> None:
        super().__init__()
        self.dim = dim

    def load_dialect_impl(self, dialect: Dialect) -> Any:
        if dialect.name == "postgresql":
            return dialect.type_descriptor(Vector(self.dim))
        return dialect.type_descriptor(JSON())

    def process_bind_param(self, value: list[float] | None, dialect: Dialect) -> Any:
        if value is None:
            return None
        return [float(x) for x in value]

    def process_result_value(self, value: Any, dialect: Dialect) -> list[float] | None:
        if value is None:
            return None
        return [float(x) for x in value]


class Base(DeclarativeBase):
    """Base class for all ORM models."""


class TimestampMixin:
    """Adds created_at and updated_at columns to every table."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


class User(TimestampMixin, Base):
    """Registered user with personal digest and delivery preferences."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(500), nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata", nullable=False)
    digest_time: Mapped[str] = mapped_column(String(10), default="06:00", nullable=False)
    summary_style: Mapped[str] = mapped_column(String(32), default="concise", nullable=False)
    max_items: Mapped[int] = mapped_column(Integer, default=15, nullable=False)
    email_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    telegram_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    require_digest_approval: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    daily_lookback_hours: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)
    auto_schedule_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_scheduled_digest_date: Mapped[str | None] = mapped_column(
        String(10), nullable=True, default=None
    )
    extra_email_recipients: Mapped[list[str]] = mapped_column(
        JSON, default=list, nullable=False
    )
    topic_weights: Mapped[dict[str, float]] = mapped_column(JSON, default=dict, nullable=False)
    telegram_chat_id: Mapped[str | None] = mapped_column(
        String(64), unique=True, nullable=True, index=True
    )
    telegram_link_token: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)

    sources: Mapped[list["Source"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    digests: Mapped[list["Digest"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    refresh_tokens: Mapped[list["RefreshToken"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    feedback_items: Mapped[list["Feedback"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


class RefreshToken(TimestampMixin, Base):
    """Rotating refresh token store for secure session renewal."""

    __tablename__ = "refresh_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    replaced_by_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)

    user: Mapped["User"] = relationship(back_populates="refresh_tokens")


class Source(TimestampMixin, Base):
    """An RSS or Atom feed configured by a user."""

    __tablename__ = "sources"
    __table_args__ = (UniqueConstraint("user_id", "feed_url", name="uq_sources_user_feed"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"), default=1, nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    site_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    feed_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    type: Mapped[str] = mapped_column(String(20), default="rss", nullable=False)
    scrape_selector: Mapped[str | None] = mapped_column(String(200), nullable=True, default=None)
    etag: Mapped[str | None] = mapped_column(String(500), nullable=True)
    last_modified: Mapped[str | None] = mapped_column(String(200), nullable=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    weight: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)

    user: Mapped["User"] = relationship(back_populates="sources")
    articles: Mapped[list["Article"]] = relationship(
        back_populates="source", cascade="all, delete-orphan"
    )


class Article(TimestampMixin, Base):
    """A fetched article item belonging to a Source."""

    __tablename__ = "articles"
    __table_args__ = (UniqueConstraint("source_id", "guid", name="uq_articles_source_guid"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"), nullable=False, index=True)
    guid: Mapped[str] = mapped_column(String(1000), nullable=False)
    url: Mapped[str] = mapped_column(String(2000), nullable=False)
    canonical_url: Mapped[str] = mapped_column(String(2000), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    extracted_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    extraction_status: Mapped[str] = mapped_column(String(32), nullable=False)
    embedding: Mapped[list[float] | None] = mapped_column(EmbeddingVector(1536), nullable=True)

    source: Mapped["Source"] = relationship(back_populates="articles")
    summaries: Mapped[list["Summary"]] = relationship(
        back_populates="article", cascade="all, delete-orphan"
    )


class Summary(TimestampMixin, Base):
    """Structured LLM summary (or failure/rejection record) for an Article."""

    __tablename__ = "summaries"
    __table_args__ = (
        UniqueConstraint("article_id", "model", "prompt_version", name="uq_summary_art_model_ver"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.id"), nullable=False, index=True)
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(50), nullable=False)
    headline: Mapped[str] = mapped_column(String(200), nullable=False)
    bullets: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    why_it_matters: Mapped[str] = mapped_column(Text, default="", nullable=False)
    topics: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    importance: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    faithfulness_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cost_estimate: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)

    article: Mapped["Article"] = relationship(back_populates="summaries")


class Cluster(TimestampMixin, Base):
    """Groups articles across sources covering the same underlying story."""

    __tablename__ = "clusters"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    label: Mapped[str] = mapped_column(String(250), nullable=False)

    members: Mapped[list["ClusterArticle"]] = relationship(
        back_populates="cluster", cascade="all, delete-orphan"
    )


class ClusterArticle(TimestampMixin, Base):
    """Join table linking Articles to a story Cluster."""

    __tablename__ = "cluster_articles"
    __table_args__ = (UniqueConstraint("cluster_id", "article_id", name="uq_cluster_article"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    cluster_id: Mapped[int] = mapped_column(ForeignKey("clusters.id"), nullable=False, index=True)
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.id"), nullable=False, index=True)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    cluster: Mapped["Cluster"] = relationship(back_populates="members")
    article: Mapped["Article"] = relationship()


class Digest(TimestampMixin, Base):
    """A single generated digest batch for a user."""

    __tablename__ = "digests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"), default=1, nullable=False, index=True
    )
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    digest_type: Mapped[str] = mapped_column(String(20), default="daily", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)

    user: Mapped["User"] = relationship(back_populates="digests")
    items: Mapped[list["DigestItem"]] = relationship(
        back_populates="digest", cascade="all, delete-orphan"
    )
    deliveries: Mapped[list["Delivery"]] = relationship(
        back_populates="digest", cascade="all, delete-orphan"
    )


class DigestItem(TimestampMixin, Base):
    """Links an Article (and optional story Cluster) to a Digest."""

    __tablename__ = "digest_items"
    __table_args__ = (UniqueConstraint("digest_id", "article_id", name="uq_digest_article"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    digest_id: Mapped[int] = mapped_column(ForeignKey("digests.id"), nullable=False, index=True)
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.id"), nullable=False, index=True)
    cluster_id: Mapped[int | None] = mapped_column(
        ForeignKey("clusters.id"), nullable=True, index=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    why_this_item: Mapped[str] = mapped_column(Text, default="", nullable=False)

    digest: Mapped["Digest"] = relationship(back_populates="items")
    article: Mapped["Article"] = relationship()
    cluster: Mapped["Cluster | None"] = relationship()


class Delivery(TimestampMixin, Base):
    """Tracks each channel send attempt with an idempotency key."""

    __tablename__ = "deliveries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    digest_id: Mapped[int] = mapped_column(ForeignKey("digests.id"), nullable=False, index=True)
    channel: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_message_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(200), unique=True, nullable=False)

    digest: Mapped["Digest"] = relationship(back_populates="deliveries")


class Feedback(TimestampMixin, Base):
    """Stores user thumbs-up (+1) or thumbs-down (-1) ratings on articles."""

    __tablename__ = "feedback"
    __table_args__ = (UniqueConstraint("user_id", "article_id", name="uq_feedback_user_article"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.id"), nullable=False, index=True)
    rating: Mapped[int] = mapped_column(Integer, nullable=False)

    user: Mapped["User"] = relationship(back_populates="feedback_items")
    article: Mapped["Article"] = relationship()


class JobRun(TimestampMixin, Base):
    """Audit log of every pipeline execution."""

    __tablename__ = "job_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="running", nullable=False)
    stats: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)


class ApprovalCheckpoint(TimestampMixin, Base):
    """Persists LangGraph HITL checkpoint state and approval status across restarts."""

    __tablename__ = "approval_checkpoints"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    thread_id: Mapped[str] = mapped_column(String(120), unique=True, nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    target_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    state_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)


class EvalRun(TimestampMixin, Base):
    """Stores metrics for prompt, model, and clustering evaluation benchmarks."""

    __tablename__ = "eval_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    dataset_version: Mapped[str] = mapped_column(String(50), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(50), nullable=False)
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
