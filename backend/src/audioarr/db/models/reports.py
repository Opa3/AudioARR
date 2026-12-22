"""Problem reports (AP-174): someone reports a problem with a book, an admin takes care of it."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from audioarr.db.base import Base, TimestampMixin, utcnow
from audioarr.db.columns import StrEnumType, UTCDateTime


class ReportReason(StrEnum):
    WRONG_BOOK = "wrong_book"
    BROKEN_FILE = "broken_file"
    WRONG_LANGUAGE = "wrong_language"
    CHAPTERS = "chapters"
    """Chapters missing or wrong."""
    QUALITY = "quality"
    OTHER = "other"


class ReportStatus(StrEnum):
    OPEN = "open"
    RESOLVED = "resolved"


class ProblemReport(TimestampMixin, Base):
    """A problem with a book in the library, with the conversation about it."""

    __tablename__ = "problem_reports"

    id: Mapped[int] = mapped_column(primary_key=True)
    book_id: Mapped[int | None] = mapped_column(
        ForeignKey("books.id", ondelete="SET NULL"), index=True
    )
    library_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("library_items.id", ondelete="SET NULL")
    )
    """The folder the problem is about, when the book was in the library at the time."""
    wish_id: Mapped[int | None] = mapped_column(ForeignKey("wishes.id", ondelete="SET NULL"))
    """The request the report was made from, if any."""
    title: Mapped[str] = mapped_column(String(500))
    """Title of the book when reported, so the report still reads well if the book goes."""
    reason: Mapped[ReportReason] = mapped_column(StrEnumType(ReportReason, 32))
    text: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[ReportStatus] = mapped_column(
        StrEnumType(ReportStatus, 16), default=ReportStatus.OPEN, index=True
    )
    reported_by: Mapped[str] = mapped_column(String(255))
    """Login of the person who reported it."""
    resolved_by: Mapped[str | None] = mapped_column(String(255))
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    replacement_wish_id: Mapped[int | None] = mapped_column(
        ForeignKey("wishes.id", ondelete="SET NULL")
    )
    """Searched again: the wish that looks for another release to replace the item."""

    messages: Mapped[list[ProblemReportMessage]] = relationship(
        back_populates="report",
        order_by="ProblemReportMessage.id",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return f"<ProblemReport {self.id} {self.reason} {self.status}>"


class ProblemReportMessage(Base):
    """One message in the conversation of a report."""

    __tablename__ = "problem_report_messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    report_id: Mapped[int] = mapped_column(
        ForeignKey("problem_reports.id", ondelete="CASCADE"), index=True
    )
    author: Mapped[str] = mapped_column(String(255))
    """Login, or ``system`` for what AudioARR adds itself (e.g. "searched again")."""
    from_admin: Mapped[bool] = mapped_column(default=False)
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    report: Mapped[ProblemReport] = relationship(back_populates="messages")
