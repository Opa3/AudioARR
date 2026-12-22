"""Blocklist of releases that failed: kept apart from the wish, so it survives new wishes.

Releases blocked before (``attributes.blocked``) are taken over.

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-18
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "release_blocks",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("indexer_id", sa.String(length=64), nullable=False),
        sa.Column("indexer_name", sa.String(length=255), nullable=False),
        sa.Column("guid", sa.String(length=1024), nullable=False),
        sa.Column("info_hash", sa.String(length=64), nullable=True),
        sa.Column("title", sa.String(length=1024), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("release_id", sa.Integer(), nullable=True),
        sa.Column("wish_id", sa.Integer(), nullable=True),
        sa.Column("book_id", sa.Integer(), nullable=True),
        sa.Column("download_id", sa.Integer(), nullable=True),
        sa.Column("created_by", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["release_id"],
            ["releases.id"],
            name=op.f("fk_release_blocks_release_id_releases"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["wish_id"],
            ["wishes.id"],
            name=op.f("fk_release_blocks_wish_id_wishes"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_release_blocks_book_id_books"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["download_id"],
            ["downloads.id"],
            name=op.f("fk_release_blocks_download_id_downloads"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_release_blocks")),
        sa.UniqueConstraint("indexer_id", "guid", name="uq_release_blocks_indexer_guid"),
    )
    op.create_index(
        op.f("ix_release_blocks_info_hash"), "release_blocks", ["info_hash"], unique=False
    )
    op.create_index(op.f("ix_release_blocks_wish_id"), "release_blocks", ["wish_id"], unique=False)
    op.execute(
        """
        INSERT OR IGNORE INTO release_blocks
            (indexer_id, indexer_name, guid, title, reason, release_id, wish_id, book_id,
             created_by, created_at, updated_at)
        SELECT r.indexer_id, r.indexer_name, r.guid, r.title, 'Gesperrt nach einem Fehlversuch',
               r.id, r.wish_id, w.book_id, 'system', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
        FROM releases AS r LEFT JOIN wishes AS w ON w.id = r.wish_id
        WHERE json_extract(r.attributes, '$.blocked') = 1
        """
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_release_blocks_wish_id"), table_name="release_blocks")
    op.drop_index(op.f("ix_release_blocks_info_hash"), table_name="release_blocks")
    op.drop_table("release_blocks")
