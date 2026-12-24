"""Users: who they are in the chat, and what the chat agent does for them.

While the agent (Hermes) tells people apart (setting ``hermes.people``, off after the
installation), it acts for the person who writes: ``users.chat_name`` is their user id in the
chat, ``users.hermes_access`` what they may do there. Empty and ``none`` for everyone so far.

Revision ID: 0043
Revises: 0042
Create Date: 2026-12-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0043"
down_revision: str | None = "0042"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("chat_name", sa.String(length=255), nullable=True))
        batch.add_column(
            sa.Column("hermes_access", sa.String(length=8), nullable=False, server_default="none")
        )
        batch.create_unique_constraint(op.f("uq_users_chat_name"), ["chat_name"])


def downgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.drop_constraint(op.f("uq_users_chat_name"), type_="unique")
        batch.drop_column("hermes_access")
        batch.drop_column("chat_name")
