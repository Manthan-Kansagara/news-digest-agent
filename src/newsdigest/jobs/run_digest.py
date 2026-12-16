"""CLI and background job running the full digest pipeline."""

import argparse
import logging
import socket
import sys
from contextlib import nullcontext
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from newsdigest.bot.approval_graph import start_pending_approval
from newsdigest.config import Settings, get_settings
from newsdigest.db.models import (
    Article,
    Delivery,
    Digest,
    DigestItem,
    JobRun,
    Source,
    User,
    utc_now,
)
from newsdigest.db.session import build_engine, create_session_factory, init_db, session_scope
from newsdigest.delivery.base import Deliverer
from newsdigest.delivery.email_resend import ResendEmailDeliverer, parse_recipient_list
from newsdigest.delivery.email_smtp import SMTPDeliverer
from newsdigest.delivery.telegram import TelegramDeliverer
from newsdigest.extraction.base import Extractor
from newsdigest.extraction.fallback import extract_with_fallback
from newsdigest.extraction.trafilatura_extractor import TrafilaturaExtractor
from newsdigest.llm.client import LLMClient
from newsdigest.llm.embeddings import EmbeddingClient, OpenAIEmbeddingClient
from newsdigest.llm.providers.openai_provider import OpenAIProvider
from newsdigest.observability.tracing import DigestTracer
from newsdigest.pipeline.cluster import (
    StoryCandidate,
    StoryGroup,
    ensure_article_embeddings,
    group_articles_into_stories,
)
from newsdigest.pipeline.compose import (
    DigestEntry,
    DigestPayload,
    build_digest_entry,
    compose_digest,
)
from newsdigest.pipeline.dedupe import (
    ArticleCandidate,
    canonicalize_url,
    compute_content_hash,
    is_new,
)
from newsdigest.pipeline.rank import rank_stories, score_story_with_reason
from newsdigest.pipeline.summarize import summarize_article
from newsdigest.pipeline.weekly import build_rollup_digest
from newsdigest.sources.feeds import fetch_feed
from newsdigest.sources.loader import add_source_to_db, sync_sources_from_yaml
from newsdigest.sources.url_safety import ResolverFn
from newsdigest.sources.web_scraper import fetch_web_source

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class RunStats:
    """Counters recorded into job_runs.stats for every pipeline execution."""

    sources_checked: int = 0
    sources_not_modified: int = 0
    sources_failed: int = 0
    entries_seen: int = 0
    new_articles: int = 0
    extracted_ok: int = 0
    extracted_rss_fallback: int = 0
    extracted_failed: int = 0
    summarized_ok: int = 0
    summarized_failed: int = 0
    rejected_summaries: int = 0
    budget_skipped: int = 0
    clusters_formed: int = 0
    digest_items: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_estimate: float = 0.0
    delivery_status: str = "skipped"

    def merge(self, other: "RunStats") -> None:
        """Accumulate counters from another user's run into a global batch summary."""
        self.sources_checked += other.sources_checked
        self.sources_not_modified += other.sources_not_modified
        self.sources_failed += other.sources_failed
        self.entries_seen += other.entries_seen
        self.new_articles += other.new_articles
        self.extracted_ok += other.extracted_ok
        self.extracted_rss_fallback += other.extracted_rss_fallback
        self.extracted_failed += other.extracted_failed
        self.summarized_ok += other.summarized_ok
        self.summarized_failed += other.summarized_failed
        self.rejected_summaries += other.rejected_summaries
        self.budget_skipped += other.budget_skipped
        self.clusters_formed += other.clusters_formed
        self.digest_items += other.digest_items
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.cost_estimate += other.cost_estimate
        if other.delivery_status == "failed":
            self.delivery_status = "failed"
        elif other.delivery_status == "sent" and self.delivery_status != "failed":
            self.delivery_status = "sent"
        elif self.delivery_status == "skipped":
            self.delivery_status = other.delivery_status


