"""Upgrades: a cutoff in the quality profile and what the automatic upgrades checked.

``quality_profiles.upgrade_until_format`` and ``upgrade_until_bitrate_kbps`` say from which
quality on a book is good enough. ``upgrade_checks`` remembers per book folder when the
indexers were last asked for a better release and whether a person took the folder out.

Revision ID: 0035
Revises: 0034
Create Date: 2026-11-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0035"
down_revision: str | None = "0034"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("quality_profiles") as batch:
        batch.add_column(sa.Column("upgrade_until_format", sa.String(length=32), nullable=True))
        batch.add_column(sa.Column("upgrade_until_bitrate_kbps", sa.Integer(), nullable=True))
    op.create_table(
        "upgrade_checks",
        sa.Column("library_item_id", sa.Integer(), nullable=False),
        sa.Column("checked_at", sa.DateTime(), nullable=True),
        sa.Column("outcome", sa.String(length=16), nullable=True),
        sa.Column("hits", sa.Integer(), nullable=False),
        sa.Column("skip", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["library_item_id"],
            ["library_items.id"],
            name=op.f("fk_upgrade_checks_library_item_id_library_items"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("library_item_id", name=op.f("pk_upgrade_checks")),
    )
    with op.batch_alter_table("upgrade_checks", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_upgrade_checks_checked_at"), ["checked_at"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("upgrade_checks", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_upgrade_checks_checked_at"))
    op.drop_table("upgrade_checks")
    with op.batch_alter_table("quality_profiles") as batch:
        batch.drop_column("upgrade_until_bitrate_kbps")
        batch.drop_column("upgrade_until_format")
