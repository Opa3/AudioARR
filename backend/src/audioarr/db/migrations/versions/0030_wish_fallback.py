"""Wishes: the same work in the fallback language.

A wish for a book in the preferred language that finds no release can take the same work in
the fallback language (``general.fallback_language``). ``fallback_book_id`` is that book,
``fallback_state`` says how sure it is, and ``preferred_book_id`` keeps the book that was
wished first once the wish took the fallback.

Revision ID: 0030
Revises: 0029
Create Date: 2026-11-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0030"
down_revision: str | None = "0029"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("wishes") as batch:
        batch.add_column(sa.Column("fallback_book_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("fallback_state", sa.String(length=16), nullable=True))
        batch.add_column(sa.Column("fallback_checked_at", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("preferred_book_id", sa.Integer(), nullable=True))
        batch.create_foreign_key(
            op.f("fk_wishes_fallback_book_id_books"),
            "books",
            ["fallback_book_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_foreign_key(
            op.f("fk_wishes_preferred_book_id_books"),
            "books",
            ["preferred_book_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_index(op.f("ix_wishes_fallback_book_id"), ["fallback_book_id"])
        batch.create_index(op.f("ix_wishes_preferred_book_id"), ["preferred_book_id"])


def downgrade() -> None:
    with op.batch_alter_table("wishes") as batch:
        batch.drop_index(op.f("ix_wishes_preferred_book_id"))
        batch.drop_index(op.f("ix_wishes_fallback_book_id"))
        batch.drop_constraint(op.f("fk_wishes_preferred_book_id_books"), type_="foreignkey")
        batch.drop_constraint(op.f("fk_wishes_fallback_book_id_books"), type_="foreignkey")
        batch.drop_column("preferred_book_id")
        batch.drop_column("fallback_checked_at")
        batch.drop_column("fallback_state")
        batch.drop_column("fallback_book_id")
