"""M4B: which encoder merges the book, Audiobookshelf's or AudioARR's own ffmpeg (AP-079).

Revision ID: 0022
Revises: 0021
Create Date: 2026-11-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0022"
down_revision: str | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("m4b_conversions") as batch:
        batch.add_column(sa.Column("engine", sa.String(length=16), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("m4b_conversions") as batch:
        batch.drop_column("engine")
