"""When someone last looked at the suggestions of the language model (UP-27).

Suggestions are made in the background for people who opened the row lately. Rows from before
were all made when someone looked, so ``updated_at`` stands in.

Revision ID: 0028
Revises: 0027
Create Date: 2026-11-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0028"
down_revision: str | None = "0027"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("ai_recommendations", schema=None) as batch_op:
        batch_op.add_column(sa.Column("seen_at", sa.DateTime(), nullable=True))
    op.execute("UPDATE ai_recommendations SET seen_at = updated_at")


def downgrade() -> None:
    with op.batch_alter_table("ai_recommendations", schema=None) as batch_op:
        batch_op.drop_column("seen_at")
