"""Merging books into one M4B with the library server's encoder (UP-07, ``docs/m4b.md``)."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import JSON, Float, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from audioarr.db.base import Base, TimestampMixin
from audioarr.db.columns import StrEnumType, UTCDateTime
from audioarr.db.models.catalog import Book
from audioarr.db.models.library import ImportJob, LibraryItem


class M4bStatus(StrEnum):
    PENDING = "pending"
    """Queued: checks, chapters and the start of the encoder come next."""
    WAITING = "waiting"
    """Waits until the download is no longer seeded (setting ``m4b.timing``)."""
    REVIEW = "review"
    """Waits until a person confirms the chapter names."""
    ENCODING = "encoding"
    """The library server is encoding."""
    VERIFYING = "verifying"
    """The encoder finished, the result is being checked."""
    COMPLETED = "completed"
    SKIPPED = "skipped"
    """Nothing to do or not allowed by the profile (``reason`` says why)."""
    FAILED = "failed"
    CANCELLED = "cancelled"


ACTIVE_M4B_STATUSES = frozenset(
    {
        M4bStatus.PENDING,
        M4bStatus.WAITING,
        M4bStatus.REVIEW,
        M4bStatus.ENCODING,
        M4bStatus.VERIFYING,
    }
)


class M4bConversion(TimestampMixin, Base):
    """One attempt to merge the audio files of a library item into one M4B.

    Its own step with its own status: whatever happens here, the import stays completed and the
    book stays playable as a multi-file book.
    """

    __tablename__ = "m4b_conversions"

    id: Mapped[int] = mapped_column(primary_key=True)
    import_job_id: Mapped[int | None] = mapped_column(
        ForeignKey("import_jobs.id", ondelete="SET NULL"), index=True
    )
    """The import that brought the files. ``None`` when started by hand for an existing book."""
    library_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("library_items.id", ondelete="SET NULL"), index=True
    )
    book_id: Mapped[int | None] = mapped_column(
        ForeignKey("books.id", ondelete="SET NULL"), index=True
    )
    abs_item_id: Mapped[str] = mapped_column(String(64), index=True)
    rel_path: Mapped[str | None] = mapped_column(String(4096))
    """Folder of the book relative to the library folder."""
    status: Mapped[M4bStatus] = mapped_column(
        StrEnumType(M4bStatus), default=M4bStatus.PENDING, index=True
    )
    message: Mapped[str | None] = mapped_column(Text)
    """Current state in German, for the UI."""
    error: Mapped[str | None] = mapped_column(Text)
    allow_reencode: Mapped[bool] = mapped_column(default=False)
    """Started by hand with permission to encode MP3 again, whatever the profile says."""
    engine: Mapped[str | None] = mapped_column(String(16))
    """``audiobookshelf`` or ``ffmpeg`` (``M4bEngine``). ``None``: Audiobookshelf (older rows)."""
    mode: Mapped[str | None] = mapped_column(String(16))
    """``copy`` (AAC joined without encoding) or ``encode``."""
    encode_options: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    progress: Mapped[float | None] = mapped_column(Float)
    """Percent, while encoding, if the library server reports it."""
    chapters: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    """The prepared chapters (``core.m4b.chapters.ChapterPlan``)."""
    chapters_confirmed: Mapped[bool] = mapped_column(default=False)
    """A person confirmed or changed the chapter names."""
    source_files: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    """The audio files before the merge: path in the item, size, duration, codec, inode."""
    seed_files: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    """Files in the download folder that must not change (AP-077), with inode, size, time."""
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    """What the check of the finished file found."""
    steps: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    requested_by: Mapped[str] = mapped_column(String(255), default="system")
    wait_until: Mapped[datetime | None] = mapped_column(UTCDateTime)
    """With ``waiting``: merge at this time at the latest (setting ``m4b.max_wait_days``)."""
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    encode_started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    import_job: Mapped[ImportJob | None] = relationship()
    library_item: Mapped[LibraryItem | None] = relationship()
    book: Mapped[Book | None] = relationship()

    def __repr__(self) -> str:
        return f"<M4bConversion {self.id} {self.abs_item_id} {self.status}>"
