"""End-to-end integration tests using respx, FakeLLM, and FakeDeliverer."""

import json
from pathlib import Path

import httpx
import respx
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from tests.conftest import FakeDeliverer, FakeLLMProvider

from newsdigest.config import Settings
from newsdigest.db.models import JobRun, Source, User
from newsdigest.jobs.run_digest import run
from newsdigest.llm.client import LLMClient, RateLimitError

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def _seed_sources(session_factory: sessionmaker[Session]) -> None:
    with session_factory() as session:
        session.add(User(id=1, email="reader@example.com", password_hash="hash"))
        session.flush()
        session.add_all(
            [
                Source(user_id=1, name="Example Tech", feed_url="https://example.com/rss.xml"),
                Source(user_id=1, name="Broken Feed", feed_url="https://broken.example.com/rss.xml"),
            ]
        )
        session.commit()


@respx.mock
def test_full_pipeline_dry_run_real_run_and_idempotency(
    db_session_factory: sessionmaker[Session],
) -> None:
    _seed_sources(db_session_factory)
    rss_xml = (FIXTURES / "sample_rss.xml").read_bytes()
    article_html = (FIXTURES / "sample_article.html").read_text(encoding="utf-8")

    respx.get("https://example.com/rss.xml").mock(
        return_value=httpx.Response(200, content=rss_xml, headers={"ETag": '"v1"'})
    )
    respx.get("https://broken.example.com/rss.xml").mock(return_value=httpx.Response(500))
    respx.get("https://example.com/articles/python-312?utm_source=rss").mock(
        return_value=httpx.Response(200, text=article_html, headers={"Content-Type": "text/html"})
    )
    # Second article in sample_rss.xml returns 403 -> falls back to RSS description
    respx.get("https://example.com/articles/blocked-story").mock(return_value=httpx.Response(403))

    # Script FakeLLM:
    # Article 1 (item-101) gets valid JSON.
    # Article 2 (item-102) hits persistent 429s -> falls back to title-and-link only!
    summary_1 = json.dumps(
        {
            "status": "ok",
            "headline": "Python 3.12 speeds up loops and improves errors",
            "bullets": [
                "Clearer syntax error suggestions for typos.",
                "Faster comprehensions without code changes.",
            ],
            "why_it_matters": "Everyday Python scripts become faster and easier to debug.",
            "topics": ["python"],
            "importance": 4,
        }
    )
    judge_ok = json.dumps(
        {
            "claims": [{"claim": "Python 3.12 errors", "supported": True, "reason": "in text"}],
            "score": 1.0,
            "verdict": "pass",
        }
    )
    provider = FakeLLMProvider(
        responses=[
            summary_1,
            judge_ok,
            RateLimitError("429"),
            RateLimitError("429"),
        ]
    )
    llm_client = LLMClient(provider=provider, max_rate_limit_retries=1, sleep_fn=lambda _: None)
    deliverer = FakeDeliverer()
    settings = Settings(email_to="reader@example.com", max_articles_per_run=10)

    # 1. Dry run: prints digest, sends nothing, caches summary_1
    with httpx.Client() as http_client:
        dry_stats = run(
            dry_run=True,
            settings=settings,
            session_factory=db_session_factory,
            http_client=http_client,
            llm_client=llm_client,
            deliverer=deliverer,
            sync_yaml=False,
        )
    assert dry_stats.delivery_status == "dry_run"
    assert dry_stats.sources_failed == 1
    assert dry_stats.new_articles == 2
    assert len(deliverer.sent) == 0

    # 2. Real run right after dry-run: sends both items (item-101 summarized, item-102 title-only)
    respx.get("https://example.com/rss.xml").mock(return_value=httpx.Response(304))
    provider_2 = FakeLLMProvider(
        responses=[RateLimitError("429"), RateLimitError("429")]
    )
    llm_client_2 = LLMClient(provider=provider_2, max_rate_limit_retries=1, sleep_fn=lambda _: None)

    with httpx.Client() as http_client:
        real_stats = run(
            dry_run=False,
            settings=settings,
            session_factory=db_session_factory,
            http_client=http_client,
            llm_client=llm_client_2,
            deliverer=deliverer,
            sync_yaml=False,
        )
    assert real_stats.delivery_status == "sent"
    assert real_stats.digest_items == 2
    assert len(deliverer.sent) == 1
    sent_payload = deliverer.sent[0][0]
    assert "Python 3.12 speeds up loops" in sent_payload.text_body
    assert "Blocked Site Story" in sent_payload.text_body
    assert "https://example.com/articles/blocked-story" in sent_payload.text_body

    # 3. Immediate re-run: nothing new, sends zero duplicate emails
    with httpx.Client() as http_client:
        repeat_stats = run(
            dry_run=False,
            settings=settings,
            session_factory=db_session_factory,
            http_client=http_client,
            llm_client=llm_client_2,
            deliverer=deliverer,
            sync_yaml=False,
        )
    assert repeat_stats.delivery_status == "empty"
    assert len(deliverer.sent) == 1

    with db_session_factory() as session:
        job_runs = session.scalars(select(JobRun)).all()
        assert len(job_runs) == 3
        assert job_runs[1].stats["sources_failed"] == 1
