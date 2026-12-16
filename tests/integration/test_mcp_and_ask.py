"""Integration tests for FastMCP tools, 403 approval gate, /ask, and weekly API."""

import json
import socket

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker
from tests.conftest import FakeDeliverer, FakeLLMProvider

from newsdigest.api.main import create_app
from newsdigest.config import Settings
from newsdigest.db.models import Article, Digest, DigestItem, Source, Summary, User, utc_now
from newsdigest.evals.run_eval import OfflineBoWEmbedder
from newsdigest.llm.client import LLMClient
from newsdigest.mcp_server.server import (
    MCPPermissionError,
    add_source_tool,
    ask_archive_tool,
    get_today_digest_tool,
    list_sources_tool,
    pause_source_tool,
    search_articles_tool,
)


def _public_resolver(host: str, port: int, **_: object) -> list[object]:
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]


def test_fastmcp_read_tools_and_approval_gated_write_tools(
    db_session_factory: sessionmaker[Session],
) -> None:
    settings = Settings(mcp_approval_secret="approved-ref-999")
    embedder = OfflineBoWEmbedder()
    now = utc_now()

    with db_session_factory() as session:
        u1 = User(id=1, email="u1@example.com", password_hash="h")
        u2 = User(id=2, email="u2@example.com", password_hash="h")
        session.add_all([u1, u2])
        session.flush()

        s1 = Source(user_id=1, name="HN", feed_url="https://hn.example/rss")
        s2 = Source(user_id=2, name="Secret", feed_url="https://secret.example/rss")
        session.add_all([s1, s2])
        session.flush()

        a1 = Article(
            source_id=s1.id,
            guid="g1",
            url="https://hn.example/1",
            canonical_url="https://hn.example/1",
            title="FastMCP Integrates With AI Clients",
            fetched_at=now,
            content_hash="h_mcp",
            extracted_text="FastMCP exposes read and approval-gated write tools over stdio.",
            extraction_status="ok",
            embedding=embedder.embed_texts(["FastMCP exposes read and write tools"])[0],
        )
        session.add(a1)
        session.flush()
        session.add(
            Summary(
                article_id=a1.id,
                model="m",
                prompt_version="v2",
                headline="FastMCP exposes archive tools",
                bullets=["Supports stdio and HTTP."],
                status="ok",
                importance=4,
            )
        )
        dig = Digest(user_id=1, period_start=now, period_end=now, status="sent")
        session.add(dig)
        session.flush()
        session.add(
            DigestItem(
                digest_id=dig.id,
                article_id=a1.id,
                position=1,
                why_this_item="importance 4/5",
            )
        )
        session.commit()
        a1_id = a1.id
        s1_id = s1.id

    # Read tools respect per-user isolation
    u1_sources = list_sources_tool(user_id=1, settings=settings, session_factory=db_session_factory)
    u2_sources = list_sources_tool(user_id=2, settings=settings, session_factory=db_session_factory)
    assert len(u1_sources) == 1 and u1_sources[0]["name"] == "HN"
    assert len(u2_sources) == 1 and u2_sources[0]["name"] == "Secret"

    today = get_today_digest_tool(user_id=1, settings=settings, session_factory=db_session_factory)
    assert today["items"][0]["headline"] == "FastMCP exposes archive tools"

    hits = search_articles_tool(
        query="FastMCP tools",
        user_id=1,
        settings=settings,
        session_factory=db_session_factory,
        embedder=embedder,
    )
    assert len(hits) == 1

    rag_json = json.dumps(
        {
            "abstained": False,
            "answer": "FastMCP exposes read and approval-gated write tools.",
            "cited_ids": [a1_id],
        }
    )
    llm_client = LLMClient(provider=FakeLLMProvider([rag_json]), sleep_fn=lambda _: None)
    ask_res = ask_archive_tool(
        question="What does FastMCP expose?",
        user_id=1,
        settings=settings,
        session_factory=db_session_factory,
        llm_client=llm_client,
        embedder=embedder,
    )
    assert not ask_res["abstained"]
    assert ask_res["citations"][0]["article_id"] == a1_id

    # Write tools return 403 (MCPPermissionError) without valid approval_reference
    with pytest.raises(MCPPermissionError) as exc_info:
        add_source_tool(
            name="Blocked",
            url="https://new.example/rss",
            approval_reference="",
            user_id=1,
            settings=settings,
            session_factory=db_session_factory,
            resolver=_public_resolver,
        )
    assert exc_info.value.status_code == 403

    with pytest.raises(MCPPermissionError):
        pause_source_tool(
            source_id=s1_id,
            approval_reference="wrong-token",
            user_id=1,
            settings=settings,
            session_factory=db_session_factory,
        )

    # With valid approval_reference, write tools succeed
    added = add_source_tool(
        name="Approved Feed",
        url="https://approved.example/rss",
        approval_reference="approved-ref-999",
        user_id=1,
        settings=settings,
        session_factory=db_session_factory,
        resolver=_public_resolver,
    )
    assert added["status"] == "active"

    paused = pause_source_tool(
        source_id=s1_id,
        approval_reference="approved-ref-999",
        user_id=1,
        settings=settings,
        session_factory=db_session_factory,
    )
    assert paused["status"] == "paused"


