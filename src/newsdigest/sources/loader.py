"""Load feed definitions from sources.yaml or CLI into SQLite."""

from dataclasses import dataclass
from pathlib import Path

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from newsdigest.db.models import Source


@dataclass(slots=True)
class SourceConfig:
    """A single feed entry parsed from sources.yaml."""

    name: str
    url: str
    enabled: bool = True


def load_sources_yaml(path: Path) -> list[SourceConfig]:
    """Read and validate feed entries from a YAML configuration file."""
    if not path.exists():
        raise FileNotFoundError(f"Sources file not found: {path}")

    raw_data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    raw_sources = raw_data.get("sources", [])
    if not isinstance(raw_sources, list):
        raise ValueError("`sources` in sources.yaml must be a list")

    configs: list[SourceConfig] = []
    for item in raw_sources:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "")).strip()
        url = str(item.get("url", "")).strip()
        enabled = bool(item.get("enabled", True))
        if not name or not url:
            continue
        configs.append(SourceConfig(name=name, url=url, enabled=enabled))
    return configs


def sync_sources_from_yaml(
    session: Session,
    path: Path,
    user_id: int = 1,
) -> tuple[int, int]:
    """Upsert sources from YAML into the DB without overwriting cached ETag headers.

    Returns (added_count, updated_count).
    """
    configs = load_sources_yaml(path)
    existing_by_url = {
        src.feed_url: src
        for src in session.scalars(select(Source).where(Source.user_id == user_id)).all()
    }

    added = 0
    updated = 0
    for cfg in configs:
        target_status = "active" if cfg.enabled else "paused"
        existing = existing_by_url.get(cfg.url)
        if existing is None:
            session.add(
                Source(
                    user_id=user_id,
                    name=cfg.name,
                    feed_url=cfg.url,
                    status=target_status,
                )
            )
            added += 1
        else:
            changed = False
            if existing.name != cfg.name:
                existing.name = cfg.name
                changed = True
            if existing.status != target_status:
                existing.status = target_status
                changed = True
            if changed:
                updated += 1

    session.flush()
    return added, updated


def add_source_to_db(
    session: Session,
    name: str,
    feed_url: str,
    user_id: int = 1,
) -> tuple[Source, bool]:
    """Insert a new active source or return the existing row. Returns (source, created)."""
    clean_url = feed_url.strip()
    clean_name = name.strip()
    existing = session.scalar(
        select(Source).where(Source.user_id == user_id, Source.feed_url == clean_url)
    )
    if existing is not None:
        return existing, False

    source = Source(
        user_id=user_id,
        name=clean_name,
        feed_url=clean_url,
        status="active",
    )
    session.add(source)
    session.flush()
    return source, True
