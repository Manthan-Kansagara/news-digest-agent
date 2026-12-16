"""Summarization orchestration using LangGraph verification and content-hash caching."""

import logging
from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from newsdigest.db.models import Article, Source, Summary
from newsdigest.llm.client import LLMClient
from newsdigest.llm.schemas import ArticleInput
from newsdigest.observability.tracing import DigestTracer
from newsdigest.pipeline.graph import build_summary_graph, run_summary_graph

logger = logging.getLogger(__name__)


def _find_cached_summary(
    session: Session,
    article: Article,
    model: str,
    prompt_version: str,
) -> Summary | None:
    """Reuse an existing Summary for the same article or identical content_hash."""
    direct = session.scalar(
        select(Summary).where(
            Summary.article_id == article.id,
            Summary.model == model,
            Summary.prompt_version == prompt_version,
        )
    )
    if direct is not None:
        return direct

    return session.scalar(
        select(Summary)
        .join(Article, Summary.article_id == Article.id)
        .where(
            Article.content_hash == article.content_hash,
            Summary.model == model,
            Summary.prompt_version == prompt_version,
            Summary.status == "ok",
        )
    )


def summarize_article(
    session: Session,
    article: Article,
    source: Source,
    llm_client: LLMClient | None = None,
    llm_factory: Callable[[], LLMClient] | None = None,
    model_name: str = "",
    prompt_version: str = "summary_v2",
    style: str = "concise",
    tracer: DigestTracer | None = None,
    verify: bool = True,
    faithfulness_threshold: float = 0.75,
) -> Summary:
    """Run LangGraph summarize -> verify -> retry -> fallback, or return cached Summary."""
    active_model = llm_client.provider.model_name if llm_client else model_name
    active_prompt = llm_client.prompt_version if llm_client else prompt_version

    cached = _find_cached_summary(
        session, article, model=active_model, prompt_version=active_prompt
    )
    if cached is not None:
        if cached.article_id == article.id:
            return cached
        cloned = Summary(
            article_id=article.id,
            model=active_model,
            prompt_version=active_prompt,
            headline=cached.headline,
            bullets=list(cached.bullets),
            why_it_matters=cached.why_it_matters,
            topics=list(cached.topics),
            importance=cached.importance,
            faithfulness_score=cached.faithfulness_score,
            status=cached.status,
            input_tokens=0,
            output_tokens=0,
            cost_estimate=0.0,
        )
        session.add(cloned)
        session.flush()
        return cloned

    if article.extraction_status == "failed" or not article.extracted_text:
        summary = Summary(
            article_id=article.id,
            model=active_model,
            prompt_version=active_prompt,
            headline=article.title[:90],
            bullets=[],
            why_it_matters="",
            topics=[],
            importance=1,
            faithfulness_score=None,
            status="insufficient_text",
        )
        session.add(summary)
        session.flush()
        return summary

    client = llm_client or (llm_factory() if llm_factory is not None else None)
    if client is None:
        raise ValueError("Either llm_client or llm_factory must be provided.")

    published_str = article.published_at.isoformat() if article.published_at else "unknown"
    article_input = ArticleInput(
        title=article.title,
        source_name=source.name,
        published_at=published_str,
        text=article.extracted_text,
    )

    graph = build_summary_graph(llm_client=client, tracer=tracer, verify=verify)
    final_state = run_summary_graph(
        graph=graph,
        article=article_input,
        style=style,
        prompt_version=active_prompt,
        retry_prompt_version="summary_v2",
        max_retries=1,
        faithfulness_threshold=faithfulness_threshold,
    )

    status = final_state["status"]
    judge_res = final_state["judge_result"]
    faithfulness = judge_res.output.score if judge_res is not None else None
    summary_res = final_state["summary_result"]

    if status == "ok" and summary_res is not None:
        summary = Summary(
            article_id=article.id,
            model=active_model,
            prompt_version=active_prompt,
            headline=summary_res.output.headline or article.title[:90],
            bullets=summary_res.output.bullets,
            why_it_matters=summary_res.output.why_it_matters,
            topics=summary_res.output.topics,
            importance=summary_res.output.importance,
            faithfulness_score=faithfulness,
            status="ok",
            input_tokens=final_state["input_tokens"],
            output_tokens=final_state["output_tokens"],
            cost_estimate=final_state["cost_estimate"],
        )
    else:
        # Never expose an unverified/rejected AI summary; fallback to title + extractive snippet.
        if status == "rejected":
            logger.warning(
                "Summary rejected by faithfulness judge for article_id=%s (score=%s)",
                article.id,
                faithfulness,
            )
        snippet = final_state["extractive_snippet"]
        summary = Summary(
            article_id=article.id,
            model=active_model,
            prompt_version=active_prompt,
            headline=article.title[:90],
            bullets=[snippet] if snippet and status == "rejected" else [],
            why_it_matters="",
            topics=[],
            importance=1,
            faithfulness_score=faithfulness,
            status=status,
            input_tokens=final_state["input_tokens"],
            output_tokens=final_state["output_tokens"],
            cost_estimate=final_state["cost_estimate"],
        )

    session.add(summary)
    session.flush()
    return summary
