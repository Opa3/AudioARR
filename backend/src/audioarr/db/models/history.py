"""History: who or what did what, and when."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from audioarr.db.base import Base, utcnow
from audioarr.db.columns import UTCDateTime


class HistoryEvent(Base):
    """Append-only. Rows survive the things they talk about (references become ``NULL``),
    except a request taken back right away (``core/undo.py``), which leaves no trace.

    IDs are never handed out twice (``AUTOINCREMENT``): the notifications and the live events
    read the history by ID.
    """

    __tablename__ = "history"
    __table_args__ = ({"sqlite_autoincrement": True},)

    id: Mapped[int] = mapped_column(primary_key=True)
    occurred_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)
    event_type: Mapped[str] = mapped_column(String(64), index=True)
    """Dotted name such as ``wish.created``, ``release.grabbed``, ``import.completed``. A plain
    string: new events need no migration."""
    actor: Mapped[str] = mapped_column(String(255), default="system")
    """``user:<login>`` for people, ``system`` or ``job:<kind>`` for AudioARR itself."""
    message: Mapped[str | None] = mapped_column(Text)
    data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    """Details of the event. Must never contain credentials."""

    author_id: Mapped[int | None] = mapped_column(
        ForeignKey("authors.id", ondelete="SET NULL"), index=True
    )
    series_id: Mapped[int | None] = mapped_column(
        ForeignKey("series.id", ondelete="SET NULL"), index=True
    )
    book_id: Mapped[int | None] = mapped_column(
        ForeignKey("books.id", ondelete="SET NULL"), index=True
    )
    wish_id: Mapped[int | None] = mapped_column(
        ForeignKey("wishes.id", ondelete="SET NULL"), index=True
    )
    download_id: Mapped[int | None] = mapped_column(
        ForeignKey("downloads.id", ondelete="SET NULL"), index=True
    )
    import_job_id: Mapped[int | None] = mapped_column(
        ForeignKey("import_jobs.id", ondelete="SET NULL"), index=True
    )

    def __repr__(self) -> str:
        return f"<HistoryEvent {self.id} {self.event_type}>"
