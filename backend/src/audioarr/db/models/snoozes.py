"""Decisions the chat agent was told to bring up again later (``core/hermes/decisions.py``)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from audioarr.db.base import Base, utcnow
from audioarr.db.columns import UTCDateTime


class DecisionSnooze(Base):
    """One intervention that was put off. Only the agent leaves it alone until then: the web
    page shows it all the same. The row goes once the time is up."""

    __tablename__ = "decision_snoozes"

    id: Mapped[int] = mapped_column(primary_key=True)
    case_key: Mapped[str] = mapped_column(String(32), unique=True)
    """``request:12``, or ``import:5`` for an import that belongs to no request."""
    wish_id: Mapped[int | None] = mapped_column(
        ForeignKey("wishes.id", ondelete="CASCADE"), index=True
    )
    import_job_id: Mapped[int | None] = mapped_column(
        ForeignKey("import_jobs.id", ondelete="CASCADE"), index=True
    )
    """The import that waited then: a newer one is a new intervention."""
    reason: Mapped[str] = mapped_column(String(32))
    """``decisions.Reason`` then: waiting for something else is a new intervention."""
    until: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    created_by: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    def __repr__(self) -> str:
        return f"<DecisionSnooze {self.case_key} until={self.until}>"
