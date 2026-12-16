"""Telegram webhook update handlers for commands, HITL approvals, /ask RAG, and feedback."""

import logging
import socket
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from newsdigest.bot.approval_graph import resume_approval, start_pending_approval
from newsdigest.config import Settings
from newsdigest.db.models import (
    Article,
    Digest,
    DigestItem,
    Feedback,
    Source,
    Summary,
    User,
)
from newsdigest.delivery.telegram import TELEGRAM_API_BASE, split_telegram_message
from newsdigest.llm.client import LLMClient
from newsdigest.llm.embeddings import EmbeddingClient, OpenAIEmbeddingClient
from newsdigest.llm.providers.openai_provider import OpenAIProvider
from newsdigest.pipeline.compose import DigestEntry, build_digest_entry, compose_digest
from newsdigest.pipeline.rag import ask_archive
from newsdigest.pipeline.weekly import build_rollup_digest
from newsdigest.sources.discovery import FeedDiscoveryError, discover_and_preview_feed
from newsdigest.sources.url_safety import ResolverFn, UnsafeURLError

logger = logging.getLogger(__name__)


def _send_telegram_text(
    http_client: httpx.Client,
    bot_token: str,
    chat_id: str,
    text: str,
    reply_markup: dict[str, Any] | None = None,
) -> None:
    if not bot_token:
        return
    url = f"{TELEGRAM_API_BASE}/bot{bot_token}/sendMessage"
    chunks = split_telegram_message(text)
    for idx, chunk in enumerate(chunks):
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "text": chunk,
            "disable_web_page_preview": True,
        }
        if reply_markup is not None and idx == len(chunks) - 1:
            payload["reply_markup"] = reply_markup
        try:
            http_client.post(url, json=payload, timeout=10.0)
        except httpx.HTTPError as exc:
            logger.warning("Failed sending Telegram reply to %s: %s", chat_id, exc)


def _answer_callback(
    http_client: httpx.Client,
    bot_token: str,
    callback_id: str,
    text: str,
) -> None:
    if not bot_token or not callback_id:
        return
    url = f"{TELEGRAM_API_BASE}/bot{bot_token}/answerCallbackQuery"
    try:
        http_client.post(
            url,
            json={"callback_query_id": callback_id, "text": text},
            timeout=10.0,
        )
    except httpx.HTTPError as exc:
        logger.warning("Failed answering Telegram callback %s: %s", callback_id, exc)


def _handle_hitl_callback(
    parts: list[str],
    user: User,
    chat_id: str,
    callback_id: str,
    db: Session,
    http_client: httpx.Client,
    settings: Settings,
) -> str:
    # Format: hitl:<source|digest>:<target_id>:<yes|no>
    if len(parts) != 4:
        return "ignored"
    kind = parts[1]
    decision = parts[3]
    try:
        target_id = int(parts[2])
    except ValueError:
        return "ignored"

    if kind not in ("source", "digest") or decision not in ("yes", "no"):
        return "ignored"

    approved = decision == "yes"
    final_status = resume_approval(
        session=db,
        user_id=user.id,
        kind=kind,
        target_id=target_id,
        approved=approved,
    )
    if kind == "source":
        msg = (
            f"Source [{target_id}] approved and activated."
            if approved
            else f"Source [{target_id}] rejected (will never fetch)."
        )
    else:
        if approved:
            digest = db.scalar(
                select(Digest).where(Digest.id == target_id, Digest.user_id == user.id)
            )
            if digest is not None:
                from newsdigest.jobs.run_digest import deliver_digest_for_user

                rows = db.execute(
                    select(Article, Source)
                    .join(DigestItem, DigestItem.article_id == Article.id)
                    .join(Source, Article.source_id == Source.id)
                    .where(DigestItem.digest_id == digest.id)
                    .order_by(DigestItem.position.asc())
                ).all()
                entries: list[DigestEntry] = []
                for r in rows:
                    art, src = r[0], r[1]
                    summary = db.scalar(
                        select(Summary)
                        .where(Summary.article_id == art.id)
                        .order_by(Summary.id.desc())
                    )
                    entries.append(build_digest_entry(art, src, summary))
                payload = compose_digest(digest.id, entries, digest.created_at)
                deliver_digest_for_user(
                    session=db,
                    user=user,
                    digest=digest,
                    payload=payload,
                    settings=settings,
                    http_client=http_client,
                )
        msg = (
            f"Digest [{target_id}] approved and sent."
            if approved
            else f"Digest [{target_id}] rejected."
        )
    _answer_callback(http_client, settings.telegram_bot_token, callback_id, final_status.title())
    _send_telegram_text(http_client, settings.telegram_bot_token, chat_id, msg)
    return f"hitl_{kind}_{final_status}"


