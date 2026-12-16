"""Digest history, detail view, weekly roll-up, HITL approval, and manual run-now."""

from dataclasses import asdict
from typing import Annotated

import httpx
from fastapi import APIRouter, Body, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from newsdigest.api.deps import (
    get_app_settings,
    get_current_user,
    get_db,
    get_http_client,
    get_session_factory,
)
from newsdigest.api.schemas import (
    ApprovalActionResponse,
    DigestDetailOut,
    DigestItemOut,
    DigestSummaryOut,
    RollupRequest,
    RunNowRequest,
    RunNowResponse,
)
from newsdigest.bot.approval_graph import resume_approval
from newsdigest.config import Settings
from newsdigest.db.models import (
    Article,
    ClusterArticle,
    Digest,
    DigestItem,
    Feedback,
    Source,
    Summary,
    User,
)
from newsdigest.jobs.run_digest import deliver_digest_for_user, run
from newsdigest.pipeline.compose import DigestEntry, build_digest_entry, compose_digest
from newsdigest.pipeline.weekly import build_rollup_digest, title_prefix_for_digest_type

router = APIRouter(prefix="/digests", tags=["digests"])


def _load_digest_entries(
    db: Session,
    digest: Digest,
    user_id: int,
) -> tuple[list[DigestItemOut], list[DigestEntry]]:
    rows = db.execute(
        select(DigestItem, Article, Source)
        .join(Article, DigestItem.article_id == Article.id)
        .join(Source, Article.source_id == Source.id)
        .where(DigestItem.digest_id == digest.id)
        .order_by(DigestItem.position.asc(), DigestItem.id.asc())
    ).all()

    article_ids = [row[1].id for row in rows]
    ratings_by_article: dict[int, int] = {}
    if article_ids:
        fb_rows = db.scalars(
            select(Feedback).where(
                Feedback.user_id == user_id,
                Feedback.article_id.in_(article_ids),
            )
        ).all()
        ratings_by_article = {fb.article_id: fb.rating for fb in fb_rows}

    cluster_ids = {row[0].cluster_id for row in rows if row[0].cluster_id is not None}
    cluster_sources: dict[int, list[tuple[bool, str]]] = {}
    cluster_primary_article: dict[int, int] = {}
    if cluster_ids:
        ca_rows = db.execute(
            select(ClusterArticle, Source.name)
            .join(Article, ClusterArticle.article_id == Article.id)
            .join(Source, Article.source_id == Source.id)
            .where(ClusterArticle.cluster_id.in_(cluster_ids))
        ).all()
        for ca_row in ca_rows:
            ca, s_name = ca_row[0], str(ca_row[1])
            cluster_sources.setdefault(ca.cluster_id, []).append((ca.is_primary, s_name))
            if ca.is_primary:
                cluster_primary_article[ca.cluster_id] = ca.article_id

    seen_positions: set[int] = set()
    out_items: list[DigestItemOut] = []
    compose_entries: list[DigestEntry] = []

    for row in rows:
        digest_item, article, source = row[0], row[1], row[2]
        if (
            digest_item.cluster_id is not None
            and digest_item.cluster_id in cluster_primary_article
            and article.id != cluster_primary_article[digest_item.cluster_id]
        ):
            continue
        if digest_item.position in seen_positions:
            continue
        seen_positions.add(digest_item.position)

        summary = db.scalar(
            select(Summary)
            .where(Summary.article_id == article.id)
            .order_by(Summary.id.desc())
        )
        also_covered_by: list[str] = []
        if digest_item.cluster_id is not None:
            for is_primary, peer_name in cluster_sources.get(digest_item.cluster_id, []):
                if not is_primary and peer_name != source.name and peer_name not in also_covered_by:
                    also_covered_by.append(peer_name)

        out_items.append(
            DigestItemOut(
                article_id=article.id,
                position=digest_item.position,
                source_name=source.name,
                title=article.title,
                url=article.url,
                headline=(summary.headline if summary and summary.headline else article.title),
                bullets=list(summary.bullets) if summary else [],
                why_it_matters=summary.why_it_matters if summary else "",
                topics=list(summary.topics) if summary else [],
                importance=summary.importance if summary else 1,
                summary_status=summary.status if summary else "failed",
                faithfulness_score=summary.faithfulness_score if summary else None,
                also_covered_by=also_covered_by,
                cluster_id=digest_item.cluster_id,
                why_this_item=digest_item.why_this_item,
                user_rating=ratings_by_article.get(article.id),
            )
        )
        compose_entries.append(
            build_digest_entry(
                article=article,
                source=source,
                summary=summary,
                also_covered_by=also_covered_by,
                cluster_id=digest_item.cluster_id,
                why_this_item=digest_item.why_this_item,
            )
        )

    return out_items, compose_entries


