"""Suggestions of the language model on the discover page, and those someone dismissed (UP-27).

Revision ID: 0027
Revises: 0026
Create Date: 2026-11-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0027"
down_revision: str | None = "0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ai_recommendations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("items", sa.JSON(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("model", sa.String(length=128), nullable=False),
        sa.Column("call_id", sa.Integer(), nullable=True),
        sa.Column("made_at", sa.DateTime(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_ai_recommendations_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_recommendations")),
        sa.UniqueConstraint("user_id", "language", name=op.f("uq_ai_recommendations_user_id")),
    )
    with op.batch_alter_table("ai_recommendations", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_ai_recommendations_user_id"), ["user_id"], unique=False
        )
    op.create_table(
        "dismissed_recommendations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("asin", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column("authors", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_dismissed_recommendations_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dismissed_recommendations")),
        sa.UniqueConstraint("user_id", "asin", name=op.f("uq_dismissed_recommendations_user_id")),
    )
    with op.batch_alter_table("dismissed_recommendations", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_dismissed_recommendations_user_id"), ["user_id"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("dismissed_recommendations", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_dismissed_recommendations_user_id"))
    op.drop_table("dismissed_recommendations")
    with op.batch_alter_table("ai_recommendations", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_ai_recommendations_user_id"))
    op.drop_table("ai_recommendations")
