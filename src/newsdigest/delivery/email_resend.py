"""Email delivery via Resend HTTPS API."""

import logging

import resend
from resend.exceptions import ResendError

from newsdigest.delivery.base import DeliveryResult
from newsdigest.pipeline.compose import DigestPayload

logger = logging.getLogger(__name__)


class ResendEmailDeliverer:
    """Sends digest emails through Resend with idempotency keys."""

    channel = "email"

    def __init__(self, api_key: str, sender: str) -> None:
        if not api_key:
            raise ValueError("RESEND_API_KEY must be set to send email")
        if not sender:
            raise ValueError("EMAIL_FROM must be set to send email")
        self.api_key = api_key
        self.sender = sender

    def send(
        self,
        digest: DigestPayload,
        recipient: str,
        idempotency_key: str,
    ) -> DeliveryResult:
        if not recipient:
            return DeliveryResult(status="failed", error="EMAIL_TO is empty")

        resend.api_key = self.api_key
        params: resend.Emails.SendParams = {
            "from": self.sender,
            "to": [recipient],
            "subject": digest.subject,
            "text": digest.text_body,
            "html": digest.html_body,
        }
        options: resend.Emails.SendOptions = {"idempotency_key": idempotency_key}

        try:
            response = resend.Emails.send(params, options=options)
            message_id = response.get("id") if isinstance(response, dict) else None
            return DeliveryResult(status="sent", provider_message_id=message_id)
        except ResendError as exc:
            logger.error("Resend delivery failed for digest_id=%s: %s", digest.digest_id, exc)
            return DeliveryResult(status="failed", error=str(exc))
        except Exception as exc:  # pragma: no cover - defensive network catch
            logger.error("Unexpected email error for digest_id=%s: %s", digest.digest_id, exc)
            return DeliveryResult(status="failed", error=str(exc))
