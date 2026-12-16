"""Sources CRUD and SSRF-safe feed preview endpoints."""

import socket

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from newsdigest.api.deps import get_app_settings, get_current_user, get_db, get_http_client
from newsdigest.api.schemas import (
    ApprovalActionResponse,
    SourceCreateRequest,
    SourceOut,
    SourcePreviewRequest,
    SourcePreviewResponse,
    SourceUpdateRequest,
)
from newsdigest.bot.approval_graph import resume_approval
from newsdigest.config import Settings
from newsdigest.db.models import (
    Article,
    ClusterArticle,
    DigestItem,
    Feedback,
    Source,
    Summary,
    User,
)
from newsdigest.sources.discovery import FeedDiscoveryError, discover_and_preview_feed
from newsdigest.sources.url_safety import ResolverFn, UnsafeURLError, validate_public_url

router = APIRouter(prefix="/sources", tags=["sources"])


def _get_resolver(request: Request) -> ResolverFn:
    injected: ResolverFn | None = getattr(request.app.state, "url_resolver", None)
    return injected if injected is not None else socket.getaddrinfo


def _to_source_out(source: Source) -> SourceOut:
    return SourceOut(
        id=source.id,
        name=source.name,
        site_url=source.site_url,
        feed_url=source.feed_url,
        type=source.type,
        scrape_selector=source.scrape_selector,
        status=source.status,
        consecutive_failures=source.consecutive_failures,
        last_checked_at=source.last_checked_at,
        next_retry_at=source.next_retry_at,
    )


@router.get("", response_model=list[SourceOut])
def list_sources(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[SourceOut]:
    """List all sources owned by the authenticated user."""
    sources = db.scalars(
        select(Source).where(Source.user_id == current_user.id).order_by(Source.id.desc())
    ).all()
    return [_to_source_out(src) for src in sources]


@router.post("/preview", response_model=SourcePreviewResponse)
def preview_source(
    payload: SourcePreviewRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    http_client: httpx.Client = Depends(get_http_client),
    settings: Settings = Depends(get_app_settings),
) -> SourcePreviewResponse:
    """Validate URL safety (SSRF), discover its RSS/Atom feed, and preview 3 titles."""
    _ = current_user
    resolver = _get_resolver(request)
    try:
        preview = discover_and_preview_feed(
            raw_url=payload.url,
            http_client=http_client,
            user_agent=settings.user_agent,
            timeout=settings.http_timeout_seconds,
            resolver=resolver,
            scrape_selector=payload.scrape_selector,
        )
    except UnsafeURLError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except FeedDiscoveryError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return SourcePreviewResponse(
        site_url=preview.site_url,
        feed_url=preview.feed_url,
        feed_title=preview.feed_title,
        latest_titles=preview.latest_titles,
        source_type=preview.source_type,
        scrape_selector=preview.scrape_selector,
    )


@router.post("", response_model=SourceOut, status_code=status.HTTP_201_CREATED)
def create_source(
    payload: SourceCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SourceOut:
    """Create a new feed source after enforcing SSRF validation and per-user limits."""
    resolver = _get_resolver(request)
    try:
        safe_feed_url = validate_public_url(payload.feed_url, resolver=resolver)
        safe_site_url = (
            validate_public_url(payload.site_url, resolver=resolver)
            if payload.site_url
            else None
        )
    except UnsafeURLError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    count = db.scalar(
        select(func.count(Source.id)).where(Source.user_id == current_user.id)
    ) or 0
    if count >= 50:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Maximum source limit (50) reached.",
        )

    existing = db.scalar(
        select(Source).where(Source.user_id == current_user.id, Source.feed_url == safe_feed_url)
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You are already subscribed to this feed.",
        )

    clean_selector = payload.scrape_selector.strip() if payload.scrape_selector else None
    source = Source(
        user_id=current_user.id,
        name=payload.name.strip(),
        site_url=safe_site_url,
        feed_url=safe_feed_url,
        type=payload.source_type,
        scrape_selector=clean_selector or None,
        status="active",
    )
    db.add(source)
    db.flush()
    return _to_source_out(source)


@router.patch("/{source_id}", response_model=SourceOut)
def update_source(
    source_id: int,
    payload: SourceUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SourceOut:
    """Update source name or pause/resume status (owned by current user only)."""
    source = db.scalar(
        select(Source).where(Source.id == source_id, Source.user_id == current_user.id)
    )
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found.")

    if payload.name is not None:
        source.name = payload.name.strip()
    if payload.status is not None:
        source.status = payload.status
        if payload.status == "active":
            source.consecutive_failures = 0
            source.next_retry_at = None

    db.flush()
    return _to_source_out(source)


@router.delete("/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_source(
    source_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Delete a source owned by the authenticated user."""
    source = db.scalar(
        select(Source).where(Source.id == source_id, Source.user_id == current_user.id)
    )
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found.")

    article_ids = select(Article.id).where(Article.source_id == source.id)
    db.execute(delete(Feedback).where(Feedback.article_id.in_(article_ids)))
    db.execute(delete(DigestItem).where(DigestItem.article_id.in_(article_ids)))
    db.execute(delete(ClusterArticle).where(ClusterArticle.article_id.in_(article_ids)))
    db.execute(delete(Summary).where(Summary.article_id.in_(article_ids)))
    db.execute(delete(Article).where(Article.source_id == source.id))
    db.delete(source)
    db.flush()


@router.post("/{source_id}/approve", response_model=ApprovalActionResponse)
def approve_source(
    source_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ApprovalActionResponse:
    """Approve a pending source via LangGraph HITL resume so it can begin fetching."""
    source = db.scalar(
        select(Source).where(Source.id == source_id, Source.user_id == current_user.id)
    )
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found.")
    final_status = resume_approval(
        session=db, user_id=current_user.id, kind="source", target_id=source.id, approved=True
    )
    return ApprovalActionResponse(kind="source", target_id=source.id, status=final_status)


@router.post("/{source_id}/reject", response_model=ApprovalActionResponse)
def reject_source(
    source_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ApprovalActionResponse:
    """Reject a pending source via LangGraph HITL resume so it never fetches."""
    source = db.scalar(
        select(Source).where(Source.id == source_id, Source.user_id == current_user.id)
    )
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found.")
    final_status = resume_approval(
        session=db, user_id=current_user.id, kind="source", target_id=source.id, approved=False
    )
    return ApprovalActionResponse(kind="source", target_id=source.id, status=final_status)
