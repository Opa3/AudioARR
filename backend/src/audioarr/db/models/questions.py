"""Questions a request asks the person who asked for it, instead of a rejection.

See ``core/questions.py`` for who asks what, and what an answer does.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import JSON, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from audioarr.db.base import Base, utcnow
from audioarr.db.columns import StrEnumType, UTCDateTime
from audioarr.db.models.catalog import Book, Edition
from audioarr.db.models.enums import QuestionAnswer, QuestionReason, QuestionState

if TYPE_CHECKING:
    from audioarr.db.models.requests import Wish


class WishQuestion(Base):
    """One question of one request. At most one per wish is open at a time (in code).

    A question lies on top of the status of the wish, it is not a status of its own: an admin
    question keeps the wish waiting for approval, one of AudioARR keeps it searching. Only
    ``not_possible`` comes with a status, the wish is rejected underneath.
    """

    __tablename__ = "wish_questions"

    id: Mapped[int] = mapped_column(primary_key=True)
    wish_id: Mapped[int] = mapped_column(ForeignKey("wishes.id", ondelete="CASCADE"), index=True)
    """The wish asked about: a book wish, the series wish for questions of an admin about a
    series, or a volume for questions of AudioARR about that volume."""
    reason: Mapped[QuestionReason] = mapped_column(StrEnumType(QuestionReason, 32))
    state: Mapped[QuestionState] = mapped_column(
        StrEnumType(QuestionState, 16), default=QuestionState.OPEN, index=True
    )
    asked_by: Mapped[str | None] = mapped_column(String(255))
    """Login of the admin who asked. ``None``: AudioARR asked by itself. Never shown in the
    request app ("Ein Admin fragt")."""
    text: Mapped[str | None] = mapped_column(Text)
    """What the admin wrote or changed, shown as it is. ``None``: the interface words the
    question from ``reason`` and ``params`` in the language of whoever reads it."""
    params: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    """Facts for the wording and the answer, e.g. ``release_date``, ``runtime_minutes``,
    ``language``, ``days``. Never credentials."""
    offer_book_id: Mapped[int | None] = mapped_column(
        ForeignKey("books.id", ondelete="SET NULL"), index=True
    )
    """What "yes" switches the wish to: the same work in the other language, the book in the
    library, or the collection."""
    offer_edition_id: Mapped[int | None] = mapped_column(
        ForeignKey("editions.id", ondelete="SET NULL"), index=True
    )
    """What "yes" pins: the audio drama or another narration."""
    answer: Mapped[QuestionAnswer | None] = mapped_column(StrEnumType(QuestionAnswer, 8))
    answer_text: Mapped[str | None] = mapped_column(Text)
    """The person's own words ("Antworten" on a question in an admin's words)."""
    answered_by: Mapped[str | None] = mapped_column(String(255))
    asked_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    answered_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    """Time of the latest answer; changing the answer moves it."""
    reminder_sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    """The one reminder of a question nobody answered (``jobs/questions.py``)."""
    closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    """When it was withdrawn or became obsolete."""
    undo: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    """The fields of the wish before the answer and what the answer made of them, so it can be
    taken back or changed. ``None`` while nobody answered."""
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)

    wish: Mapped[Wish] = relationship(back_populates="questions")
    offer_book: Mapped[Book | None] = relationship()
    offer_edition: Mapped[Edition | None] = relationship()

    def __repr__(self) -> str:
        return f"<WishQuestion {self.id} wish={self.wish_id} {self.reason} {self.state}>"
