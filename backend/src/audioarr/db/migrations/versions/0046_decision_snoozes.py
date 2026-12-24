"""Interventions the chat agent was told to bring up again later.

Revision ID: 0046
Revises: 0045
Create Date: 2026-12-24
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0046"
down_revision: str | None = "0045"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "decision_snoozes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("case_key", sa.String(length=32), nullable=False),
        sa.Column("wish_id", sa.Integer(), nullable=True),
        sa.Column("import_job_id", sa.Integer(), nullable=True),
        sa.Column("reason", sa.String(length=32), nullable=False),
        sa.Column("until", sa.DateTime(), nullable=False),
        sa.Column("created_by", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["wish_id"],
            ["wishes.id"],
            name=op.f("fk_decision_snoozes_wish_id_wishes"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["import_job_id"],
            ["import_jobs.id"],
            name=op.f("fk_decision_snoozes_import_job_id_import_jobs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_decision_snoozes")),
        sa.UniqueConstraint("case_key", name=op.f("uq_decision_snoozes_case_key")),
    )
    op.create_index(op.f("ix_decision_snoozes_wish_id"), "decision_snoozes", ["wish_id"])
    op.create_index(
        op.f("ix_decision_snoozes_import_job_id"), "decision_snoozes", ["import_job_id"]
    )
    op.create_index(op.f("ix_decision_snoozes_until"), "decision_snoozes", ["until"])


def downgrade() -> None:
    op.drop_table("decision_snoozes")
