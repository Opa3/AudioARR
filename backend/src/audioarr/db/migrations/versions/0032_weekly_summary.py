"""Notifications per person: the weekly summary (switch, weekday, time, next run).

Revision ID: 0032
Revises: 0031
Create Date: 2026-11-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0032"
down_revision: str | None = "0031"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("notification_preferences") as batch:
        batch.add_column(
            sa.Column("summary", sa.Boolean(), server_default=sa.false(), nullable=False)
        )
        batch.add_column(
            sa.Column("summary_day", sa.String(length=9), server_default="monday", nullable=False)
        )
        batch.add_column(
            sa.Column("summary_time", sa.String(length=5), server_default="08:00", nullable=False)
        )
        batch.add_column(sa.Column("summary_next_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("notification_preferences") as batch:
        batch.drop_column("summary_next_at")
        batch.drop_column("summary_time")
        batch.drop_column("summary_day")
        batch.drop_column("summary")