def _build_default_llm_client(settings: Settings) -> LLMClient:
    """Instantiate the configured LLM summarizer and faithfulness judge."""
    provider_name = settings.llm_provider.lower()
    if provider_name == "openai":
        provider = OpenAIProvider(
            api_key=settings.llm_api_key,
            model=settings.llm_model,
            reasoning_effort=settings.llm_reasoning_effort,
        )
        judge_model = settings.llm_judge_model or settings.llm_model
        judge_provider = (
            provider
            if judge_model == settings.llm_model
            else OpenAIProvider(
                api_key=settings.llm_api_key,
                model=judge_model,
                reasoning_effort=settings.llm_reasoning_effort,
            )
        )
    else:
        raise ValueError(f"Unsupported LLM_PROVIDER: {settings.llm_provider}")
    return LLMClient(
        provider=provider,
        prompt_version=settings.prompt_version,
        judge_provider=judge_provider,
        max_input_chars=settings.llm_max_input_chars,
    )


def _build_default_embedder(settings: Settings) -> EmbeddingClient | None:
    if not settings.llm_api_key:
        return None
    if settings.llm_provider.lower() == "openai":
        return OpenAIEmbeddingClient(
            api_key=settings.llm_api_key,
            model=settings.embedding_model,
        )
    return None


def _ensure_default_user(session: Session, settings: Settings) -> User:
    """Ensure a CLI fallback user row exists when syncing sources.yaml."""
    user = session.get(User, settings.default_user_id)
    if user is not None:
        return user
    user = User(
        id=settings.default_user_id,
        email=settings.email_to or f"cli-user-{settings.default_user_id}@localhost",
        password_hash="!cli-disabled",
        summary_style=settings.summary_style,
        max_items=settings.max_articles_per_run,
    )
    session.add(user)
    session.flush()
    return user


def _record_source_failure(source: Source, settings: Settings, now: datetime) -> None:
    """Increment failure count and apply exponential backoff when threshold is reached."""
    source.consecutive_failures += 1
    if source.consecutive_failures >= settings.source_failure_threshold:
        exponent = source.consecutive_failures - settings.source_failure_threshold
        backoff_hours = min(24, 2**exponent)
        source.status = "failing"
        source.next_retry_at = now + timedelta(hours=backoff_hours)


def _fetch_and_store_articles(
    session: Session,
    user_id: int,
    settings: Settings,
    http_client: httpx.Client,
    extractor: Extractor,
    stats: RunStats,
    tracer: DigestTracer,
    url_resolver: ResolverFn = socket.getaddrinfo,
    lookback_hours: int | None = None,
    max_entries_per_source: int = 8,
) -> None:
    """Fetch eligible feeds (active or due failing sources) and store deduplicated articles."""
    now = utc_now()
    cutoff = (
        now - timedelta(hours=lookback_hours)
        if lookback_hours is not None and lookback_hours > 0
        else None
    )
    sources = session.scalars(
        select(Source).where(
            Source.user_id == user_id,
            or_(
                Source.status == "active",
                (Source.status == "failing")
                & (Source.next_retry_at.is_(None) | (Source.next_retry_at <= now)),
            ),
        )
    ).all()

    for source in sources:
        stats.sources_checked += 1
        with tracer.span(
            "fetch_feed",
            input_data={"source": source.name, "feed_url": source.feed_url, "type": source.type},
            metadata={"source_id": source.id},
        ) as fetch_span:
            if source.type == "web":
                feed_res = fetch_web_source(
                    source=source,
                    http_client=http_client,
                    user_agent=settings.user_agent,
                    timeout=settings.http_timeout_seconds,
                    resolver=url_resolver,
                )
            else:
                feed_res = fetch_feed(
                    source=source,
                    http_client=http_client,
                    user_agent=settings.user_agent,
                    timeout=settings.http_timeout_seconds,
                )
            fetch_span.set_io(
                output_data={
                    "status": feed_res.status,
                    "entries": len(feed_res.entries),
                    "error": feed_res.error,
                }
            )
        source.last_checked_at = now

        if feed_res.status == "not_modified":
            stats.sources_not_modified += 1
            source.consecutive_failures = 0
            source.next_retry_at = None
            if source.status == "failing":
                source.status = "active"
            continue

        if feed_res.status == "error":
            stats.sources_failed += 1
            _record_source_failure(source, settings, now)
            continue

        source.consecutive_failures = 0
        source.next_retry_at = None
        if source.status == "failing":
            source.status = "active"
        source.etag = feed_res.etag
        source.last_modified = feed_res.last_modified

        new_for_source = 0
        for entry in feed_res.entries:
            if new_for_source >= max_entries_per_source:
                break
            if cutoff is not None and entry.published_at is not None:
                pub = (
                    entry.published_at
                    if entry.published_at.tzinfo is not None
                    else entry.published_at.replace(tzinfo=UTC)
                )
                if pub < cutoff:
                    continue
            stats.entries_seen += 1
            canon_url = canonicalize_url(entry.url)

            quick_candidate = ArticleCandidate(
                source_id=source.id,
                guid=entry.guid,
                canonical_url=canon_url,
                content_hash="__pending__",
            )
            if not is_new(quick_candidate, session):
                continue

            with tracer.span(
                "extract",
                input_data={"url": entry.url, "title": entry.title},
                metadata={"source_id": source.id},
            ) as extract_span:
                extracted = extract_with_fallback(
                    url=entry.url,
                    title=entry.title,
                    extractor=extractor,
                    http_client=http_client,
                    user_agent=settings.user_agent,
                    timeout=settings.http_timeout_seconds,
                    rss_content=entry.rss_content,
                    rss_summary=entry.rss_summary,
                )
                extract_span.set_io(
                    output_data={
                        "status": extracted.status,
                        "chars": len(extracted.text or ""),
                    }
                )
            content_hash = compute_content_hash(
                extracted.title or entry.title,
                extracted.text,
            )
            full_candidate = ArticleCandidate(
                source_id=source.id,
                guid=entry.guid,
                canonical_url=canon_url,
                content_hash=content_hash,
            )
            if not is_new(full_candidate, session):
                continue

            if extracted.status == "ok":
                stats.extracted_ok += 1
            elif extracted.status == "rss_fallback":
                stats.extracted_rss_fallback += 1
            else:
                stats.extracted_failed += 1

            article = Article(
                source_id=source.id,
                guid=entry.guid,
                url=entry.url,
                canonical_url=canon_url,
                title=(extracted.title or entry.title)[:500],
                published_at=entry.published_at,
                fetched_at=utc_now(),
                content_hash=content_hash,
                extracted_text=extracted.text,
                extraction_status=extracted.status,
            )
            session.add(article)
            session.flush()
            stats.new_articles += 1
            new_for_source += 1


