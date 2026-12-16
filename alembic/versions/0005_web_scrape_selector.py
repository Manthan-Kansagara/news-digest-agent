"""Add optional scrape_selector column on sources for non-RSS web fallback.

Revision ID: 0005_web_scrape_selector
Revises: 0004_schedule_duration_controls
Create Date: 2026-12-16
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_web_scrape_selector"
down_revision: str | Sequence[str] | None = "0004_schedule_duration_controls"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "sources",
        sa.Column("scrape_selector", sa.String(length=200), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("sources", "scrape_selector")
