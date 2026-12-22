"""Wishes: what the person asking chose beyond the book.

A note for whoever approves the wish, the version (abridged or not), a narrator and the
language the wish falls back to (``core/wishes.py``, ``WishOptions``).

Revision ID: 0034
Revises: 0033
Create Date: 2026-11-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0034"
down_revision: str | None = "0033"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("wishes") as batch:
        batch.add_column(sa.Column("note", sa.Text(), nullable=True))
        batch.add_column(sa.Column("wanted_version", sa.String(length=16), nullable=True))
        batch.add_column(sa.Column("wanted_narrator", sa.String(length=255), nullable=True))
        batch.add_column(sa.Column("fallback_choice", sa.String(length=8), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("wishes") as batch:
        batch.drop_column("fallback_choice")
        batch.drop_column("wanted_narrator")
        batch.drop_column("wanted_version")
        batch.drop_column("note")