def _get_unsent_articles(
    session: Session,
    user_id: int,
    candidate_limit: int,
    lookback_hours: int | None = None,
) -> list[tuple[Article, Source]]:
    """Return unsent daily articles ordered by source weight and recency."""
    sent_article_ids = (
        select(DigestItem.article_id)
        .join(Digest, DigestItem.digest_id == Digest.id)
        .where(
            Digest.user_id == user_id,
            Digest.digest_type == "daily",
            Digest.status == "sent",
        )
    )
    stmt = (
        select(Article, Source)
        .join(Source, Article.source_id == Source.id)
        .where(Source.user_id == user_id, ~Article.id.in_(sent_article_ids))
    )
    if lookback_hours is not None and lookback_hours > 0:
        cutoff = utc_now() - timedelta(hours=lookback_hours)
        stmt = stmt.where(func.coalesce(Article.published_at, Article.fetched_at) >= cutoff)
    stmt = stmt.order_by(
        Source.weight.desc(),
        Article.published_at.desc().nullslast(),
        Article.id.desc(),
    ).limit(candidate_limit)
    return [(row[0], row[1]) for row in session.execute(stmt).all()]


def _deliver_channel(
    session: Session,
    user: User,
    digest: Digest,
    payload: DigestPayload,
    channel: str,
    recipient: str,
    deliverer: Deliverer,
) -> str:
    """Idempotently deliver a digest over a single channel and record the Delivery row."""
    idempotency_key = f"{user.id}:{channel}:{digest.id}"
    existing = session.scalar(
        select(Delivery).where(
            Delivery.idempotency_key == idempotency_key,
            Delivery.status == "sent",
        )
    )
    if existing is not None:
        return "skipped"

    result = deliverer.send(
        digest=payload,
        recipient=recipient,
        idempotency_key=idempotency_key,
    )
    session.add(
        Delivery(
            digest_id=digest.id,
            channel=channel,
            status=result.status,
            provider_message_id=result.provider_message_id,
            error=result.error,
            sent_at=utc_now() if result.status == "sent" else None,
            idempotency_key=idempotency_key,
        )
    )
    return result.status


