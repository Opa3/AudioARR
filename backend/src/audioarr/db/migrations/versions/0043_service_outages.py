"""Outages of the services, and which messages each admin channel gets.

``service_states`` holds what the last look at each service found (``core/system/outages.py``).

Which messages are sent used to be chosen once for all admin channels
(``notifications.on_available`` and its siblings). It is now chosen per channel
(``email.groups`` and so on). A choice that differs from the new default is carried over to
every channel, so nobody gets a message they had switched off.

Revision ID: 0043
Revises: 0042
Create Date: 2026-12-23
"""

import json
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "0043"
down_revision: str | None = "0042"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CHANNELS = ("email", "matrix", "ntfy", "webhook")
SWITCHES = {
    # former switch: (its default, the groups it stands for now)
    "on_available": (True, ("available",)),
    "on_attention": (True, ("approval", "attention", "report")),
    "on_error": (True, ("service", "error")),
    "on_activity": (False, ("activity",)),
}

settings = sa.table(
    "settings",
    sa.column("key", sa.String),
    sa.column("value", sa.Text),
    sa.column("is_secret", sa.Boolean),
    sa.column("updated_at", sa.DateTime),
)


def _keys() -> list[str]:
    return [f"notifications.{switch}" for switch in SWITCHES]


def _choice_per_channel() -> None:
    connection = op.get_bind()
    stored = {
        key.removeprefix("notifications."): value
        for key, value in connection.execute(
            sa.select(settings.c.key, settings.c.value).where(settings.c.key.in_(_keys()))
        )
    }
    chosen: list[str] = []
    changed = False
    for switch, (default, groups) in SWITCHES.items():
        on = default
        if switch in stored:
            try:
                on = json.loads(stored[switch]) is True
            except ValueError:
                on = default
        changed = changed or on != default
        chosen += groups if on else ()
    if changed:
        value = json.dumps([*chosen, "summary"])
        now = datetime.now(UTC).replace(tzinfo=None)
        connection.execute(
            sa.insert(settings),
            [
                {
                    "key": f"{channel}.groups",
                    "value": value,
                    "is_secret": False,
                    "updated_at": now,
                }
                for channel in CHANNELS
            ],
        )
    connection.execute(sa.delete(settings).where(settings.c.key.in_(_keys())))


def upgrade() -> None:
    op.create_table(
        "service_states",
        sa.Column("name", sa.String(length=32), nullable=False),
        sa.Column("failing_since", sa.DateTime(), nullable=True),
        sa.Column("reported_at", sa.DateTime(), nullable=True),
        sa.Column("refused", sa.Boolean(), server_default=sa.text("0"), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("checked_at", sa.DateTime(), nullable=False),
        sa.Column("last_ok_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("name", name=op.f("pk_service_states")),
    )
    _choice_per_channel()


def downgrade() -> None:
    connection = op.get_bind()
    connection.execute(
        sa.delete(settings).where(
            settings.c.key.in_([f"{channel}.groups" for channel in (*CHANNELS, "admin_push")])
        )
    )
    op.drop_table("service_states")
