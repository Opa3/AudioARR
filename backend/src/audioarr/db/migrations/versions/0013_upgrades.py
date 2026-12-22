"""Upgrades: a wish can look for a better release of a book in the library and replace it.

Revision ID: 0013
Revises: 0012
Create Date: 2026-11-18
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("wishes") as batch:
        batch.add_column(sa.Column("replaces_item_id", sa.Integer(), nullable=True))
        batch.create_foreign_key(
            op.f("fk_wishes_replaces_item_id_library_items"),
            "library_items",
            ["replaces_item_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_index(op.f("ix_wishes_replaces_item_id"), ["replaces_item_id"])


def downgrade() -> None:
    with op.batch_alter_table("wishes") as batch:
        batch.drop_index(op.f("ix_wishes_replaces_item_id"))
        batch.drop_constraint(op.f("fk_wishes_replaces_item_id_library_items"), type_="foreignkey")
        batch.drop_column("replaces_item_id")
