"""Add extra_email_recipients list to users for multi-recipient digest broadcast.

Revision ID: 0006_extra_email_recipients
Revises: 0005_web_scrape_selector
Create Date: 2026-12-16
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_extra_email_recipients"
down_revision: str | Sequence[str] | None = "0005_web_scrape_selector"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "extra_email_recipients",
            sa.JSON(),
            nullable=False,
            server_default="[]",
        ),
    )


def downgrade() -> None:
    op.drop_column("users", "extra_email_recipients")
