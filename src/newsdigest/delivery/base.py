"""Delivery interface and result types."""

from dataclasses import dataclass
from typing import Literal, Protocol

from newsdigest.pipeline.compose import DigestPayload

DeliveryStatus = Literal["sent", "failed", "skipped"]


@dataclass(slots=True)
class DeliveryResult:
    """Result of attempting to deliver a digest over a channel."""

    status: DeliveryStatus
    provider_message_id: str | None = None
    error: str | None = None


class Deliverer(Protocol):
    """Contract implemented by any delivery channel (Email, Telegram, etc.)."""

    channel: str

    def send(
        self,
        digest: DigestPayload,
        recipient: str,
        idempotency_key: str,
    ) -> DeliveryResult:
        """Send a digest idempotently and return a DeliveryResult."""
        ...