def test_api_ask_approve_source_weekly_and_approve_digest(
    db_session_factory: sessionmaker[Session],
) -> None:
    now = utc_now()
    settings = Settings(jwt_secret_key="test-jwt-secret-key-with-sufficient-length")
    app = create_app(settings)
    deliverer = FakeDeliverer()
    app.state.session_factory = db_session_factory
    app.state.deliverer = deliverer
    app.state.embedder = OfflineBoWEmbedder()

    client = TestClient(app)
    reg = client.post(
        "/auth/register",
        json={"email": "api4@example.com", "password": "Password123!"},
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    user_id = reg.json()["user"]["id"]

    with db_session_factory() as session:
        src = Source(
            user_id=user_id,
            name="Mint",
            feed_url="https://mint.example/rss",
            status="pending_approval",
        )
        session.add(src)
        session.flush()
        art = Article(
            source_id=src.id,
            guid="m1",
            url="https://mint.example/1",
            canonical_url="https://mint.example/1",
            title="UPI hits 17.2B transactions",
            fetched_at=now,
            content_hash="hm1",
            extracted_text="UPI processed 17.2 billion transactions in November.",
            extraction_status="ok",
        )
        session.add(art)
        session.flush()
        session.add(
            Summary(
                article_id=art.id,
                model="m",
                prompt_version="v2",
                headline="UPI hits 17.2B transactions",
                bullets=["17.2B transactions in November."],
                topics=["fintech"],
                importance=5,
                status="ok",
            )
        )
        session.commit()
        src_id = src.id
        art_id = art.id

    # Approve pending source
    app_res = client.post(f"/sources/{src_id}/approve", headers=headers)
    assert app_res.status_code == 200
    assert app_res.json()["status"] == "approved"

    # Ask archive endpoint
    rag_json = json.dumps(
        {
            "abstained": False,
            "answer": "UPI processed 17.2 billion transactions in November.",
            "cited_ids": [art_id],
        }
    )
    app.state.llm_client = LLMClient(provider=FakeLLMProvider([rag_json]), sleep_fn=lambda _: None)
    ask_res = client.post(
        "/ask",
        headers=headers,
        json={"question": "How many UPI transactions in November?"},
    )
    assert ask_res.status_code == 200
    assert not ask_res.json()["abstained"]
    assert len(ask_res.json()["citations"]) == 1

    # Enable require_digest_approval -> weekly digest pauses at awaiting_approval -> approve sends
    client.patch("/settings", headers=headers, json={"require_digest_approval": True})
    weekly_res = client.post("/digests/weekly", headers=headers)
    assert weekly_res.status_code == 200
    assert weekly_res.json()["status"] == "awaiting_approval"
    assert len(deliverer.sent) == 0

    digest_id = weekly_res.json()["id"]
    send_res = client.post(f"/digests/{digest_id}/approve", headers=headers)
    assert send_res.status_code == 200
    assert send_res.json()["status"] == "sent"
    assert len(deliverer.sent) == 1
