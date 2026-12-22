"""Catalog: what exists (authors, series, books, editions), independent of what is owned."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import JSON, Date, Float, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.ext.associationproxy import AssociationProxy, association_proxy
from sqlalchemy.orm import Mapped, mapped_column, relationship

from audioarr.core.types import EditionKind, Language
from audioarr.db.base import Base, TimestampMixin
from audioarr.db.columns import StrEnumType, UTCDateTime


class Author(TimestampMixin, Base):
    __tablename__ = "authors"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255), index=True)
    sort_name: Mapped[str | None] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text)
    image_url: Mapped[str | None] = mapped_column(String(2048))
    audible_id: Mapped[str | None] = mapped_column(String(32), index=True)
    """Author ASIN at Audible."""
    hardcover_id: Mapped[str | None] = mapped_column(String(64), index=True)
    folder_name: Mapped[str | None] = mapped_column(String(255))
    """Existing folder below the library root. Reused as is, never renamed."""
    monitored: Mapped[bool] = mapped_column(default=False)
    """New books of this author in ``monitor_language`` are wished automatically."""
    monitored_since: Mapped[datetime | None] = mapped_column(UTCDateTime)
    """When monitoring was switched on. Books released from that day on count as new."""
    monitor_language: Mapped[Language | None] = mapped_column(StrEnumType(Language, 8))
    monitor_profile_id: Mapped[int | None] = mapped_column(
        ForeignKey("quality_profiles.id", ondelete="SET NULL")
    )
    """Profile of the wishes monitoring creates. ``None``: the default profile."""
    works_checked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    """When the newest books of the author were last fetched from the metadata provider."""

    series: Mapped[list[Series]] = relationship(back_populates="author")
    book_links: Mapped[list[BookAuthor]] = relationship(
        back_populates="author", cascade="all, delete-orphan", passive_deletes=True
    )
    books: AssociationProxy[list[Book]] = association_proxy(
        "book_links", "book", creator=lambda book: BookAuthor(book=book)
    )

    def __repr__(self) -> str:
        return f"<Author {self.id} {self.name!r}>"


class Series(TimestampMixin, Base):
    """A series in one language.

    German and English releases of the same series are separate rows, because the split into
    volumes can differ (Das Rad der Zeit: 37 German volumes, 14 in the original).
    """

    __tablename__ = "series"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255), index=True)
    language: Mapped[Language] = mapped_column(StrEnumType(Language, 8))
    author_id: Mapped[int] = mapped_column(
        ForeignKey("authors.id", ondelete="RESTRICT"), index=True
    )
    """Primary author. Decides below which author folder the series lives."""
    original_series_id: Mapped[int | None] = mapped_column(
        ForeignKey("series.id", ondelete="SET NULL"), index=True
    )
    """The same series in its original language, if this row is a translation."""
    description: Mapped[str | None] = mapped_column(Text)
    audible_id: Mapped[str | None] = mapped_column(String(32), index=True)
    """Series ASIN at Audible."""
    hardcover_id: Mapped[str | None] = mapped_column(String(64), index=True)
    folder_name: Mapped[str | None] = mapped_column(String(255))
    """Existing folder below the author folder, for example ``Das Rad der Zeit`` without the
    language suffix. Reused as is, never renamed."""
    monitored: Mapped[bool] = mapped_column(default=False)
    """New volumes are wished automatically (``core/monitoring.py``)."""
    monitored_since: Mapped[datetime | None] = mapped_column(UTCDateTime)
    """When monitoring was switched on. Volumes released from that day on count as new."""
    monitor_profile_id: Mapped[int | None] = mapped_column(
        ForeignKey("quality_profiles.id", ondelete="SET NULL")
    )
    """Profile of the wishes monitoring creates. ``None``: the default profile."""
    volumes_checked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    """When all volumes were last fetched from the metadata provider (finding gaps)."""

    author: Mapped[Author] = relationship(back_populates="series")
    original: Mapped[Series | None] = relationship(back_populates="translations", remote_side=[id])
    translations: Mapped[list[Series]] = relationship(back_populates="original")
    book_links: Mapped[list[SeriesBook]] = relationship(
        back_populates="series",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="SeriesBook.position_sort",
    )
    books: AssociationProxy[list[Book]] = association_proxy(
        "book_links", "book", creator=lambda book: SeriesBook(book=book)
    )

    def __repr__(self) -> str:
        return f"<Series {self.id} {self.name!r} ({self.language})>"


class Book(TimestampMixin, Base):
    """One volume as it is listed in a language: the unit a wish asks for.

    The audio productions of it (unabridged reading, abridged reading, audio drama) are its
    editions.
    """

    __tablename__ = "books"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(500), index=True)
    subtitle: Mapped[str | None] = mapped_column(String(500))
    language: Mapped[Language] = mapped_column(StrEnumType(Language, 8))
    description: Mapped[str | None] = mapped_column(Text)
    release_date: Mapped[date | None] = mapped_column(Date)
    hardcover_id: Mapped[str | None] = mapped_column(String(64), index=True)
    folder_name: Mapped[str | None] = mapped_column(String(255))
    """Existing volume folder (``NN - Titel``). Reused as is, never renamed."""

    author_links: Mapped[list[BookAuthor]] = relationship(
        back_populates="book",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="BookAuthor.position",
    )
    authors: AssociationProxy[list[Author]] = association_proxy(
        "author_links", "author", creator=lambda author: BookAuthor(author=author)
    )
    series_links: Mapped[list[SeriesBook]] = relationship(
        back_populates="book", cascade="all, delete-orphan", passive_deletes=True
    )
    editions: Mapped[list[Edition]] = relationship(
        back_populates="book", cascade="all, delete-orphan", passive_deletes=True
    )

    def __repr__(self) -> str:
        return f"<Book {self.id} {self.title!r} ({self.language})>"


class BookAuthor(Base):
    """Authors of a book, in order. The first one decides the author folder of a standalone."""

    __tablename__ = "book_authors"

    book_id: Mapped[int] = mapped_column(
        ForeignKey("books.id", ondelete="CASCADE"), primary_key=True
    )
    author_id: Mapped[int] = mapped_column(
        ForeignKey("authors.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    position: Mapped[int] = mapped_column(default=0)

    book: Mapped[Book] = relationship(back_populates="author_links")
    author: Mapped[Author] = relationship(back_populates="book_links")


class SeriesBook(Base):
    """Membership of a book in a series, with its position.

    A book can be listed in several series (a sub-series and its universe). Exactly one
    membership should be primary: it decides the series folder and the volume number.
    """

    __tablename__ = "series_books"

    series_id: Mapped[int] = mapped_column(
        ForeignKey("series.id", ondelete="CASCADE"), primary_key=True
    )
    book_id: Mapped[int] = mapped_column(
        ForeignKey("books.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    position: Mapped[str | None] = mapped_column(String(32))
    """Position as shown, a string because "1.5" and "1-3" exist."""
    position_sort: Mapped[float | None] = mapped_column(Float)
    """Numeric position for ordering and for finding gaps."""
    position_locked: Mapped[bool] = mapped_column(default=False)
    """The position was set by hand: a fetch from the metadata provider keeps it."""
    is_primary: Mapped[bool] = mapped_column(default=True)

    series: Mapped[Series] = relationship(back_populates="book_links")
    book: Mapped[Book] = relationship(back_populates="series_links")


class Edition(TimestampMixin, Base):
    """One concrete audio production of a book. The ASIN identifies it."""

    __tablename__ = "editions"

    id: Mapped[int] = mapped_column(primary_key=True)
    book_id: Mapped[int] = mapped_column(ForeignKey("books.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(500))
    subtitle: Mapped[str | None] = mapped_column(String(500))
    language: Mapped[Language] = mapped_column(StrEnumType(Language, 8))
    abridged: Mapped[bool | None] = mapped_column()
    """``None`` when the source does not say."""
    kind: Mapped[EditionKind] = mapped_column(StrEnumType(EditionKind), default=EditionKind.READING)
    narrators: Mapped[list[str]] = mapped_column(JSON, default=list)
    asin: Mapped[str | None] = mapped_column(String(32))
    isbn: Mapped[str | None] = mapped_column(String(32))
    runtime_minutes: Mapped[int | None] = mapped_column()
    release_date: Mapped[date | None] = mapped_column(Date)
    publisher: Mapped[str | None] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text)
    cover_url: Mapped[str | None] = mapped_column(String(2048))
    metadata_source: Mapped[str | None] = mapped_column(String(32))
    """Name of the metadata provider this row was filled from."""
    extra: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    """Provider-specific details that have no column."""

    book: Mapped[Book] = relationship(back_populates="editions")

    __table_args__ = (UniqueConstraint("asin"),)

    def __repr__(self) -> str:
        return f"<Edition {self.id} {self.title!r} asin={self.asin}>"
