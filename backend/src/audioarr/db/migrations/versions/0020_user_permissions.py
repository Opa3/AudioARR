"""Users: role of AudioARR, single permissions, profile from Keycloak, link to Audiobookshelf
(UP-18: AP-180, AP-173).

``skip_approval`` becomes the override ``auto_approve``; the column stays and is kept in step.

Revision ID: 0020
Revises: 0019
Create Date: 2026-11-19
"""

import json
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0020"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("role_id", sa.String(length=32), nullable=True))
        batch.add_column(sa.Column("permission_overrides", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("display_name", sa.String(length=255), nullable=True))
        batch.add_column(sa.Column("picture_url", sa.String(length=1000), nullable=True))
        batch.add_column(sa.Column("abs_user_id", sa.String(length=64), nullable=True))
        batch.add_column(sa.Column("abs_username", sa.String(length=255), nullable=True))
        batch.add_column(
            sa.Column("abs_link_manual", sa.Boolean(), nullable=False, server_default=sa.false())
        )
    users = sa.table(
        "users",
        sa.column("skip_approval", sa.Boolean()),
        sa.column("permission_overrides", sa.JSON()),
    )
    op.execute(
        users.update()
        .where(users.c.skip_approval.is_(True))
        .values(permission_overrides=json.loads('{"auto_approve": true}'))
    )


def downgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.drop_column("abs_link_manual")
        batch.drop_column("abs_username")
        batch.drop_column("abs_user_id")
        batch.drop_column("picture_url")
        batch.drop_column("display_name")
        batch.drop_column("permission_overrides")
        batch.drop_column("role_id")
