"""What each person keeps an eye on (AP-182, ``docs/portal.md``).

A book on the watchlist that is announced gets a wish in its person's name on its release day,
unless the person only keeps it in mind (``request_on_release``). Following a series puts its
new volumes on the watchlist.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import ForeignKey, String, UniqueConstraint, true
from sqlalchemy.orm import Mapped, mapped_column, relationship

from audioarr.db.base import Base, TimestampMixin
from audioarr.db.columns import UTCDateTime
from audioarr.db.models.catalog import Book, Series


class WatchlistItem(TimestampMixin, Base):
    """One book on the watchlist of one person. ``created_at`` is when it was added."""

    __tablename__ = "watchlist_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    book_id: Mapped[int] = mapped_column(ForeignKey("books.id", ondelete="CASCADE"), index=True)
    series_id: Mapped[int | None] = mapped_column(
        ForeignKey("series.id", ondelete="SET NULL"), index=True
    )
    """Put there because the person follows this series, ``None``: by hand."""
    handled_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    """When it came out and AudioARR acted on it. ``None``: not yet."""
    outcome: Mapped[str | None] = mapped_column(String(16))
    """``requested``, ``wished`` (someone else wished it already), ``owned`` or
    ``not_allowed`` (the person may no longer request)."""
    wish_id: Mapped[int | None] = mapped_column(ForeignKey("wishes.id", ondelete="SET NULL"))
    """The wish made on the release day, or the one that was there already."""
    request_on_release: Mapped[bool] = mapped_column(default=True, server_default=true())
    """The release day asks for the book in the person's name. ``False``: only kept in mind
    ("Für später merken"), the release day leaves it alone."""

    book: Mapped[Book] = relationship()

    __table_args__ = (UniqueConstraint("user_id", "book_id"),)

    def __repr__(self) -> str:
        return f"<WatchlistItem {self.user_id} book {self.book_id}>"


class SeriesFollow(TimestampMixin, Base):
    """A series someone follows: its new volumes land on their watchlist (AP-182)."""

    __tablename__ = "series_follows"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    series_id: Mapped[int] = mapped_column(ForeignKey("series.id", ondelete="CASCADE"), index=True)

    series: Mapped[Series] = relationship()

    __table_args__ = (UniqueConstraint("user_id", "series_id"),)

    def __repr__(self) -> str:
        return f"<SeriesFollow {self.user_id} series {self.series_id}>"
