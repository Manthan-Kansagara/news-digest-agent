"""Unit and integration tests for Telegram message splitting, webhook security, and commands."""

import socket
from pathlib import Path

import httpx
import respx
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from newsdigest.api.main import create_app
from newsdigest.config import Settings
from newsdigest.db.models import Article, Feedback, Source, User, utc_now
from newsdigest.delivery.telegram import (
    TELEGRAM_MAX_CHARS,
    TelegramDeliverer,
    split_telegram_message,
)
from newsdigest.pipeline.compose import DigestEntry, DigestPayload

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def _public_resolver(host: str, port: int, **_: object) -> list[object]:
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]


def test_split_telegram_message_respects_4096_limit() -> None:
    long_text = "\n".join(f"• Headline {i}: " + ("x" * 180) for i in range(40))
    chunks = split_telegram_message(long_text)
    assert len(chunks) >= 2
    assert all(len(c) <= TELEGRAM_MAX_CHARS for c in chunks)
    assert "\n".join(chunks) == long_text


@respx.mock
def test_telegram_deliverer_sends_multiple_chunks() -> None:
    route = respx.post("https://api.telegram.org/botTEST_TOKEN/sendMessage").mock(
        return_value=httpx.Response(200, json={"ok": True, "result": {"message_id": 77}})
    )
    long_text = "\n".join(f"Line {i}: " + ("a" * 100) for i in range(60))
    payload = DigestPayload(
        digest_id=1,
        subject="Digest",
        text_body=long_text,
        html_body="",
        items=[
            DigestEntry(
                article_id=10,
                source_name="HN",
                url="https://example.com/10",
                headline="Big Release",
                bullets=["Fact 1"],
                why_it_matters="",
                status="ok",
            )
        ],
    )
    with httpx.Client() as client:
        deliverer = TelegramDeliverer(bot_token="TEST_TOKEN", http_client=client)
        res = deliverer.send(payload, recipient="999111", idempotency_key="1:telegram:1")

    assert res.status == "sent"
    assert res.provider_message_id == "77"
    assert route.call_count >= 2


@respx.mock
def test_telegram_webhook_secret_linking_commands_and_feedback(
    db_session_factory: sessionmaker[Session],
) -> None:
    settings = Settings(
        telegram_bot_token="BOT_SECRET",
        telegram_webhook_secret="hook-secret-123",
    )
    app = create_app(settings)
    app.state.session_factory = db_session_factory
    app.state.url_resolver = _public_resolver

    with db_session_factory() as session:
        user = User(
            email="tg@example.com",
            password_hash="hash",
            telegram_link_token="link-xyz",
        )
        session.add(user)
        session.flush()
        src = Source(user_id=user.id, name="HN", feed_url="https://hn.example.com/rss")
        session.add(src)
        session.flush()
        art = Article(
            source_id=src.id,
            guid="g1",
            url="https://hn.example.com/1",
            canonical_url="https://hn.example.com/1",
            title="Story 1",
            fetched_at=utc_now(),
            content_hash="h1",
            extracted_text="Body",
            extraction_status="ok",
        )
        session.add(art)
        session.commit()
        src_id = src.id
        art_id = art.id

    respx.post("https://api.telegram.org/botBOT_SECRET/sendMessage").mock(
        return_value=httpx.Response(200, json={"ok": True, "result": {"message_id": 1}})
    )
    respx.post("https://api.telegram.org/botBOT_SECRET/answerCallbackQuery").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )
    rss_xml = (FIXTURES / "sample_rss.xml").read_bytes()
    respx.get("https://newfeed.example.com/rss").mock(
        return_value=httpx.Response(200, content=rss_xml)
    )

    with httpx.Client() as shared_client:
        app.state.http_client = shared_client
        client = TestClient(app)

        # 1. Missing/wrong webhook secret -> 403
        bad = client.post(
            "/telegram/webhook",
            headers={"X-Telegram-Bot-Api-Secret-Token": "wrong"},
            json={"message": {"text": "/sources", "chat": {"id": 555}}},
        )
        assert bad.status_code == 403

        # 2. Unknown chat ignored
        unk = client.post(
            "/telegram/webhook",
            headers={"X-Telegram-Bot-Api-Secret-Token": "hook-secret-123"},
            json={"message": {"text": "/sources", "chat": {"id": 555}}},
        )
        assert unk.status_code == 200
        assert unk.json()["status"] == "ignored_unknown_chat"

        # 3. Link account with /start <token>
        link = client.post(
            "/telegram/webhook",
            headers={"X-Telegram-Bot-Api-Secret-Token": "hook-secret-123"},
            json={"message": {"text": "/start link-xyz", "chat": {"id": 555}}},
        )
        assert link.json()["status"] == "linked"

        # 4. /add private IP rejected
        add_bad = client.post(
            "/telegram/webhook",
            headers={"X-Telegram-Bot-Api-Secret-Token": "hook-secret-123"},
            json={"message": {"text": "/add http://127.0.0.1/rss", "chat": {"id": 555}}},
        )
        assert add_bad.json()["status"] == "rejected"

        # 5. /add valid feed -> enters pending_approval until HITL approved
        add_ok = client.post(
            "/telegram/webhook",
            headers={"X-Telegram-Bot-Api-Secret-Token": "hook-secret-123"},
            json={"message": {"text": "/add https://newfeed.example.com/rss", "chat": {"id": 555}}},
        )
        assert add_ok.json()["status"] == "pending_approval"

        with db_session_factory() as session:
            pending_src = session.scalar(
                select(Source).where(Source.feed_url == "https://newfeed.example.com/rss")
            )
            assert pending_src is not None
            assert pending_src.status == "pending_approval"
            pending_id = pending_src.id

        # 5b. Approve via inline HITL Yes button -> becomes active
        approve_cb = client.post(
            "/telegram/webhook",
            headers={"X-Telegram-Bot-Api-Secret-Token": "hook-secret-123"},
            json={
                "callback_query": {
                    "id": "cb-hitl-1",
                    "data": f"hitl:source:{pending_id}:yes",
                    "message": {"chat": {"id": 555}},
                }
            },
        )
        assert approve_cb.json()["status"] == "hitl_source_approved"

        with db_session_factory() as session:
            approved_src = session.get(Source, pending_id)
            assert approved_src is not None and approved_src.status == "active"

        # 6. /pause <id>
        pause = client.post(
            "/telegram/webhook",
            headers={"X-Telegram-Bot-Api-Secret-Token": "hook-secret-123"},
            json={"message": {"text": f"/pause {src_id}", "chat": {"id": 555}}},
        )
        assert pause.json()["status"] == "paused"

        # 7. Inline feedback callback_query
        fb = client.post(
            "/telegram/webhook",
            headers={"X-Telegram-Bot-Api-Secret-Token": "hook-secret-123"},
            json={
                "callback_query": {
                    "id": "cb-1",
                    "data": f"fb:{art_id}:1",
                    "message": {"chat": {"id": 555}},
                }
            },
        )
        assert fb.json()["status"] == "feedback_saved"

    with db_session_factory() as session:
        saved_fb = session.scalar(select(Feedback).where(Feedback.article_id == art_id))
        assert saved_fb is not None and saved_fb.rating == 1
        paused_src = session.get(Source, src_id)
        assert paused_src is not None and paused_src.status == "paused"
