"""Compose plain-text and HTML digest payloads from summarized and clustered stories."""

from dataclasses import dataclass, field
from datetime import datetime
from html import escape

from newsdigest.db.models import Article, Source, Summary


@dataclass(slots=True)
class DigestEntry:
    """One item rendered inside a digest."""

    article_id: int
    source_name: str
    url: str
    headline: str
    bullets: list[str]
    why_it_matters: str
    status: str
    also_covered_by: list[str] = field(default_factory=list)
    cluster_id: int | None = None
    faithfulness_score: float | None = None
    why_this_item: str = ""


@dataclass(slots=True)
class DigestPayload:
    """Complete formatted digest ready for delivery or dry-run printing."""

    digest_id: int
    subject: str
    text_body: str
    html_body: str
    items: list[DigestEntry]


def build_digest_entry(
    article: Article,
    source: Source,
    summary: Summary | None,
    also_covered_by: list[str] | None = None,
    cluster_id: int | None = None,
    why_this_item: str = "",
) -> DigestEntry:
    """Convert DB rows into a DigestEntry (title+excerpt fallback if unverified/failed)."""
    extra_sources = list(also_covered_by or [])
    if summary is not None and summary.status == "ok" and summary.bullets:
        return DigestEntry(
            article_id=article.id,
            source_name=source.name,
            url=article.url,
            headline=summary.headline,
            bullets=list(summary.bullets),
            why_it_matters=summary.why_it_matters,
            status="ok",
            also_covered_by=extra_sources,
            cluster_id=cluster_id,
            faithfulness_score=summary.faithfulness_score,
            why_this_item=why_this_item,
        )

    extractive_bullets = (
        list(summary.bullets)
        if summary is not None and summary.status == "rejected" and summary.bullets
        else []
    )
    return DigestEntry(
        article_id=article.id,
        source_name=source.name,
        url=article.url,
        headline=article.title,
        bullets=extractive_bullets,
        why_it_matters="",
        status=summary.status if summary is not None else "failed",
        also_covered_by=extra_sources,
        cluster_id=cluster_id,
        faithfulness_score=summary.faithfulness_score if summary else None,
        why_this_item=why_this_item,
    )


def compose_digest(
    digest_id: int,
    entries: list[DigestEntry],
    generated_at: datetime,
    title_prefix: str = "Personal News Digest",
) -> DigestPayload:
    """Render both plain text and clean HTML email bodies."""
    date_label = generated_at.strftime("%Y-%m-%d")
    subject = f"{title_prefix} - {date_label} ({len(entries)} items)"

    text_lines: list[str] = [
        f"{title_prefix} ({date_label})",
        "AI-generated summaries from your chosen sources. Always verify via the source link.",
        "",
    ]
    html_items: list[str] = []

    for entry in entries:
        text_lines.append(f"• {entry.headline}")
        for bullet in entry.bullets:
            prefix = "  [Excerpt] " if entry.status == "rejected" else "  - "
            text_lines.append(f"{prefix}{bullet}")
        if entry.why_it_matters:
            text_lines.append(f"  Why it matters: {entry.why_it_matters}")
        covered = (
            f" · Also covered by: {', '.join(entry.also_covered_by)}"
            if entry.also_covered_by
            else ""
        )
        text_lines.append(f"  Source: {entry.source_name}{covered} · {entry.url}")
        text_lines.append("")

        bullets_html = "".join(f"<li>{escape(b)}</li>" for b in entry.bullets)
        bullets_block = (
            f"<ul style='margin:6px 0;padding-left:20px;'>{bullets_html}</ul>"
            if bullets_html
            else ""
        )
        why_block = (
            "<p style='margin:4px 0;color:#374151;'>"
            f"<strong>Why it matters:</strong> {escape(entry.why_it_matters)}</p>"
            if entry.why_it_matters
            else ""
        )
        covered_html = (
            f" · Also covered by: {escape(', '.join(entry.also_covered_by))}"
            if entry.also_covered_by
            else ""
        )
        html_items.append(
            "<div style='margin-bottom:20px;padding-bottom:14px;border-bottom:1px solid #e5e7eb;'>"
            f"<h3 style='margin:0 0 6px 0;font-size:16px;'>{escape(entry.headline)}</h3>"
            f"{bullets_block}"
            f"{why_block}"
            f"<p style='margin:6px 0 0 0;font-size:13px;color:#6b7280;'>"
            f"Source: {escape(entry.source_name)}{covered_html} · "
            f"<a href='{escape(entry.url, quote=True)}'>Read original</a></p>"
            "</div>"
        )

    html_body = (
        "<html><body style='font-family:system-ui,-apple-system,sans-serif;max-width:680px;"
        "margin:24px auto;padding:0 16px;color:#111827;line-height:1.5;'>"
        f"<h2 style='margin-bottom:4px;'>{escape(title_prefix)} ({escape(date_label)})</h2>"
        "<p style='margin-top:0;font-size:13px;color:#6b7280;'>"
        "AI-generated summaries from your chosen sources. "
        "Original links included on every item.</p>"
        + "".join(html_items)
        + "</body></html>"
    )

    return DigestPayload(
        digest_id=digest_id,
        subject=subject,
        text_body="\n".join(text_lines).strip(),
        html_body=html_body,
        items=entries,
    )
