"""Notifications per person (AP-192): what someone wants to hear about, their weekly summary,
their devices for Web Push, and the "notify me" switch on a request."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, ForeignKey, String, Text, UniqueConstraint, false
from sqlalchemy.orm import Mapped, mapped_column

from audioarr.db.base import Base, TimestampMixin
from audioarr.db.columns import UTCDateTime


class NotificationPreference(TimestampMixin, Base):
    """Someone's own choice. Without a row the defaults of ``core/notifications/personal.py``
    apply."""

    __tablename__ = "notification_preferences"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    events: Mapped[list[str]] = mapped_column(JSON, default=list)
    """Occasions switched on (``core.notifications.personal.PersonalEvent``)."""
    channel: Mapped[str] = mapped_column(String(8), default="both")
    """``push``, ``email`` or ``both``."""
    new_requests: Mapped[bool] = mapped_column(default=True)
    """For people who approve: a message for every request waiting for approval."""
    language: Mapped[str] = mapped_column(String(8), default="de")
    """Language of the messages (``de`` or ``en``)."""
    summary: Mapped[bool] = mapped_column(default=False, server_default=false())
    """The weekly summary (``core/notifications/summary.py``) is switched on."""
    summary_day: Mapped[str] = mapped_column(String(9), default="monday", server_default="monday")
    """Weekday of the summary (``core.settings.Weekday``)."""
    summary_time: Mapped[str] = mapped_column(String(5), default="08:00", server_default="08:00")
    """Time of day of the summary as ``HH:MM``, in the local time of the server."""
    summary_next_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    """When the next summary is due. ``None`` while it is switched off."""


class PushSubscription(TimestampMixin, Base):
    """One browser or installed app that receives Web Push for a person."""

    __tablename__ = "push_subscriptions"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    endpoint: Mapped[str] = mapped_column(Text)
    """Address at the browser's push service. Secret enough: whoever knows it (and the keys)
    can send to the device, so it is never shown in full."""
    p256dh: Mapped[str] = mapped_column(String(128))
    auth: Mapped[str] = mapped_column(String(64))
    device: Mapped[str | None] = mapped_column(String(255))
    """Name for the list in the profile, from the browser (e.g. "Firefox auf Android")."""
    last_success_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_error: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (UniqueConstraint("endpoint"),)

    def __repr__(self) -> str:
        return f"<PushSubscription {self.id} user={self.user_id}>"


class WishFollower(TimestampMixin, Base):
    """The "notify me" switch of one person on one request (the top wish of a series).

    ``notify`` false mutes the person who requested it; true lets anyone else follow it.
    """

    __tablename__ = "wish_followers"

    id: Mapped[int] = mapped_column(primary_key=True)
    wish_id: Mapped[int] = mapped_column(ForeignKey("wishes.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    notify: Mapped[bool] = mapped_column(default=True)

    __table_args__ = (UniqueConstraint("wish_id", "user_id"),)
