"""Article extraction backed by newspaper4k."""

import warnings

import newspaper

from newsdigest.extraction.base import ExtractionResult

MIN_EXTRACTED_CHARS = 150


class NewspaperExtractor:
    """Extracts main article text using newspaper4k."""

    def __init__(self, min_chars: int = MIN_EXTRACTED_CHARS) -> None:
        self.min_chars = min_chars

    def extract(self, url: str, html: str | None) -> ExtractionResult:
        if not html or not html.strip():
            return ExtractionResult(text=None, title=None, status="failed")

        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            article = newspaper.Article(url)
            article.download(input_html=html)
            article.parse()

        title = article.title.strip() if article.title else None
        text = article.text.strip() if article.text else ""
        if len(text) < self.min_chars:
            return ExtractionResult(text=None, title=title, status="failed")

        return ExtractionResult(text=text, title=title, status="ok")
