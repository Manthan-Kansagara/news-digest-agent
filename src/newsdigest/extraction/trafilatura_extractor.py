"""Article extraction backed by trafilatura."""

import trafilatura

from newsdigest.extraction.base import ExtractionResult

MIN_EXTRACTED_CHARS = 150


class TrafilaturaExtractor:
    """Extracts main article text using trafilatura."""

    def __init__(self, min_chars: int = MIN_EXTRACTED_CHARS) -> None:
        self.min_chars = min_chars

    def extract(self, url: str, html: str | None) -> ExtractionResult:
        if not html or not html.strip():
            return ExtractionResult(text=None, title=None, status="failed")

        text = trafilatura.extract(
            html,
            url=url,
            include_comments=False,
            include_tables=False,
            favor_precision=True,
        )
        metadata = trafilatura.extract_metadata(html, default_url=url)
        title = metadata.title.strip() if metadata and metadata.title else None

        if not text or len(text.strip()) < self.min_chars:
            return ExtractionResult(text=None, title=title, status="failed")

        return ExtractionResult(text=text.strip(), title=title, status="ok")
