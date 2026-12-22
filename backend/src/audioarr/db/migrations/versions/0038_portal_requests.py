"""Request portal: bookmarks without automatic request, what each person has seen, and
history IDs that are never handed out twice.

``watchlist_items.request_on_release`` says whether the release day asks for the book (true,
as every entry did so far) or the entry only keeps it in mind. ``users.mine_seen_at`` is when
the person last looked at their requests: what arrived after it counts in the badge; existing
users start now, so their badge starts at 0. ``users.recap_seen_at`` is where the recap "Seit
deinem letzten Besuch" starts; existing users start at their last login.

``history`` gets ``AUTOINCREMENT``: a request taken back right away deletes its events, and
the notifications and the live events read the history by ID, so a deleted ID must not come
back for a later event.

Revision ID: 0038
Revises: 0037
Create Date: 2026-11-24
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0038"
down_revision: str | None = "0037"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("watchlist_items") as batch:
        batch.add_column(
            sa.Column("request_on_release", sa.Boolean(), server_default=sa.true(), nullable=False)
        )
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("mine_seen_at", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("recap_seen_at", sa.DateTime(), nullable=True))
    # Naive UTC like every UTCDateTime column.
    op.execute("UPDATE users SET mine_seen_at = CURRENT_TIMESTAMP")
    op.execute("UPDATE users SET recap_seen_at = last_login_at")
    # Copies the table; the highest ID so far is where the counter starts.
    with op.batch_alter_table(
        "history", recreate="always", table_kwargs={"sqlite_autoincrement": True}
    ):
        pass


def downgrade() -> None:
    with op.batch_alter_table(
        "history", recreate="always", table_kwargs={"sqlite_autoincrement": False}
    ):
        pass
    with op.batch_alter_table("users") as batch:
        batch.drop_column("recap_seen_at")
        batch.drop_column("mine_seen_at")
    with op.batch_alter_table("watchlist_items") as batch:
        batch.drop_column("request_on_release")
