"""Langfuse v5 tracing wrapper with secret/email scrubbing and safe no-op fallback."""

import logging
import re
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from newsdigest.config import Settings

logger = logging.getLogger(__name__)

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_SECRET_RE = re.compile(r"\b(?:sk|pk|re|whsec)-[A-Za-z0-9_-]{8,}\b")


def scrub_text(value: str) -> str:
    """Redact email addresses and API key patterns before sending telemetry."""
    cleaned = _EMAIL_RE.sub("[REDACTED_EMAIL]", value)
    return _SECRET_RE.sub("[REDACTED_SECRET]", cleaned)


def _scrub_value(val: Any) -> Any:
    if isinstance(val, str):
        return scrub_text(val)
    if isinstance(val, dict):
        return scrub_metadata(val)
    if isinstance(val, list):
        return [_scrub_value(item) for item in val]
    return val


def scrub_metadata(data: dict[str, Any] | None) -> dict[str, Any]:
    """Return a copy of metadata with sensitive keys/values redacted."""
    if not data:
        return {}
    sanitized: dict[str, Any] = {}
    for key, val in data.items():
        lower_key = key.lower()
        if any(s in lower_key for s in ("secret", "token", "password", "api_key", "email")):
            sanitized[key] = "[REDACTED]"
        else:
            sanitized[key] = _scrub_value(val)
    return sanitized


class SpanHandle:
    """Minimal handle exposed inside `with tracer.span(...)`."""

    def __init__(self, observation: Any | None = None) -> None:
        self._obs = observation

    def set_attributes(self, metadata: dict[str, Any]) -> None:
        if self._obs is None:
            return
        try:
            self._obs.update(metadata=scrub_metadata(metadata))
        except Exception as exc:  # pragma: no cover - defensive telemetry guard
            logger.debug("Langfuse span update failed: %s", exc)

    def set_io(
        self,
        input_data: Any = None,
        output_data: Any = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        if self._obs is None:
            return
        try:
            kwargs: dict[str, Any] = {}
            if input_data is not None:
                kwargs["input"] = _scrub_value(input_data)
            if output_data is not None:
                kwargs["output"] = _scrub_value(output_data)
            if metadata is not None:
                kwargs["metadata"] = scrub_metadata(metadata)
            if kwargs:
                self._obs.update(**kwargs)
        except Exception as exc:  # pragma: no cover
            logger.debug("Langfuse span IO update failed: %s", exc)

    def set_generation(
        self,
        model: str,
        version: str,
        input_tokens: int,
        output_tokens: int,
        cost_usd: float,
        input_data: Any = None,
        output_data: Any = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        if self._obs is None:
            return
        try:
            self._obs.update(
                model=model,
                version=version,
                input=_scrub_value(input_data) if input_data is not None else None,
                output=_scrub_value(output_data) if output_data is not None else None,
                usage_details={"input": input_tokens, "output": output_tokens},
                cost_details={"total": cost_usd},
                metadata=scrub_metadata(metadata) if metadata else None,
            )
        except Exception as exc:  # pragma: no cover
            logger.debug("Langfuse generation update failed: %s", exc)


class DigestTracer:
    """Wraps Langfuse client; acts as a safe no-op when keys are unconfigured."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._client: Any | None = None
        if settings and settings.langfuse_public_key and settings.langfuse_secret_key:
            try:
                from langfuse import Langfuse

                base_url = settings.resolved_langfuse_url() or "https://cloud.langfuse.com"
                self._client = Langfuse(
                    public_key=settings.langfuse_public_key,
                    secret_key=settings.langfuse_secret_key,
                    base_url=base_url,
                )
            except Exception as exc:  # pragma: no cover - optional external telemetry
                logger.warning("Could not initialize Langfuse client, continuing without: %s", exc)
                self._client = None

    @property
    def enabled(self) -> bool:
        return self._client is not None

    @contextmanager
    def span(
        self,
        name: str,
        as_type: str = "span",
        metadata: dict[str, Any] | None = None,
        input_data: Any = None,
    ) -> Iterator[SpanHandle]:
        """Open a nested Langfuse observation or a zero-cost no-op span."""
        if self._client is None:
            yield SpanHandle(None)
            return

        clean_meta = scrub_metadata(metadata)
        clean_in = _scrub_value(input_data) if input_data is not None else None
        with self._client.start_as_current_observation(
            as_type=as_type,
            name=name,
            input=clean_in,
            metadata=clean_meta,
        ) as obs:
            yield SpanHandle(obs)

    def score_trace(self, name: str, value: float, comment: str | None = None) -> None:
        """Attach a numeric evaluation score (e.g. faithfulness) to the active trace."""
        if self._client is None:
            return
        try:
            self._client.score_current_trace(
                name=name,
                value=float(value),
                comment=scrub_text(comment) if comment else None,
            )
        except Exception as exc:  # pragma: no cover
            logger.debug("Langfuse score_current_trace failed: %s", exc)

    def get_trace_url(self) -> str | None:
        """Return the clickable Langfuse URL for the currently active trace, if any."""
        if self._client is None:
            return None
        try:
            url = self._client.get_trace_url()
            return str(url) if url else None
        except Exception:  # pragma: no cover
            return None

    def flush(self) -> None:
        """Flush buffered spans to Langfuse at the end of a job run."""
        if self._client is None:
            return
        try:
            self._client.flush()
        except Exception as exc:  # pragma: no cover
            logger.debug("Langfuse flush failed: %s", exc)
