"""Optional SMTP email deliverer (e.g. Gmail App Password) for multi-recipient broadcasts."""

import logging
import smtplib
from email.message import EmailMessage

from newsdigest.delivery.base import DeliveryResult
from newsdigest.delivery.email_resend import parse_recipient_list
from newsdigest.pipeline.compose import DigestPayload

logger = logging.getLogger(__name__)


class SMTPDeliverer:
    """Sends HTML + plaintext digest emails over SMTP SSL/STARTTLS."""

    channel = "email"

    def __init__(
        self,
        host: str,
        port: int,
        username: str,
        password: str,
        sender: str = "",
    ) -> None:
        self.host = host.strip()
        self.port = port
        self.username = username.strip()
        self.password = password.strip()
        self.sender = sender.strip() or self.username
        if not self.username or not self.password:
            raise ValueError("SMTP_USERNAME and SMTP_PASSWORD must be set for SMTP delivery")

    def send(
        self,
        digest: DigestPayload,
        recipient: str,
        idempotency_key: str,
    ) -> DeliveryResult:
        recipients = parse_recipient_list(recipient)
        if not recipients:
            return DeliveryResult(status="failed", error="No valid email recipients")

        msg = EmailMessage()
        msg["Subject"] = digest.subject
        msg["From"] = self.sender
        msg["To"] = ", ".join(recipients)
        msg["X-Idempotency-Key"] = idempotency_key
        msg.set_content(digest.text_body)
        msg.add_alternative(digest.html_body, subtype="html")

        try:
            if self.port == 465:
                with smtplib.SMTP_SSL(self.host, self.port, timeout=20) as smtp:
                    smtp.login(self.username, self.password)
                    smtp.send_message(msg)
            else:
                with smtplib.SMTP(self.host, self.port, timeout=20) as smtp:
                    smtp.starttls()
                    smtp.login(self.username, self.password)
                    smtp.send_message(msg)
            return DeliveryResult(status="sent", provider_message_id=f"smtp:{idempotency_key}")
        except Exception as exc:
            logger.error("SMTP delivery failed for digest_id=%s: %s", digest.digest_id, exc)
            return DeliveryResult(status="failed", error=str(exc))
