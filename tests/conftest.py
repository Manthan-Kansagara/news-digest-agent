"""Shared test fixtures: in-memory SQLite DB, FakeLLMProvider, and FakeDeliverer."""

from dataclasses import dataclass, field

import pytest
from pydantic_settings import SettingsConfigDict
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from newsdigest.config import Settings, get_settings
from newsdigest.db.models import Base
from newsdigest.delivery.base import DeliveryResult
from newsdigest.llm.client import RateLimitError, RawCompletion
from newsdigest.pipeline.compose import DigestPayload


@pytest.fixture(autouse=True)
def _isolate_test_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Prevent tests from loading real API keys or DB URLs from local `.env`."""
    monkeypatch.setitem(
        Settings.model_config,
        "env_file",
        None,
    )
    for var in (
        "DATABASE_URL",
        "LLM_API_KEY",
        "RESEND_API_KEY",
        "LANGFUSE_PUBLIC_KEY",
        "LANGFUSE_SECRET_KEY",
        "LANGFUSE_BASE_URL",
        "LANGFUSE_HOST",
    ):
        monkeypatch.delenv(var, raising=False)
    get_settings.cache_clear()
    _ = SettingsConfigDict


@pytest.fixture()
def db_session_factory() -> sessionmaker[Session]:
    """Create a fresh in-memory SQLite database for each test."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class FakeLLMProvider:
    """Deterministic in-memory LLMProvider for unit and integration tests."""

    def __init__(self, responses: list[str | Exception], model_name: str = "fake-nano") -> None:
        self.model_name = model_name
        self._responses = list(responses)
        self.calls: list[tuple[str, str]] = []

    def complete_json(self, system_prompt: str, user_prompt: str) -> RawCompletion:
        self.calls.append((system_prompt, user_prompt))
        if not self._responses:
            raise AssertionError("FakeLLMProvider ran out of scripted responses")
        next_item = self._responses.pop(0)
        if isinstance(next_item, Exception):
            raise next_item
        return RawCompletion(
            raw_text=next_item,
            input_tokens=120,
            output_tokens=45,
            cost_estimate=0.000024,
        )


@dataclass
class FakeDeliverer:
    """Records sent digests instead of calling Resend over the network."""

    channel: str = "email"
    sent: list[tuple[DigestPayload, str, str]] = field(default_factory=list)
    fail_with: str | None = None

    def send(
        self,
        digest: DigestPayload,
        recipient: str,
        idempotency_key: str,
    ) -> DeliveryResult:
        if self.fail_with:
            return DeliveryResult(status="failed", error=self.fail_with)
        self.sent.append((digest, recipient, idempotency_key))
        return DeliveryResult(status="sent", provider_message_id=f"msg_{digest.digest_id}")


__all__ = ["FakeDeliverer", "FakeLLMProvider", "RateLimitError", "db_session_factory"]
