"""Add embeddings, story clusters, and eval_runs tables.

Revision ID: 0002_clusters_evals
Revises: 0001_initial_schema
Create Date: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision: str = "0002_clusters_evals"
down_revision: str | Sequence[str] | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")
        embedding_type: sa.types.TypeEngine[object] = Vector(1536)
    else:
        embedding_type = sa.JSON()

    op.add_column("articles", sa.Column("embedding", embedding_type, nullable=True))

    op.create_table(
        "clusters",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("label", sa.String(length=250), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_clusters_user_id", "clusters", ["user_id"])

    op.create_table(
        "cluster_articles",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("cluster_id", sa.Integer(), sa.ForeignKey("clusters.id"), nullable=False),
        sa.Column("article_id", sa.Integer(), sa.ForeignKey("articles.id"), nullable=False),
        sa.Column("is_primary", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("cluster_id", "article_id", name="uq_cluster_article"),
    )
    op.create_index("ix_cluster_articles_cluster_id", "cluster_articles", ["cluster_id"])
    op.create_index("ix_cluster_articles_article_id", "cluster_articles", ["article_id"])

    with op.batch_alter_table("digest_items") as batch_op:
        batch_op.add_column(sa.Column("cluster_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_digest_items_cluster_id", "clusters", ["cluster_id"], ["id"]
        )
        batch_op.create_index("ix_digest_items_cluster_id", ["cluster_id"])

    op.create_table(
        "eval_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("dataset_version", sa.String(length=50), nullable=False),
        sa.Column("prompt_version", sa.String(length=50), nullable=False),
        sa.Column("model", sa.String(length=100), nullable=False),
        sa.Column("metrics", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("eval_runs")
    with op.batch_alter_table("digest_items") as batch_op:
        batch_op.drop_index("ix_digest_items_cluster_id")
        batch_op.drop_constraint("fk_digest_items_cluster_id", type_="foreignkey")
        batch_op.drop_column("cluster_id")
    op.drop_table("cluster_articles")
    op.drop_table("clusters")
    op.drop_column("articles", "embedding")
