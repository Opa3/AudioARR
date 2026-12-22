"""Downloads: seed protection for MyAnonamouse (UP-21, AP-210 to AP-214).

When the minimum seed time was reached, the current hit-and-run warning, and whether a
freeleech wedge was spent.

Revision ID: 0023
Revises: 0022
Create Date: 2026-11-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("downloads") as batch:
        batch.add_column(sa.Column("seed_satisfied_at", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("seed_warning", sa.Text(), nullable=True))
        batch.add_column(sa.Column("seed_warned_at", sa.DateTime(), nullable=True))
        batch.add_column(
            sa.Column("freeleech_wedge", sa.Boolean(), nullable=False, server_default=sa.false())
        )


def downgrade() -> None:
    with op.batch_alter_table("downloads") as batch:
        batch.drop_column("freeleech_wedge")
        batch.drop_column("seed_warned_at")
        batch.drop_column("seed_warning")
        batch.drop_column("seed_satisfied_at")
