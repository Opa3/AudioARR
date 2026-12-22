"""Lists from Goodreads, Hardcover and Audible (UP-20, AP-200).

Revision ID: 0024
Revises: 0023
Create Date: 2026-11-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0024"
down_revision: str | None = "0023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "import_lists",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("source", sa.String(length=24), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("secret", sa.Text(), nullable=True),
        sa.Column("action", sa.String(length=16), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=True),
        sa.Column("quality_profile_id", sa.Integer(), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("interval_hours", sa.Integer(), nullable=False),
        sa.Column("only_new", sa.Boolean(), nullable=False),
        sa.Column("synced_at", sa.DateTime(), nullable=True),
        sa.Column("sync_error", sa.String(length=500), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["quality_profile_id"],
            ["quality_profiles.id"],
            name=op.f("fk_import_lists_quality_profile_id_quality_profiles"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_import_lists_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_import_lists")),
    )
    with op.batch_alter_table("import_lists", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_import_lists_user_id"), ["user_id"], unique=False)

    op.create_table(
        "import_list_items",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("list_id", sa.Integer(), nullable=False),
        sa.Column("external_id", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column("authors", sa.JSON(), nullable=False),
        sa.Column("isbn", sa.String(length=13), nullable=True),
        sa.Column("source_asin", sa.String(length=10), nullable=True),
        sa.Column("source_editions", sa.JSON(), nullable=True),
        sa.Column("url", sa.String(length=500), nullable=True),
        sa.Column("cover_url", sa.String(length=1000), nullable=True),
        sa.Column("added_at", sa.DateTime(), nullable=True),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("detail", sa.String(length=300), nullable=True),
        sa.Column("edition_asin", sa.String(length=10), nullable=True),
        sa.Column("matched_by", sa.String(length=8), nullable=True),
        sa.Column("book_id", sa.Integer(), nullable=True),
        sa.Column("wish_id", sa.Integer(), nullable=True),
        sa.Column("candidates", sa.JSON(), nullable=True),
        sa.Column("seen_at", sa.DateTime(), nullable=True),
        sa.Column("removed_at", sa.DateTime(), nullable=True),
        sa.Column("handled_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_import_list_items_book_id_books"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["list_id"],
            ["import_lists.id"],
            name=op.f("fk_import_list_items_list_id_import_lists"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["wish_id"],
            ["wishes.id"],
            name=op.f("fk_import_list_items_wish_id_wishes"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_import_list_items")),
        sa.UniqueConstraint("list_id", "external_id", name=op.f("uq_import_list_items_list_id")),
    )
    with op.batch_alter_table("import_list_items", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_import_list_items_list_id"), ["list_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_import_list_items_state"), ["state"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("import_list_items", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_import_list_items_state"))
        batch_op.drop_index(batch_op.f("ix_import_list_items_list_id"))

    op.drop_table("import_list_items")
    with op.batch_alter_table("import_lists", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_import_lists_user_id"))

    op.drop_table("import_lists")
