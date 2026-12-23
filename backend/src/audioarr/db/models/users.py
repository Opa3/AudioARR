"""People who use AudioARR, with their limits in the request portal (AP-153)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from audioarr.core.types import FallbackLanguage, Language
from audioarr.db.base import Base, TimestampMixin
from audioarr.db.columns import StrEnumType, UTCDateTime
from audioarr.db.models.enums import HermesAccess


class User(TimestampMixin, Base):
    """Someone who logged in. Recorded at every login; the login decides the role.

    Limits left empty (``None``) follow the settings section ``portal``. Admins have no limits.
    """

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    login: Mapped[str] = mapped_column(String(255))
    """Login name, the same as ``wishes.requested_by``."""
    email: Mapped[str | None] = mapped_column(String(320))
    """From Keycloak, for notifications later (AP-152)."""
    role: Mapped[str] = mapped_column(String(16), default="user")
    """Role at the last login (``admin`` or ``user``). For display only: the role that counts
    is worked out again on every request."""
    role_id: Mapped[str | None] = mapped_column(String(32))
    """Role of AudioARR at the last Keycloak login (settings section ``roles``, AP-180).
    ``None`` for other logins (admins) and rows from before."""
    permission_overrides: Mapped[dict[str, bool] | None] = mapped_column(JSON)
    """Single permissions granted (``true``) or taken away (``false``) for this user, on top
    of the role. Never ``admin``."""
    display_name: Mapped[str | None] = mapped_column(String(255))
    """``name`` from Keycloak at the last login."""
    picture_url: Mapped[str | None] = mapped_column(String(1000))
    """``picture`` from Keycloak at the last login, only ``https://``."""
    abs_user_id: Mapped[str | None] = mapped_column(String(64))
    """Linked account in Audiobookshelf (AP-173)."""
    abs_username: Mapped[str | None] = mapped_column(String(255))
    """User name of that account, kept for display."""
    abs_link_manual: Mapped[bool] = mapped_column(default=False)
    """The link (or no link) was set by hand and stays; otherwise it follows the accounts."""
    abs_limited_tag: Mapped[str | None] = mapped_column(String(255))
    """The tag AudioARR limits the person's account to, their "Angefragt von …"
    (``core/library/abs_access.py``). ``None``: AudioARR does not limit it."""
    abs_limited_account: Mapped[str | None] = mapped_column(String(64))
    """The account in Audiobookshelf AudioARR limited, set with ``abs_limited_tag``: once the
    link goes or moves to another account, AudioARR frees that one. A link that went with a
    deactivation leaves the account as it is until it is active again (and linked again)."""
    last_login_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    max_open_wishes: Mapped[int | None] = mapped_column()
    """Open book wishes at most, counting every volume of a series wish."""
    max_wishes_per_week: Mapped[int | None] = mapped_column()
    """Book wishes in the last 7 days at most (rejected and withdrawn ones do not count)."""
    default_language: Mapped[Language | None] = mapped_column(StrEnumType(Language, 8))
    """The own preferred language: preselected in the search, and the language whose wishes
    may fall back. ``None``: the general default."""
    fallback_language: Mapped[FallbackLanguage | None] = mapped_column(
        StrEnumType(FallbackLanguage, 8)
    )
    """The own fallback language for wishes (``core/language_fallback.py``). ``none``: none at
    all, ``None``: the general default."""
    theme: Mapped[str | None] = mapped_column(String(8))
    """The look the person chose (``system``, ``light`` or ``dark``), kept at the account so
    it follows them to every browser. ``None``: never chose, the browser's own applies."""
    palette: Mapped[str | None] = mapped_column(String(16))
    """The colour theme the person chose (``core/users.py``, ``Palette``), as ``theme``.
    ``None``: never chose, the default look (Graphit) applies."""
    locale: Mapped[str | None] = mapped_column(String(8))
    """The language of the app the person chose (``de`` or ``en``), as ``theme``."""
    portal_view: Mapped[str | None] = mapped_column(String(8))
    """The look of the request app the person chose (``classic`` or ``shelf``), as ``theme``.
    ``None``: never chose, the classic one applies."""
    seen_hints: Mapped[list[str] | None] = mapped_column(JSON)
    """Which parts of the introduction the person has seen (``core/users.py``, ``SeenHint``),
    so that they come once per account and not once per browser. ``None``: none."""
    skip_approval: Mapped[bool] = mapped_column(default=False)
    """Wishes of this user start at once, without an admin. Same as the override
    ``auto_approve: true`` and kept in step with it (AP-180)."""
    chat_name: Mapped[str | None] = mapped_column(String(255))
    """The person's user id in the chat where the agent (Hermes) reads, for Matrix
    ``@alex:example.org``, in lower case. ``None``: the agent does not know them."""
    hermes_access: Mapped[HermesAccess] = mapped_column(
        StrEnumType(HermesAccess, 8), default=HermesAccess.NONE
    )
    """What the agent does for the person while it tells people apart (``hermes.people``)."""
    mine_seen_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    """When the person last looked at their requests in the portal: requests that arrived
    after it count in the badge (``GET /wishes/mine``). ``None``: never, everything counts."""
    recap_seen_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    """Where the recap "Seit deinem letzten Besuch" starts. ``None``: never seen."""

    __table_args__ = (UniqueConstraint("login"), UniqueConstraint("chat_name"))

    def __repr__(self) -> str:
        return f"<User {self.id} {self.login!r}>"
