"""Compare trafilatura vs newspaper4k on enabled sources.

Usage:
    uv run python scripts/bakeoff_extractors.py --per-source 2
"""

import argparse
import statistics
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from newsdigest.config import get_settings
from newsdigest.db.models import Source
from newsdigest.extraction.base import Extractor
from newsdigest.extraction.fallback import fetch_article_html
from newsdigest.extraction.newspaper_extractor import NewspaperExtractor
from newsdigest.extraction.trafilatura_extractor import TrafilaturaExtractor
from newsdigest.sources.feeds import fetch_feed
from newsdigest.sources.loader import load_sources_yaml


@dataclass(slots=True)
class ExtractorStats:
    """Mutable benchmark counters for one article extractor."""

    ok: int = 0
    total: int = 0
    lengths: list[float] = field(default_factory=list)
    ms: list[float] = field(default_factory=list)


def run_bakeoff(sources_path: Path, per_source: int = 2) -> None:
    """Fetch sample articles from enabled sources and compare both extractors."""
    settings = get_settings()
    configs = [c for c in load_sources_yaml(sources_path) if c.enabled]
    extractors: dict[str, Extractor] = {
        "trafilatura": TrafilaturaExtractor(),
        "newspaper4k": NewspaperExtractor(),
    }
    stats: dict[str, ExtractorStats] = {name: ExtractorStats() for name in extractors}

    with httpx.Client() as client:
        for cfg in configs:
            source = Source(name=cfg.name, feed_url=cfg.url)
            feed_res = fetch_feed(
                source=source,
                http_client=client,
                user_agent=settings.user_agent,
                timeout=settings.http_timeout_seconds,
            )
            if feed_res.status != "ok":
                print(f"[SKIP] {cfg.name}: {feed_res.error}")
                continue

            for entry in feed_res.entries[:per_source]:
                html = fetch_article_html(
                    url=entry.url,
                    http_client=client,
                    user_agent=settings.user_agent,
                    timeout=settings.http_timeout_seconds,
                )
                print(f"\nArticle: {entry.title[:70]} ({cfg.name})")
                for name, ext in extractors.items():
                    t0 = time.perf_counter()
                    res = ext.extract(entry.url, html)
                    elapsed_ms = (time.perf_counter() - t0) * 1000
                    bucket = stats[name]
                    bucket.total += 1
                    bucket.ms.append(elapsed_ms)
                    if res.status == "ok" and res.text:
                        bucket.ok += 1
                        bucket.lengths.append(float(len(res.text)))
                        print(
                            f"  {name:12s} -> OK   "
                            f"({len(res.text):5d} chars, {elapsed_ms:5.1f} ms)"
                        )
                    else:
                        print(f"  {name:12s} -> FAIL ({elapsed_ms:5.1f} ms)")

    print("\n=== Bake-off Summary ===")
    for name, bucket in stats.items():
        rate = (bucket.ok / bucket.total * 100) if bucket.total else 0.0
        med_len = statistics.median(bucket.lengths) if bucket.lengths else 0.0
        med_ms = statistics.median(bucket.ms) if bucket.ms else 0.0
        print(
            f"{name:12s}: {bucket.ok}/{bucket.total} ({rate:5.1f}%) | "
            f"median chars={med_len:6.0f} | median time={med_ms:5.1f} ms"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare trafilatura vs newspaper4k.")
    parser.add_argument("--sources", type=Path, default=Path("sources.yaml"))
    parser.add_argument("--per-source", type=int, default=2)
    args = parser.parse_args()
    run_bakeoff(args.sources, per_source=args.per_source)


if __name__ == "__main__":
    main()
