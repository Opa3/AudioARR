"""What the check of the chapter marks found for each book (``docs/kapitel.md``)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, Float, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from audioarr.db.base import Base, TimestampMixin
from audioarr.db.columns import UTCDateTime
from audioarr.db.models.library import LibraryItem


class ChapterCheck(TimestampMixin, Base):
    """The chapter marks of one book as Audiobookshelf plays them, and what Audible offers.

    One row per ``LibraryItem`` that Audiobookshelf knows and that has audio, written by the
    job ``chapters.check`` (``jobs/chapters.py``). ``status`` and ``findings`` come from
    ``core/chapters/check.py``, ``fit`` and ``proposal`` from ``core/chapters/proposal.py``.
    """

    __tablename__ = "chapter_checks"

    library_item_id: Mapped[int] = mapped_column(
        ForeignKey("library_items.id", ondelete="CASCADE"), primary_key=True
    )
    status: Mapped[str] = mapped_column(String(16), index=True)
    """``ok``, ``missing``, ``broken`` or ``tracks`` (``check.ChapterStatus``)."""
    findings: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    """``[{"code": ..., "count": ..., "seconds": ...}]`` (``check.ChapterFinding``)."""
    chapter_count: Mapped[int] = mapped_column(default=0)
    duration: Mapped[float | None] = mapped_column(Float)
    """Length of the audio in seconds, as the check saw it."""
    asin: Mapped[str | None] = mapped_column(String(16))
    """The edition at Audible the proposal was looked up for."""
    asin_by_hand: Mapped[str | None] = mapped_column(String(16))
    """An ASIN a person typed for this book. It is asked first from then on."""
    fit: Mapped[str | None] = mapped_column(String(16), index=True)
    """How Audible's chapters fit the audio (``proposal.Fit``). ``None``: not looked up."""
    proposal: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    """The chapters Audible offers, laid over the audio (``proposal.Proposal``)."""
    looked_up_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    ignored: Mapped[bool] = mapped_column(Boolean, default=False)
    """A person chose to leave the chapters as they are."""
    ignored_by: Mapped[str | None] = mapped_column(String(255))
    ignored_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    repaired_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    """When AudioARR last wrote chapters for this book into Audiobookshelf."""
    repaired_by: Mapped[str | None] = mapped_column(String(255))
    """The person who asked for it, or ``system`` for the setting
    ``library.chapters_auto_repair``."""
    previous: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON)
    """The chapters Audiobookshelf had before the repair, to take it back."""
    checked_at: Mapped[datetime] = mapped_column(UTCDateTime)

    item: Mapped[LibraryItem] = relationship()

    def __repr__(self) -> str:
        return f"<ChapterCheck {self.library_item_id} {self.status}>"
