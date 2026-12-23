"""Users of the request portal: recorded at login, limits for their wishes (AP-153),
permissions granted or taken away per user (AP-180).

Admins have no limits. For portal users every limit comes from their row in ``users`` or, when
that is empty, from the settings section ``portal``. Limits count book wishes, so a series
wish counts once per volume it asks for, and e-book requests.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Literal, get_args

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.core.auth import AuthMethod, Principal
from audioarr.core.auth.roles import effective_roles
from audioarr.core.ebooks.requests import NOT_COUNTED_PER_WEEK as _EBOOKS_NOT_COUNTED
from audioarr.core.ebooks.requests import OPEN_STATUSES as _OPEN_EBOOKS
from audioarr.core.permissions import (
    BuiltinRole,
    Permission,
    clean_overrides,
    effective,
    has,
)
from audioarr.core.settings import AppSettings, PortalSettings
from audioarr.core.types import Language
from audioarr.core.wishes import OPEN_STATUSES
from audioarr.db.models import EbookRequest, User, Wish, WishStatus

WEEK = timedelta(days=7)

Theme = Literal["system", "light", "dark"]
"""The look a person chose (``users.theme``)."""
Palette = Literal["graphit", "espresso", "hermes", "nous", "midnight", "ember", "rose", "wald"]
"""The colour theme a person chose (``users.palette``), light and dark each; ``graphit`` is the
look the app always had."""
AppLocale = Literal["de", "en"]
"""The language of the app a person chose (``users.locale``)."""
PortalView = Literal["classic", "shelf"]
"""The look of the request app a person chose (``users.portal_view``); ``classic`` is the look
it always had."""
SeenHint = Literal["intro", "tour_admin", "tip_news", "tip_ask", "tip_mine"]
"""A part of the introduction a person saw: the two cards of the request app, the tour of the
admin area, and the three tips of the request app. Each is shown once per account."""
_NOT_COUNTED_PER_WEEK = (WishStatus.REJECTED, WishStatus.CANCELLED)


class LimitReachedError(Exception):
    """A new wish would exceed a limit. The message is shown to the user."""


@dataclass(frozen=True, slots=True)
class Limits:
    max_open_wishes: int | None
    """``None``: no limit."""
    max_wishes_per_week: int | None
    default_language: Language | None


@dataclass(frozen=True, slots=True)
class Usage:
    open_wishes: int
    wishes_this_week: int


@dataclass(frozen=True, slots=True)
class Quota:
    """How many more book wishes fit now, for the request app."""

    remaining: int | None
    """The least room any limit leaves, never below 0. ``None``: no limit is set."""
    limited_by: Literal["week", "open"] | None
    """The limit that leaves that room; ``open`` when both leave the same, since only a
    finished wish frees that one."""
    next_free_at: datetime | None
    """Only when the week leaves no room: when the next wish leaves the 7 days."""


NO_QUOTA = Quota(remaining=None, limited_by=None, next_free_at=None)


async def record_login(
    session: AsyncSession,
    *,
    login: str,
    role: str,
    email: str | None,
    now: datetime,
    role_id: str | None = None,
    display_name: str | None = None,
    picture_url: str | None = None,
) -> User:
    """Create or refresh the row of someone who just logged in. Flushes, does not commit.

    ``role_id``, ``display_name`` and ``picture_url`` come from Keycloak logins.
    """
    user = await find_user(session, login)
    if user is None:
        user = User(login=login)
        session.add(user)
    user.role = role
    user.role_id = role_id
    user.last_login_at = now
    if email:
        user.email = email
    if display_name:
        user.display_name = display_name
    if role_id is not None:
        user.picture_url = picture_url
    await session.flush()
    return user


async def find_user(session: AsyncSession, login: str) -> User | None:
    return await session.scalar(select(User).where(User.login == login))


def seen_hints_of(user: User | None) -> list[SeenHint]:
    """The parts of the introduction the person saw, in the order of ``SeenHint``."""
    seen = set(user.seen_hints or ()) if user else set()
    return [hint for hint in get_args(SeenHint) if hint in seen]


def add_seen_hints(user: User, hints: list[SeenHint]) -> None:
    """Remember more parts of the introduction as seen; nothing is ever forgotten."""
    known = set(user.seen_hints or ()) | set(hints)
    user.seen_hints = [hint for hint in get_args(SeenHint) if hint in known]


def limits_for(user: User | None, portal: PortalSettings) -> Limits:
    """The limits of a portal user: their own where set, else the defaults."""

    def pick(own: int | None, default: int | None) -> int | None:
        return own if own is not None else default

    return Limits(
        max_open_wishes=pick(user.max_open_wishes if user else None, portal.max_open_wishes),
        max_wishes_per_week=pick(
            user.max_wishes_per_week if user else None, portal.max_wishes_per_week
        ),
        default_language=user.default_language if user else None,
    )


# ------------------------------------------------------------------------ permissions


def overrides_of(user: User | None) -> dict[str, bool]:
    """Permissions granted or taken away for this user. ``skip_approval`` from before roles
    counts as ``auto_approve``."""
    if user is None:
        return {}
    overrides = clean_overrides(user.permission_overrides)
    if user.skip_approval:
        overrides.setdefault(Permission.AUTO_APPROVE.value, True)
    return overrides


def set_overrides(user: User, overrides: Mapping[str, object] | None) -> None:
    """Store the overrides; ``skip_approval`` follows ``auto_approve``."""
    cleaned = clean_overrides(overrides)
    user.permission_overrides = cleaned or None
    user.skip_approval = cleaned.get(Permission.AUTO_APPROVE.value) is True


def with_overrides(principal: Principal, user: User | None) -> Principal:
    """The principal with the overrides of its row. Only Keycloak logins have a role to
    change; admins keep every permission."""
    if principal.is_admin or principal.grants is None or user is None:
        return principal
    return replace(principal, grants=effective(principal.grants, overrides_of(user)))


async def load_overrides(
    session_factory: async_sessionmaker[AsyncSession], principal: Principal
) -> Principal:
    """``with_overrides`` for a Keycloak login, reading its row. Others come back as they are."""
    if principal.method is not AuthMethod.OIDC or principal.is_admin:
        return principal
    async with session_factory() as session:
        return with_overrides(principal, await find_user(session, principal.name))


def permissions_of(user: User, settings: AppSettings) -> frozenset[Permission]:
    """What this user may do, without a session: role at the last login under the current
    roles, with the overrides. For notifications to approvers and the like (UP-19)."""
    if user.role == "admin":
        return frozenset({Permission.ADMIN})
    roles = effective_roles(settings.roles, settings.oidc)
    role = roles.role(user.role_id) or roles.role(BuiltinRole.USER)
    granted = role.permissions if role is not None else ()
    permissions = effective(granted, overrides_of(user))
    # The role may have become the admin role since the last login; that needs a new login.
    return permissions - {Permission.ADMIN}


def user_can(user: User, permission: Permission, settings: AppSettings) -> bool:
    """``True`` if this user may do ``permission`` (admins may everything)."""
    return has(permissions_of(user, settings), permission)


def can_request(settings: AppSettings) -> Callable[[User], bool]:
    """Whether a person may request books, as one function: for what each person sees in
    Audiobookshelf (``core/library/request_tags.py``)."""
    return lambda user: user_can(user, Permission.REQUEST, settings)


async def usage_of(session: AsyncSession, login: str, *, now: datetime) -> Usage:
    """Book wishes and e-book requests of this login: open ones, and those of the last 7
    days."""
    books = select(func.count(Wish.id)).where(Wish.requested_by == login, Wish.book_id.is_not(None))
    ebooks = select(func.count(EbookRequest.id)).where(EbookRequest.requested_by == login)
    open_wishes = await session.scalar(books.where(Wish.status.in_(OPEN_STATUSES))) or 0
    open_wishes += await session.scalar(ebooks.where(EbookRequest.status.in_(_OPEN_EBOOKS))) or 0
    this_week = (
        await session.scalar(
            books.where(Wish.created_at >= now - WEEK, Wish.status.not_in(_NOT_COUNTED_PER_WEEK))
        )
        or 0
    )
    this_week += (
        await session.scalar(
            ebooks.where(
                EbookRequest.created_at >= now - WEEK,
                EbookRequest.status.not_in(_EBOOKS_NOT_COUNTED),
            )
        )
        or 0
    )
    return Usage(open_wishes=open_wishes, wishes_this_week=this_week)


async def quota_of(
    session: AsyncSession, login: str, limits: Limits, usage: Usage, *, now: datetime
) -> Quota:
    """The room the limits leave this login (``usage`` from ``usage_of``)."""
    rooms: list[tuple[int, Literal["week", "open"]]] = []
    if limits.max_open_wishes is not None:
        rooms.append((max(0, limits.max_open_wishes - usage.open_wishes), "open"))
    if limits.max_wishes_per_week is not None:
        rooms.append((max(0, limits.max_wishes_per_week - usage.wishes_this_week), "week"))
    if not rooms:
        return NO_QUOTA
    remaining, limited_by = min(rooms, key=lambda room: (room[0], room[1] != "open"))
    next_free_at = None
    if limited_by == "week" and remaining == 0 and limits.max_wishes_per_week is not None:
        # Room comes back when so many counted wishes left the 7 days that one more fits.
        counted = list(
            await session.scalars(
                select(Wish.created_at).where(
                    Wish.requested_by == login,
                    Wish.book_id.is_not(None),
                    Wish.created_at >= now - WEEK,
                    Wish.status.not_in(_NOT_COUNTED_PER_WEEK),
                )
            )
        )
        counted += await session.scalars(
            select(EbookRequest.created_at).where(
                EbookRequest.requested_by == login,
                EbookRequest.created_at >= now - WEEK,
                EbookRequest.status.not_in(_EBOOKS_NOT_COUNTED),
            )
        )
        counted.sort()
        leaving = usage.wishes_this_week - limits.max_wishes_per_week
        if 0 <= leaving < len(counted):
            next_free_at = counted[leaving] + WEEK
    return Quota(remaining=remaining, limited_by=limited_by, next_free_at=next_free_at)


async def check_limits(
    session: AsyncSession, login: str, limits: Limits, *, added: int, now: datetime
) -> None:
    """Raise if the ``added`` book wishes just flushed went beyond a limit.

    Runs after the new wishes are flushed, so the caller rolls back on the error. That way a
    series wish counts exactly the volumes it created.
    """
    usage = await usage_of(session, login, now=now)
    if limits.max_open_wishes is not None and usage.open_wishes > limits.max_open_wishes:
        raise LimitReachedError(
            _limit_message(
                f"Höchstens {limits.max_open_wishes} offene Anfragen",
                before=usage.open_wishes - added,
                added=added,
            )
        )
    if (
        limits.max_wishes_per_week is not None
        and usage.wishes_this_week > limits.max_wishes_per_week
    ):
        raise LimitReachedError(
            _limit_message(
                f"Höchstens {limits.max_wishes_per_week} Anfragen in 7 Tagen",
                before=usage.wishes_this_week - added,
                added=added,
            )
        )


def _limit_message(limit: str, *, before: int, added: int) -> str:
    """Addressed to the portal user, who sees it below the search hit: in the words of the
    request portal ("Anfragen")."""
    if added == 1:
        return f"{limit}, du hast schon {before}"
    return f"{limit}, du hast schon {before} und diese Serie bräuchte {added} weitere"
