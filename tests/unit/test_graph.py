"""Unit tests for LangGraph verify-retry-fallback workflow and Langfuse scrubbing."""

import json

from tests.conftest import FakeLLMProvider

from newsdigest.llm.client import LLMClient
from newsdigest.llm.schemas import ArticleInput
from newsdigest.observability.tracing import DigestTracer, scrub_metadata
from newsdigest.pipeline.graph import build_summary_graph, run_summary_graph


def _ok_summary(headline: str = "Python 3.12 adds hints") -> str:
    return json.dumps(
        {
            "status": "ok",
            "headline": headline,
            "bullets": ["Syntax suggestions are clearer."],
            "why_it_matters": "Faster debugging.",
            "topics": ["python"],
            "importance": 4,
        }
    )


def _judge(score: float, verdict: str) -> str:
    return json.dumps(
        {
            "claims": [{"claim": "c1", "supported": verdict == "pass", "reason": "check"}],
            "score": score,
            "verdict": verdict,
        }
    )


def test_graph_passes_on_first_attempt() -> None:
    provider = FakeLLMProvider(responses=[_ok_summary(), _judge(1.0, "pass")])
    client = LLMClient(provider=provider, prompt_version="summary_v1", sleep_fn=lambda _: None)
    graph = build_summary_graph(client)

    state = run_summary_graph(
        graph,
        ArticleInput(
            title="Python 3.12",
            source_name="HN",
            published_at="2026-12-15",
            text="Python 3.12 adds clearer syntax suggestions.",
        ),
        prompt_version="summary_v1",
    )

    assert state["status"] == "ok"
    assert state["retry_count"] == 0
    assert state["judge_result"] is not None
    assert state["judge_result"].output.score == 1.0


def test_graph_retries_with_stricter_prompt_and_recovers() -> None:
    provider = FakeLLMProvider(
        responses=[
            _ok_summary("Hallucinated headline"),
            _judge(0.2, "fail"),
            _ok_summary("Grounded headline"),
            _judge(1.0, "pass"),
        ]
    )
    client = LLMClient(provider=provider, prompt_version="summary_v1", sleep_fn=lambda _: None)
    graph = build_summary_graph(client)

    state = run_summary_graph(
        graph,
        ArticleInput(
            title="Story",
            source_name="HN",
            published_at="2026-12-15",
            text="Actual factual text about Python.",
        ),
        prompt_version="summary_v1",
        retry_prompt_version="summary_v2",
        max_retries=1,
    )

    assert state["status"] == "ok"
    assert state["retry_count"] == 1
    assert state["summary_result"] is not None
    assert state["summary_result"].output.headline == "Grounded headline"
    # Second summarize call used summary_v2 system prompt
    assert "Quote numbers" in provider.calls[2][0]


def test_graph_falls_back_to_extractive_snippet_when_verification_fails_twice() -> None:
    provider = FakeLLMProvider(
        responses=[
            _ok_summary("Bad 1"),
            _judge(0.0, "fail"),
            _ok_summary("Bad 2"),
            _judge(0.25, "fail"),
        ]
    )
    client = LLMClient(provider=provider, prompt_version="summary_v1", sleep_fn=lambda _: None)
    graph = build_summary_graph(client)

    state = run_summary_graph(
        graph,
        ArticleInput(
            title="Real Title",
            source_name="HN",
            published_at="2026-12-15",
            text="First factual sentence in the article. Second factual sentence here.",
        ),
        prompt_version="summary_v1",
        max_retries=1,
    )

    assert state["status"] == "rejected"
    assert "First factual sentence" in state["extractive_snippet"]


def test_tracer_scrubs_secrets_and_emails_in_noop_mode() -> None:
    cleaned = scrub_metadata(
        {
            "email": "me@example.com",
            "api_key": "sk-1234567890abcdef",
            "note": "Contact user@test.org with sk-secret123456",
        }
    )
    assert cleaned["email"] == "[REDACTED]"
    assert cleaned["api_key"] == "[REDACTED]"
    assert "user@test.org" not in cleaned["note"]
    assert "sk-secret123456" not in cleaned["note"]

    tracer = DigestTracer(None)
    assert not tracer.enabled
    with tracer.span("test") as span:
        span.set_attributes({"ok": True})
    tracer.score_trace("faithfulness", 1.0)
    tracer.flush()
