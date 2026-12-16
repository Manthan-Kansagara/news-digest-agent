"""Telegram delivery channel with 4,096-character message splitting and inline feedback."""

import logging
from typing import Any

import httpx

from newsdigest.delivery.base import DeliveryResult
from newsdigest.pipeline.compose import DigestPayload

logger = logging.getLogger(__name__)

TELEGRAM_MAX_CHARS = 4096
TELEGRAM_API_BASE = "https://api.telegram.org"


def split_telegram_message(text: str, max_length: int = TELEGRAM_MAX_CHARS) -> list[str]:
    """Split a long digest into chunks that each fit within Telegram's character limit."""
    stripped = text.strip()
    if not stripped:
        return []
    if len(stripped) <= max_length:
        return [stripped]

    chunks: list[str] = []
    current_lines: list[str] = []
    current_len = 0

    for line in stripped.splitlines():
        # Hard-wrap an abnormally long single line so no chunk ever exceeds max_length
        if len(line) > max_length:
            if current_lines:
                chunks.append("\n".join(current_lines))
                current_lines = []
                current_len = 0
            for start in range(0, len(line), max_length):
                chunks.append(line[start : start + max_length])
            continue

        added_len = len(line) + (1 if current_lines else 0)
        if current_len + added_len > max_length:
            chunks.append("\n".join(current_lines))
            current_lines = [line]
            current_len = len(line)
        else:
            current_lines.append(line)
            current_len += added_len

    if current_lines:
        chunks.append("\n".join(current_lines))

    return chunks


def build_feedback_keyboard(digest: DigestPayload) -> dict[str, Any] | None:
    """Build inline 👍/👎 buttons for digest items (up to 8 rows)."""
    if not digest.items:
        return None
    rows: list[list[dict[str, str]]] = []
    for idx, item in enumerate(digest.items[:8], start=1):
        label = item.headline[:24].rstrip()
        if len(item.headline) > 24:
            label += "..."
        rows.append(
            [
                {"text": f"👍 {idx}. {label}", "callback_data": f"fb:{item.article_id}:1"},
                {"text": "👎", "callback_data": f"fb:{item.article_id}:-1"},
            ]
        )
    return {"inline_keyboard": rows}


class TelegramDeliverer:
    """Sends digests to a user's linked Telegram chat via the Bot HTTP API."""

    channel = "telegram"

    def __init__(
        self,
        bot_token: str,
        http_client: httpx.Client | None = None,
        timeout: float = 15.0,
    ) -> None:
        if not bot_token:
            raise ValueError("TELEGRAM_BOT_TOKEN must be set to send Telegram messages")
        self.bot_token = bot_token
        self.http_client = http_client
        self.timeout = timeout

    def _post_message(
        self,
        client: httpx.Client,
        chat_id: str,
        text: str,
        reply_markup: dict[str, Any] | None = None,
    ) -> str | None:
        url = f"{TELEGRAM_API_BASE}/bot{self.bot_token}/sendMessage"
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "text": text,
            "disable_web_page_preview": True,
        }
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup

        response = client.post(url, json=payload, timeout=self.timeout)
        response.raise_for_status()
        body = response.json()
        if not body.get("ok"):
            raise RuntimeError(body.get("description") or "Telegram API returned ok=false")
        result = body.get("result") or {}
        msg_id = result.get("message_id")
        return str(msg_id) if msg_id is not None else None

    def send(
        self,
        digest: DigestPayload,
        recipient: str,
        idempotency_key: str,
    ) -> DeliveryResult:
        if not recipient:
            return DeliveryResult(status="failed", error="telegram_chat_id is empty")

        chunks = split_telegram_message(digest.text_body)
        if not chunks:
            return DeliveryResult(status="skipped", error="Empty digest text")

        keyboard = build_feedback_keyboard(digest)
        own_client = self.http_client is None
        client = self.http_client or httpx.Client()
        last_msg_id: str | None = None
        try:
            for idx, chunk in enumerate(chunks):
                is_last = idx == len(chunks) - 1
                last_msg_id = self._post_message(
                    client=client,
                    chat_id=recipient,
                    text=chunk,
                    reply_markup=keyboard if is_last else None,
                )
            return DeliveryResult(status="sent", provider_message_id=last_msg_id)
        except Exception as exc:
            logger.error(
                "Telegram delivery failed for digest_id=%s key=%s: %s",
                digest.digest_id,
                idempotency_key,
                exc,
            )
            return DeliveryResult(status="failed", error=str(exc))
        finally:
            if own_client:
                client.close()
