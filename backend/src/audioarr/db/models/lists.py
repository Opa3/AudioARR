"""Lists from Goodreads, Hardcover and Audible that wish their books (UP-20, ``docs/listen.md``).

A list belongs to one person: its books are requested in their name, with their permissions,
approval and limits. Every book of the list is one item; the item remembers what became of it.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import JSON, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from audioarr.core.types import Language
from audioarr.db.base import Base, TimestampMixin
from audioarr.db.columns import StrEnumType, UTCDateTime


class ListSourceKind(StrEnum):
    GOODREADS = "goodreads"
    """A shelf through its RSS feed (AP-201)."""
    GOODREADS_EXPORT = "goodreads_export"
    """A shelf from the CSV export, imported once (AP-201)."""
    HARDCOVER = "hardcover"
    """A reading status or an own list (AP-202)."""
    AUDIBLE = "audible"
    """The wishlist of an Audible account (AP-203)."""


class ListAction(StrEnum):
    REQUEST = "request"
    """Request every book; announced ones go on the watchlist and are requested when out."""
    WATCH = "watch"
    """Only put the books on the person's watchlist."""


class ListItemState(StrEnum):
    PENDING = "pending"
    """New, not looked up yet."""
    UNMATCHED = "unmatched"
    """No sure match at Audible: waits for a decision (``candidates``)."""
    REQUESTED = "requested"
    """A wish in the person's name (``wish_id``)."""
    WISHED = "wished"
    """Someone had wished it already; the person follows that wish."""
    WATCHED = "watched"
    """On the watchlist: announced, or the list only watches."""
    OWNED = "owned"
    """In the library already."""
    SKIPPED = "skipped"
    """Was on the list before it was connected and the list only takes new entries."""
    IGNORED = "ignored"
    """Someone decided this entry gets nothing."""
    NOT_ALLOWED = "not_allowed"
    """The person may not request (any more). Tried again at every sync."""
    LIMIT = "limit"
    """A limit of the person was reached. Tried again at every sync."""
    FAILED = "failed"
    """The lookup failed (Audible not reachable). Tried again at every sync."""


RETRY_STATES = frozenset(
    {ListItemState.PENDING, ListItemState.NOT_ALLOWED, ListItemState.LIMIT, ListItemState.FAILED}
)
"""States a sync works on again."""


class ImportList(TimestampMixin, Base):
    __tablename__ = "import_lists"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    source: Mapped[ListSourceKind] = mapped_column(StrEnumType(ListSourceKind, 24))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    """Whose list it is: their books are requested in their name."""
    config: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    """What the source reads, without secrets: Goodreads user id and shelf, Hardcover status or
    list id, Audible marketplace and account name."""
    secret: Mapped[str | None] = mapped_column(Text)
    """Encrypted JSON (``SecretCipher``): Goodreads feed key, own Hardcover token, Audible
    device. Never in the API."""
    action: Mapped[ListAction] = mapped_column(StrEnumType(ListAction, 16))
    language: Mapped[Language | None] = mapped_column(StrEnumType(Language, 8))
    """Language of the audiobooks to look for. ``None``: the person's search language, else
    the general default."""
    quality_profile_id: Mapped[int | None] = mapped_column(
        ForeignKey("quality_profiles.id", ondelete="SET NULL")
    )
    enabled: Mapped[bool] = mapped_column(default=True)
    interval_hours: Mapped[int] = mapped_column(default=6)
    only_new: Mapped[bool] = mapped_column(default=False)
    """Entries on the list at the first sync are only remembered (``skipped``)."""
    synced_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    """Last sync that read the list. ``None``: never."""
    sync_error: Mapped[str | None] = mapped_column(String(500))
    """Why the last sync failed. ``None`` after a sync that worked."""

    items: Mapped[list[ImportListItem]] = relationship(
        back_populates="import_list", cascade="all, delete-orphan", passive_deletes=True
    )

    def __repr__(self) -> str:
        return f"<ImportList {self.id} {self.source} {self.name!r}>"


class ImportListItem(TimestampMixin, Base):
    """One book of a list, as the source names it, and what AudioARR made of it."""

    __tablename__ = "import_list_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    list_id: Mapped[int] = mapped_column(
        ForeignKey("import_lists.id", ondelete="CASCADE"), index=True
    )
    external_id: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(500))
    authors: Mapped[list[str]] = mapped_column(JSON, default=list)
    isbn: Mapped[str | None] = mapped_column(String(13))
    source_asin: Mapped[str | None] = mapped_column(String(10))
    """The Audible edition the source names itself (Audible wishlist)."""
    source_editions: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON)
    """Audiobook editions the source knows (``asin``, ``language``), tried before a search."""
    url: Mapped[str | None] = mapped_column(String(500))
    cover_url: Mapped[str | None] = mapped_column(String(1000))
    added_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    """When it was put on the list at the source."""
    state: Mapped[ListItemState] = mapped_column(StrEnumType(ListItemState, 16), index=True)
    detail: Mapped[str | None] = mapped_column(String(300))
    """Why it is in its state, for the UI."""
    edition_asin: Mapped[str | None] = mapped_column(String(10))
    """The Audible edition it was matched to."""
    matched_by: Mapped[str | None] = mapped_column(String(8))
    """``source`` (ASIN from the list), ``search`` or ``manual`` (stays at every sync)."""
    book_id: Mapped[int | None] = mapped_column(ForeignKey("books.id", ondelete="SET NULL"))
    wish_id: Mapped[int | None] = mapped_column(ForeignKey("wishes.id", ondelete="SET NULL"))
    candidates: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON)
    """Up to five Audible hits for an unmatched entry."""
    seen_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    """Last sync that found it on the list."""
    removed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    """Since when it is no longer on the list. Its wish stays."""
    handled_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    import_list: Mapped[ImportList] = relationship(back_populates="items")

    __table_args__ = (UniqueConstraint("list_id", "external_id"),)

    def __repr__(self) -> str:
        return f"<ImportListItem {self.list_id} {self.external_id} {self.state}>"
