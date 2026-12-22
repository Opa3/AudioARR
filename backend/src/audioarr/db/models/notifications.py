"""Notifications: what was sent to whom, and how far the history has been read (AP-120)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from audioarr.db.base import Base, TimestampMixin
from audioarr.db.columns import UTCDateTime


class NotificationDelivery(TimestampMixin, Base):
    """One message of one history event over one channel to one recipient.

    The row exists once per event, channel and recipient, so a retry never sends again what
    already arrived.
    """

    __tablename__ = "notification_deliveries"

    id: Mapped[int] = mapped_column(primary_key=True)
    history_id: Mapped[int] = mapped_column(index=True)
    """The history event (``history.id``). No foreign key: the log may outlive the event (a
    request taken back right away deletes its events, ``core/undo.py``); history IDs are
    never handed out twice. ``0`` for the weekly summary, which reports no single event: its
    row per channel and recipient is used again every week."""
    event_type: Mapped[str] = mapped_column(String(64))
    channel: Mapped[str] = mapped_column(String(16))
    """``email``, ``matrix``, ``ntfy`` or ``webhook``."""
    recipient: Mapped[str] = mapped_column(String(255))
    """``admins`` or the login of the person who wished something. Never an address."""
    title: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(16))
    """``sent`` or ``failed``."""
    error: Mapped[str | None] = mapped_column(Text)
    """Why the last attempt failed. Never contains credentials."""
    attempts: Mapped[int] = mapped_column(default=0)

    __table_args__ = (UniqueConstraint("history_id", "channel", "recipient"),)

    def __repr__(self) -> str:
        return f"<NotificationDelivery {self.id} {self.event_type} {self.channel} {self.status}>"


class NotificationCursor(Base):
    """How far notifications have looked: ``history`` by event ID, ``jobs`` by time.

    ``summary`` is the weekly summary for the admins: ``checked_at`` is when the next one is
    due, ``position`` the weekday and time it was worked out for.
    """

    __tablename__ = "notification_cursors"

    name: Mapped[str] = mapped_column(String(32), primary_key=True)
    position: Mapped[int] = mapped_column(default=0)
    """Last ``history.id`` that was looked at."""
    checked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    """Failed jobs finished up to this moment have been reported."""

    def __repr__(self) -> str:
        return f"<NotificationCursor {self.name} {self.position} {self.checked_at}>"
