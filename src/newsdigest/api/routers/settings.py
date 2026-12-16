"""User settings and article feedback endpoints."""

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from newsdigest.api.deps import get_current_user, get_db
from newsdigest.api.routers.auth import to_user_profile
from newsdigest.api.schemas import (
    FeedbackRequest,
    FeedbackResponse,
    SettingsUpdateRequest,
    UserProfile,
)
from newsdigest.db.models import Article, Feedback, Source, User
from newsdigest.pipeline.personalize import recompute_user_preferences

router = APIRouter(tags=["settings"])


@router.get("/settings", response_model=UserProfile)
def get_settings_route(current_user: User = Depends(get_current_user)) -> UserProfile:
    """Return the authenticated user's settings."""
    return to_user_profile(current_user)


@router.patch("/settings", response_model=UserProfile)
def update_settings_route(
    payload: SettingsUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserProfile:
    """Update the authenticated user's digest and delivery preferences."""
    if payload.timezone is not None:
        tz_name = payload.timezone.strip()
        try:
            ZoneInfo(tz_name)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid timezone: {tz_name}",
            ) from exc
        current_user.timezone = tz_name
    if payload.digest_time is not None:
        current_user.digest_time = payload.digest_time
    if payload.summary_style is not None:
        current_user.summary_style = payload.summary_style
    if payload.max_items is not None:
        current_user.max_items = payload.max_items
    if payload.email_enabled is not None:
        current_user.email_enabled = payload.email_enabled
    if payload.telegram_enabled is not None:
        if payload.telegram_enabled and not current_user.telegram_chat_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Link your Telegram chat first before enabling Telegram delivery.",
            )
        current_user.telegram_enabled = payload.telegram_enabled
    if payload.require_digest_approval is not None:
        current_user.require_digest_approval = payload.require_digest_approval
    if payload.daily_lookback_hours is not None:
        current_user.daily_lookback_hours = (
            None if payload.daily_lookback_hours == 0 else payload.daily_lookback_hours
        )
    if payload.auto_schedule_enabled is not None:
        current_user.auto_schedule_enabled = payload.auto_schedule_enabled
    if payload.extra_email_recipients is not None:
        primary_low = current_user.email.strip().lower()
        seen: set[str] = {primary_low}
        normalized_extras: list[str] = []
        for raw_addr in payload.extra_email_recipients:
            addr = str(raw_addr).strip().lower()
            if addr and addr not in seen:
                seen.add(addr)
                normalized_extras.append(addr)
        current_user.extra_email_recipients = normalized_extras

    db.flush()
    return to_user_profile(current_user)


@router.post("/feedback", response_model=FeedbackResponse)
def submit_feedback(
    payload: FeedbackRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FeedbackResponse:
    """Save or update a thumbs-up (+1) or thumbs-down (-1) rating for an article."""
    owned_article = db.scalar(
        select(Article.id)
        .join(Source, Article.source_id == Source.id)
        .where(Article.id == payload.article_id, Source.user_id == current_user.id)
    )
    if owned_article is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Article not found.")

    existing = db.scalar(
        select(Feedback).where(
            Feedback.user_id == current_user.id,
            Feedback.article_id == payload.article_id,
        )
    )
    if existing is None:
        db.add(
            Feedback(
                user_id=current_user.id,
                article_id=payload.article_id,
                rating=payload.rating,
            )
        )
    else:
        existing.rating = payload.rating

    db.flush()
    recompute_user_preferences(db, current_user)
    return FeedbackResponse(article_id=payload.article_id, rating=payload.rating)
