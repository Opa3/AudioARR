"""Users: the colour theme at the account.

Besides light or dark (``users.theme``) a person can now choose a colour theme (Graphit, which
the app always had, and Espresso, Hermes Teal, Nous Blue, Midnight, Ember, Rosé, Wald), each
with a light and a dark variant. ``users.palette`` keeps the choice, like the look and the
language, so that it follows the person to every browser. Empty for everyone so far, which
means the look the app always had.

Revision ID: 0041
Revises: 0040
Create Date: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0041"
down_revision: str | None = "0040"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("palette", sa.String(length=16), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.drop_column("palette")
