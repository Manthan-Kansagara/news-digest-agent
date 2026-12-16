"""FastMCP server with per-user read tools and approval-gated write tools."""

import argparse
import hmac
import socket
from typing import Any

from fastmcp import FastMCP
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from newsdigest.config import Settings, get_settings
from newsdigest.db.models import Article, Digest, DigestItem, Source, Summary, User
from newsdigest.db.session import build_engine, create_session_factory, init_db, session_scope
from newsdigest.llm.client import LLMClient
from newsdigest.llm.embeddings import EmbeddingClient, OpenAIEmbeddingClient
from newsdigest.llm.providers.openai_provider import OpenAIProvider
from newsdigest.pipeline.rag import ask_archive, hybrid_retrieve
from newsdigest.sources.url_safety import ResolverFn, validate_public_url


class MCPPermissionError(PermissionError):
    """Raised with HTTP-403 semantics when a write tool lacks a valid approval_reference."""

    status_code = 403


def _resolve_session_factory(
    settings: Settings,
    session_factory: sessionmaker[Session] | None = None,
) -> sessionmaker[Session]:
    if session_factory is not None:
        return session_factory
    engine = build_engine(settings.database_url)
    if settings.database_url.startswith("sqlite"):
        init_db(engine)
    return create_session_factory(engine)


def _require_user(session: Session, user_id: int) -> User:
    user = session.get(User, user_id)
    if user is None:
        raise ValueError(f"User {user_id} not found.")
    return user


def _verify_approval_reference(approval_reference: str, settings: Settings) -> None:
    expected = settings.mcp_approval_secret
    provided = approval_reference.strip()
    if not provided or not expected or not hmac.compare_digest(provided, expected):
        raise MCPPermissionError(
            "403 Forbidden: a valid approval_reference is required for write tools."
        )


def list_sources_tool(
    user_id: int | None = None,
    settings: Settings | None = None,
    session_factory: sessionmaker[Session] | None = None,
) -> list[dict[str, Any]]:
    """List feed sources owned by the given user."""
    cfg = settings or get_settings()
    uid = user_id if user_id is not None else cfg.mcp_default_user_id
    sf = _resolve_session_factory(cfg, session_factory)

    with session_scope(sf) as session:
        _require_user(session, uid)
        rows = session.scalars(
            select(Source).where(Source.user_id == uid).order_by(Source.id.asc())
        ).all()
        return [
            {
                "id": src.id,
                "name": src.name,
                "feed_url": src.feed_url,
                "status": src.status,
                "consecutive_failures": src.consecutive_failures,
                "weight": src.weight,
            }
            for src in rows
        ]


def get_today_digest_tool(
    user_id: int | None = None,
    settings: Settings | None = None,
    session_factory: sessionmaker[Session] | None = None,
) -> dict[str, Any]:
    """Return the user's latest digest items with summaries, links, and reasons."""
    cfg = settings or get_settings()
    uid = user_id if user_id is not None else cfg.mcp_default_user_id
    sf = _resolve_session_factory(cfg, session_factory)

    with session_scope(sf) as session:
        _require_user(session, uid)
        latest = session.scalar(
            select(Digest)
            .where(Digest.user_id == uid, Digest.status != "empty")
            .order_by(Digest.id.desc())
        )
        if latest is None:
            return {"digest_id": None, "status": "empty", "items": []}

        rows = session.execute(
            select(DigestItem, Article, Source)
            .join(Article, DigestItem.article_id == Article.id)
            .join(Source, Article.source_id == Source.id)
            .where(DigestItem.digest_id == latest.id, Source.user_id == uid)
            .order_by(DigestItem.position.asc(), DigestItem.id.asc())
        ).all()

        seen_pos: set[int] = set()
        items: list[dict[str, Any]] = []
        for row in rows:
            di, art, src = row[0], row[1], row[2]
            if di.position in seen_pos:
                continue
            seen_pos.add(di.position)
            summary = session.scalar(
                select(Summary)
                .where(Summary.article_id == art.id)
                .order_by(Summary.id.desc())
            )
            items.append(
                {
                    "position": di.position,
                    "article_id": art.id,
                    "source": src.name,
                    "title": art.title,
                    "url": art.url,
                    "headline": summary.headline if summary else art.title,
                    "bullets": list(summary.bullets) if summary else [],
                    "why_it_matters": summary.why_it_matters if summary else "",
                    "why_this_item": di.why_this_item,
                }
            )
        return {
            "digest_id": latest.id,
            "digest_type": latest.digest_type,
            "status": latest.status,
            "items": items,
        }


def search_articles_tool(
    query: str,
    user_id: int | None = None,
    limit: int = 8,
    settings: Settings | None = None,
    session_factory: sessionmaker[Session] | None = None,
    embedder: EmbeddingClient | None = None,
) -> list[dict[str, Any]]:
    """Search the user's news archive using hybrid vector + full-text RRF retrieval."""
    cfg = settings or get_settings()
    uid = user_id if user_id is not None else cfg.mcp_default_user_id
    sf = _resolve_session_factory(cfg, session_factory)

    active_embedder = embedder
    if active_embedder is None and cfg.llm_api_key:
        active_embedder = OpenAIEmbeddingClient(
            api_key=cfg.llm_api_key, model=cfg.embedding_model
        )

    with session_scope(sf) as session:
        _require_user(session, uid)
        results = hybrid_retrieve(
            session=session,
            user_id=uid,
            query=query,
            embedder=active_embedder,
            top_k=limit,
        )
        return [
            {
                "article_id": r.article_id,
                "title": r.title,
                "source": r.source_name,
                "url": r.url,
                "rrf_score": round(r.rrf_score, 5),
                "snippet": r.snippet[:400],
            }
            for r in results
        ]


