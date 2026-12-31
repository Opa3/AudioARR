"""What the statistics count over time: traffic per day and how full the disks were.

``downloads.counted_*`` stays ``NULL`` for downloads that exist already: what they moved before
the counting started is not put into one day.

Revision ID: 0047
Revises: 0046
Create Date: 2026-12-31
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0047"
down_revision: str | None = "0046"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "transfer_days",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("client", sa.String(length=32), nullable=False),
        sa.Column("category", sa.String(length=100), nullable=False),
        sa.Column("indexer", sa.String(length=255), nullable=False),
        sa.Column("downloaded_bytes", sa.BigInteger(), nullable=False),
        sa.Column("uploaded_bytes", sa.BigInteger(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_transfer_days")),
        sa.UniqueConstraint(
            "day", "client", "category", "indexer", name=op.f("uq_transfer_days_day")
        ),
    )
    op.create_table(
        "disk_days",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("path", sa.String(length=4096), nullable=False),
        sa.Column("total_bytes", sa.BigInteger(), nullable=False),
        sa.Column("used_bytes", sa.BigInteger(), nullable=False),
        sa.Column("free_bytes", sa.BigInteger(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_disk_days")),
        sa.UniqueConstraint("day", "path", name=op.f("uq_disk_days_day")),
    )
    op.add_column("downloads", sa.Column("counted_downloaded_bytes", sa.BigInteger()))
    op.add_column("downloads", sa.Column("counted_uploaded_bytes", sa.BigInteger()))


def downgrade() -> None:
    with op.batch_alter_table("downloads") as batch:
        batch.drop_column("counted_uploaded_bytes")
        batch.drop_column("counted_downloaded_bytes")
    op.drop_table("disk_days")
    op.drop_table("transfer_days")
