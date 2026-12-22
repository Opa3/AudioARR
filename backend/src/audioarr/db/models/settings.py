"""Settings entered in the web UI."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import String, Text
from sqlalchemy.orm import Mapped, mapped_column

from audioarr.db.base import Base, utcnow
from audioarr.db.columns import UTCDateTime


class Setting(Base):
    """One field of one settings section. Read and written only by ``core.settings``."""

    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    """``<section>.<field>``, for example ``prowlarr.api_key``."""
    value: Mapped[str] = mapped_column(Text)
    """JSON for normal fields, ciphertext for secrets."""
    is_secret: Mapped[bool] = mapped_column(default=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)

    def __repr__(self) -> str:
        return f"<Setting {self.key}>"
