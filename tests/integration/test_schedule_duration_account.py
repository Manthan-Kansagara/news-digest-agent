"""Tests for feed duration windows, account management APIs, and daily schedule controls."""

import json
import socket
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import respx
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from tests.conftest import FakeDeliverer, FakeLLMProvider

from newsdigest.api.main import create_app
from newsdigest.bot.telegram_handlers import process_telegram_update
from newsdigest.config import Settings
from newsdigest.db.models import Article, Base, Source, Summary, User, utc_now
from newsdigest.delivery.email_resend import ResendEmailDeliverer, parse_recipient_list
from newsdigest.delivery.email_smtp import SMTPDeliverer
from newsdigest.jobs.run_digest import is_user_due, resolve_email_recipients, run
from newsdigest.llm.client import LLMClient
from newsdigest.pipeline.compose import DigestPayload


def _public_resolver(host: str, port: int, **_: object) -> list[object]:
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]


def _fk_session_factory() -> sessionmaker[Session]:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_conn: Any, _: Any) -> None:
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def _make_app_client(
    sf: sessionmaker[Session],
) -> tuple[TestClient, FakeDeliverer, FakeLLMProvider]:
    settings = Settings(
        jwt_secret_key="test-jwt-secret-key-with-at-least-32-chars",
        internal_run_secret="cron-secret-123",
    )
    app = create_app(settings)
    deliverer = FakeDeliverer()
    summary_json = json.dumps(
        {
            "status": "ok",
            "headline": "Fresh headline inside window",
            "bullets": ["Point one."],
            "why_it_matters": "Relevant update.",
            "topics": ["tech"],
            "importance": 4,
        }
    )
    judge_json = json.dumps(
        {
            "claims": [{"claim": "supported", "supported": True, "reason": "ok"}],
            "score": 1.0,
            "verdict": "pass",
        }
    )
    provider = FakeLLMProvider([summary_json, judge_json] * 10)
    app.state.session_factory = sf
    app.state.url_resolver = _public_resolver
    app.state.deliverer = deliverer
    app.state.llm_client = LLMClient(provider=provider, sleep_fn=lambda _: None)
    return TestClient(app), deliverer, provider


def test_settings_duration_timing_and_account_lifecycle() -> None:
    sf = _fk_session_factory()
    client, _, _ = _make_app_client(sf)

    reg_a = client.post(
        "/auth/register",
        json={"email": "owner@example.com", "password": "Password123!"},
    )
    assert reg_a.status_code == 201
    hdr = {"Authorization": f"Bearer {reg_a.json()['access_token']}"}

    # Register a second user to test email uniqueness conflict
    client.post(
        "/auth/register",
        json={"email": "other@example.com", "password": "Password123!"},
    )

    # Invalid timezone rejected with 400
    bad_tz = client.patch("/settings", headers=hdr, json={"timezone": "Mars/Olympus"})
    assert bad_tz.status_code == 400

    # Valid daily timing + 24h duration + pause toggle saved
    ok_set = client.patch(
        "/settings",
        headers=hdr,
        json={
            "timezone": "Asia/Kolkata",
            "digest_time": "08:00",
            "daily_lookback_hours": 24,
            "auto_schedule_enabled": False,
        },
    )
    assert ok_set.status_code == 200
    data = ok_set.json()
    assert data["digest_time"] == "08:00"
    assert data["daily_lookback_hours"] == 24
    assert data["auto_schedule_enabled"] is False

    # Passing 0 clears lookback back to None (all unsent)
    clr = client.patch("/settings", headers=hdr, json={"daily_lookback_hours": 0})
    assert clr.status_code == 200
    assert clr.json()["daily_lookback_hours"] is None

    # Update email: conflict vs success
    assert (
        client.patch("/auth/account", headers=hdr, json={"email": "other@example.com"}).status_code
        == 409
    )
    upd = client.patch("/auth/account", headers=hdr, json={"email": "renamed@example.com"})
    assert upd.status_code == 200 and upd.json()["email"] == "renamed@example.com"

    # Change password
    assert (
        client.post(
            "/auth/change-password",
            headers=hdr,
            json={"current_password": "WrongPassword!", "new_password": "NewPassword456!"},
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/auth/change-password",
            headers=hdr,
            json={"current_password": "Password123!", "new_password": "NewPassword456!"},
        ).status_code
        == 204
    )
    assert (
        client.post(
            "/auth/login",
            json={"email": "renamed@example.com", "password": "NewPassword456!"},
        ).status_code
        == 200
    )

    # Seed source & article to prove DELETE /auth/account respects FK cleanup
    client.post(
        "/sources",
        headers=hdr,
        json={"name": "Tech Feed", "feed_url": "https://tech.example.com/rss"},
    )
    assert (
        client.request(
            "DELETE", "/auth/account", headers=hdr, json={"password": "WrongPassword!"}
        ).status_code
        == 401
    )
    assert (
        client.request(
            "DELETE", "/auth/account", headers=hdr, json={"password": "NewPassword456!"}
        ).status_code
        == 204
    )
    assert (
        client.post(
            "/auth/login",
            json={"email": "renamed@example.com", "password": "NewPassword456!"},
        ).status_code
        == 401
    )