def _handle_callback_query(
    callback: dict[str, Any],
    db: Session,
    http_client: httpx.Client,
    settings: Settings,
) -> str:
    callback_id = str(callback.get("id") or "")
    data = str(callback.get("data") or "")
    message = callback.get("message") or {}
    chat = message.get("chat") or {}
    chat_id = str(chat.get("id") or "")

    if not chat_id:
        return "ignored"

    user = db.scalar(select(User).where(User.telegram_chat_id == chat_id))
    if user is None:
        _answer_callback(
            http_client, settings.telegram_bot_token, callback_id, "Link account first"
        )
        return "unknown_chat"

    parts = data.split(":")
    if parts and parts[0] == "hitl":
        return _handle_hitl_callback(parts, user, chat_id, callback_id, db, http_client, settings)

    if len(parts) != 3 or parts[0] != "fb":
        _answer_callback(http_client, settings.telegram_bot_token, callback_id, "Unknown action")
        return "ignored"

    try:
        article_id = int(parts[1])
        rating = int(parts[2])
    except ValueError:
        return "ignored"

    if rating not in (1, -1):
        return "ignored"

    owned = db.scalar(
        select(Article.id)
        .join(Source, Article.source_id == Source.id)
        .where(Article.id == article_id, Source.user_id == user.id)
    )
    if owned is None:
        _answer_callback(http_client, settings.telegram_bot_token, callback_id, "Article not found")
        return "forbidden"

    existing = db.scalar(
        select(Feedback).where(Feedback.user_id == user.id, Feedback.article_id == article_id)
    )
    if existing is None:
        db.add(Feedback(user_id=user.id, article_id=article_id, rating=rating))
    else:
        existing.rating = rating
    db.flush()

    label = "Saved 👍" if rating == 1 else "Saved 👎"
    _answer_callback(http_client, settings.telegram_bot_token, callback_id, label)
    return "feedback_saved"


def _handle_start_command(
    text: str,
    chat_id: str,
    db: Session,
    http_client: httpx.Client,
    settings: Settings,
) -> str:
    parts = text.split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        _send_telegram_text(
            http_client,
            settings.telegram_bot_token,
            chat_id,
            "Copy your personal link command (/start <token>) from Settings in the web app.",
        )
        return "start_missing_token"

    token = parts[1].strip()
    user = db.scalar(select(User).where(User.telegram_link_token == token))
    if user is None:
        _send_telegram_text(
            http_client,
            settings.telegram_bot_token,
            chat_id,
            "Invalid or expired link token. Check Settings in the web app.",
        )
        return "invalid_token"

    user.telegram_chat_id = chat_id
    user.telegram_enabled = True
    db.flush()
    _send_telegram_text(
        http_client,
        settings.telegram_bot_token,
        chat_id,
        (
            f"Linked to {user.email}! "
            "Commands: /today, /sources, /add <url>, /pause <id>, /ask <question>"
        ),
    )
    return "linked"


def _handle_today_command(
    user: User,
    chat_id: str,
    db: Session,
    http_client: httpx.Client,
    settings: Settings,
) -> str:
    latest_digest = db.scalar(
        select(Digest)
        .where(Digest.user_id == user.id, Digest.status.in_(["sent", "dry_run", "pending"]))
        .order_by(Digest.id.desc())
    )
    if latest_digest is None:
        _send_telegram_text(
            http_client,
            settings.telegram_bot_token,
            chat_id,
            "No digests yet. Add a source with /add <url> or click Run Now in the dashboard.",
        )
        return "empty"

    rows = db.execute(
        select(Article, Source)
        .join(DigestItem, DigestItem.article_id == Article.id)
        .join(Source, Article.source_id == Source.id)
        .where(DigestItem.digest_id == latest_digest.id)
        .order_by(DigestItem.position.asc())
    ).all()

    if not rows:
        _send_telegram_text(
            http_client, settings.telegram_bot_token, chat_id, "Latest digest is empty."
        )
        return "empty"

    entries: list[DigestEntry] = []
    for row in rows:
        article, source = row[0], row[1]
        summary = db.scalar(
            select(Summary)
            .where(Summary.article_id == article.id)
            .order_by(Summary.id.desc())
        )
        entries.append(build_digest_entry(article, source, summary))

    payload = compose_digest(latest_digest.id, entries, latest_digest.created_at)
    _send_telegram_text(http_client, settings.telegram_bot_token, chat_id, payload.text_body)
    return "sent_today"


