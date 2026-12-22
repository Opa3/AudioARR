"""Users: the look, the app language and the seen parts of the introduction at the account.

Until now the introduction of the request app (and the admin area's tour) remembered what a
person had seen only in the browser (``localStorage``), and so did the look and the language of
the app. Whoever came from another browser, or whose browser forgot its storage, got the
welcome cards again and had to choose again. ``users.theme`` and ``users.locale`` keep the
two choices, ``users.seen_hints`` the parts of the introduction seen (a JSON list). All three
are empty for everyone so far; the app hands what its browser knows to the account on the next
visit.

Revision ID: 0040
Revises: 0039
Create Date: 2026-11-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0040"
down_revision: str | None = "0039"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("theme", sa.String(length=8), nullable=True))
        batch.add_column(sa.Column("locale", sa.String(length=8), nullable=True))
        batch.add_column(sa.Column("seen_hints", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.drop_column("seen_hints")
        batch.drop_column("locale")
        batch.drop_column("theme")
