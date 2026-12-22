"""Wishes and the quality profiles that decide which release fulfils them."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import JSON, CheckConstraint, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from audioarr.core.types import EditionKind, FallbackLanguage, Language
from audioarr.db.base import Base, TimestampMixin
from audioarr.db.columns import StrEnumType, UTCDateTime
from audioarr.db.models.catalog import Book, Edition, Series
from audioarr.db.models.enums import (
    AudioFormat,
    FallbackState,
    Mp3Policy,
    WishStatus,
    WishVersion,
)

if TYPE_CHECKING:
    from audioarr.db.models.library import LibraryItem
    from audioarr.db.models.questions import WishQuestion


def _default_formats() -> list[str]:
    return [AudioFormat.M4B.value, AudioFormat.M4A.value, AudioFormat.MP3.value]


class QualityProfile(TimestampMixin, Base):
    __tablename__ = "quality_profiles"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    is_default: Mapped[bool] = mapped_column(default=False)
    """Used for wishes without a profile. At most one row should be the default."""
    preferred_language: Mapped[Language | None] = mapped_column(StrEnumType(Language, 8))
    """Language preselected for new wishes with this profile."""
    prefer_unabridged: Mapped[bool] = mapped_column(default=True)
    allow_abridged: Mapped[bool] = mapped_column(default=False)
    """Whether an abridged release may fulfil a wish when nothing unabridged exists."""
    preferred_kind: Mapped[EditionKind | None] = mapped_column(StrEnumType(EditionKind))
    """Reading or audio drama, ``None`` for no preference."""
    formats: Mapped[list[str]] = mapped_column(JSON, default=_default_formats)
    """Accepted ``AudioFormat`` values, best first. Formats that are not listed are rejected."""
    min_bitrate_kbps: Mapped[int | None] = mapped_column()
    mp3_policy: Mapped[Mp3Policy] = mapped_column(StrEnumType(Mp3Policy), default=Mp3Policy.KEEP)
    convert_to_m4b: Mapped[bool] = mapped_column(default=True)
    """Let the library server merge multi-file books into one M4B after the import."""
    allow_upgrades: Mapped[bool] = mapped_column(default=False)
    """Replace an owned release when a better one appears."""
    upgrade_until_format: Mapped[AudioFormat | None] = mapped_column(StrEnumType(AudioFormat))
    """Cutoff of the upgrades (``core/upgrades.py``): a book in this format, or in one further
    up in ``formats``, is good enough. ``None``: only the first format is."""
    upgrade_until_bitrate_kbps: Mapped[int | None] = mapped_column()
    """Cutoff of the upgrades: a book below this bitrate is replaced by one at or above it.
    ``None``: ``min_bitrate_kbps`` is the limit."""

    __table_args__ = (UniqueConstraint("name"),)

    def __repr__(self) -> str:
        return f"<QualityProfile {self.id} {self.name!r}>"


class Wish(TimestampMixin, Base):
    """A requested book or series.

    A series wish has one child wish per volume (``parent``/``children``). Releases, downloads
    and imports always belong to book wishes.
    """

    __tablename__ = "wishes"

    id: Mapped[int] = mapped_column(primary_key=True)
    book_id: Mapped[int | None] = mapped_column(
        ForeignKey("books.id", ondelete="CASCADE"), index=True
    )
    series_id: Mapped[int | None] = mapped_column(
        ForeignKey("series.id", ondelete="CASCADE"), index=True
    )
    edition_id: Mapped[int | None] = mapped_column(
        ForeignKey("editions.id", ondelete="SET NULL"), index=True
    )
    """Pins one edition (for example the audio drama). ``None``: any edition the profile
    accepts."""
    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("wishes.id", ondelete="CASCADE"), index=True
    )
    language: Mapped[Language] = mapped_column(StrEnumType(Language, 8))
    quality_profile_id: Mapped[int | None] = mapped_column(
        ForeignKey("quality_profiles.id", ondelete="SET NULL"), index=True
    )
    """``None``: the default profile applies."""
    status: Mapped[WishStatus] = mapped_column(
        StrEnumType(WishStatus), default=WishStatus.PENDING, index=True
    )
    status_message: Mapped[str | None] = mapped_column(Text)
    """Why the wish is in its state, shown to the user. Never contains credentials."""
    requested_by: Mapped[str | None] = mapped_column(String(255))
    """Login name of the person who asked. ``None`` for wishes created by AudioARR itself."""
    last_searched_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    fulfilled_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    replaces_item_id: Mapped[int | None] = mapped_column(
        # use_alter: wishes -> library_items -> import_jobs -> wishes is a cycle.
        ForeignKey("library_items.id", ondelete="SET NULL", use_alter=True),
        index=True,
    )
    """Upgrade: the book is in the library already, this wish looks for a better release and
    replaces the library item with it. ``None``: an ordinary wish."""
    fallback_book_id: Mapped[int | None] = mapped_column(
        ForeignKey("books.id", ondelete="SET NULL"), index=True
    )
    """The same work in the fallback language (``general.fallback_language``), searched when
    ``book`` finds no release. Found by ``core/language_fallback.py``."""
    fallback_state: Mapped[FallbackState | None] = mapped_column(StrEnumType(FallbackState, 16))
    """``None``: not looked up yet."""
    fallback_checked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    """When the same work in the fallback language was last looked up."""
    preferred_book_id: Mapped[int | None] = mapped_column(
        ForeignKey("books.id", ondelete="SET NULL"), index=True
    )
    """Set once the wish took the fallback: the book that was wished first. ``book`` is the
    one in the fallback language then."""
    note: Mapped[str | None] = mapped_column(Text)
    """What the person asking wrote for whoever approves it or picks a release by hand, for
    example "the new translation, please". Their words, never changed by AudioARR."""
    wanted_version: Mapped[WishVersion | None] = mapped_column(StrEnumType(WishVersion, 16))
    """Chosen with the request: only this version fulfils the wish, whatever the quality
    profile says about abridged releases. ``None``: the profile decides."""
    wanted_narrator: Mapped[str | None] = mapped_column(String(255))
    """Chosen with the request: a release that names other narrators is not taken."""
    fallback_choice: Mapped[FallbackLanguage | None] = mapped_column(
        StrEnumType(FallbackLanguage, 8)
    )
    """Chosen with the request: the language this wish falls back to, ``none`` for never.
    ``None``: ``general.fallback_language`` applies."""

    book: Mapped[Book | None] = relationship(foreign_keys=[book_id])
    fallback_book: Mapped[Book | None] = relationship(foreign_keys=[fallback_book_id])
    preferred_book: Mapped[Book | None] = relationship(foreign_keys=[preferred_book_id])
    series: Mapped[Series | None] = relationship()
    edition: Mapped[Edition | None] = relationship()
    quality_profile: Mapped[QualityProfile | None] = relationship()
    replaces_item: Mapped[LibraryItem | None] = relationship()
    parent: Mapped[Wish | None] = relationship(back_populates="children", remote_side=[id])
    children: Mapped[list[Wish]] = relationship(
        back_populates="parent", cascade="all, delete-orphan", passive_deletes=True
    )
    questions: Mapped[list[WishQuestion]] = relationship(
        back_populates="wish",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="WishQuestion.id",
    )
    """Questions to the person who asked (``core/questions.py``), oldest first."""

    __table_args__ = (
        CheckConstraint("(book_id IS NULL) <> (series_id IS NULL)", name="book_or_series"),
    )

    def __repr__(self) -> str:
        target = f"book={self.book_id}" if self.book_id is not None else f"series={self.series_id}"
        return f"<Wish {self.id} {target} {self.status}>"
