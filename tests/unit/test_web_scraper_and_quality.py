"""Tests for Phase 5 robots-aware web scraping fallback and /quality-metrics API."""

import json
import socket
from datetime import timedelta

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from tests.conftest import FakeDeliverer, FakeLLMProvider

from newsdigest.api.main import create_app
from newsdigest.config import Settings
from newsdigest.db.models import Base, JobRun, User, utc_now
from newsdigest.jobs.run_digest import check_and_send_health_alert
from newsdigest.llm.client import LLMClient
from newsdigest.sources.discovery import FeedDiscoveryError, discover_and_preview_feed


def _public_resolver(host: str, port: int, **_: object) -> list[object]:
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]


def _make_sf() -> sessionmaker[Session]:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@respx.mock
def test_robots_disallow_blocks_web_discovery() -> None:
    respx.get("https://blocked-scrape.example/").mock(
        return_value=httpx.Response(
            200,
            text=(
                "<html><body><article>"
                "<a href='/p/1'>Long Article Title Here</a>"
                "</article></body></html>"
            ),
        )
    )
    respx.get("https://blocked-scrape.example/robots.txt").mock(
        return_value=httpx.Response(200, text="User-agent: *\nDisallow: /\n")
    )
    with httpx.Client() as hc:
        with pytest.raises(FeedDiscoveryError, match="robots.txt"):
            discover_and_preview_feed(
                "https://blocked-scrape.example/",
                http_client=hc,
                user_agent="NewsDigestBot/1.0",
                resolver=_public_resolver,
            )


@respx.mock
def test_sitemap_fallback_discovers_entries() -> None:
    respx.get("https://mapsite.example/").mock(
        return_value=httpx.Response(200, text="<html><title>Map News</title><body>Hi</body></html>")
    )
    respx.get("https://mapsite.example/robots.txt").mock(
        return_value=httpx.Response(
            200,
            text="User-agent: *\nAllow: /\nSitemap: https://mapsite.example/sitemap.xml\n",
        )
    )
    sitemap_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        "<url><loc>https://mapsite.example/news/quantum-breakthrough</loc>"
        "<lastmod>2026-12-16T02:00:00Z</lastmod></url>"
        "</urlset>"
    )
    respx.get("https://mapsite.example/sitemap.xml").mock(
        return_value=httpx.Response(200, text=sitemap_xml)
    )

    with httpx.Client() as hc:
        preview = discover_and_preview_feed(
            "https://mapsite.example/",
            http_client=hc,
            user_agent="NewsDigestBot/1.0",
            resolver=_public_resolver,
        )

    assert preview.source_type == "web"
    assert preview.feed_url == "https://mapsite.example/sitemap.xml"
    assert preview.latest_titles == ["Quantum Breakthrough"]


