"""Books a person may see in Audiobookshelf without a request of their own, and whose account
AudioARR limits there.

``book_unlocks`` holds one row per person and book: unlocked in the request app, in the
library already when their series request, watchlist or list asked for it, asked for by someone
else when they did, or listened to in Audiobookshelf (``core/library/unlocks.py``). While each
person sees only their own books, such a book gets the tag "Angefragt von …" like a requested
one.

``users.abs_limited_tag`` is the tag AudioARR limits the person's account in Audiobookshelf to,
``users.abs_limited_account`` that account (``core/library/abs_access.py``); empty for everyone
so far.

Revision ID: 0039
Revises: 0038
Create Date: 2026-11-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0039"
down_revision: str | None = "0038"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "book_unlocks",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("book_id", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_book_unlocks_book_id_books"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_book_unlocks_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_book_unlocks")),
        sa.UniqueConstraint("user_id", "book_id", name=op.f("uq_book_unlocks_user_id")),
    )
    op.create_index(op.f("ix_book_unlocks_book_id"), "book_unlocks", ["book_id"], unique=False)
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("abs_limited_tag", sa.String(length=255), nullable=True))
        batch.add_column(sa.Column("abs_limited_account", sa.String(length=64), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.drop_column("abs_limited_account")
        batch.drop_column("abs_limited_tag")
    op.drop_index(op.f("ix_book_unlocks_book_id"), table_name="book_unlocks")
    op.drop_table("book_unlocks")
