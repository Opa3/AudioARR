"""Users: an own fallback language.

Next to the own preferred language (``default_language``) a person can say which language
their wishes fall back to (``core/language_fallback.py``): ``none`` for none at all, ``de`` or
``en``. Empty means the general setting (``general.fallback_language``) applies, as before.

Revision ID: 0033
Revises: 0032
Create Date: 2026-11-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0033"
down_revision: str | None = "0032"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("fallback_language", sa.String(length=8), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.drop_column("fallback_language")