def test_web_scrape_source_e2e_and_quality_metrics_api() -> None:
    sf = _make_sf()
    settings = Settings(jwt_secret_key="test-jwt-secret-key-with-at-least-32-chars")
    app = create_app(settings)
    deliverer = FakeDeliverer()
    summary_json = json.dumps(
        {
            "status": "ok",
            "headline": "Scraped engineering story",
            "bullets": ["Clean robots-safe extraction succeeded."],
            "why_it_matters": "Non-RSS sites work too.",
            "topics": ["engineering"],
            "importance": 4,
        }
    )
    judge_json = json.dumps(
        {
            "claims": [{"claim": "ok", "supported": True, "reason": "matched"}],
            "score": 0.9,
            "verdict": "pass",
        }
    )
    provider = FakeLLMProvider([summary_json, judge_json] * 4)

    with respx.mock(assert_all_called=False) as router:
        router.get("https://norss.example/robots.txt").mock(
            return_value=httpx.Response(200, text="User-agent: *\nAllow: /\n")
        )
        router.get("https://norss.example/").mock(
            return_value=httpx.Response(
                200,
                text=(
                    "<html><title>NoRSS Blog</title><body>"
                    "<div class='post-card'>"
                    "<a href='/posts/custom-one'>Custom Selector Post One</a>"
                    "</div></body></html>"
                ),
            )
        )
        router.get("https://norss.example/posts/custom-one").mock(
            return_value=httpx.Response(
                200,
                text=(
                    "<html><body><article><h1>Custom Selector Post One</h1>"
                    "<p>Full body paragraph extracted from a page without any RSS feed at all. "
                    "It verifies end-to-end scraping, extraction, summarization, and metrics.</p>"
                    "</article></body></html>"
                ),
            )
        )

        with httpx.Client() as hc:
            app.state.session_factory = sf
            app.state.url_resolver = _public_resolver
            app.state.http_client = hc
            app.state.deliverer = deliverer
            app.state.llm_client = LLMClient(provider=provider, sleep_fn=lambda _: None)

            client = TestClient(app)
            reg = client.post(
                "/auth/register",
                json={"email": "phase5@example.com", "password": "Password123!"},
            )
            hdr = {"Authorization": f"Bearer {reg.json()['access_token']}"}

            # Preview with custom CSS selector falls back to web source cleanly
            prev = client.post(
                "/sources/preview",
                headers=hdr,
                json={"url": "https://norss.example/", "scrape_selector": "div.post-card a"},
            )
            assert prev.status_code == 200, prev.text
            assert prev.json()["source_type"] == "web"
            assert prev.json()["scrape_selector"] == "div.post-card a"
            assert prev.json()["latest_titles"] == ["Custom Selector Post One"]

            created = client.post(
                "/sources",
                headers=hdr,
                json={
                    "name": prev.json()["feed_title"],
                    "feed_url": prev.json()["feed_url"],
                    "site_url": prev.json()["site_url"],
                    "source_type": "web",
                    "scrape_selector": "div.post-card a",
                },
            )
            assert created.status_code == 201
            assert created.json()["type"] == "web"

            # Run pipeline on web-scraped source
            rn = client.post("/digests/run-now", headers=hdr)
            assert rn.status_code == 200 and rn.json()["status"] == "sent"

            # Verify Quality Dashboard API metrics & web_sources count
            qm = client.get("/quality-metrics", headers=hdr)
            assert qm.status_code == 200, qm.text
            q = qm.json()
            assert q["total_runs"] == 1
            assert q["web_sources"] == 1
            assert q["avg_faithfulness_pct"] == 90.0
            assert len(q["digests"]) == 1
            assert q["runs"][0]["failure_rate_pct"] == 0.0


@respx.mock
def test_three_day_health_alert_sends_telegram_message() -> None:
    sf = _make_sf()
    settings = Settings(telegram_bot_token="123:HEALTH")
    now = utc_now()

    with sf() as s:
        u = User(email="alert@example.com", password_hash="h", telegram_chat_id="chat-alert")
        s.add(u)
        s.flush()
        # 2 unhealthy days -> should NOT alert yet
        for d in (2, 1):
            s.add(
                JobRun(
                    user_id=u.id,
                    started_at=now - timedelta(days=d),
                    finished_at=now - timedelta(days=d),
                    status="ok",
                    stats={"delivery_status": "empty"},
                )
            )
        s.commit()

        with httpx.Client() as hc:
            assert check_and_send_health_alert(s, u, settings, hc) is False

            # Add 3rd unhealthy day -> triggers alert once
            day3 = JobRun(
                user_id=u.id,
                started_at=now,
                finished_at=now,
                status="failed",
                stats={"delivery_status": "failed"},
            )
            s.add(day3)
            s.flush()

            tg_route = respx.post("https://api.telegram.org/bot123:HEALTH/sendMessage").mock(
                return_value=httpx.Response(200, json={"ok": True})
            )
            assert check_and_send_health_alert(s, u, settings, hc) is True
            assert tg_route.called
            day3.stats = {**day3.stats, "health_alert_sent": True}
            s.flush()
            # Does not re-send same day once marked sent
            assert check_and_send_health_alert(s, u, settings, hc) is False
