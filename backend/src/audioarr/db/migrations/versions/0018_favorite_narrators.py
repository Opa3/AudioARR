"""Favourite narrators per user for the discover page (UP-17, AP-176).

Revision ID: 0018
Revises: 0017
Create Date: 2026-11-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "favorite_narrators",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_favorite_narrators_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_favorite_narrators")),
        sa.UniqueConstraint("user_id", "name", name=op.f("uq_favorite_narrators_user_id")),
    )
    with op.batch_alter_table("favorite_narrators", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_favorite_narrators_user_id"), ["user_id"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("favorite_narrators", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_favorite_narrators_user_id"))
    op.drop_table("favorite_narrators")
