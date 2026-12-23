"""E-book requests, and the look of the request app at the account.

``ebook_requests`` holds what people asked for as e-book (``core/ebooks``). It stands apart
from the audiobook wishes. ``users.portal_view`` keeps the choice between the classic request
app and the bookshelf view; empty for everyone so far, which means the classic one.

Revision ID: 0042
Revises: 0041
Create Date: 2026-12-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0042"
down_revision: str | None = "0041"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ebook_requests",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("requested_by", sa.String(length=255), nullable=True),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column("authors", sa.JSON(), nullable=False),
        sa.Column("series", sa.String(length=255), nullable=True),
        sa.Column("series_position", sa.String(length=32), nullable=True),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("year", sa.Integer(), nullable=True),
        sa.Column("cover_url", sa.String(length=2048), nullable=True),
        sa.Column("asin", sa.String(length=32), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("status_message", sa.Text(), nullable=True),
        sa.Column("release_id", sa.Integer(), nullable=True),
        sa.Column("download_id", sa.Integer(), nullable=True),
        sa.Column("file_format", sa.String(length=8), nullable=True),
        sa.Column("path", sa.String(length=4096), nullable=True),
        sa.Column("searched_at", sa.DateTime(), nullable=True),
        sa.Column("done_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["release_id"],
            ["releases.id"],
            name=op.f("fk_ebook_requests_release_id_releases"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["download_id"],
            ["downloads.id"],
            name=op.f("fk_ebook_requests_download_id_downloads"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ebook_requests")),
    )
    for column in ("requested_by", "asin", "status", "release_id", "download_id"):
        op.create_index(op.f(f"ix_ebook_requests_{column}"), "ebook_requests", [column])
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("portal_view", sa.String(length=8), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.drop_column("portal_view")
    op.drop_table("ebook_requests")
