"""Add daily lookback duration and schedule control fields to users.

Revision ID: 0004_schedule_duration_controls
Revises: 0003_hitl_personalization
Create Date: 2026-12-16
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_schedule_duration_controls"
down_revision: str | Sequence[str] | None = "0003_hitl_personalization"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("daily_lookback_hours", sa.Integer(), nullable=True),
    )
    op.add_column(
        "users",
        sa.Column(
            "auto_schedule_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
    )
    op.add_column(
        "users",
        sa.Column("last_scheduled_digest_date", sa.String(length=10), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("users", "last_scheduled_digest_date")
    op.drop_column("users", "auto_schedule_enabled")
    op.drop_column("users", "daily_lookback_hours")
