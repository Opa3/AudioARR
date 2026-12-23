"""E-book requests (``core/ebooks``).

E-books are kept apart from the audiobook wishes on purpose: the whole wish pipeline (search,
import, Audiobookshelf checks, M4B, upgrades, gaps) is about audio. A request here carries its
own copy of the book's details, so it needs no row in the catalog. Its download is an ordinary
row in ``downloads`` (without a wish), so seeding rules and MyAnonamouse protection apply to it
like to any other download.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from audioarr.core.types import Language
from audioarr.db.base import Base, TimestampMixin
from audioarr.db.columns import StrEnumType, UTCDateTime
from audioarr.db.models.acquisition import Download, Release
from audioarr.db.models.enums import EbookStatus


class EbookRequest(TimestampMixin, Base):
    __tablename__ = "ebook_requests"

    id: Mapped[int] = mapped_column(primary_key=True)
    requested_by: Mapped[str | None] = mapped_column(String(255), index=True)
    """Login name of the person who asked, like ``wishes.requested_by``."""
    title: Mapped[str] = mapped_column(String(500))
    authors: Mapped[list[str]] = mapped_column(JSON, default=list)
    series: Mapped[str | None] = mapped_column(String(255))
    series_position: Mapped[str | None] = mapped_column(String(32))
    language: Mapped[Language] = mapped_column(StrEnumType(Language, 8))
    year: Mapped[int | None] = mapped_column()
    cover_url: Mapped[str | None] = mapped_column(String(2048))
    """From the metadata provider only, never an address a person typed."""
    asin: Mapped[str | None] = mapped_column(String(32), index=True)
    """The audio edition the book was found through, if it came from the catalog."""
    status: Mapped[EbookStatus] = mapped_column(
        StrEnumType(EbookStatus), default=EbookStatus.SEARCHING, index=True
    )
    status_message: Mapped[str | None] = mapped_column(Text)
    """Why the request is in its state. Never contains credentials."""
    release_id: Mapped[int | None] = mapped_column(
        ForeignKey("releases.id", ondelete="SET NULL"), index=True
    )
    download_id: Mapped[int | None] = mapped_column(
        ForeignKey("downloads.id", ondelete="SET NULL"), index=True
    )
    file_format: Mapped[str | None] = mapped_column(String(8))
    path: Mapped[str | None] = mapped_column(String(4096))
    """The filed e-book, relative to the e-book folder."""
    searched_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    done_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    release: Mapped[Release | None] = relationship()
    download: Mapped[Download | None] = relationship()

    def __repr__(self) -> str:
        return f"<EbookRequest {self.id} {self.title!r} {self.status}>"
