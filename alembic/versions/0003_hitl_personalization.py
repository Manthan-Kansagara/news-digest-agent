"""Add HITL approval checkpoints, digest_type, topic weights, and why_this_item.

Revision ID: 0003_hitl_personalization
Revises: 0002_clusters_evals
Create Date: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_hitl_personalization"
down_revision: str | Sequence[str] | None = "0002_clusters_evals"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "require_digest_approval",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.add_column(
        "users",
        sa.Column("topic_weights", sa.JSON(), nullable=False, server_default="{}"),
    )
    op.add_column(
        "digests",
        sa.Column("digest_type", sa.String(length=20), nullable=False, server_default="daily"),
    )
    op.add_column(
        "digest_items",
        sa.Column("why_this_item", sa.Text(), nullable=False, server_default=""),
    )
    op.create_table(
        "approval_checkpoints",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("thread_id", sa.String(length=120), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("target_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("state_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("thread_id", name="uq_approval_checkpoints_thread_id"),
    )
    op.create_index("ix_approval_checkpoints_thread_id", "approval_checkpoints", ["thread_id"])
    op.create_index("ix_approval_checkpoints_user_id", "approval_checkpoints", ["user_id"])
    op.create_index("ix_approval_checkpoints_target_id", "approval_checkpoints", ["target_id"])


def downgrade() -> None:
    op.drop_table("approval_checkpoints")
    op.drop_column("digest_items", "why_this_item")
    op.drop_column("digests", "digest_type")
    op.drop_column("users", "topic_weights")
    op.drop_column("users", "require_digest_approval")
