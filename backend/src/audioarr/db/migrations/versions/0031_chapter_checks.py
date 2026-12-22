"""Chapter marks: what the check found for each book and what Audible offers.

Revision ID: 0031
Revises: 0030
Create Date: 2026-11-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0031"
down_revision: str | None = "0030"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "chapter_checks",
        sa.Column("library_item_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("findings", sa.JSON(), nullable=False),
        sa.Column("chapter_count", sa.Integer(), nullable=False),
        sa.Column("duration", sa.Float(), nullable=True),
        sa.Column("asin", sa.String(length=16), nullable=True),
        sa.Column("asin_by_hand", sa.String(length=16), nullable=True),
        sa.Column("fit", sa.String(length=16), nullable=True),
        sa.Column("proposal", sa.JSON(), nullable=True),
        sa.Column("looked_up_at", sa.DateTime(), nullable=True),
        sa.Column("ignored", sa.Boolean(), nullable=False),
        sa.Column("ignored_by", sa.String(length=255), nullable=True),
        sa.Column("ignored_at", sa.DateTime(), nullable=True),
        sa.Column("repaired_at", sa.DateTime(), nullable=True),
        sa.Column("repaired_by", sa.String(length=255), nullable=True),
        sa.Column("previous", sa.JSON(), nullable=True),
        sa.Column("checked_at", sa.DateTime(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["library_item_id"],
            ["library_items.id"],
            name=op.f("fk_chapter_checks_library_item_id_library_items"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("library_item_id", name=op.f("pk_chapter_checks")),
    )
    with op.batch_alter_table("chapter_checks", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_chapter_checks_status"), ["status"], unique=False)
        batch_op.create_index(batch_op.f("ix_chapter_checks_fit"), ["fit"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("chapter_checks", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_chapter_checks_fit"))
        batch_op.drop_index(batch_op.f("ix_chapter_checks_status"))
    op.drop_table("chapter_checks")
