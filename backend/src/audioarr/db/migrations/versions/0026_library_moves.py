"""Library: book folders moved to where the name templates put them (UP-25, AP-250 to AP-254).

Revision ID: 0026
Revises: 0025
Create Date: 2026-11-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0026"
down_revision: str | None = "0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "library_moves",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("run_id", sa.String(length=32), nullable=False),
        sa.Column("library_item_id", sa.Integer(), nullable=True),
        sa.Column("book_id", sa.Integer(), nullable=True),
        sa.Column("from_path", sa.String(length=4096), nullable=False),
        sa.Column("to_path", sa.String(length=4096), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("error_code", sa.String(length=32), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("warnings", sa.JSON(), nullable=False),
        sa.Column("created_dirs", sa.JSON(), nullable=False),
        sa.Column("removed_dirs", sa.JSON(), nullable=False),
        sa.Column("files", sa.Integer(), nullable=False),
        sa.Column("linked_files", sa.Integer(), nullable=False),
        sa.Column("abs_item_id", sa.String(length=64), nullable=True),
        sa.Column("abs_state", sa.String(length=16), nullable=True),
        sa.Column("undo_of", sa.Integer(), nullable=True),
        sa.Column("auto", sa.Boolean(), nullable=False),
        sa.Column("requested_by", sa.String(length=255), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_library_moves_book_id_books"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["library_item_id"],
            ["library_items.id"],
            name=op.f("fk_library_moves_library_item_id_library_items"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["undo_of"],
            ["library_moves.id"],
            name=op.f("fk_library_moves_undo_of_library_moves"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_library_moves")),
    )
    with op.batch_alter_table("library_moves", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_library_moves_library_item_id"), ["library_item_id"], unique=False
        )
        batch_op.create_index(batch_op.f("ix_library_moves_run_id"), ["run_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_library_moves_status"), ["status"], unique=False)
        batch_op.create_index(batch_op.f("ix_library_moves_undo_of"), ["undo_of"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("library_moves", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_library_moves_undo_of"))
        batch_op.drop_index(batch_op.f("ix_library_moves_status"))
        batch_op.drop_index(batch_op.f("ix_library_moves_run_id"))
        batch_op.drop_index(batch_op.f("ix_library_moves_library_item_id"))
    op.drop_table("library_moves")