def test_rollup_windows_24h_2d_7d_30d_and_run_now_lookback() -> None:
    sf = _fk_session_factory()
    client, deliverer, _ = _make_app_client(sf)
    now = utc_now()

    reg = client.post(
        "/auth/register",
        json={"email": "win@example.com", "password": "Password123!"},
    )
    hdr = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    uid = reg.json()["user"]["id"]

    with sf() as s:
        src = Source(user_id=uid, name="Archive Feed", feed_url="https://archive.example/rss")
        s.add(src)
        s.flush()

        ages = [
            ("Fresh 3h", timedelta(hours=3)),
            ("Two Day 36h", timedelta(hours=36)),
            ("Week 5d", timedelta(days=5)),
            ("Month 20d", timedelta(days=20)),
        ]
        for idx, (title, delta) in enumerate(ages):
            art = Article(
                source_id=src.id,
                guid=f"g-{idx}",
                url=f"https://archive.example/{idx}",
                canonical_url=f"https://archive.example/{idx}",
                title=title,
                published_at=now - delta,
                fetched_at=now - delta,
                content_hash=f"h-{idx}",
                extracted_text=f"{title} details in full article body.",
                extraction_status="ok",
            )
            s.add(art)
            s.flush()
            s.add(
                Summary(
                    article_id=art.id,
                    model="fake",
                    prompt_version="summary_v2",
                    headline=title,
                    bullets=[f"{title} bullet."],
                    status="ok",
                    importance=4,
                )
            )
        s.commit()

    # Rollup 1d (24h) -> only 1 item; 2d -> 2 items; 7d -> 3 items; 30d -> 4 items
    r1 = client.post("/digests/rollup", headers=hdr, json={"lookback_days": 1})
    assert r1.status_code == 200
    assert r1.json()["digest_type"] == "24h" and r1.json()["item_count"] == 1

    r2 = client.post("/digests/rollup", headers=hdr, json={"lookback_days": 2})
    assert r2.status_code == 200
    assert r2.json()["digest_type"] == "2d" and r2.json()["item_count"] == 2

    r7 = client.post("/digests/rollup", headers=hdr, json={"lookback_days": 7})
    assert r7.status_code == 200
    assert r7.json()["digest_type"] == "weekly" and r7.json()["item_count"] == 3

    r30 = client.post("/digests/rollup", headers=hdr, json={"lookback_days": 30})
    assert r30.status_code == 200
    assert r30.json()["digest_type"] == "monthly" and r30.json()["item_count"] == 4
    assert len(deliverer.sent) == 4

    # Telegram /digest 2d & /digest 30d
    with sf() as s:
        u = s.scalar(select(User).where(User.id == uid))
        assert u is not None
        u.telegram_chat_id = "chat-win-1"
        s.commit()

        settings = Settings(telegram_bot_token="123:ABC")
        sent_tg: list[str] = []
        with respx.mock(assert_all_called=False) as router:
            def _cap(req: httpx.Request) -> httpx.Response:
                sent_tg.append(json.loads(req.content.decode("utf-8"))["text"])
                return httpx.Response(200, json={"ok": True})

            router.post("https://api.telegram.org/bot123:ABC/sendMessage").mock(side_effect=_cap)
            with httpx.Client() as hc:
                assert (
                    process_telegram_update(
                        {"message": {"chat": {"id": "chat-win-1"}, "text": "/digest 2d"}},
                        s,
                        hc,
                        settings,
                    )
                    == "sent_2d"
                )
                assert (
                    process_telegram_update(
                        {"message": {"chat": {"id": "chat-win-1"}, "text": "/digest 1m"}},
                        s,
                        hc,
                        settings,
                    )
                    == "sent_30d"
                )
        assert "2 Days" in sent_tg[0]
        assert "Monthly" in sent_tg[1]


