"""The services AudioARR asks, as the last look found them (``core/system/outages.py``)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import String, Text, false
from sqlalchemy.orm import Mapped, mapped_column

from audioarr.db.base import Base
from audioarr.db.columns import UTCDateTime


class ServiceState(Base):
    """One service that is set up. The row goes when the service is no longer set up."""

    __tablename__ = "service_states"

    name: Mapped[str] = mapped_column(String(32), primary_key=True)
    """``prowlarr``, ``qbittorrent``, ... (``core/service_names.py``)."""
    failing_since: Mapped[datetime | None] = mapped_column(UTCDateTime)
    """When a check first got no answer. ``None``: the last check was fine."""
    reported_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    """When the outage went into the history (``service.down``). ``None``: no outage, or not
    confirmed by a second check yet."""
    refused: Mapped[bool] = mapped_column(default=False, server_default=false())
    """The service answers but turns AudioARR away (wrong password or API key)."""
    error: Mapped[str | None] = mapped_column(Text)
    """Why the last check failed, a German sentence. Never contains credentials."""
    checked_at: Mapped[datetime] = mapped_column(UTCDateTime)
    last_ok_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    def __repr__(self) -> str:
        return f"<ServiceState {self.name} failing_since={self.failing_since}>"
