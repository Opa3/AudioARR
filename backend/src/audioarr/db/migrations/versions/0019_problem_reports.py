"""Problem reports with their conversation (AP-174).

Revision ID: 0019
Revises: 0018
Create Date: 2026-11-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "problem_reports",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("book_id", sa.Integer(), nullable=True),
        sa.Column("library_item_id", sa.Integer(), nullable=True),
        sa.Column("wish_id", sa.Integer(), nullable=True),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column("reason", sa.String(length=32), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("reported_by", sa.String(length=255), nullable=False),
        sa.Column("resolved_by", sa.String(length=255), nullable=True),
        sa.Column("resolved_at", sa.DateTime(), nullable=True),
        sa.Column("replacement_wish_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_problem_reports_book_id_books"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["library_item_id"],
            ["library_items.id"],
            name=op.f("fk_problem_reports_library_item_id_library_items"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["replacement_wish_id"],
            ["wishes.id"],
            name=op.f("fk_problem_reports_replacement_wish_id_wishes"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["wish_id"],
            ["wishes.id"],
            name=op.f("fk_problem_reports_wish_id_wishes"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_problem_reports")),
    )
    op.create_index(
        op.f("ix_problem_reports_book_id"), "problem_reports", ["book_id"], unique=False
    )
    op.create_index(op.f("ix_problem_reports_status"), "problem_reports", ["status"], unique=False)
    op.create_table(
        "problem_report_messages",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("report_id", sa.Integer(), nullable=False),
        sa.Column("author", sa.String(length=255), nullable=False),
        sa.Column("from_admin", sa.Boolean(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["report_id"],
            ["problem_reports.id"],
            name=op.f("fk_problem_report_messages_report_id_problem_reports"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_problem_report_messages")),
    )
    op.create_index(
        op.f("ix_problem_report_messages_report_id"),
        "problem_report_messages",
        ["report_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_problem_report_messages_report_id"), table_name="problem_report_messages"
    )
    op.drop_table("problem_report_messages")
    op.drop_index(op.f("ix_problem_reports_status"), table_name="problem_reports")
    op.drop_index(op.f("ix_problem_reports_book_id"), table_name="problem_reports")
    op.drop_table("problem_reports")