def resolve_email_recipients(user: User, settings: Settings) -> list[str]:
    """Combine primary recipient (EMAIL_TO override or user.email) and extra broadcast list."""
    raw_primary = settings.email_to.strip() if settings.email_to.strip() else user.email
    combined = [*parse_recipient_list(raw_primary), *(user.extra_email_recipients or [])]
    seen: set[str] = set()
    recipients: list[str] = []
    for addr in combined:
        cleaned = addr.strip()
        low = cleaned.lower()
        if cleaned and not low.endswith("@localhost") and low not in seen:
            seen.add(low)
            recipients.append(cleaned)
    return recipients


def deliver_digest_for_user(
    session: Session,
    user: User,
    digest: Digest,
    payload: DigestPayload,
    settings: Settings,
    http_client: httpx.Client,
    deliverer: Deliverer | None = None,
) -> str:
    """Send a digest across all enabled channels for a user and update digest.status."""
    channel_statuses: list[str] = []
    recipients = resolve_email_recipients(user, settings)
    recipient_str = ",".join(recipients)

    if deliverer is not None:
        target = recipient_str or (settings.email_to or user.email)
        channel_statuses.append(
            _deliver_channel(
                session, user, digest, payload, deliverer.channel, target, deliverer
            )
        )
    else:
        if user.email_enabled and recipient_str:
            provider_name = settings.email_provider.strip().lower()
            email_deliv: Deliverer | None = None
            if (
                provider_name in ("smtp", "gmail")
                and settings.smtp_username.strip()
                and settings.smtp_password.strip()
            ):
                custom_sender = (
                    settings.email_from
                    if settings.email_from != "onboarding@resend.dev"
                    else ""
                )
                email_deliv = SMTPDeliverer(
                    host=settings.smtp_host,
                    port=settings.smtp_port,
                    username=settings.smtp_username,
                    password=settings.smtp_password,
                    sender=custom_sender,
                )
            elif settings.resend_api_key.strip():
                email_deliv = ResendEmailDeliverer(
                    api_key=settings.resend_api_key,
                    sender=settings.email_from,
                )
            if email_deliv is not None:
                channel_statuses.append(
                    _deliver_channel(
                        session, user, digest, payload, "email", recipient_str, email_deliv
                    )
                )
        if user.telegram_enabled and user.telegram_chat_id and settings.telegram_bot_token:
            tg_deliv = TelegramDeliverer(
                bot_token=settings.telegram_bot_token,
                http_client=http_client,
                timeout=settings.http_timeout_seconds,
            )
            channel_statuses.append(
                _deliver_channel(
                    session,
                    user,
                    digest,
                    payload,
                    "telegram",
                    user.telegram_chat_id,
                    tg_deliv,
                )
            )

    if "sent" in channel_statuses:
        digest.status = "sent"
        return "sent"
    if "failed" in channel_statuses:
        digest.status = "failed"
        return "failed"
    if "skipped" in channel_statuses:
        digest.status = "sent"
        return "skipped"
    digest.status = "pending"
    return "skipped"


def check_and_send_health_alert(
    session: Session,
    user: User,
    settings: Settings,
    http_client: httpx.Client,
) -> bool:
    """Alert via Telegram if runs failed or yielded zero items for 3 consecutive run days."""
    if not user.telegram_chat_id or not settings.telegram_bot_token:
        return False

    recent_runs = session.scalars(
        select(JobRun)
        .where(JobRun.user_id == user.id, JobRun.status != "running")
        .order_by(JobRun.started_at.desc(), JobRun.id.desc())
        .limit(30)
    ).all()

    by_day: dict[str, JobRun] = {}
    for jr in recent_runs:
        day_key = jr.started_at.strftime("%Y-%m-%d")
        if day_key not in by_day:
            by_day[day_key] = jr
        if len(by_day) == 3:
            break

    if len(by_day) < 3:
        return False

    latest_days = list(by_day.values())
    if any(bool((jr.stats or {}).get("health_alert_sent")) for jr in latest_days[:1]):
        return False

    unhealthy = all(
        jr.status == "failed" or str((jr.stats or {}).get("delivery_status")) in ("empty", "failed")
        for jr in latest_days
    )
    if not unhealthy:
        return False

    from newsdigest.delivery.telegram import TELEGRAM_API_BASE

    try:
        resp = http_client.post(
            f"{TELEGRAM_API_BASE}/bot{settings.telegram_bot_token}/sendMessage",
            json={
                "chat_id": user.telegram_chat_id,
                "text": (
                    "⚠️ News Digest Health Alert: Your last 3 days of runs failed or "
                    "delivered 0 items. Check your Sources and Job Runs in the dashboard."
                ),
            },
            timeout=10.0,
        )
        return resp.status_code < 400
    except httpx.HTTPError as exc:
        logger.warning("Failed sending 3-day health alert to Telegram: %s", exc)
        return False


