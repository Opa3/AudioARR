"""E-books in Audiobookshelf: the entry there, the message to the person, the upright cover.

``ebook_requests`` learns where Audiobookshelf shows the book (``abs_item_id``), when the people
who asked were told (``ready_at``) and its upright cover (``portrait_url``). ``ebook_followers``
holds everyone else who asked for the same book, ``ebook_covers`` what the lookup of upright
covers found. E-books that are done already count as told, so nobody gets a message about an old
one.

Revision ID: 0044
Revises: 0043
Create Date: 2026-12-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0044"
down_revision: str | None = "0043"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("ebook_requests") as batch:
        batch.add_column(sa.Column("portrait_url", sa.String(length=2048), nullable=True))
        batch.add_column(sa.Column("abs_item_id", sa.String(length=64), nullable=True))
        batch.add_column(sa.Column("ready_at", sa.DateTime(), nullable=True))
        batch.create_index(op.f("ix_ebook_requests_abs_item_id"), ["abs_item_id"])
    op.execute("UPDATE ebook_requests SET ready_at = done_at WHERE status = 'done'")
    op.create_table(
        "ebook_followers",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("request_id", sa.Integer(), nullable=False),
        sa.Column("login", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["request_id"],
            ["ebook_requests.id"],
            name=op.f("fk_ebook_followers_request_id_ebook_requests"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ebook_followers")),
        sa.UniqueConstraint("request_id", "login", name=op.f("uq_ebook_followers_request_id")),
    )
    op.create_index(op.f("ix_ebook_followers_login"), "ebook_followers", ["login"])
    op.create_table(
        "ebook_covers",
        sa.Column("key", sa.String(length=400), nullable=False),
        sa.Column("url", sa.String(length=2048), nullable=True),
        sa.Column("checked_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("key", name=op.f("pk_ebook_covers")),
    )


def downgrade() -> None:
    op.drop_table("ebook_covers")
    op.drop_table("ebook_followers")
    with op.batch_alter_table("ebook_requests") as batch:
        batch.drop_index(op.f("ix_ebook_requests_abs_item_id"))
        batch.drop_column("ready_at")
        batch.drop_column("abs_item_id")
        batch.drop_column("portrait_url")
