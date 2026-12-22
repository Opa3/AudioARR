"""Download tracking: when progress last changed, how long a download must seed, who started it.

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-18
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("downloads") as batch:
        batch.add_column(sa.Column("progress_changed_at", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("min_seed_seconds", sa.Integer(), nullable=True))
        batch.add_column(
            sa.Column("automatic", sa.Boolean(), nullable=False, server_default=sa.false())
        )


def downgrade() -> None:
    with op.batch_alter_table("downloads") as batch:
        batch.drop_column("automatic")
        batch.drop_column("min_seed_seconds")
        batch.drop_column("progress_changed_at")