def _finalize_job_run(
    session: Session,
    job_run: JobRun,
    user: User,
    stats: RunStats,
    settings: Settings,
    http_client: httpx.Client,
    dry_run: bool,
) -> None:
    """Persist JobRun status/stats and send 3-day Telegram health alert if warranted."""
    job_run.finished_at = utc_now()
    if stats.delivery_status == "failed":
        job_run.status = "failed"
    elif stats.sources_failed > 0:
        job_run.status = "partial"
    else:
        job_run.status = "ok"
    job_run.stats = asdict(stats)
    session.flush()
    if not dry_run and check_and_send_health_alert(session, user, settings, http_client):
        job_run.stats = {**job_run.stats, "health_alert_sent": True}
        session.flush()


def is_user_due(user: User, now_utc: datetime | None = None) -> tuple[bool, str]:
    """Return (is_due, local_date_str) based on auto_schedule_enabled, timezone, and digest_time."""
    if not user.auto_schedule_enabled:
        return False, ""
    ref = now_utc or utc_now()
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=UTC)
    try:
        tz = ZoneInfo(user.timezone or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        tz = ZoneInfo("UTC")
    local_now = ref.astimezone(tz)
    local_date = local_now.strftime("%Y-%m-%d")
    if user.last_scheduled_digest_date == local_date:
        return False, local_date
    try:
        hh_str, mm_str = (user.digest_time or "06:00").split(":", 1)
        target_minutes = int(hh_str) * 60 + int(mm_str)
    except ValueError:
        target_minutes = 6 * 60
    now_minutes = local_now.hour * 60 + local_now.minute
    return now_minutes >= target_minutes, local_date


def _run_user_pipeline(
    session: Session,
    user: User,
    settings: Settings,
    http_client: httpx.Client,
    extractor: Extractor,
    llm_client: LLMClient | None,
    embedder: EmbeddingClient | None,
    deliverer: Deliverer | None,
    tracer: DigestTracer,
    dry_run: bool,
    limit_override: int | None,
    verify: bool,
    lookback_hours: int | None = None,
    url_resolver: ResolverFn = socket.getaddrinfo,
) -> RunStats:
    """Execute ingestion, LangGraph summarization, clustering, ranking, and delivery."""
    stats = RunStats()
    run_started = datetime.now(UTC)
    requested_limit = limit_override if limit_override is not None else user.max_items
    item_limit = min(requested_limit, settings.max_articles_per_run)
    candidate_pool_limit = (
        min(item_limit * 2, item_limit + 4) if embedder is not None else item_limit
    )

    job_run = JobRun(user_id=user.id, started_at=run_started, status="running", stats={})
    session.add(job_run)
    session.flush()

    with tracer.span(
        "pipeline_run",
        input_data={"user_id": user.id, "dry_run": dry_run, "limit": item_limit},
        metadata={"user_id": user.id, "dry_run": dry_run},
    ) as root_span:
        trace_url = tracer.get_trace_url()
        if trace_url:
            logger.info("Langfuse trace: %s", trace_url)
        effective_lookback = (
            lookback_hours if lookback_hours is not None else user.daily_lookback_hours
        )
        _fetch_and_store_articles(
            session=session,
            user_id=user.id,
            settings=settings,
            http_client=http_client,
            extractor=extractor,
            stats=stats,
            tracer=tracer,
            url_resolver=url_resolver,
            lookback_hours=effective_lookback,
        )

        unsent_pairs = _get_unsent_articles(
            session,
            user_id=user.id,
            candidate_limit=candidate_pool_limit,
            lookback_hours=effective_lookback,
        )
        if not unsent_pairs:
            digest = Digest(
                user_id=user.id,
                period_start=run_started,
                period_end=utc_now(),
                status="empty",
            )
            session.add(digest)
            stats.delivery_status = "empty"
            _finalize_job_run(session, job_run, user, stats, settings, http_client, dry_run)
            return stats

        active_llm = llm_client
        candidates: list[StoryCandidate] = []

        def _get_or_build_llm() -> LLMClient:
            nonlocal active_llm
            if active_llm is None:
                active_llm = _build_default_llm_client(settings)
            return active_llm

        for article, source in unsent_pairs:
            if stats.cost_estimate >= settings.max_run_cost_usd:
                stats.budget_skipped += 1
                continue

            summary = summarize_article(
                session=session,
                article=article,
                source=source,
                llm_client=active_llm,
                llm_factory=_get_or_build_llm,
                model_name=settings.llm_model,
                prompt_version=settings.prompt_version,
                style=user.summary_style or settings.summary_style,
                tracer=tracer,
                verify=verify,
                faithfulness_threshold=settings.faithfulness_threshold,
            )
            if summary.status == "ok":
                stats.summarized_ok += 1
            elif summary.status == "rejected":
                stats.rejected_summaries += 1
            else:
                stats.summarized_failed += 1
            stats.input_tokens += summary.input_tokens
            stats.output_tokens += summary.output_tokens
            stats.cost_estimate += summary.cost_estimate
            candidates.append(StoryCandidate(article=article, source=source, summary=summary))

        if not candidates:
            digest = Digest(
                user_id=user.id,
                period_start=run_started,
                period_end=utc_now(),
                status="empty",
            )
            session.add(digest)
            stats.delivery_status = "empty"
            _finalize_job_run(session, job_run, user, stats, settings, http_client, dry_run)
            return stats

        with tracer.span(
            "cluster",
            input_data={"candidate_count": len(candidates)},
            metadata={"candidate_count": len(candidates)},
        ) as cluster_span:
            if embedder is not None and len(candidates) > 1:
                ensure_article_embeddings(
                    session, [c.article for c in candidates], embedder=embedder
                )
                stories = group_articles_into_stories(
                    session=session,
                    user_id=user.id,
                    candidates=candidates,
                    similarity_threshold=settings.cluster_similarity_threshold,
                    time_window_hours=settings.cluster_time_window_hours,
                    persist_clusters=not dry_run,
                )
                stats.clusters_formed = sum(1 for s in stories if s.cluster_size > 1)
            else:
                stories = [StoryGroup(primary=c, members=[c]) for c in candidates]
            cluster_span.set_io(
                output_data={
                    "stories": len(stories),
                    "clusters_formed": stats.clusters_formed,
                }
            )

        ranked_stories = rank_stories(stories, max_items=item_limit, user=user)
        entries: list[DigestEntry] = []
        reasons: list[str] = []
        for story in ranked_stories:
            _, why = score_story_with_reason(story, user=user)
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
            period_start=run_started,
            period_end=utc_now(),
            digest_type="daily",
            status=(
                "dry_run"
                if dry_run
                else ("awaiting_approval" if user.require_digest_approval else "pending")
            ),
        )
        session.add(digest)
        session.flush()

        for position, (story, why) in enumerate(zip(ranked_stories, reasons, strict=True), start=1):
            for member in story.members:
                session.add(
                    DigestItem(
                        digest_id=digest.id,
                        article_id=member.article.id,
                        cluster_id=story.cluster_id,
                        position=position,
                        why_this_item=why,
                    )
                )
        stats.digest_items = len(entries)

        payload = compose_digest(digest_id=digest.id, entries=entries, generated_at=utc_now())

        with tracer.span(
            "deliver",
            input_data={"digest_id": digest.id, "items": len(entries), "dry_run": dry_run},
            metadata={"digest_id": digest.id, "items": len(entries)},
        ) as deliver_span:
            if dry_run:
                stats.delivery_status = "dry_run"
                print(payload.text_body)
            elif user.require_digest_approval:
                start_pending_approval(
                    session=session, user_id=user.id, kind="digest", target_id=digest.id
                )
                stats.delivery_status = "awaiting_approval"
                if user.telegram_chat_id and settings.telegram_bot_token:
                    from newsdigest.delivery.telegram import TELEGRAM_API_BASE

                    try:
                        http_client.post(
                            f"{TELEGRAM_API_BASE}/bot{settings.telegram_bot_token}/sendMessage",
                            json={
                                "chat_id": user.telegram_chat_id,
                                "text": (
                                    f"Digest #{digest.id} ({len(entries)} items) is ready.\n"
                                    "Approve sending?"
                                ),
                                "reply_markup": {
                                    "inline_keyboard": [
                                        [
                                            {
                                                "text": "✅ Approve & Send",
                                                "callback_data": f"hitl:digest:{digest.id}:yes",
                                            },
                                            {
                                                "text": "❌ Reject",
                                                "callback_data": f"hitl:digest:{digest.id}:no",
                                            },
                                        ]
                                    ]
                                },
                            },
                            timeout=10.0,
                        )
                    except httpx.HTTPError as exc:
                        logger.warning("Failed sending Telegram digest approval prompt: %s", exc)
            else:
                stats.delivery_status = deliver_digest_for_user(
                    session=session,
                    user=user,
                    digest=digest,
                    payload=payload,
                    settings=settings,
                    http_client=http_client,
                    deliverer=deliverer,
                )
            deliver_span.set_io(output_data={"delivery_status": stats.delivery_status})

        _finalize_job_run(session, job_run, user, stats, settings, http_client, dry_run)
        root_span.set_io(output_data=job_run.stats)
    return stats


