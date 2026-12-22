"""Monitoring of series and authors: since when, with which profile, last check of an author.

Revision ID: 0010
Revises: 0009
Create Date: 2026-11-18
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("series") as batch:
        batch.add_column(sa.Column("monitored_since", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("monitor_profile_id", sa.Integer(), nullable=True))
        batch.create_foreign_key(
            op.f("fk_series_monitor_profile_id_quality_profiles"),
            "quality_profiles",
            ["monitor_profile_id"],
            ["id"],
            ondelete="SET NULL",
        )
    with op.batch_alter_table("authors") as batch:
        batch.add_column(
            sa.Column("monitored", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        batch.add_column(sa.Column("monitored_since", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("monitor_language", sa.String(length=8), nullable=True))
        batch.add_column(sa.Column("monitor_profile_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("works_checked_at", sa.DateTime(), nullable=True))
        batch.create_foreign_key(
            op.f("fk_authors_monitor_profile_id_quality_profiles"),
            "quality_profiles",
            ["monitor_profile_id"],
            ["id"],
            ondelete="SET NULL",
        )
    # A series monitored before this migration counts as monitored from now on.
    op.execute("UPDATE series SET monitored_since = CURRENT_TIMESTAMP WHERE monitored = 1")


def downgrade() -> None:
    with op.batch_alter_table("authors") as batch:
        batch.drop_constraint(
            op.f("fk_authors_monitor_profile_id_quality_profiles"), type_="foreignkey"
        )
        batch.drop_column("works_checked_at")
        batch.drop_column("monitor_profile_id")
        batch.drop_column("monitor_language")
        batch.drop_column("monitored_since")
        batch.drop_column("monitored")
    with op.batch_alter_table("series") as batch:
        batch.drop_constraint(
            op.f("fk_series_monitor_profile_id_quality_profiles"), type_="foreignkey"
        )
        batch.drop_column("monitor_profile_id")
        batch.drop_column("monitored_since")