def _handle_sources_command(
    user: User,
    chat_id: str,
    db: Session,
    http_client: httpx.Client,
    settings: Settings,
) -> str:
    sources = db.scalars(
        select(Source).where(Source.user_id == user.id).order_by(Source.id.asc())
    ).all()
    if not sources:
        _send_telegram_text(
            http_client,
            settings.telegram_bot_token,
            chat_id,
            "You have no sources yet. Add one with /add <url>.",
        )
        return "no_sources"

    lines = ["Your sources:"]
    for src in sources:
        lines.append(f"[{src.id}] {src.name} — {src.status} (failures: {src.consecutive_failures})")
    _send_telegram_text(http_client, settings.telegram_bot_token, chat_id, "\n".join(lines))
    return "listed_sources"


def _handle_add_command(
    user: User,
    text: str,
    chat_id: str,
    db: Session,
    http_client: httpx.Client,
    settings: Settings,
    resolver: ResolverFn,
) -> str:
    parts = text.split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        _send_telegram_text(
            http_client, settings.telegram_bot_token, chat_id, "Usage: /add https://example.com"
        )
        return "bad_args"

    raw_url = parts[1].strip()
    try:
        preview = discover_and_preview_feed(
            raw_url=raw_url,
            http_client=http_client,
            user_agent=settings.user_agent,
            timeout=settings.http_timeout_seconds,
            resolver=resolver,
        )
    except (UnsafeURLError, FeedDiscoveryError) as exc:
        _send_telegram_text(
            http_client, settings.telegram_bot_token, chat_id, f"Could not add URL: {exc}"
        )
        return "rejected"

    existing = db.scalar(
        select(Source).where(Source.user_id == user.id, Source.feed_url == preview.feed_url)
    )
    if existing is not None:
        _send_telegram_text(
            http_client,
            settings.telegram_bot_token,
            chat_id,
            f"Already subscribed: [{existing.id}] {existing.name} ({existing.status})",
        )
        return "duplicate"

    # Bot-added sources enter pending_approval and wait for LangGraph HITL confirmation.
    source = Source(
        user_id=user.id,
        name=preview.feed_title[:200],
        site_url=preview.site_url,
        feed_url=preview.feed_url,
        status="pending_approval",
    )
    db.add(source)
    db.flush()
    start_pending_approval(session=db, user_id=user.id, kind="source", target_id=source.id)

    titles_block = "\n".join(f"- {t}" for t in preview.latest_titles)
    keyboard = {
        "inline_keyboard": [
            [
                {"text": "✅ Approve", "callback_data": f"hitl:source:{source.id}:yes"},
                {"text": "❌ Reject", "callback_data": f"hitl:source:{source.id}:no"},
            ]
        ]
    }
    _send_telegram_text(
        http_client,
        settings.telegram_bot_token,
        chat_id,
        (
            f"Pending approval [{source.id}] {source.name}\n"
            f"Feed: {source.feed_url}\n"
            f"Latest:\n{titles_block}\n\n"
            "Approve adding this source?"
        ),
        reply_markup=keyboard,
    )
    return "pending_approval"


def _handle_pause_command(
    user: User,
    text: str,
    chat_id: str,
    db: Session,
    http_client: httpx.Client,
    settings: Settings,
) -> str:
    parts = text.split(maxsplit=1)
    if len(parts) < 2:
        _send_telegram_text(http_client, settings.telegram_bot_token, chat_id, "Usage: /pause <id>")
        return "bad_args"

    try:
        source_id = int(parts[1].strip())
    except ValueError:
        _send_telegram_text(
            http_client, settings.telegram_bot_token, chat_id, "Source ID must be a number."
        )
        return "bad_args"

    source = db.scalar(select(Source).where(Source.id == source_id, Source.user_id == user.id))
    if source is None:
        _send_telegram_text(
            http_client, settings.telegram_bot_token, chat_id, f"Source {source_id} not found."
        )
        return "not_found"

    source.status = "paused"
    db.flush()
    _send_telegram_text(
        http_client,
        settings.telegram_bot_token,
        chat_id,
        f"Paused [{source.id}] {source.name}.",
    )
    return "paused"


def _parse_digest_window_days(arg: str) -> int | None:
    cleaned = arg.strip().lower()
    aliases = {
        "24h": 1,
        "1d": 1,
        "day": 1,
        "2d": 2,
        "48h": 2,
        "7d": 7,
        "1w": 7,
        "week": 7,
        "30d": 30,
        "1m": 30,
        "month": 30,
    }
    if cleaned in aliases:
        return aliases[cleaned]
    if cleaned.endswith("d") and cleaned[:-1].isdigit():
        val = int(cleaned[:-1])
        return val if 1 <= val <= 90 else None
    return None


