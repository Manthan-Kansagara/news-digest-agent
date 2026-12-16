"""Integration tests for FastAPI auth, user isolation, SSRF API rules, and run-now flow."""

import json
import socket
from pathlib import Path

import httpx
import respx
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from tests.conftest import FakeDeliverer, FakeLLMProvider

from newsdigest.api.main import create_app
from newsdigest.config import Settings
from newsdigest.db.models import Source
from newsdigest.jobs.run_digest import run
from newsdigest.llm.client import LLMClient

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def _public_resolver(host: str, port: int, **_: object) -> list[object]:
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]


def _make_test_app(
    db_session_factory: sessionmaker[Session],
    http_client: httpx.Client | None = None,
) -> tuple[TestClient, FakeDeliverer]:
    settings = Settings(
        jwt_secret_key="test-jwt-secret-key-with-sufficient-length",
        internal_run_secret="internal-secret-abc",
        email_to="owner@example.com",
    )
    app = create_app(settings)
    deliverer = FakeDeliverer()
    summary_json = json.dumps(
        {
            "status": "ok",
            "headline": "Python 3.12 adds clearer errors",
            "bullets": ["Syntax suggestions are easier to read."],
            "why_it_matters": "Faster debugging.",
            "topics": ["python"],
            "importance": 4,
        }
    )
    judge_json = json.dumps(
        {
            "claims": [{"claim": "ok", "supported": True, "reason": "matched"}],
            "score": 1.0,
            "verdict": "pass",
        }
    )
    provider = FakeLLMProvider(responses=[summary_json, judge_json] * 10)
    app.state.session_factory = db_session_factory
    app.state.url_resolver = _public_resolver
    app.state.deliverer = deliverer
    app.state.llm_client = LLMClient(provider=provider, sleep_fn=lambda _: None)
    if http_client is not None:
        app.state.http_client = http_client
    return TestClient(app), deliverer


