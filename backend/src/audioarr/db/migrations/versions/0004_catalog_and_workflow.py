"""Catalog (authors, series, books, editions) and workflow (wishes, releases, downloads,
imports, library items, history).

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-15
"""

from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "authors",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("sort_name", sa.String(length=255), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("image_url", sa.String(length=2048), nullable=True),
        sa.Column("audible_id", sa.String(length=32), nullable=True),
        sa.Column("hardcover_id", sa.String(length=64), nullable=True),
        sa.Column("folder_name", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_authors")),
    )
    op.create_index(op.f("ix_authors_audible_id"), "authors", ["audible_id"], unique=False)
    op.create_index(op.f("ix_authors_hardcover_id"), "authors", ["hardcover_id"], unique=False)
    op.create_index(op.f("ix_authors_name"), "authors", ["name"], unique=False)

    op.create_table(
        "books",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column("subtitle", sa.String(length=500), nullable=True),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("release_date", sa.Date(), nullable=True),
        sa.Column("hardcover_id", sa.String(length=64), nullable=True),
        sa.Column("folder_name", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_books")),
    )
    op.create_index(op.f("ix_books_hardcover_id"), "books", ["hardcover_id"], unique=False)
    op.create_index(op.f("ix_books_title"), "books", ["title"], unique=False)

    quality_profiles = op.create_table(
        "quality_profiles",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("is_default", sa.Boolean(), nullable=False),
        sa.Column("preferred_language", sa.String(length=8), nullable=True),
        sa.Column("prefer_unabridged", sa.Boolean(), nullable=False),
        sa.Column("allow_abridged", sa.Boolean(), nullable=False),
        sa.Column("preferred_kind", sa.String(length=32), nullable=True),
        sa.Column("formats", sa.JSON(), nullable=False),
        sa.Column("min_bitrate_kbps", sa.Integer(), nullable=True),
        sa.Column("mp3_policy", sa.String(length=32), nullable=False),
        sa.Column("convert_to_m4b", sa.Boolean(), nullable=False),
        sa.Column("allow_upgrades", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_quality_profiles")),
        sa.UniqueConstraint("name", name=op.f("uq_quality_profiles_name")),
    )

    op.create_table(
        "book_authors",
        sa.Column("book_id", sa.Integer(), nullable=False),
        sa.Column("author_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["author_id"],
            ["authors.id"],
            name=op.f("fk_book_authors_author_id_authors"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_book_authors_book_id_books"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("book_id", "author_id", name=op.f("pk_book_authors")),
    )
    op.create_index(op.f("ix_book_authors_author_id"), "book_authors", ["author_id"], unique=False)

    op.create_table(
        "editions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("book_id", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column("subtitle", sa.String(length=500), nullable=True),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("abridged", sa.Boolean(), nullable=True),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("narrators", sa.JSON(), nullable=False),
        sa.Column("asin", sa.String(length=32), nullable=True),
        sa.Column("isbn", sa.String(length=32), nullable=True),
        sa.Column("runtime_minutes", sa.Integer(), nullable=True),
        sa.Column("release_date", sa.Date(), nullable=True),
        sa.Column("publisher", sa.String(length=255), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("cover_url", sa.String(length=2048), nullable=True),
        sa.Column("metadata_source", sa.String(length=32), nullable=True),
        sa.Column("extra", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["book_id"], ["books.id"], name=op.f("fk_editions_book_id_books"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_editions")),
        sa.UniqueConstraint("asin", name=op.f("uq_editions_asin")),
    )
    op.create_index(op.f("ix_editions_book_id"), "editions", ["book_id"], unique=False)

    op.create_table(
        "series",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("author_id", sa.Integer(), nullable=False),
        sa.Column("original_series_id", sa.Integer(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("audible_id", sa.String(length=32), nullable=True),
        sa.Column("hardcover_id", sa.String(length=64), nullable=True),
        sa.Column("folder_name", sa.String(length=255), nullable=True),
        sa.Column("monitored", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["author_id"],
            ["authors.id"],
            name=op.f("fk_series_author_id_authors"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["original_series_id"],
            ["series.id"],
            name=op.f("fk_series_original_series_id_series"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_series")),
    )
    op.create_index(op.f("ix_series_audible_id"), "series", ["audible_id"], unique=False)
    op.create_index(op.f("ix_series_author_id"), "series", ["author_id"], unique=False)
    op.create_index(op.f("ix_series_hardcover_id"), "series", ["hardcover_id"], unique=False)
    op.create_index(op.f("ix_series_name"), "series", ["name"], unique=False)
    op.create_index(
        op.f("ix_series_original_series_id"), "series", ["original_series_id"], unique=False
    )

    op.create_table(
        "series_books",
        sa.Column("series_id", sa.Integer(), nullable=False),
        sa.Column("book_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.String(length=32), nullable=True),
        sa.Column("position_sort", sa.Float(), nullable=True),
        sa.Column("is_primary", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_series_books_book_id_books"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["series_id"],
            ["series.id"],
            name=op.f("fk_series_books_series_id_series"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("series_id", "book_id", name=op.f("pk_series_books")),
    )
    op.create_index(op.f("ix_series_books_book_id"), "series_books", ["book_id"], unique=False)

    op.create_table(
        "wishes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("book_id", sa.Integer(), nullable=True),
        sa.Column("series_id", sa.Integer(), nullable=True),
        sa.Column("edition_id", sa.Integer(), nullable=True),
        sa.Column("parent_id", sa.Integer(), nullable=True),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("quality_profile_id", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("status_message", sa.Text(), nullable=True),
        sa.Column("requested_by", sa.String(length=255), nullable=True),
        sa.Column("last_searched_at", sa.DateTime(), nullable=True),
        sa.Column("fulfilled_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "(book_id IS NULL) <> (series_id IS NULL)", name=op.f("ck_wishes_book_or_series")
        ),
        sa.ForeignKeyConstraint(
            ["book_id"], ["books.id"], name=op.f("fk_wishes_book_id_books"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["edition_id"],
            ["editions.id"],
            name=op.f("fk_wishes_edition_id_editions"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["parent_id"],
            ["wishes.id"],
            name=op.f("fk_wishes_parent_id_wishes"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["quality_profile_id"],
            ["quality_profiles.id"],
            name=op.f("fk_wishes_quality_profile_id_quality_profiles"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["series_id"],
            ["series.id"],
            name=op.f("fk_wishes_series_id_series"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_wishes")),
    )
    op.create_index(op.f("ix_wishes_book_id"), "wishes", ["book_id"], unique=False)
    op.create_index(op.f("ix_wishes_edition_id"), "wishes", ["edition_id"], unique=False)
    op.create_index(op.f("ix_wishes_parent_id"), "wishes", ["parent_id"], unique=False)
    op.create_index(
        op.f("ix_wishes_quality_profile_id"), "wishes", ["quality_profile_id"], unique=False
    )
    op.create_index(op.f("ix_wishes_series_id"), "wishes", ["series_id"], unique=False)
    op.create_index(op.f("ix_wishes_status"), "wishes", ["status"], unique=False)

    op.create_table(
        "releases",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("wish_id", sa.Integer(), nullable=True),
        sa.Column("book_id", sa.Integer(), nullable=True),
        sa.Column("indexer_id", sa.String(length=64), nullable=False),
        sa.Column("indexer_name", sa.String(length=255), nullable=False),
        sa.Column("guid", sa.String(length=1024), nullable=False),
        sa.Column("title", sa.String(length=1024), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("download_url_encrypted", sa.Text(), nullable=True),
        sa.Column("info_url", sa.String(length=2048), nullable=True),
        sa.Column("published_at", sa.DateTime(), nullable=True),
        sa.Column("seeders", sa.Integer(), nullable=True),
        sa.Column("leechers", sa.Integer(), nullable=True),
        sa.Column("grabs", sa.Integer(), nullable=True),
        sa.Column("freeleech", sa.Boolean(), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=True),
        sa.Column("abridged", sa.Boolean(), nullable=True),
        sa.Column("kind", sa.String(length=32), nullable=True),
        sa.Column("audio_format", sa.String(length=32), nullable=True),
        sa.Column("bitrate_kbps", sa.Integer(), nullable=True),
        sa.Column("attributes", sa.JSON(), nullable=False),
        sa.Column("score", sa.Integer(), nullable=True),
        sa.Column("rejections", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["book_id"], ["books.id"], name=op.f("fk_releases_book_id_books"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["wish_id"], ["wishes.id"], name=op.f("fk_releases_wish_id_wishes"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_releases")),
    )
    op.create_index(op.f("ix_releases_book_id"), "releases", ["book_id"], unique=False)
    op.create_index("ix_releases_indexer_guid", "releases", ["indexer_id", "guid"], unique=False)
    op.create_index(op.f("ix_releases_wish_id"), "releases", ["wish_id"], unique=False)

    op.create_table(
        "downloads",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("release_id", sa.Integer(), nullable=True),
        sa.Column("wish_id", sa.Integer(), nullable=True),
        sa.Column("client", sa.String(length=32), nullable=False),
        sa.Column("client_id", sa.String(length=64), nullable=True),
        sa.Column("name", sa.String(length=1024), nullable=False),
        sa.Column("stage", sa.String(length=32), nullable=False),
        sa.Column("progress", sa.Float(), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("category", sa.String(length=100), nullable=True),
        sa.Column("save_path", sa.String(length=4096), nullable=True),
        sa.Column("content_path", sa.String(length=4096), nullable=True),
        sa.Column("ratio", sa.Float(), nullable=True),
        sa.Column("seeding_seconds", sa.Integer(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("removed_at", sa.DateTime(), nullable=True),
        sa.Column("last_checked_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["release_id"],
            ["releases.id"],
            name=op.f("fk_downloads_release_id_releases"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["wish_id"],
            ["wishes.id"],
            name=op.f("fk_downloads_wish_id_wishes"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_downloads")),
        sa.UniqueConstraint("client", "client_id", name="uq_downloads_client_client_id"),
    )
    op.create_index(op.f("ix_downloads_release_id"), "downloads", ["release_id"], unique=False)
    op.create_index(op.f("ix_downloads_stage"), "downloads", ["stage"], unique=False)
    op.create_index(op.f("ix_downloads_wish_id"), "downloads", ["wish_id"], unique=False)

    op.create_table(
        "import_jobs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("download_id", sa.Integer(), nullable=True),
        sa.Column("wish_id", sa.Integer(), nullable=True),
        sa.Column("book_id", sa.Integer(), nullable=True),
        sa.Column("edition_id", sa.Integer(), nullable=True),
        sa.Column("job_id", sa.Integer(), nullable=True),
        sa.Column("source_path", sa.String(length=4096), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("steps", sa.JSON(), nullable=False),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_import_jobs_book_id_books"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["download_id"],
            ["downloads.id"],
            name=op.f("fk_import_jobs_download_id_downloads"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["edition_id"],
            ["editions.id"],
            name=op.f("fk_import_jobs_edition_id_editions"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["job_id"], ["jobs.id"], name=op.f("fk_import_jobs_job_id_jobs"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["wish_id"],
            ["wishes.id"],
            name=op.f("fk_import_jobs_wish_id_wishes"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_import_jobs")),
    )
    op.create_index(op.f("ix_import_jobs_book_id"), "import_jobs", ["book_id"], unique=False)
    op.create_index(
        op.f("ix_import_jobs_download_id"), "import_jobs", ["download_id"], unique=False
    )
    op.create_index(op.f("ix_import_jobs_edition_id"), "import_jobs", ["edition_id"], unique=False)
    op.create_index(op.f("ix_import_jobs_job_id"), "import_jobs", ["job_id"], unique=False)
    op.create_index(op.f("ix_import_jobs_status"), "import_jobs", ["status"], unique=False)
    op.create_index(op.f("ix_import_jobs_wish_id"), "import_jobs", ["wish_id"], unique=False)

    op.create_table(
        "history",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("actor", sa.String(length=255), nullable=False),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("author_id", sa.Integer(), nullable=True),
        sa.Column("series_id", sa.Integer(), nullable=True),
        sa.Column("book_id", sa.Integer(), nullable=True),
        sa.Column("wish_id", sa.Integer(), nullable=True),
        sa.Column("download_id", sa.Integer(), nullable=True),
        sa.Column("import_job_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(
            ["author_id"],
            ["authors.id"],
            name=op.f("fk_history_author_id_authors"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["book_id"], ["books.id"], name=op.f("fk_history_book_id_books"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["download_id"],
            ["downloads.id"],
            name=op.f("fk_history_download_id_downloads"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["import_job_id"],
            ["import_jobs.id"],
            name=op.f("fk_history_import_job_id_import_jobs"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["series_id"],
            ["series.id"],
            name=op.f("fk_history_series_id_series"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["wish_id"], ["wishes.id"], name=op.f("fk_history_wish_id_wishes"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_history")),
    )
    op.create_index(op.f("ix_history_author_id"), "history", ["author_id"], unique=False)
    op.create_index(op.f("ix_history_book_id"), "history", ["book_id"], unique=False)
    op.create_index(op.f("ix_history_download_id"), "history", ["download_id"], unique=False)
    op.create_index(op.f("ix_history_event_type"), "history", ["event_type"], unique=False)
    op.create_index(op.f("ix_history_import_job_id"), "history", ["import_job_id"], unique=False)
    op.create_index(op.f("ix_history_occurred_at"), "history", ["occurred_at"], unique=False)
    op.create_index(op.f("ix_history_series_id"), "history", ["series_id"], unique=False)
    op.create_index(op.f("ix_history_wish_id"), "history", ["wish_id"], unique=False)

    op.create_table(
        "library_items",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("book_id", sa.Integer(), nullable=True),
        sa.Column("edition_id", sa.Integer(), nullable=True),
        sa.Column("import_job_id", sa.Integer(), nullable=True),
        sa.Column("path", sa.String(length=4096), nullable=False),
        sa.Column("managed", sa.Boolean(), nullable=False),
        sa.Column("files", sa.JSON(), nullable=False),
        sa.Column("file_count", sa.Integer(), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("duration_seconds", sa.Float(), nullable=True),
        sa.Column("audio_format", sa.String(length=32), nullable=True),
        sa.Column("language", sa.String(length=8), nullable=True),
        sa.Column("detected", sa.JSON(), nullable=False),
        sa.Column("abs_item_id", sa.String(length=64), nullable=True),
        sa.Column("abs_library_id", sa.String(length=64), nullable=True),
        sa.Column("is_missing", sa.Boolean(), nullable=False),
        sa.Column("last_scanned_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_library_items_book_id_books"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["edition_id"],
            ["editions.id"],
            name=op.f("fk_library_items_edition_id_editions"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["import_job_id"],
            ["import_jobs.id"],
            name=op.f("fk_library_items_import_job_id_import_jobs"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_library_items")),
        sa.UniqueConstraint("path", name=op.f("uq_library_items_path")),
    )
    op.create_index(
        op.f("ix_library_items_abs_item_id"), "library_items", ["abs_item_id"], unique=False
    )
    op.create_index(op.f("ix_library_items_book_id"), "library_items", ["book_id"], unique=False)
    op.create_index(
        op.f("ix_library_items_edition_id"), "library_items", ["edition_id"], unique=False
    )
    op.create_index(
        op.f("ix_library_items_import_job_id"), "library_items", ["import_job_id"], unique=False
    )

    # One profile must exist, so that wishes work right after the first start.
    now = datetime.now(UTC).replace(tzinfo=None)
    op.bulk_insert(
        quality_profiles,
        [
            {
                "name": "Standard",
                "is_default": True,
                "preferred_language": None,
                "prefer_unabridged": True,
                "allow_abridged": False,
                "preferred_kind": None,
                "formats": ["m4b", "m4a", "mp3"],
                "min_bitrate_kbps": None,
                "mp3_policy": "keep",
                "convert_to_m4b": True,
                "allow_upgrades": False,
                "created_at": now,
                "updated_at": now,
            }
        ],
    )


def downgrade() -> None:
    op.drop_table("library_items")
    op.drop_table("history")
    op.drop_table("import_jobs")
    op.drop_table("downloads")
    op.drop_table("releases")
    op.drop_table("wishes")
    op.drop_table("series_books")
    op.drop_table("series")
    op.drop_table("editions")
    op.drop_table("book_authors")
    op.drop_table("quality_profiles")
    op.drop_table("books")
    op.drop_table("authors")
