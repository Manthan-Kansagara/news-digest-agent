"""Pydantic request and response schemas for the FastAPI backend."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, EmailStr, Field


class AuthCredentials(BaseModel):
    """Email and password payload for registration and login."""

    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class UserProfile(BaseModel):
    """Public user representation returned to the frontend."""

    id: int
    email: str
    timezone: str
    digest_time: str
    summary_style: str
    max_items: int
    email_enabled: bool
    telegram_enabled: bool
    require_digest_approval: bool = False
    daily_lookback_hours: int | None = None
    auto_schedule_enabled: bool = True
    last_scheduled_digest_date: str | None = None
    extra_email_recipients: list[str] = Field(default_factory=list)
    topic_weights: dict[str, float] = Field(default_factory=dict)
    telegram_linked: bool
    telegram_link_token: str | None = None


class AuthResponse(BaseModel):
    """Access token plus current user profile."""

    access_token: str
    token_type: str = "bearer"
    user: UserProfile


class SourcePreviewRequest(BaseModel):
    """Site or feed URL pasted by the user for SSRF check and feed discovery."""

    url: str = Field(min_length=3, max_length=1000)
    scrape_selector: str | None = Field(default=None, max_length=200)


class SourcePreviewResponse(BaseModel):
    """Discovered feed or scrape target metadata and up to 3 sample headlines."""

    site_url: str
    feed_url: str
    feed_title: str
    latest_titles: list[str]
    source_type: Literal["rss", "web"] = "rss"
    scrape_selector: str | None = None


class SourceCreateRequest(BaseModel):
    """Confirmed source creation payload."""

    name: str = Field(min_length=1, max_length=200)
    feed_url: str = Field(min_length=3, max_length=1000)
    site_url: str | None = Field(default=None, max_length=500)
    source_type: Literal["rss", "web"] = "rss"
    scrape_selector: str | None = Field(default=None, max_length=200)


class SourceUpdateRequest(BaseModel):
    """Editable source fields."""

    name: str | None = Field(default=None, min_length=1, max_length=200)
    status: Literal["active", "paused"] | None = None
    scrape_selector: str | None = Field(default=None, max_length=200)


class SourceOut(BaseModel):
    """Source record returned by /sources endpoints."""

    id: int
    name: str
    site_url: str | None
    feed_url: str
    type: str
    scrape_selector: str | None = None
    status: str
    consecutive_failures: int
    last_checked_at: datetime | None
    next_retry_at: datetime | None


class DigestItemOut(BaseModel):
    """One article summary inside a digest detail view."""

    article_id: int
    position: int
    source_name: str
    title: str
    url: str
    headline: str
    bullets: list[str]
    why_it_matters: str
    topics: list[str]
    importance: int
    summary_status: str
    faithfulness_score: float | None = None
    also_covered_by: list[str] = Field(default_factory=list)
    cluster_id: int | None = None
    why_this_item: str = ""
    user_rating: int | None = None


class DigestSummaryOut(BaseModel):
    """Digest metadata shown in the digests list."""

    id: int
    period_start: datetime
    period_end: datetime
    digest_type: str = "daily"
    status: str
    item_count: int
    created_at: datetime


class DigestDetailOut(DigestSummaryOut):
    """Full digest with ordered items and delivery statuses."""

    items: list[DigestItemOut]


class SettingsUpdateRequest(BaseModel):
    """Updatable user delivery and digest preferences."""

    timezone: str | None = Field(default=None, min_length=2, max_length=64)
    digest_time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    summary_style: Literal["concise", "detailed"] | None = None
    max_items: int | None = Field(default=None, ge=1, le=50)
    email_enabled: bool | None = None
    telegram_enabled: bool | None = None
    require_digest_approval: bool | None = None
    daily_lookback_hours: int | None = Field(default=None, ge=0, le=2160)
    auto_schedule_enabled: bool | None = None
    extra_email_recipients: list[EmailStr] | None = Field(default=None, max_length=20)


class AccountUpdateRequest(BaseModel):
    """Update account email address."""

    email: EmailStr


class PasswordChangeRequest(BaseModel):
    """Change the authenticated user's password."""

    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class AccountDeleteRequest(BaseModel):
    """Password confirmation required before deleting an account."""

    password: str = Field(min_length=1, max_length=128)


class RunNowRequest(BaseModel):
    """Optional overrides when manually triggering a digest run."""

    lookback_hours: int | None = Field(default=None, ge=1, le=2160)


class RollupRequest(BaseModel):
    """Lookback window for archive roll-up digests (1, 2, 7, 30 days, etc.)."""

    lookback_days: int = Field(default=7, ge=1, le=90)


class QualityRunPoint(BaseModel):
    """Per-run cost and source failure telemetry for the Quality Dashboard."""

    run_id: int
    started_at: datetime
    status: str
    cost_usd: float
    summarized_ok: int
    rejected_summaries: int
    sources_checked: int
    sources_failed: int
    failure_rate_pct: float


class QualityDigestPoint(BaseModel):
    """Per-digest faithfulness and fallback telemetry for the Quality Dashboard."""

    digest_id: int
    created_at: datetime
    digest_type: str
    avg_faithfulness_pct: float | None
    ai_ok_count: int
    extractive_fallback_count: int


class QualityDashboardResponse(BaseModel):
    """Aggregated quality, cost, and source reliability time series."""

    avg_faithfulness_pct: float | None = None
    total_cost_usd: float = 0.0
    avg_failure_rate_pct: float = 0.0
    total_runs: int = 0
    total_sources: int = 0
    rss_sources: int = 0
    web_sources: int = 0
    failing_sources: int = 0
    runs: list[QualityRunPoint] = Field(default_factory=list)
    digests: list[QualityDigestPoint] = Field(default_factory=list)


class FeedbackRequest(BaseModel):
    """User rating (+1 or -1) on a digest article."""

    article_id: int
    rating: Literal[1, -1]


class FeedbackResponse(BaseModel):
    """Saved feedback confirmation."""

    article_id: int
    rating: int


class JobRunOut(BaseModel):
    """Job execution audit log record."""

    id: int
    user_id: int | None
    started_at: datetime
    finished_at: datetime | None
    status: str
    stats: dict[str, Any]


class RunNowResponse(BaseModel):
    """Summary counters returned by POST /digests/run-now and POST /internal/run."""

    status: str
    stats: dict[str, Any]


class AskRequest(BaseModel):
    """Question posed to the user's news archive."""

    question: str = Field(min_length=2, max_length=500)


class AskCitationOut(BaseModel):
    """Source citation for an Archive Q&A response."""

    article_id: int
    title: str
    url: str
    source_name: str


class AskResponse(BaseModel):
    """Grounded Archive Q&A answer with abstention flag and citations."""

    abstained: bool
    answer: str
    citations: list[AskCitationOut] = Field(default_factory=list)


class ApprovalActionResponse(BaseModel):
    """Outcome of approving or rejecting a pending source or digest."""

    kind: str
    target_id: int
    status: str
