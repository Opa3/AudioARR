"""Search results and downloads."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, BigInteger, Float, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from audioarr.core.types import EditionKind, Language
from audioarr.db.base import Base, TimestampMixin
from audioarr.db.columns import StrEnumType, UTCDateTime
from audioarr.db.models.catalog import Book
from audioarr.db.models.enums import AudioFormat, DownloadStage
from audioarr.db.models.requests import Wish


class Release(TimestampMixin, Base):
    """One search hit from an indexer, parsed and scored."""

    __tablename__ = "releases"

    id: Mapped[int] = mapped_column(primary_key=True)
    wish_id: Mapped[int | None] = mapped_column(
        ForeignKey("wishes.id", ondelete="CASCADE"), index=True
    )
    """The wish this hit was found for. ``None`` for a manual search without a wish."""
    book_id: Mapped[int | None] = mapped_column(
        ForeignKey("books.id", ondelete="SET NULL"), index=True
    )
    """The book the release was matched to. ``None`` for packs and unmatched hits."""

    indexer_id: Mapped[str] = mapped_column(String(64))
    indexer_name: Mapped[str] = mapped_column(String(255))
    guid: Mapped[str] = mapped_column(String(1024))
    title: Mapped[str] = mapped_column(String(1024))
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    download_url_encrypted: Mapped[str | None] = mapped_column(Text)
    """Torrent or magnet link, encrypted with ``audioarr.core.crypto.SecretCipher``. The link
    can carry a passkey or the Prowlarr API key: it is never logged and never returned by the
    API."""
    info_url: Mapped[str | None] = mapped_column(String(2048))
    published_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    seeders: Mapped[int | None] = mapped_column()
    leechers: Mapped[int | None] = mapped_column()
    grabs: Mapped[int | None] = mapped_column()
    freeleech: Mapped[bool] = mapped_column(default=False)

    language: Mapped[Language | None] = mapped_column(StrEnumType(Language, 8))
    abridged: Mapped[bool | None] = mapped_column()
    kind: Mapped[EditionKind | None] = mapped_column(StrEnumType(EditionKind))
    audio_format: Mapped[AudioFormat | None] = mapped_column(StrEnumType(AudioFormat))
    bitrate_kbps: Mapped[int | None] = mapped_column()
    attributes: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    """Everything else the indexer or the parser knows (for MAM: author, narrator, file types)."""

    score: Mapped[int | None] = mapped_column()
    """Rating by the quality profile, higher is better. ``None`` until scored."""
    rejections: Mapped[list[str]] = mapped_column(JSON, default=list)
    """Reasons why the profile does not accept this release. Empty means acceptable."""

    wish: Mapped[Wish | None] = relationship()
    book: Mapped[Book | None] = relationship()
    downloads: Mapped[list[Download]] = relationship(back_populates="release")

    __table_args__ = (Index("ix_releases_indexer_guid", "indexer_id", "guid"),)

    def __repr__(self) -> str:
        return f"<Release {self.id} {self.title!r} score={self.score}>"


class Download(TimestampMixin, Base):
    """A download AudioARR started. Foreign downloads in the client never get a row."""

    __tablename__ = "downloads"

    id: Mapped[int] = mapped_column(primary_key=True)
    release_id: Mapped[int | None] = mapped_column(
        ForeignKey("releases.id", ondelete="SET NULL"), index=True
    )
    wish_id: Mapped[int | None] = mapped_column(
        ForeignKey("wishes.id", ondelete="SET NULL"), index=True
    )
    client: Mapped[str] = mapped_column(String(32), default="qbittorrent")
    client_id: Mapped[str | None] = mapped_column(String(64))
    """Identifier in the client, for torrents the info hash. ``None`` until the client has it."""
    name: Mapped[str] = mapped_column(String(1024))
    stage: Mapped[DownloadStage] = mapped_column(
        StrEnumType(DownloadStage), default=DownloadStage.PENDING, index=True
    )
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    eta_seconds: Mapped[int | None] = mapped_column()
    """Remaining time while downloading, as the client estimates it. ``None`` when unknown."""
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    category: Mapped[str | None] = mapped_column(String(100))
    save_path: Mapped[str | None] = mapped_column(String(4096))
    content_path: Mapped[str | None] = mapped_column(String(4096))
    """File or folder of the download as the client sees it."""
    ratio: Mapped[float | None] = mapped_column(Float)
    counted_downloaded_bytes: Mapped[int | None] = mapped_column(BigInteger, default=0)
    """How much of what the client says it received is already in ``transfer_days``."""
    counted_uploaded_bytes: Mapped[int | None] = mapped_column(BigInteger, default=0)
    """The same for what it sent. ``None`` (both): a download from before the counting, whose
    first reading is only the starting point."""
    seeding_seconds: Mapped[int | None] = mapped_column()
    error: Mapped[str | None] = mapped_column(Text)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    """When the files were complete."""
    removed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_checked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    progress_changed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    """Last time the progress moved. Basis for detecting stuck downloads."""
    min_seed_seconds: Mapped[int | None] = mapped_column()
    """The download is never removed before it seeded this long (tracker rules)."""
    automatic: Mapped[bool] = mapped_column(default=False)
    """Started by AudioARR on its own. Only these count against the daily limit."""
    missing_since: Mapped[datetime | None] = mapped_column(UTCDateTime)
    """The client stopped showing the download at this time. It counts as gone only after a
    grace period."""
    seed_satisfied_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    """When it first seeded ``min_seed_seconds`` (UP-21). Until then it is unsatisfied."""
    seed_warning: Mapped[str | None] = mapped_column(Text)
    """Why the minimum seed time is in danger right now (hit and run), ``None`` if it is not."""
    seed_warned_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    """Since when ``seed_warning`` holds."""
    freeleech_wedge: Mapped[bool] = mapped_column(default=False)
    """A freeleech wedge of MyAnonamouse was spent on it."""

    release: Mapped[Release | None] = relationship(back_populates="downloads")
    wish: Mapped[Wish | None] = relationship()

    __table_args__ = (
        UniqueConstraint("client", "client_id", name="uq_downloads_client_client_id"),
    )

    def __repr__(self) -> str:
        return f"<Download {self.id} {self.name!r} {self.stage}>"


class ReleaseBlock(TimestampMixin, Base):
    """A release that must not be downloaded again, whichever wish finds it.

    Matched by indexer and GUID, and by the info hash where it is known, so the same torrent
    listed again is blocked too.
    """

    __tablename__ = "release_blocks"

    id: Mapped[int] = mapped_column(primary_key=True)
    indexer_id: Mapped[str] = mapped_column(String(64))
    indexer_name: Mapped[str] = mapped_column(String(255))
    guid: Mapped[str] = mapped_column(String(1024))
    info_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    title: Mapped[str] = mapped_column(String(1024))
    reason: Mapped[str] = mapped_column(Text)
    """Why, in German, for the UI."""
    release_id: Mapped[int | None] = mapped_column(ForeignKey("releases.id", ondelete="SET NULL"))
    wish_id: Mapped[int | None] = mapped_column(
        ForeignKey("wishes.id", ondelete="SET NULL"), index=True
    )
    """The wish the release failed for. Counts its failed attempts."""
    book_id: Mapped[int | None] = mapped_column(ForeignKey("books.id", ondelete="SET NULL"))
    download_id: Mapped[int | None] = mapped_column(ForeignKey("downloads.id", ondelete="SET NULL"))
    created_by: Mapped[str] = mapped_column(String(255), default="system")
    """``system`` or ``user:<login>``."""

    __table_args__ = (
        UniqueConstraint("indexer_id", "guid", name="uq_release_blocks_indexer_guid"),
    )

    def __repr__(self) -> str:
        return f"<ReleaseBlock {self.id} {self.title!r}>"