def test_auth_rotation_and_user_isolation(db_session_factory: sessionmaker[Session]) -> None:
    client, _ = _make_test_app(db_session_factory)

    # Register User A
    reg_a = client.post(
        "/auth/register",
        json={"email": "alice@example.com", "password": "Password123!"},
    )
    assert reg_a.status_code == 201
    token_a = reg_a.json()["access_token"]
    old_cookie = reg_a.cookies.get("refresh_token")
    assert old_cookie

    # Refresh rotates cookie and issues new access token
    ref = client.post("/auth/refresh")
    assert ref.status_code == 200
    new_cookie = ref.cookies.get("refresh_token")
    assert new_cookie and new_cookie != old_cookie
    token_a = ref.json()["access_token"]

    # Replaying old refresh cookie from a separate jar is rejected
    replay_client, _ = _make_test_app(db_session_factory)
    replay_client.cookies.set("refresh_token", old_cookie)
    replay = replay_client.post("/auth/refresh")
    assert replay.status_code == 401

    # User A creates a source
    src_a = client.post(
        "/sources",
        headers={"Authorization": f"Bearer {token_a}"},
        json={"name": "Alice Feed", "feed_url": "https://alice.example.com/rss"},
    )
    assert src_a.status_code == 201
    source_id = src_a.json()["id"]

    # Register User B in a separate client cookie jar
    client_b, _ = _make_test_app(db_session_factory)
    reg_b = client_b.post(
        "/auth/register",
        json={"email": "bob@example.com", "password": "Password123!"},
    )
    assert reg_b.status_code == 201
    token_b = reg_b.json()["access_token"]

    # User B cannot see, modify, or delete User A's source
    list_b = client_b.get("/sources", headers={"Authorization": f"Bearer {token_b}"})
    assert list_b.status_code == 200
    assert list_b.json() == []

    patch_b = client_b.patch(
        f"/sources/{source_id}",
        headers={"Authorization": f"Bearer {token_b}"},
        json={"status": "paused"},
    )
    assert patch_b.status_code == 404

    del_b = client_b.delete(
        f"/sources/{source_id}",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert del_b.status_code == 404


@respx.mock
def test_preview_ssrf_run_now_feedback_settings_and_internal_run(
    db_session_factory: sessionmaker[Session],
) -> None:
    rss_xml = (FIXTURES / "sample_rss.xml").read_bytes()
    article_html = (FIXTURES / "sample_article.html").read_text(encoding="utf-8")

    respx.get("https://tech.example.com/").mock(
        return_value=httpx.Response(
            200,
            text='<link rel="alternate" type="application/rss+xml" href="/feed.xml" />',
        )
    )
    respx.get("https://tech.example.com/feed.xml").mock(
        return_value=httpx.Response(200, content=rss_xml)
    )
    respx.get("https://example.com/articles/python-312?utm_source=rss").mock(
        return_value=httpx.Response(200, text=article_html, headers={"Content-Type": "text/html"})
    )
    respx.get("https://example.com/articles/blocked-story").mock(return_value=httpx.Response(403))
    respx.get("https://redir.example.com/").mock(
        return_value=httpx.Response(302, headers={"Location": "http://127.0.0.1/secret"})
    )

    with httpx.Client() as shared_http:
        client, deliverer = _make_test_app(db_session_factory, http_client=shared_http)
        assert client.get("/health").json() == {"status": "ok"}

        reg = client.post(
            "/auth/register",
            json={"email": "manthan@example.com", "password": "Password123!"},
        )
        headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

        # SSRF blocked on preview (direct private IP + redirect to private IP)
        bad_ip = client.post(
            "/sources/preview",
            headers=headers,
            json={"url": "http://169.254.169.254/latest/meta-data/"},
        )
        assert bad_ip.status_code == 400

        bad_redir = client.post(
            "/sources/preview",
            headers=headers,
            json={"url": "https://redir.example.com/"},
        )
        assert bad_redir.status_code == 400

        # Valid preview discovers feed and 2 titles
        prev = client.post(
            "/sources/preview",
            headers=headers,
            json={"url": "https://tech.example.com/"},
        )
        assert prev.status_code == 200
        assert prev.json()["feed_url"] == "https://tech.example.com/feed.xml"
        assert len(prev.json()["latest_titles"]) == 2

        # Confirm source creation
        created = client.post(
            "/sources",
            headers=headers,
            json={
                "name": prev.json()["feed_title"],
                "feed_url": prev.json()["feed_url"],
                "site_url": prev.json()["site_url"],
            },
        )
        assert created.status_code == 201

        # Update settings
        upd = client.patch(
            "/settings",
            headers=headers,
            json={"max_items": 10, "summary_style": "detailed"},
        )
        assert upd.status_code == 200
        assert upd.json()["max_items"] == 10

        # Run digest now -> creates digest + sends 1 email
        run_res = client.post("/digests/run-now", headers=headers)
        assert run_res.status_code == 200
        assert run_res.json()["status"] == "sent"
        assert len(deliverer.sent) == 1

        # List digests & fetch detail
        digests = client.get("/digests", headers=headers).json()
        assert len(digests) == 1
        detail = client.get(f"/digests/{digests[0]['id']}", headers=headers).json()
        assert len(detail["items"]) == 2
        article_id = detail["items"][0]["article_id"]

        # Submit feedback
        fb = client.post(
            "/feedback",
            headers=headers,
            json={"article_id": article_id, "rating": 1},
        )
        assert fb.status_code == 200
        assert fb.json()["rating"] == 1

        # Job runs endpoint shows the run
        jobs = client.get("/job-runs", headers=headers).json()
        assert len(jobs) == 1

        # Internal run secret enforcement
        assert client.post("/internal/run").status_code == 403
        internal_ok = client.post(
            "/internal/run",
            headers={"X-Internal-Run-Secret": "internal-secret-abc"},
        )
        assert internal_ok.status_code == 200


@respx.mock
def test_source_failure_backoff_marks_failing_after_threshold(
    db_session_factory: sessionmaker[Session],
) -> None:
    respx.get("https://flaky.example.com/rss").mock(return_value=httpx.Response(500))
    settings = Settings(source_failure_threshold=3)

    with db_session_factory() as session:
        from newsdigest.db.models import User

        session.add(User(id=1, email="u@example.com", password_hash="h"))
        session.flush()
        session.add(Source(user_id=1, name="Flaky", feed_url="https://flaky.example.com/rss"))
        session.commit()

    with httpx.Client() as client:
        for _ in range(3):
            run(
                user_id=1,
                dry_run=True,
                settings=settings,
                session_factory=db_session_factory,
                http_client=client,
                sync_yaml=False,
            )

        # 4th run should skip Flaky because next_retry_at is in the future
        fourth = run(
            user_id=1,
            dry_run=True,
            settings=settings,
            session_factory=db_session_factory,
            http_client=client,
            sync_yaml=False,
        )

    assert fourth.sources_checked == 0
    with db_session_factory() as session:
        src = session.scalar(select(Source).where(Source.user_id == 1))
        assert src is not None
        assert src.status == "failing"
        assert src.consecutive_failures == 3
        assert src.next_retry_at is not None


def test_seed_demo_users_can_login_via_api(tmp_path: Path) -> None:
    from scripts.seed_demo import seed_demo

    db_file = tmp_path / "seed_login.db"
    db_url = f"sqlite:///{db_file}"
    seed_demo(database_url=db_url)

    app = create_app(
        Settings(
            database_url=db_url,
            jwt_secret_key="test-jwt-secret-key-with-sufficient-length",
        )
    )
    client = TestClient(app)

    alice_login = client.post(
        "/auth/login",
        json={"email": "alice@example.com", "password": "Password123!"},
    )
    assert alice_login.status_code == 200
    assert alice_login.json()["user"]["email"] == "alice@example.com"

    bob_login = client.post(
        "/auth/login",
        json={"email": "bob@example.com", "password": "Password123!"},
    )
    assert bob_login.status_code == 200
    assert bob_login.json()["user"]["email"] == "bob@example.com"
