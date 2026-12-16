"""Deterministic local server for Playwright E2E tests (no real LLM/network calls)."""

import json
import os
import socket
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import httpx
import respx
import uvicorn

from newsdigest.api.main import create_app
from newsdigest.config import Settings
from newsdigest.db.session import build_engine, create_session_factory, init_db
from newsdigest.delivery.base import DeliveryResult
from newsdigest.evals.run_eval import OfflineBoWEmbedder
from newsdigest.llm.client import LLMClient, RawCompletion
from newsdigest.pipeline.compose import DigestPayload

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"


def _public_resolver(host: str, port: int, **_: object) -> list[object]:
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]


class _E2EProvider:
    model_name = "e2e-fake"

    def complete_json(self, system_prompt: str, user_prompt: str) -> RawCompletion:
        _ = system_prompt
        if "<summary>" in user_prompt:
            return RawCompletion(
                raw_text=json.dumps(
                    {
                        "claims": [{"claim": "verified", "supported": True, "reason": "in text"}],
                        "score": 1.0,
                        "verdict": "pass",
                    }
                ),
                input_tokens=50,
                output_tokens=20,
                cost_estimate=0.0,
            )
        return RawCompletion(
            raw_text=json.dumps(
                {
                    "status": "ok",
                    "headline": "Python 3.12 speeds up loops",
                    "bullets": ["Clearer syntax hints.", "Faster comprehensions."],
                    "why_it_matters": "Less time debugging.",
                    "topics": ["python"],
                    "importance": 4,
                }
            ),
            input_tokens=100,
            output_tokens=40,
            cost_estimate=0.0,
        )


@dataclass
class _E2EDeliverer:
    channel: str = "email"
    sent: list[DigestPayload] = field(default_factory=list)

    def send(
        self, digest: DigestPayload, recipient: str, idempotency_key: str
    ) -> DeliveryResult:
        _ = (recipient, idempotency_key)
        self.sent.append(digest)
        return DeliveryResult(status="sent", provider_message_id=f"e2e_{digest.digest_id}")


def main() -> None:
    tmp_db = Path(tempfile.gettempdir()) / "newsdigest_e2e.db"
    if tmp_db.exists():
        tmp_db.unlink()

    db_url = f"sqlite:///{tmp_db}"
    engine = build_engine(db_url)
    init_db(engine)

    e2e_port = int(os.getenv("E2E_API_PORT", "8000"))
    web_port = int(os.getenv("E2E_WEB_PORT", "5173"))
    Settings.model_config["env_file"] = None
    settings = Settings(
        database_url=db_url,
        jwt_secret_key="e2e-test-jwt-secret-key-with-at-least-32-chars",
        cors_origins=f"http://127.0.0.1:{web_port},http://localhost:{web_port}",
        llm_api_key="",
        resend_api_key="",
        langfuse_public_key="",
        langfuse_secret_key="",
    )
    app = create_app(settings)
    app.state.session_factory = create_session_factory(engine)
    app.state.url_resolver = _public_resolver
    app.state.llm_client = LLMClient(provider=_E2EProvider(), sleep_fn=lambda _: None)
    app.state.embedder = OfflineBoWEmbedder()
    app.state.deliverer = _E2EDeliverer()

    rss_xml = (FIXTURES / "sample_rss.xml").read_bytes()
    article_html = (FIXTURES / "sample_article.html").read_text(encoding="utf-8")

    with respx.mock(assert_all_called=False) as router:
        router.get("https://e2e-news.example.com/").mock(
            return_value=httpx.Response(
                200,
                text='<link rel="alternate" type="application/rss+xml" href="/rss.xml" />',
            )
        )
        router.get("https://e2e-news.example.com/rss.xml").mock(
            return_value=httpx.Response(200, content=rss_xml)
        )
        router.get("https://example.com/articles/python-312?utm_source=rss").mock(
            return_value=httpx.Response(
                200, text=article_html, headers={"Content-Type": "text/html"}
            )
        )
        router.get("https://example.com/articles/blocked-story").mock(
            return_value=httpx.Response(403)
        )

        with httpx.Client() as http_client:
            app.state.http_client = http_client
            uvicorn.run(app, host="127.0.0.1", port=e2e_port, log_level="warning")


if __name__ == "__main__":
    main()
