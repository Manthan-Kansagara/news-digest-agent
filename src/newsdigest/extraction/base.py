"""Base interface and result types for article text extraction."""

from dataclasses import dataclass
from typing import Literal, Protocol

ExtractionStatus = Literal["ok", "rss_fallback", "failed"]


@dataclass(slots=True)
class ExtractionResult:
    """Result of attempting to extract readable article text."""

    text: str | None
    title: str | None
    status: ExtractionStatus


class Extractor(Protocol):
    """Contract implemented by any article extraction library."""

    def extract(self, url: str, html: str | None) -> ExtractionResult:
        """Extract clean article text and title from raw HTML."""
        ...