def test_is_user_due_and_targeted_scheduled_run() -> None:
    sf = _fk_session_factory()
    # 02:30 UTC == 08:00 IST
    t_before = datetime(2026, 12, 16, 2, 0, tzinfo=UTC)  # 07:30 IST
    t_exact = datetime(2026, 12, 16, 2, 30, tzinfo=UTC)  # 08:00 IST

    with sf() as s:
        u_due = User(
            email="real@example.com",
            password_hash="h",
            timezone="Asia/Kolkata",
            digest_time="08:00",
            auto_schedule_enabled=True,
        )
        u_paused = User(
            email="demo@example.com",
            password_hash="h",
            timezone="Asia/Kolkata",
            digest_time="08:00",
            auto_schedule_enabled=False,
        )
        s.add_all([u_due, u_paused])
        s.flush()

        due_early, _ = is_user_due(u_due, now_utc=t_before)
        assert due_early is False

        due_now, dstr = is_user_due(u_due, now_utc=t_exact)
        assert due_now is True and dstr == "2026-12-16"

        due_paused, _ = is_user_due(u_paused, now_utc=t_exact)
        assert due_paused is False

        src = Source(user_id=u_due.id, name="Live", feed_url="https://live.example/rss")
        s.add(src)
        s.commit()

    # Running due_only at 02:30 UTC marks real@example.com last_scheduled_digest_date='2026-12-16'
    deliverer = FakeDeliverer()
    with respx.mock(assert_all_called=False) as router:
        router.get("https://live.example/rss").mock(return_value=httpx.Response(304))
        with httpx.Client() as hc:
            res = run(
                due_only=True,
                now_utc=t_exact,
                session_factory=sf,
                http_client=hc,
                deliverer=deliverer,
                sync_yaml=False,
            )
            assert res.sources_checked == 1  # only u_due checked, u_paused skipped

            with sf() as s:
                u = s.scalar(select(User).where(User.email == "real@example.com"))
                assert u is not None and u.last_scheduled_digest_date == "2026-12-16"
                # Re-checking at same day returns due=False
                due_again, _ = is_user_due(u, now_utc=datetime(2026, 12, 16, 4, 0, tzinfo=UTC))
                assert due_again is False


def test_broadcast_extra_recipients_resend_strip_and_smtp(monkeypatch: Any) -> None:
    sf = _fk_session_factory()
    client, _, _ = _make_app_client(sf)

    reg = client.post(
        "/auth/register",
        json={"email": "lead@example.com", "password": "Password123!"},
    )
    hdr = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    # Invalid extra email returns 422
    bad = client.patch(
        "/settings",
        headers=hdr,
        json={"extra_email_recipients": ["not-an-email"]},
    )
    assert bad.status_code == 422

    # Valid extra emails deduplicate and strip primary address
    ok = client.patch(
        "/settings",
        headers=hdr,
        json={
            "extra_email_recipients": [
                "lead@example.com",
                "FriendOne@Example.com",
                "friendtwo@example.com",
                "friendone@example.com",
            ]
        },
    )
    assert ok.status_code == 200
    assert ok.json()["extra_email_recipients"] == [
        "friendone@example.com",
        "friendtwo@example.com",
    ]

    with sf() as s:
        u = s.scalar(select(User).where(User.email == "lead@example.com"))
        assert u is not None
        assert resolve_email_recipients(u, Settings()) == [
            "lead@example.com",
            "friendone@example.com",
            "friendtwo@example.com",
        ]

    # ResendEmailDeliverer strips newline in API key and sends to full parsed recipient list
    captured_params: dict[str, Any] = {}

    def _fake_send(params: Any, options: Any = None) -> dict[str, str]:
        _ = options
        captured_params.update(params)
        return {"id": "resend-multi-1"}

    monkeypatch.setattr("newsdigest.delivery.email_resend.resend.Emails.send", _fake_send)
    deliv = ResendEmailDeliverer(api_key="re_test_key\n", sender="digest@example.com\n")
    assert deliv.api_key == "re_test_key"
    payload = DigestPayload(
        digest_id=1,
        subject="Daily News",
        text_body="Hello",
        html_body="<p>Hello</p>",
        items=[],
    )
    res = deliv.send(payload, "lead@example.com, friendone@example.com", "k1")
    assert res.status == "sent"
    assert captured_params["to"] == ["lead@example.com", "friendone@example.com"]
    assert parse_recipient_list("a@x.com; A@x.com, b@y.com") == ["a@x.com", "b@y.com"]

    # SMTPDeliverer formats To header with multiple recipients cleanly
    sent_msgs: list[Any] = []

    class _FakeSMTP:
        def __init__(self, host: str, port: int, timeout: int = 20) -> None:
            _ = (host, port, timeout)

        def __enter__(self) -> "_FakeSMTP":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def login(self, user: str, pwd: str) -> None:
            _ = (user, pwd)

        def send_message(self, msg: Any) -> None:
            sent_msgs.append(msg)

    monkeypatch.setattr("newsdigest.delivery.email_smtp.smtplib.SMTP_SSL", _FakeSMTP)
    smtp = SMTPDeliverer(
        host="smtp.gmail.com",
        port=465,
        username="me@gmail.com",
        password="app-password\n",
    )
    smtp_res = smtp.send(payload, "lead@example.com,friendone@example.com", "k2")
    assert smtp_res.status == "sent"
    assert sent_msgs[0]["To"] == "lead@example.com, friendone@example.com"
