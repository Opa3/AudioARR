"""Imports into the library and what the library contains."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, BigInteger, Boolean, Float, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from audioarr.core.types import Language
from audioarr.db.base import Base, TimestampMixin
from audioarr.db.columns import StrEnumType, UTCDateTime
from audioarr.db.models.acquisition import Download
from audioarr.db.models.catalog import Book, Edition
from audioarr.db.models.enums import AudioFormat, ImportStatus
from audioarr.db.models.requests import Wish


class ImportJob(TimestampMixin, Base):
    """One attempt to bring a download (or a folder picked by hand) into the library."""

    __tablename__ = "import_jobs"

    id: Mapped[int] = mapped_column(primary_key=True)
    download_id: Mapped[int | None] = mapped_column(
        ForeignKey("downloads.id", ondelete="SET NULL"), index=True
    )
    """``None`` for a manual import from a path."""
    wish_id: Mapped[int | None] = mapped_column(
        ForeignKey("wishes.id", ondelete="SET NULL"), index=True
    )
    book_id: Mapped[int | None] = mapped_column(
        ForeignKey("books.id", ondelete="SET NULL"), index=True
    )
    """The book the files were matched to, once that is decided."""
    edition_id: Mapped[int | None] = mapped_column(
        ForeignKey("editions.id", ondelete="SET NULL"), index=True
    )
    job_id: Mapped[int | None] = mapped_column(
        ForeignKey("jobs.id", ondelete="SET NULL"), index=True
    )
    """The queue job that currently works on this import."""
    source_path: Mapped[str] = mapped_column(String(4096))
    """File or folder to import, as AudioARR sees it."""
    status: Mapped[ImportStatus] = mapped_column(
        StrEnumType(ImportStatus), default=ImportStatus.PENDING, index=True
    )
    steps: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    """Log of the pipeline steps in order: name, status, timestamps, message."""
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    download: Mapped[Download | None] = relationship()
    wish: Mapped[Wish | None] = relationship()
    book: Mapped[Book | None] = relationship()
    edition: Mapped[Edition | None] = relationship()

    def __repr__(self) -> str:
        return f"<ImportJob {self.id} {self.status}>"


class LibraryItem(TimestampMixin, Base):
    """One book folder (or single file) in the library."""

    __tablename__ = "library_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    book_id: Mapped[int | None] = mapped_column(
        ForeignKey("books.id", ondelete="SET NULL"), index=True
    )
    """``None`` while an item found in the existing library is not matched to the catalog."""
    edition_id: Mapped[int | None] = mapped_column(
        ForeignKey("editions.id", ondelete="SET NULL"), index=True
    )
    import_job_id: Mapped[int | None] = mapped_column(
        ForeignKey("import_jobs.id", ondelete="SET NULL"), index=True
    )
    path: Mapped[str] = mapped_column(String(4096))
    """Relative to the library root, with forward slashes."""
    managed: Mapped[bool] = mapped_column(default=False)
    """``True`` if AudioARR created the folder. Everything else is the existing library: only
    read, except when a person moves it to where the name templates put it (UP-25), or the
    setting ``library.auto_sort_new`` does for a new folder."""
    files: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    """Audio files in playback order: path relative to the item, size, duration, format."""
    file_count: Mapped[int] = mapped_column(default=0)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    duration_seconds: Mapped[float | None] = mapped_column(Float)
    audio_format: Mapped[AudioFormat | None] = mapped_column(StrEnumType(AudioFormat))
    language: Mapped[Language | None] = mapped_column(StrEnumType(Language, 8))
    detected: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    """What folder names, ``metadata.json`` and tags say (author, series, position, title,
    ASIN). Basis for matching existing items to the catalog."""
    abs_item_id: Mapped[str | None] = mapped_column(String(64), index=True)
    """Identifier of the item in Audiobookshelf."""
    abs_library_id: Mapped[str | None] = mapped_column(String(64))
    is_missing: Mapped[bool] = mapped_column(default=False)
    """The folder was not found during the last scan."""
    last_scanned_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    book: Mapped[Book | None] = relationship()
    edition: Mapped[Edition | None] = relationship()
    import_job: Mapped[ImportJob | None] = relationship()

    __table_args__ = (UniqueConstraint("path"),)

    def __repr__(self) -> str:
        return f"<LibraryItem {self.id} {self.path!r}>"


class UpgradeCheck(TimestampMixin, Base):
    """What the automatic upgrades know about one book folder (``core/upgrades.py``).

    A row exists once the folder was looked at or a person took it out. The quality itself is
    never stored: it is read from the ``LibraryItem`` whenever it is needed.
    """

    __tablename__ = "upgrade_checks"

    library_item_id: Mapped[int] = mapped_column(
        ForeignKey("library_items.id", ondelete="CASCADE"), primary_key=True
    )
    checked_at: Mapped[datetime | None] = mapped_column(UTCDateTime, index=True)
    """When the indexers were last asked for a better release of this folder."""
    outcome: Mapped[str | None] = mapped_column(String(16))
    """``wished`` (a better release was found, an upgrade wish looks after it) or ``nothing``
    (``core.upgrades.CheckOutcome``)."""
    hits: Mapped[int] = mapped_column(default=0)
    """Releases of the last check that are certainly this book, better or not."""
    skip: Mapped[bool] = mapped_column(Boolean, default=False)
    """A person chose to keep this folder as it is: never upgraded on its own."""


class LibraryCheck(TimestampMixin, Base):
    """Whether a book folder lies where the name templates put it (UP-24).

    One row per present ``LibraryItem``, written by the check after each reading of the
    library (``core/library/review.py``). ``expected_path`` and ``findings`` come from
    ``core/library/layout.py``.
    """

    __tablename__ = "library_checks"

    library_item_id: Mapped[int] = mapped_column(
        ForeignKey("library_items.id", ondelete="CASCADE"), primary_key=True
    )
    status: Mapped[str] = mapped_column(String(16), index=True)
    """``ok``, ``misplaced``, ``review`` or ``unidentified`` (``layout.CheckStatus``)."""
    sure: Mapped[bool] = mapped_column(Boolean, default=False)
    """A move rests on a certain identity (linked by ASIN or by hand) and nothing speaks
    against it."""
    expected_path: Mapped[str | None] = mapped_column(String(4096))
    findings: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    """``[{"code": ..., "detail": ...}]`` in order of importance."""
    identity: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    """What the expected path was built from: source, title, authors, series, position,
    language, ASIN."""
    checked_at: Mapped[datetime] = mapped_column(UTCDateTime)
    ignored: Mapped[bool] = mapped_column(Boolean, default=False)
    """A person chose to leave the book as it is."""
    ignored_key: Mapped[str | None] = mapped_column(String(4200))
    """Expected path and codes when the book was left as it is. A different proposal later
    shows the book again."""
    ignored_by: Mapped[str | None] = mapped_column(String(255))
    ignored_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    approved: Mapped[bool] = mapped_column(Boolean, default=False)
    """A person approved the proposed move (swipe mode). The book waits until that person
    starts the run; nothing moves by the approval alone (``core/library/swipe.py``)."""
    approved_key: Mapped[str | None] = mapped_column(String(4200))
    """Expected path and codes when the move was approved. A different proposal later asks
    again."""
    approved_by: Mapped[str | None] = mapped_column(String(255))
    approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    item: Mapped[LibraryItem] = relationship()

    def __repr__(self) -> str:
        return f"<LibraryCheck {self.library_item_id} {self.status}>"


class LibraryMove(TimestampMixin, Base):
    """One book folder moved (or to be moved) inside the library (UP-25).

    Rows of one run share ``run_id``. Only ``rename`` inside the library folder
    (``core/library/moves.py``), so hardlinks and Audiobookshelf items survive. An undo is a
    move of its own with ``undo_of`` set.
    """

    __tablename__ = "library_moves"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[str] = mapped_column(String(32), index=True)
    library_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("library_items.id", ondelete="SET NULL"), index=True
    )
    book_id: Mapped[int | None] = mapped_column(ForeignKey("books.id", ondelete="SET NULL"))
    from_path: Mapped[str] = mapped_column(String(4096))
    to_path: Mapped[str] = mapped_column(String(4096))
    status: Mapped[str] = mapped_column(String(16), index=True)
    """``pending``, ``moving``, ``done``, ``failed`` or ``undone`` (``sorting.MoveStatus``)."""
    error_code: Mapped[str | None] = mapped_column(String(32))
    error: Mapped[str | None] = mapped_column(Text)
    warnings: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    """What the dry run warned about, ``[{"code": ..., "detail": ...}]``."""
    created_dirs: Mapped[list[str]] = mapped_column(JSON, default=list)
    removed_dirs: Mapped[list[str]] = mapped_column(JSON, default=list)
    files: Mapped[int] = mapped_column(default=0)
    linked_files: Mapped[int] = mapped_column(default=0)
    """Hardlinks among the files, usually of a download that is still seeding."""
    abs_item_id: Mapped[str | None] = mapped_column(String(64))
    """The Audiobookshelf item before the move."""
    abs_state: Mapped[str | None] = mapped_column(String(16))
    """``waiting``, ``kept`` (same item), ``found`` (had none before), ``new_item``,
    ``not_found`` or ``not_checked``."""
    undo_of: Mapped[int | None] = mapped_column(
        ForeignKey("library_moves.id", ondelete="SET NULL"), index=True
    )
    auto: Mapped[bool] = mapped_column(Boolean, default=False)
    """Started by the setting ``library.auto_sort_new``, not by a person."""
    requested_by: Mapped[str] = mapped_column(String(255), default="system")
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    item: Mapped[LibraryItem | None] = relationship()

    def __repr__(self) -> str:
        return f"<LibraryMove {self.id} {self.status} {self.from_path!r} -> {self.to_path!r}>"