def _handle_digest_window_command(
    user: User,
    text: str,
    chat_id: str,
    db: Session,
    http_client: httpx.Client,
    settings: Settings,
    default_days: int = 7,
) -> str:
    parts = text.split(maxsplit=1)
    days = default_days
    if len(parts) > 1 and parts[1].strip():
        parsed = _parse_digest_window_days(parts[1])
        if parsed is None:
            _send_telegram_text(
                http_client,
                settings.telegram_bot_token,
                chat_id,
                "Usage: /digest 24h | 2d | 7d | 30d (or /week)",
            )
            return "bad_args"
        days = parsed

    res = build_rollup_digest(
        session=db,
        user=user,
        lookback_days=days,
        max_items=min(10, user.max_items) if days == 7 else user.max_items,
        similarity_threshold=settings.cluster_similarity_threshold,
    )
    if res.item_count == 0:
        _send_telegram_text(
            http_client,
            settings.telegram_bot_token,
            chat_id,
            f"No summarized articles found in the last {days} day(s).",
        )
        return "empty"
    _send_telegram_text(http_client, settings.telegram_bot_token, chat_id, res.payload.text_body)
    return f"sent_{days}d"


def _handle_ask_command(
    user: User,
    text: str,
    chat_id: str,
    db: Session,
    http_client: httpx.Client,
    settings: Settings,
    llm_client: LLMClient | None = None,
    embedder: EmbeddingClient | None = None,
) -> str:
    parts = text.split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        _send_telegram_text(
            http_client,
            settings.telegram_bot_token,
            chat_id,
            "Usage: /ask <your question about past news>",
        )
        return "bad_args"

    question = parts[1].strip()
    active_llm = llm_client
    if active_llm is None:
        provider = OpenAIProvider(
            api_key=settings.llm_api_key,
            model=settings.llm_model,
            reasoning_effort=settings.llm_reasoning_effort,
        )
        active_llm = LLMClient(provider=provider, max_input_chars=settings.llm_max_input_chars)

    active_embedder = embedder
    if active_embedder is None and settings.llm_api_key:
        active_embedder = OpenAIEmbeddingClient(
            api_key=settings.llm_api_key,
            model=settings.embedding_model,
        )

    res = ask_archive(
        session=db,
        user_id=user.id,
        question=question,
        llm_client=active_llm,
        embedder=active_embedder,
        top_k=settings.rag_top_k,
    )
    lines = [res.answer]
    if res.citations:
        lines.append("\nSources:")
        for c in res.citations:
            lines.append(f"- {c.source_name}: {c.title} ({c.url})")
    _send_telegram_text(http_client, settings.telegram_bot_token, chat_id, "\n".join(lines))
    return "abstained" if res.abstained else "answered"


def process_telegram_update(
    update: dict[str, Any],
    db: Session,
    http_client: httpx.Client,
    settings: Settings,
    resolver: ResolverFn = socket.getaddrinfo,
    llm_client: LLMClient | None = None,
    embedder: EmbeddingClient | None = None,
) -> str:
    """Route a Telegram webhook Update JSON payload and return a status string."""
    if "callback_query" in update and isinstance(update["callback_query"], dict):
        return _handle_callback_query(update["callback_query"], db, http_client, settings)

    message = update.get("message")
    if not isinstance(message, dict):
        return "ignored"

    text = str(message.get("text") or "").strip()
    chat = message.get("chat") or {}
    chat_id = str(chat.get("id") or "")
    if not text or not chat_id:
        return "ignored"

    if text.startswith("/start"):
        return _handle_start_command(text, chat_id, db, http_client, settings)

    user = db.scalar(select(User).where(User.telegram_chat_id == chat_id))
    if user is None:
        return "ignored_unknown_chat"

    command = text.split(maxsplit=1)[0].split("@")[0].lower()
    if command == "/today":
        return _handle_today_command(user, chat_id, db, http_client, settings)
    if command == "/digest":
        return _handle_digest_window_command(
            user, text, chat_id, db, http_client, settings, default_days=1
        )
    if command == "/week":
        return _handle_digest_window_command(
            user, text, chat_id, db, http_client, settings, default_days=7
        )
    if command == "/sources":
        return _handle_sources_command(user, chat_id, db, http_client, settings)
    if command == "/add":
        return _handle_add_command(user, text, chat_id, db, http_client, settings, resolver)
    if command == "/pause":
        return _handle_pause_command(user, text, chat_id, db, http_client, settings)
    if command == "/ask":
        return _handle_ask_command(
            user, text, chat_id, db, http_client, settings, llm_client=llm_client, embedder=embedder
        )

    _send_telegram_text(
        http_client,
        settings.telegram_bot_token,
        chat_id,
        (
            "Commands: /today, /digest 24h|2d|7d|30d, /week, /sources, "
            "/add <url>, /pause <id>, /ask <question>"
        ),
    )
    return "help"