def run(
    user_id: int | None = None,
    dry_run: bool = False,
    limit: int | None = None,
    settings: Settings | None = None,
    session_factory: sessionmaker[Session] | None = None,
    http_client: httpx.Client | None = None,
    extractor: Extractor | None = None,
    llm_client: LLMClient | None = None,
    embedder: EmbeddingClient | None = None,
    deliverer: Deliverer | None = None,
    sync_yaml: bool = True,
    verify: bool = True,
    weekly: bool = False,
    user_email: str | None = None,
    due_only: bool = False,
    lookback_hours: int | None = None,
    lookback_days: int | None = None,
    now_utc: datetime | None = None,
    url_resolver: ResolverFn | None = None,
) -> RunStats:
    """Execute one full digest pipeline run for one user or all registered users."""
    cfg = settings or get_settings()

    if session_factory is None:
        engine = build_engine(cfg.database_url)
        if cfg.database_url.startswith("sqlite"):
            init_db(engine)
        session_factory = create_session_factory(engine)

    active_extractor = extractor or TrafilaturaExtractor()
    active_embedder = embedder if embedder is not None else _build_default_embedder(cfg)
    tracer = DigestTracer(cfg)
    total_stats = RunStats()

    try:
        with session_scope(session_factory) as session:
            if sync_yaml and cfg.sources_file.exists():
                default_user = _ensure_default_user(session, cfg)
                added, updated = sync_sources_from_yaml(
                    session, cfg.sources_file, user_id=default_user.id
                )
                logger.info("Synced sources.yaml: added=%d updated=%d", added, updated)

            if user_id is not None:
                target_user = session.get(User, user_id)
                if target_user is None:
                    raise ValueError(f"User {user_id} not found")
                users = [target_user]
            elif user_email is not None:
                norm_email = user_email.strip().lower()
                target_user = session.scalar(select(User).where(User.email == norm_email))
                if target_user is None:
                    raise ValueError(f"User {norm_email} not found")
                users = [target_user]
            else:
                users = list(session.scalars(select(User).order_by(User.id.asc())).all())
                if not users:
                    users = [_ensure_default_user(session, cfg)]

            effective_days = lookback_days if lookback_days is not None else (7 if weekly else None)
            client_ctx = nullcontext(http_client) if http_client is not None else httpx.Client()
            with client_ctx as active_http:
                for user in users:
                    local_date = ""
                    if due_only and effective_days is None:
                        due, local_date = is_user_due(user, now_utc=now_utc)
                        if not due:
                            continue

                    if effective_days is not None:
                        w_res = build_rollup_digest(
                            session=session,
                            user=user,
                            lookback_days=effective_days,
                            max_items=(
                                limit
                                if limit is not None
                                else (
                                    min(10, user.max_items)
                                    if effective_days == 7
                                    else user.max_items
                                )
                            ),
                            similarity_threshold=cfg.cluster_similarity_threshold,
                            dry_run=dry_run,
                        )
                        w_stats = RunStats(digest_items=w_res.item_count)
                        if w_res.item_count == 0:
                            w_stats.delivery_status = "empty"
                        elif dry_run:
                            w_stats.delivery_status = "dry_run"
                            print(w_res.payload.text_body)
                        else:
                            w_stats.delivery_status = deliver_digest_for_user(
                                session=session,
                                user=user,
                                digest=w_res.digest,
                                payload=w_res.payload,
                                settings=cfg,
                                http_client=active_http,
                                deliverer=deliverer,
                            )
                        total_stats.merge(w_stats)
                        continue

                    user_stats = _run_user_pipeline(
                        session=session,
                        user=user,
                        settings=cfg,
                        http_client=active_http,
                        extractor=active_extractor,
                        llm_client=llm_client,
                        embedder=active_embedder,
                        deliverer=deliverer,
                        tracer=tracer,
                        dry_run=dry_run,
                        limit_override=limit,
                        verify=verify,
                        lookback_hours=lookback_hours,
                        url_resolver=url_resolver or socket.getaddrinfo,
                    )
                    if (
                        due_only
                        and not dry_run
                        and local_date
                        and user_stats.delivery_status != "failed"
                    ):
                        user.last_scheduled_digest_date = local_date
                    total_stats.merge(user_stats)
    finally:
        tracer.flush()

    return total_stats


