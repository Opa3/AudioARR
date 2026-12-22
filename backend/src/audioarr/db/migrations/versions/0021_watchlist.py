"""Watchlist and followed series per person (UP-18, AP-182).

Revision ID: 0021
Revises: 0020
Create Date: 2026-11-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0021"
down_revision: str | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "watchlist_items",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("book_id", sa.Integer(), nullable=False),
        sa.Column("series_id", sa.Integer(), nullable=True),
        sa.Column("handled_at", sa.DateTime(), nullable=True),
        sa.Column("outcome", sa.String(length=16), nullable=True),
        sa.Column("wish_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_watchlist_items_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_watchlist_items_book_id_books"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["series_id"],
            ["series.id"],
            name=op.f("fk_watchlist_items_series_id_series"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["wish_id"],
            ["wishes.id"],
            name=op.f("fk_watchlist_items_wish_id_wishes"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_watchlist_items")),
        sa.UniqueConstraint("user_id", "book_id", name=op.f("uq_watchlist_items_user_id")),
    )
    with op.batch_alter_table("watchlist_items", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_watchlist_items_user_id"), ["user_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_watchlist_items_book_id"), ["book_id"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_watchlist_items_series_id"), ["series_id"], unique=False
        )
    op.create_table(
        "series_follows",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("series_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_series_follows_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["series_id"],
            ["series.id"],
            name=op.f("fk_series_follows_series_id_series"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_series_follows")),
        sa.UniqueConstraint("user_id", "series_id", name=op.f("uq_series_follows_user_id")),
    )
    with op.batch_alter_table("series_follows", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_series_follows_user_id"), ["user_id"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_series_follows_series_id"), ["series_id"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("series_follows", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_series_follows_series_id"))
        batch_op.drop_index(batch_op.f("ix_series_follows_user_id"))
    op.drop_table("series_follows")
    with op.batch_alter_table("watchlist_items", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_watchlist_items_series_id"))
        batch_op.drop_index(batch_op.f("ix_watchlist_items_book_id"))
        batch_op.drop_index(batch_op.f("ix_watchlist_items_user_id"))
    op.drop_table("watchlist_items")