@router.get("", response_model=list[DigestSummaryOut])
def list_digests(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[DigestSummaryOut]:
    """Return all digests belonging to the current user (newest first)."""
    rows = db.execute(
        select(Digest, func.count(func.distinct(DigestItem.position)))
        .outerjoin(DigestItem, DigestItem.digest_id == Digest.id)
        .where(Digest.user_id == current_user.id)
        .group_by(Digest.id)
        .order_by(Digest.id.desc())
        .limit(50)
    ).all()

    return [
        DigestSummaryOut(
            id=row[0].id,
            period_start=row[0].period_start,
            period_end=row[0].period_end,
            digest_type=row[0].digest_type,
            status=row[0].status,
            item_count=int(row[1]),
            created_at=row[0].created_at,
        )
        for row in rows
    ]


@router.get("/{digest_id}", response_model=DigestDetailOut)
def get_digest(
    digest_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DigestDetailOut:
    """Return one digest with its ordered items, cluster peers, summaries, and feedback."""
    digest = db.scalar(
        select(Digest).where(Digest.id == digest_id, Digest.user_id == current_user.id)
    )
    if digest is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Digest not found.")

    items, _ = _load_digest_entries(db, digest, current_user.id)
    return DigestDetailOut(
        id=digest.id,
        period_start=digest.period_start,
        period_end=digest.period_end,
        digest_type=digest.digest_type,
        status=digest.status,
        item_count=len(items),
        created_at=digest.created_at,
        items=items,
    )


@router.post("/run-now", response_model=RunNowResponse)
def run_digest_now(
    request: Request,
    payload: Annotated[RunNowRequest | None, Body()] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    session_factory: sessionmaker[Session] = Depends(get_session_factory),
    settings: Settings = Depends(get_app_settings),
) -> RunNowResponse:
    """Trigger an immediate digest run for the authenticated user."""
    user_id = current_user.id
    db.commit()

    stats = run(
        user_id=user_id,
        dry_run=False,
        settings=settings,
        session_factory=session_factory,
        http_client=getattr(request.app.state, "http_client", None),
        extractor=getattr(request.app.state, "extractor", None),
        llm_client=getattr(request.app.state, "llm_client", None),
        embedder=getattr(request.app.state, "embedder", None),
        deliverer=getattr(request.app.state, "deliverer", None),
        sync_yaml=False,
        lookback_hours=payload.lookback_hours if payload is not None else None,
        url_resolver=getattr(request.app.state, "url_resolver", None),
    )
    return RunNowResponse(status=stats.delivery_status, stats=asdict(stats))


def _create_and_deliver_rollup(
    lookback_days: int,
    request: Request,
    current_user: User,
    db: Session,
    http_client: httpx.Client,
    settings: Settings,
) -> DigestSummaryOut:
    res = build_rollup_digest(
        session=db,
        user=current_user,
        lookback_days=lookback_days,
        max_items=min(10, current_user.max_items) if lookback_days == 7 else current_user.max_items,
        similarity_threshold=settings.cluster_similarity_threshold,
    )
    if res.item_count > 0 and not current_user.require_digest_approval:
        deliver_digest_for_user(
            session=db,
            user=current_user,
            digest=res.digest,
            payload=res.payload,
            settings=settings,
            http_client=http_client,
            deliverer=getattr(request.app.state, "deliverer", None),
        )
    elif res.item_count > 0 and current_user.require_digest_approval:
        res.digest.status = "awaiting_approval"

    db.flush()
    return DigestSummaryOut(
        id=res.digest.id,
        period_start=res.digest.period_start,
        period_end=res.digest.period_end,
        digest_type=res.digest.digest_type,
        status=res.digest.status,
        item_count=res.item_count,
        created_at=res.digest.created_at,
    )


@router.post("/rollup", response_model=DigestSummaryOut)
def generate_rollup_digest(
    payload: RollupRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    http_client: httpx.Client = Depends(get_http_client),
    settings: Settings = Depends(get_app_settings),
) -> DigestSummaryOut:
    """Generate a top-stories roll-up digest for any lookback window (1d, 2d, 7d, 30d, etc.)."""
    return _create_and_deliver_rollup(
        lookback_days=payload.lookback_days,
        request=request,
        current_user=current_user,
        db=db,
        http_client=http_client,
        settings=settings,
    )


@router.post("/weekly", response_model=DigestSummaryOut)
def generate_weekly_digest(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    http_client: httpx.Client = Depends(get_http_client),
    settings: Settings = Depends(get_app_settings),
) -> DigestSummaryOut:
    """Generate a 7-day 'Top Stories of the Week' roll-up digest from the archive."""
    return _create_and_deliver_rollup(
        lookback_days=7,
        request=request,
        current_user=current_user,
        db=db,
        http_client=http_client,
        settings=settings,
    )


@router.post("/{digest_id}/approve", response_model=ApprovalActionResponse)
def approve_digest(
    digest_id: int,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    http_client: httpx.Client = Depends(get_http_client),
    settings: Settings = Depends(get_app_settings),
) -> ApprovalActionResponse:
    """Approve an awaiting_approval digest and deliver it idempotently."""
    digest = db.scalar(
        select(Digest).where(Digest.id == digest_id, Digest.user_id == current_user.id)
    )
    if digest is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Digest not found.")

    resume_approval(
        session=db, user_id=current_user.id, kind="digest", target_id=digest.id, approved=True
    )
    _, entries = _load_digest_entries(db, digest, current_user.id)
    title_prefix = title_prefix_for_digest_type(digest.digest_type)
    payload = compose_digest(digest.id, entries, digest.created_at, title_prefix=title_prefix)
    delivery_status = deliver_digest_for_user(
        session=db,
        user=current_user,
        digest=digest,
        payload=payload,
        settings=settings,
        http_client=http_client,
        deliverer=getattr(request.app.state, "deliverer", None),
    )
    return ApprovalActionResponse(kind="digest", target_id=digest.id, status=delivery_status)


@router.post("/{digest_id}/reject", response_model=ApprovalActionResponse)
def reject_digest(
    digest_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ApprovalActionResponse:
    """Reject an awaiting_approval digest without sending."""
    digest = db.scalar(
        select(Digest).where(Digest.id == digest_id, Digest.user_id == current_user.id)
    )
    if digest is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Digest not found.")
    final_status = resume_approval(
        session=db, user_id=current_user.id, kind="digest", target_id=digest.id, approved=False
    )
    return ApprovalActionResponse(kind="digest", target_id=digest.id, status=final_status)