def _configure_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    )


def main(argv: list[str] | None = None) -> int:
    """CLI entry point supporting `run_digest [--dry-run] [--limit N]` and `add-source`."""
    args_list = list(sys.argv[1:] if argv is None else argv)
    settings = get_settings()
    _configure_logging(settings.log_level)

    if args_list and args_list[0] == "add-source":
        add_parser = argparse.ArgumentParser(prog="run_digest add-source")
        add_parser.add_argument("--name", required=True, help="Display name of the source")
        add_parser.add_argument("--url", required=True, help="RSS or Atom feed URL")
        parsed_add = add_parser.parse_args(args_list[1:])

        engine = build_engine(settings.database_url)
        if settings.database_url.startswith("sqlite"):
            init_db(engine)
        sf = create_session_factory(engine)
        with session_scope(sf) as session:
            default_user = _ensure_default_user(session, settings)
            src, created = add_source_to_db(
                session, name=parsed_add.name, feed_url=parsed_add.url, user_id=default_user.id
            )
            action = "Added" if created else "Already exists"
            print(f"{action}: [{src.id}] {src.name} -> {src.feed_url}")
        return 0

    run_parser = argparse.ArgumentParser(description="Run the news digest pipeline.")
    run_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the digest to stdout without sending email or Telegram.",
    )
    run_parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Max new articles to summarize and include in this run.",
    )
    run_parser.add_argument(
        "--sources",
        type=Path,
        default=None,
        help="Optional path to sources YAML file.",
    )
    run_parser.add_argument(
        "--weekly",
        action="store_true",
        help="Generate a 7-day top-stories weekly roll-up digest from the archive.",
    )
    run_parser.add_argument(
        "--days",
        type=int,
        default=None,
        help="Generate an archive roll-up digest for the last N days (e.g. 1, 2, 7, 30).",
    )
    run_parser.add_argument(
        "--lookback-hours",
        type=int,
        default=None,
        help="Override max article age in hours for daily unsent selection (e.g. 24, 48).",
    )
    run_parser.add_argument(
        "--user-id",
        type=int,
        default=None,
        help="Run pipeline for a single user ID.",
    )
    run_parser.add_argument(
        "--email",
        type=str,
        default=None,
        help="Run pipeline for a single user email.",
    )
    run_parser.add_argument(
        "--due-only",
        action="store_true",
        help="Only run for users whose auto_schedule_enabled is true and digest_time is due.",
    )
    parsed_run = run_parser.parse_args(args_list)
    if parsed_run.sources is not None:
        settings = settings.model_copy(update={"sources_file": parsed_run.sources})

    stats = run(
        user_id=parsed_run.user_id,
        dry_run=parsed_run.dry_run,
        limit=parsed_run.limit,
        settings=settings,
        weekly=parsed_run.weekly,
        user_email=parsed_run.email,
        due_only=parsed_run.due_only,
        lookback_hours=parsed_run.lookback_hours,
        lookback_days=parsed_run.days,
    )
    logger.info("Run finished: %s", asdict(stats))
    return 1 if stats.delivery_status == "failed" else 0


if __name__ == "__main__":
    raise SystemExit(main())
