"""Library: whether each book folder lies where the name templates put it (UP-24, AP-240).

Revision ID: 0025
Revises: 0024
Create Date: 2026-11-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0025"
down_revision: str | None = "0024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "library_checks",
        sa.Column("library_item_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("sure", sa.Boolean(), nullable=False),
        sa.Column("expected_path", sa.String(length=4096), nullable=True),
        sa.Column("findings", sa.JSON(), nullable=False),
        sa.Column("identity", sa.JSON(), nullable=False),
        sa.Column("checked_at", sa.DateTime(), nullable=False),
        sa.Column("ignored", sa.Boolean(), nullable=False),
        sa.Column("ignored_key", sa.String(length=4200), nullable=True),
        sa.Column("ignored_by", sa.String(length=255), nullable=True),
        sa.Column("ignored_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["library_item_id"],
            ["library_items.id"],
            name=op.f("fk_library_checks_library_item_id_library_items"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("library_item_id", name=op.f("pk_library_checks")),
    )
    with op.batch_alter_table("library_checks", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_library_checks_status"), ["status"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("library_checks", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_library_checks_status"))
    op.drop_table("library_checks")
