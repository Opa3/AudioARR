"""What the statistics page counts over time (``core/transfers.py``, ``core/stats/storage.py``)."""

from __future__ import annotations

from datetime import date

from sqlalchemy import BigInteger, Date, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from audioarr.db.base import Base


class TransferDay(Base):
    """Bytes AudioARR's own downloads moved on one day (UTC), by client, category and indexer.

    Kept apart from ``downloads``, so the numbers stay when a download or its wish is deleted.
    """

    __tablename__ = "transfer_days"

    id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[date] = mapped_column(Date)
    client: Mapped[str] = mapped_column(String(32))
    """``downloads.client``."""
    category: Mapped[str] = mapped_column(String(100))
    indexer: Mapped[str] = mapped_column(String(255), default="")
    """Name of the indexer, ``""`` when the release is not known."""
    downloaded_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    uploaded_bytes: Mapped[int] = mapped_column(BigInteger, default=0)

    __table_args__ = (UniqueConstraint("day", "client", "category", "indexer"),)

    def __repr__(self) -> str:
        return f"<TransferDay {self.day} {self.client} {self.indexer!r}>"


class DiskDay(Base):
    """How full one file system was on one day (UTC): the last measurement of that day."""

    __tablename__ = "disk_days"

    id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[date] = mapped_column(Date)
    path: Mapped[str] = mapped_column(String(4096))
    """The first folder AudioARR measures on this file system (the library before downloads)."""
    total_bytes: Mapped[int] = mapped_column(BigInteger)
    used_bytes: Mapped[int] = mapped_column(BigInteger)
    free_bytes: Mapped[int] = mapped_column(BigInteger)

    __table_args__ = (UniqueConstraint("day", "path"),)

    def __repr__(self) -> str:
        return f"<DiskDay {self.day} {self.path!r}>"
