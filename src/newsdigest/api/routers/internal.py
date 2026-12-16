"""Internal scheduled runner endpoint and user job-run history."""

import hmac
from dataclasses import asdict

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, sessionmaker

from newsdigest.api.deps import (
    get_app_settings,
    get_current_user,
    get_db,
    get_session_factory,
)
from newsdigest.api.schemas import (
    JobRunOut,
    QualityDashboardResponse,
    QualityDigestPoint,
    QualityRunPoint,
    RunNowResponse,
)
from newsdigest.config import Settings
from newsdigest.db.models import Digest, DigestItem, JobRun, Source, Summary, User
from newsdigest.jobs.run_digest import run

router = APIRouter(tags=["internal"])


@router.post("/internal/run", response_model=RunNowResponse)
def trigger_internal_run(
    request: Request,
    due_only: bool = False,
    x_internal_run_secret: str | None = Header(default=None, alias="X-Internal-Run-Secret"),
    session_factory: sessionmaker[Session] = Depends(get_session_factory),
    settings: Settings = Depends(get_app_settings),
) -> RunNowResponse:
    """Trigger the multi-user pipeline from an external scheduler using a shared secret."""
    expected = settings.internal_run_secret
    if not expected or not x_internal_run_secret or not hmac.compare_digest(
        x_internal_run_secret, expected
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid or missing internal run secret.",
        )

    stats = run(
        user_id=None,
        dry_run=False,
        settings=settings,
        session_factory=session_factory,
        http_client=getattr(request.app.state, "http_client", None),
        extractor=getattr(request.app.state, "extractor", None),
        llm_client=getattr(request.app.state, "llm_client", None),
        embedder=getattr(request.app.state, "embedder", None),
        deliverer=getattr(request.app.state, "deliverer", None),
        sync_yaml=False,
        due_only=due_only,
        url_resolver=getattr(request.app.state, "url_resolver", None),
    )
    return RunNowResponse(status=stats.delivery_status, stats=asdict(stats))


@router.get("/job-runs", response_model=list[JobRunOut])
def list_job_runs(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[JobRunOut]:
    """Return recent pipeline job runs visible to the authenticated user."""
    runs = db.scalars(
        select(JobRun)
        .where(or_(JobRun.user_id == current_user.id, JobRun.user_id.is_(None)))
        .order_by(JobRun.id.desc())
        .limit(30)
    ).all()
    return [
        JobRunOut(
            id=jr.id,
            user_id=jr.user_id,
            started_at=jr.started_at,
            finished_at=jr.finished_at,
            status=jr.status,
            stats=jr.stats,
        )
        for jr in runs
    ]


@router.get("/quality-metrics", response_model=QualityDashboardResponse)
def get_quality_metrics(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> QualityDashboardResponse:
    """Return faithfulness, cost, and source failure metrics for the Quality Dashboard."""
    runs = list(
        reversed(
            db.scalars(
                select(JobRun)
                .where(or_(JobRun.user_id == current_user.id, JobRun.user_id.is_(None)))
                .order_by(JobRun.id.desc())
                .limit(30)
            ).all()
        )
    )

    run_points: list[QualityRunPoint] = []
    total_cost = 0.0
    total_checked = 0
    total_failed = 0
    for jr in runs:
        st = jr.stats or {}
        cost = float(st.get("cost_estimate") or 0.0)
        checked = int(st.get("sources_checked") or 0)
        failed = int(st.get("sources_failed") or 0)
        total_cost += cost
        total_checked += checked
        total_failed += failed
        fail_pct = round((failed / checked) * 100.0, 1) if checked > 0 else 0.0
        run_points.append(
            QualityRunPoint(
                run_id=jr.id,
                started_at=jr.started_at,
                status=jr.status,
                cost_usd=round(cost, 6),
                summarized_ok=int(st.get("summarized_ok") or 0),
                rejected_summaries=int(st.get("rejected_summaries") or 0),
                sources_checked=checked,
                sources_failed=failed,
                failure_rate_pct=fail_pct,
            )
        )

    digests = list(
        reversed(
            db.scalars(
                select(Digest)
                .where(Digest.user_id == current_user.id, Digest.status != "empty")
                .order_by(Digest.id.desc())
                .limit(20)
            ).all()
        )
    )

    digest_points: list[QualityDigestPoint] = []
    all_faithfulness: list[float] = []
    for dig in digests:
        article_ids = list(
            db.scalars(
                select(DigestItem.article_id).where(DigestItem.digest_id == dig.id)
            ).all()
        )
        scores: list[float] = []
        ok_cnt = 0
        rej_cnt = 0
        for aid in article_ids:
            summ = db.scalar(
                select(Summary).where(Summary.article_id == aid).order_by(Summary.id.desc())
            )
            if summ is None:
                continue
            if summ.status == "ok":
                ok_cnt += 1
            elif summ.status == "rejected":
                rej_cnt += 1
            if summ.faithfulness_score is not None:
                pct = round(float(summ.faithfulness_score) * 100.0, 1)
                scores.append(pct)
                all_faithfulness.append(pct)
        avg_d = round(sum(scores) / len(scores), 1) if scores else None
        digest_points.append(
            QualityDigestPoint(
                digest_id=dig.id,
                created_at=dig.created_at,
                digest_type=dig.digest_type,
                avg_faithfulness_pct=avg_d,
                ai_ok_count=ok_cnt,
                extractive_fallback_count=rej_cnt,
            )
        )

    sources = db.scalars(select(Source).where(Source.user_id == current_user.id)).all()
    rss_sources = sum(1 for s in sources if s.type != "web")
    web_sources = sum(1 for s in sources if s.type == "web")
    failing_sources = sum(1 for s in sources if s.status == "failing")

    avg_faith = (
        round(sum(all_faithfulness) / len(all_faithfulness), 1) if all_faithfulness else None
    )
    avg_fail_pct = round((total_failed / total_checked) * 100.0, 1) if total_checked > 0 else 0.0

    return QualityDashboardResponse(
        avg_faithfulness_pct=avg_faith,
        total_cost_usd=round(total_cost, 6),
        avg_failure_rate_pct=avg_fail_pct,
        total_runs=len(run_points),
        total_sources=len(sources),
        rss_sources=rss_sources,
        web_sources=web_sources,
        failing_sources=failing_sources,
        runs=run_points,
        digests=digest_points,
    )
