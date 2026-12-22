"""What the discover page remembers per user (UP-17, UP-27, ``docs/entdecken.md``)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from audioarr.core.types import Language
from audioarr.db.base import Base, TimestampMixin, utcnow
from audioarr.db.columns import StrEnumType, UTCDateTime


class FavoriteNarrator(TimestampMixin, Base):
    """A narrator someone follows: their new books get a row on the discover page (AP-176)."""

    __tablename__ = "favorite_narrators"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(255))
    """As the metadata provider writes it, e.g. "David Nathan"."""

    __table_args__ = (UniqueConstraint("user_id", "name"),)

    def __repr__(self) -> str:
        return f"<FavoriteNarrator {self.user_id} {self.name!r}>"


class AiRecommendation(TimestampMixin, Base):
    """The newest suggestions of the language model for one user in one language (UP-27).

    One row per user and language, replaced by every run. The editions are kept as the
    provider described them, so the row shows without asking Audible again.
    """

    __tablename__ = "ai_recommendations"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    language: Mapped[Language] = mapped_column(StrEnumType(Language, 8))
    status: Mapped[str] = mapped_column(String(16))
    """``ok`` or ``failed`` (the model could not help, see ``error``)."""
    items: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    """``[{"edition": EditionMetadata as JSON, "reason": "..."}]``, best first."""
    error: Mapped[str | None] = mapped_column(Text)
    model: Mapped[str] = mapped_column(String(128), default="")
    call_id: Mapped[int | None] = mapped_column()
    """Row in ``ai_calls``; no foreign key, the log is purged after 90 days."""
    made_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    """When the stored ``items`` were made. A failed run sets ``updated_at`` only."""
    seen_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    """When the person last opened the row in this language (at most hourly). Suggestions are
    made in the background only for someone who looked lately (``core/ai/recommendations``)."""

    __table_args__ = (UniqueConstraint("user_id", "language"),)

    def __repr__(self) -> str:
        return f"<AiRecommendation {self.user_id} {self.language} {self.status}>"


class DismissedRecommendation(TimestampMixin, Base):
    """A suggestion someone does not want ("Nicht interessiert"): hidden, and the model is
    told not to suggest it again (UP-27)."""

    __tablename__ = "dismissed_recommendations"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    asin: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(500))
    authors: Mapped[list[str]] = mapped_column(JSON, default=list)

    __table_args__ = (UniqueConstraint("user_id", "asin"),)

    def __repr__(self) -> str:
        return f"<DismissedRecommendation {self.user_id} {self.asin}>"