def ask_archive_tool(
    question: str,
    user_id: int | None = None,
    settings: Settings | None = None,
    session_factory: sessionmaker[Session] | None = None,
    llm_client: LLMClient | None = None,
    embedder: EmbeddingClient | None = None,
) -> dict[str, Any]:
    """Answer a question grounded in the user's news archive with citations or abstain."""
    cfg = settings or get_settings()
    uid = user_id if user_id is not None else cfg.mcp_default_user_id
    sf = _resolve_session_factory(cfg, session_factory)

    active_llm = llm_client
    if active_llm is None:
        provider = OpenAIProvider(
            api_key=cfg.llm_api_key,
            model=cfg.llm_model,
            reasoning_effort=cfg.llm_reasoning_effort,
        )
        active_llm = LLMClient(provider=provider, max_input_chars=cfg.llm_max_input_chars)

    active_embedder = embedder
    if active_embedder is None and cfg.llm_api_key:
        active_embedder = OpenAIEmbeddingClient(
            api_key=cfg.llm_api_key, model=cfg.embedding_model
        )

    with session_scope(sf) as session:
        _require_user(session, uid)
        res = ask_archive(
            session=session,
            user_id=uid,
            question=question,
            llm_client=active_llm,
            embedder=active_embedder,
            top_k=cfg.rag_top_k,
        )
        return {
            "abstained": res.abstained,
            "answer": res.answer,
            "citations": [
                {
                    "article_id": c.article_id,
                    "title": c.title,
                    "url": c.url,
                    "source_name": c.source_name,
                }
                for c in res.citations
            ],
        }


def add_source_tool(
    name: str,
    url: str,
    approval_reference: str = "",
    user_id: int | None = None,
    settings: Settings | None = None,
    session_factory: sessionmaker[Session] | None = None,
    resolver: ResolverFn = socket.getaddrinfo,
) -> dict[str, Any]:
    """Add an SSRF-validated source (requires valid approval_reference; 403 otherwise)."""
    cfg = settings or get_settings()
    _verify_approval_reference(approval_reference, cfg)

    uid = user_id if user_id is not None else cfg.mcp_default_user_id
    safe_url = validate_public_url(url, resolver=resolver)
    sf = _resolve_session_factory(cfg, session_factory)

    with session_scope(sf) as session:
        _require_user(session, uid)
        existing = session.scalar(
            select(Source).where(Source.user_id == uid, Source.feed_url == safe_url)
        )
        if existing is not None:
            return {"id": existing.id, "name": existing.name, "status": existing.status}

        source = Source(
            user_id=uid,
            name=name.strip(),
            feed_url=safe_url,
            status="active",
        )
        session.add(source)
        session.flush()
        return {
            "id": source.id,
            "name": source.name,
            "feed_url": source.feed_url,
            "status": "active",
        }


def pause_source_tool(
    source_id: int,
    approval_reference: str = "",
    user_id: int | None = None,
    settings: Settings | None = None,
    session_factory: sessionmaker[Session] | None = None,
) -> dict[str, Any]:
    """Pause a source (requires valid approval_reference; 403 otherwise)."""
    cfg = settings or get_settings()
    _verify_approval_reference(approval_reference, cfg)

    uid = user_id if user_id is not None else cfg.mcp_default_user_id
    sf = _resolve_session_factory(cfg, session_factory)

    with session_scope(sf) as session:
        _require_user(session, uid)
        source = session.scalar(
            select(Source).where(Source.id == source_id, Source.user_id == uid)
        )
        if source is None:
            raise ValueError(f"Source {source_id} not found for user {uid}.")
        source.status = "paused"
        session.flush()
        return {"id": source.id, "name": source.name, "status": source.status}


mcp = FastMCP(name="news-digest-agent")


@mcp.tool
def list_sources(user_id: int | None = None) -> list[dict[str, Any]]:
    """List the user's configured news feed sources."""
    return list_sources_tool(user_id=user_id)


@mcp.tool
def get_today_digest(user_id: int | None = None) -> dict[str, Any]:
    """Get the user's latest news digest with AI summaries and source links."""
    return get_today_digest_tool(user_id=user_id)


@mcp.tool
def search_articles(query: str, user_id: int | None = None, limit: int = 8) -> list[dict[str, Any]]:
    """Search stored news articles by keywords and semantic similarity."""
    return search_articles_tool(query=query, user_id=user_id, limit=limit)


@mcp.tool
def ask_archive_question(question: str, user_id: int | None = None) -> dict[str, Any]:
    """Ask a question about past news in the archive and receive cited answers."""
    return ask_archive_tool(question=question, user_id=user_id)


@mcp.tool
def add_source(
    name: str,
    url: str,
    approval_reference: str = "",
    user_id: int | None = None,
) -> dict[str, Any]:
    """Add a new feed source. Requires a valid approval_reference (403 if missing)."""
    return add_source_tool(
        name=name,
        url=url,
        approval_reference=approval_reference,
        user_id=user_id,
    )


@mcp.tool
def pause_source(
    source_id: int,
    approval_reference: str = "",
    user_id: int | None = None,
) -> dict[str, Any]:
    """Pause an existing feed source. Requires a valid approval_reference (403 if missing)."""
    return pause_source_tool(
        source_id=source_id,
        approval_reference=approval_reference,
        user_id=user_id,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the News Digest FastMCP server.")
    parser.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8001)
    args = parser.parse_args()

    if args.transport == "http":
        mcp.run(transport="http", host=args.host, port=args.port)
    else:
        mcp.run()


if __name__ == "__main__":
    main()
