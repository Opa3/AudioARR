"""Books a person may see in Audiobookshelf without a request of their own
(``core/library/unlocks.py``)."""

from __future__ import annotations

from sqlalchemy import ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from audioarr.db.base import Base, TimestampMixin


class BookUnlock(TimestampMixin, Base):
    """A book a person wants without a wish of their own: unlocked in the request app, in the
    library already when their series request, watchlist or list asked for it, asked for by
    someone else when they did, or listened to in Audiobookshelf, before AudioARR limited their
    account there or since.

    While each person sees only their own books (``audiobookshelf.only_own_books``), it counts
    like a request for the tag "Angefragt von …" (``core/library/request_tags.py``), and so for
    what the person sees in Audiobookshelf. AudioARR never removes one.
    """

    __tablename__ = "book_unlocks"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    book_id: Mapped[int] = mapped_column(ForeignKey("books.id", ondelete="CASCADE"), index=True)
    reason: Mapped[str] = mapped_column(String(16))
    """Why (``core.library.unlocks.UnlockReason``)."""

    __table_args__ = (UniqueConstraint("user_id", "book_id"),)

    def __repr__(self) -> str:
        return f"<BookUnlock user={self.user_id} book={self.book_id} {self.reason}>"
