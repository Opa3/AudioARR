"""Users and their limits (AP-153) and permissions (AP-180).

Whoever holds ``manage_users`` (admins too) lists users, sets their limits and grants or takes
away single permissions; ``manage_requests`` may list them (to see who wished what). Everyone can
ask for their own role, permissions, limits and usage, and set their own languages: the
preferred one and the one their wishes fall back to (``core/language_fallback.py``).

``manage_users`` also links people with their accounts in Audiobookshelf (AP-173): AudioARR
reads the accounts with its admin token (``core.abs_accounts`` has the rules), every hour and on
``POST /users/abs-link``; ``PUT /users/{id}/abs-link`` sets a link by hand. They also enter who is
who in the chat of the agent and what it does for them (``core/hermes/caller.py``).
"""

from contextlib import suppress
from datetime import datetime
from typing import Annotated, Literal, get_args

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from audioarr.api.deps import AccountLinksDep, CurrentUserDep, SessionDep, SettingsStoreDep
from audioarr.api.roles import allow, for_users
from audioarr.core.abs_accounts import clear_manual, set_link
from audioarr.core.auth import Principal
from audioarr.core.auth.roles import effective_roles
from audioarr.core.hermes.caller import clean_chat_name
from audioarr.core.language_fallback import languages_of, set_own_languages
from audioarr.core.permissions import Permission
from audioarr.core.settings import AppSettings
from audioarr.core.types import FallbackLanguage, Language
from audioarr.core.users import (
    AppLocale,
    Limits,
    Palette,
    PortalView,
    Quota,
    SeenHint,
    Theme,
    Usage,
    add_seen_hints,
    find_user,
    limits_for,
    overrides_of,
    permissions_of,
    quota_of,
    seen_hints_of,
    set_overrides,
    usage_of,
)
from audioarr.db.base import utcnow
from audioarr.db.models import HermesAccess, User
from audioarr.integrations.library.base import AbsUser
from audioarr.jobs.accounts import AccountsNotConfiguredError, AccountsNotReadableError

router = APIRouter()

LimitValue = Annotated[int | None, Field(ge=1, le=10_000)]
_HERMES_FIELDS = frozenset({"chat_name", "hermes_access"})
_NO_LIMITS = Limits(None, None, default_language=None)


class LimitsOut(BaseModel):
    max_open_wishes: int | None
    """``None``: no limit."""
    max_wishes_per_week: int | None

    @classmethod
    def of(cls, limits: Limits) -> "LimitsOut":
        return cls(
            max_open_wishes=limits.max_open_wishes,
            max_wishes_per_week=limits.max_wishes_per_week,
        )


class UsageOut(BaseModel):
    open_wishes: int
    """Open book wishes, every volume of a series wish counts."""
    wishes_this_week: int
    """Book wishes of the last 7 days, without rejected and withdrawn ones."""

    @classmethod
    def of(cls, usage: Usage) -> "UsageOut":
        return cls(open_wishes=usage.open_wishes, wishes_this_week=usage.wishes_this_week)


def _sorted(permissions: frozenset[Permission]) -> list[Permission]:
    return sorted(permissions, key=list(Permission).index)


class UserOut(BaseModel):
    id: int
    login: str
    email: str | None
    display_name: str | None
    """``name`` from Keycloak."""
    picture_url: str | None
    role: str
    """``admin`` or ``user`` at the last login."""
    role_id: str | None
    """Role of AudioARR at the last Keycloak login, ``None`` for other logins."""
    role_name: str | None
    """Name of that role under the current roles, ``None`` if it no longer exists."""
    last_login_at: datetime | None
    created_at: datetime
    max_open_wishes: int | None
    """Own value, ``None``: the default from the settings applies."""
    max_wishes_per_week: int | None
    default_language: Language | None
    fallback_language: FallbackLanguage | None
    """Own fallback language for wishes. ``none``: none at all, ``None``: the general one."""
    skip_approval: bool
    """Same as ``permission_overrides.auto_approve`` being ``true``."""
    permission_overrides: dict[Permission, bool]
    """Granted (``true``) or taken away (``false``) on top of the role."""
    permissions: list[Permission]
    """What applies now: role at the last login under the current roles, with the overrides."""
    limits: LimitsOut
    """What applies now (own value or default). Admins have no limits."""
    usage: UsageOut
    abs_user_id: str | None
    """Linked account in Audiobookshelf (AP-173), ``None``: none."""
    abs_username: str | None
    abs_link_manual: bool
    """The link (or no link) was set by hand and stays as it is."""
    chat_name: str | None
    """The person's user id in the chat of the agent (Hermes), ``None``: not known there."""
    hermes_access: HermesAccess
    """What the agent does for the person while it tells people apart (``hermes.people``)."""


class UserUpdate(BaseModel):
    """Only the fields that are sent change. ``null`` falls back to the default."""

    max_open_wishes: LimitValue = None
    max_wishes_per_week: LimitValue = None
    default_language: Language | None = None
    fallback_language: FallbackLanguage | None = None
    skip_approval: bool | None = None
    """Older form of ``permission_overrides.auto_approve``."""
    permission_overrides: dict[Permission, bool] | None = None
    """Replaces every override. ``admin`` cannot be granted. ``null`` or ``{}``: none."""
    chat_name: str | None = Field(default=None, max_length=255)
    """``null`` or empty: the agent does not know the person. 409 when it is someone else's."""
    hermes_access: HermesAccess | None = None
    """``null``: none. ``admin`` lets the person decide everything through the agent, so only
    admins give or take it, and only they change the chat name of someone who has it."""

    @field_validator("permission_overrides")
    @classmethod
    def _no_admin(cls, value: dict[Permission, bool] | None) -> dict[Permission, bool] | None:
        if value and Permission.ADMIN in value:
            raise ValueError("admin comes with the role only, it cannot be set per user")
        return value


class QuotaOut(BaseModel):
    """How many more books the person can ask for now. Each volume of a series counts."""

    remaining: int | None
    """The least room any limit leaves, never below 0. ``None``: no limit."""
    limited_by: Literal["week", "open"] | None
    """``week``: the requests of the last 7 days, ``open``: the open requests. Both leave the
    same room: ``open``."""
    next_free_at: datetime | None
    """Only when the week leaves no room: when the next request leaves the 7 days."""

    @classmethod
    def of(cls, quota: Quota) -> "QuotaOut":
        return cls(
            remaining=quota.remaining,
            limited_by=quota.limited_by,
            next_free_at=quota.next_free_at,
        )


class MeOut(BaseModel):
    login: str
    role: str
    role_id: str | None
    """Role of AudioARR (``/api/v1/roles``), ``None`` for admins outside Keycloak."""
    role_name: str | None
    permissions: list[Permission]
    display_name: str | None
    picture_url: str | None
    email: str | None
    default_language: Language
    """Preselected in the search: the own language, else the general default."""
    own_language: Language | None
    """The own language, ``None``: the general default applies."""
    fallback_language: Language | None
    """What own wishes for a book in ``default_language`` fall back to: the own choice, else
    the general one. ``None``: they stay with their book."""
    own_fallback_language: FallbackLanguage | None
    """The own choice (``none``: no fallback), ``None``: the general setting applies."""
    requires_approval: bool
    """New wishes of this user wait for an admin."""
    limits: LimitsOut
    usage: UsageOut
    quota: QuotaOut
    abs_username: str | None
    """Linked account in Audiobookshelf (AP-173)."""
    theme: Theme | None
    """The look the person chose, kept at the account; ``None``: never chose."""
    palette: Palette | None
    """The colour theme the person chose; ``None``: never chose (the default look)."""
    locale: AppLocale | None
    """The language of the app the person chose; ``None``: never chose."""
    portal_view: PortalView | None
    """The look of the request app the person chose; ``None``: never chose (``classic``)."""
    seen: list[SeenHint]
    """The parts of the introduction the person saw: they do not come again."""


class MeUpdate(BaseModel):
    """Only the fields that are sent change. ``null`` falls back to the general setting."""

    default_language: Language | None = None
    fallback_language: FallbackLanguage | None = None
    """``none``: own wishes never fall back, whatever the general setting says."""
    theme: Theme | None = None
    """The look; ``null`` forgets the choice."""
    palette: Palette | None = None
    """The colour theme; ``null`` forgets the choice."""
    locale: AppLocale | None = None
    """The language of the app; ``null`` forgets the choice."""
    portal_view: PortalView | None = None
    """The look of the request app; ``null`` forgets the choice."""
    seen: list[SeenHint] | None = None
    """Parts of the introduction seen, added to those known (nothing is taken away)."""


class AbsAccountOut(BaseModel):
    """An account in Audiobookshelf, never its token."""

    id: str
    username: str
    email: str | None
    type: str
    """``root``, ``admin``, ``user`` or ``guest``."""
    is_active: bool
    has_openid_link: bool
    """Audiobookshelf knows the account from a Keycloak login."""
    linked_login: str | None
    """Who in AudioARR it is linked with."""


class AbsLinkRun(BaseModel):
    linked: list[str]
    """Logins that got an account now."""
    unlinked: list[str]
    """Logins whose account is gone."""
    accounts: int


class AbsLinkUpdate(BaseModel):
    """Link by hand: an account (``abs_user_id``) or none at all (``null``). With
    ``automatic: true`` the rules decide again, and ``abs_user_id`` is ignored."""

    abs_user_id: str | None = Field(default=None, min_length=1, max_length=64)
    automatic: bool = False


def _role_name(settings: AppSettings, role_id: str | None) -> str | None:
    role = effective_roles(settings.roles, settings.oidc).role(role_id)
    return role.name if role else None


async def _out(session: SessionDep, user: User, settings: AppSettings, now: datetime) -> UserOut:
    limits = limits_for(user, settings.portal) if user.role != "admin" else _NO_LIMITS
    return UserOut(
        id=user.id,
        login=user.login,
        email=user.email,
        display_name=user.display_name,
        picture_url=user.picture_url,
        role=user.role,
        role_id=user.role_id,
        role_name=_role_name(settings, user.role_id),
        last_login_at=user.last_login_at,
        created_at=user.created_at,
        max_open_wishes=user.max_open_wishes,
        max_wishes_per_week=user.max_wishes_per_week,
        default_language=user.default_language,
        fallback_language=user.fallback_language,
        skip_approval=user.skip_approval,
        permission_overrides={
            Permission(name): allowed for name, allowed in overrides_of(user).items()
        },
        permissions=_sorted(permissions_of(user, settings)),
        limits=LimitsOut.of(limits),
        usage=UsageOut.of(await usage_of(session, user.login, now=now)),
        abs_user_id=user.abs_user_id,
        abs_username=user.abs_username,
        abs_link_manual=user.abs_link_manual,
        chat_name=user.chat_name,
        hermes_access=user.hermes_access,
    )


@router.get("")
@allow(Permission.MANAGE_USERS, Permission.MANAGE_REQUESTS)
async def list_users(session: SessionDep, store: SettingsStoreDep) -> list[UserOut]:
    """Everyone who logged in at least once, most recent login first."""
    now = utcnow()
    users = await session.scalars(
        select(User).order_by(User.last_login_at.desc().nulls_last(), User.login)
    )
    return [await _out(session, user, store.current, now) for user in users]


async def _me(session: SessionDep, store: SettingsStoreDep, user: Principal) -> MeOut:
    settings = store.current
    row = await find_user(session, user.name)
    limits = _NO_LIMITS if user.is_admin else limits_for(row, settings.portal)
    own = row.default_language if row else None
    languages = languages_of(settings.general, row)
    now = utcnow()
    usage = await usage_of(session, user.name, now=now)
    return MeOut(
        login=user.name,
        role=user.role.value,
        role_id=user.role_id,
        role_name=_role_name(settings, user.role_id),
        permissions=_sorted(user.permissions),
        display_name=row.display_name if row else None,
        picture_url=row.picture_url if row else None,
        email=row.email if row else None,
        default_language=languages.preferred,
        own_language=own,
        fallback_language=languages.fallback,
        own_fallback_language=row.fallback_language if row else None,
        requires_approval=(
            not user.is_admin
            and settings.portal.require_approval
            and not user.can(Permission.AUTO_APPROVE)
        ),
        limits=LimitsOut.of(limits),
        usage=UsageOut.of(usage),
        quota=QuotaOut.of(await quota_of(session, user.name, limits, usage, now=now)),
        abs_username=row.abs_username if row else None,
        theme=_known(row.theme if row else None, get_args(Theme)),
        palette=_known(row.palette if row else None, get_args(Palette)),
        locale=_known(row.locale if row else None, get_args(AppLocale)),
        portal_view=_known(row.portal_view if row else None, get_args(PortalView)),
        seen=seen_hints_of(row),
    )


def _known[T: str](value: str | None, allowed: tuple[T, ...]) -> T | None:
    """``value`` if it is one of ``allowed`` (a row from a newer version may hold another)."""
    return next((item for item in allowed if item == value), None)


@router.get("/me")
@for_users
async def me(session: SessionDep, store: SettingsStoreDep, user: CurrentUserDep) -> MeOut:
    """Own role, permissions, limits and usage, for the profile page."""
    return await _me(session, store, user)


@router.patch("/me")
@for_users
async def update_me(
    body: MeUpdate, session: SessionDep, store: SettingsStoreDep, user: CurrentUserDep
) -> MeOut:
    """Own settings: the preferred language and the fallback language, the look, the colour
    theme and the language of the app, the look of the request app, and the parts of the
    introduction seen. Needs a row (any login records one).

    A new preferred language that was the own fallback language swaps the two, unless the
    fallback language is sent as well.
    """
    row = await find_user(session, user.name)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Erst einmal anmelden")
    fields = body.model_fields_set
    set_own_languages(
        row,
        store.current.general,
        preferred=body.default_language,
        change_preferred="default_language" in fields,
        fallback=body.fallback_language,
        change_fallback="fallback_language" in fields,
    )
    if "theme" in fields:
        row.theme = body.theme
    if "palette" in fields:
        row.palette = body.palette
    if "locale" in fields:
        row.locale = body.locale
    if "portal_view" in fields:
        row.portal_view = body.portal_view
    if body.seen:
        add_seen_hints(row, body.seen)
    await session.commit()
    return await _me(session, store, user)


async def _read_accounts(links: AccountLinksDep) -> list[AbsUser]:
    try:
        return await links.accounts()
    except AccountsNotConfiguredError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except AccountsNotReadableError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc


@router.get("/abs-accounts")
@allow(Permission.MANAGE_USERS)
async def list_abs_accounts(session: SessionDep, links: AccountLinksDep) -> list[AbsAccountOut]:
    """The accounts of Audiobookshelf, to pick one by hand. 409: not set up, 502: no answer."""
    accounts = await _read_accounts(links)
    linked = {
        user.abs_user_id: user.login
        for user in await session.scalars(select(User).where(User.abs_user_id.is_not(None)))
    }
    return [
        AbsAccountOut(**account.model_dump(), linked_login=linked.get(account.id))
        for account in sorted(accounts, key=lambda item: item.username.casefold())
    ]


@router.post("/abs-link")
@allow(Permission.MANAGE_USERS)
async def link_abs_accounts(links: AccountLinksDep) -> AbsLinkRun:
    """Link now instead of at the next hourly run. Links set by hand stay."""
    try:
        result = await links.link_now()
    except AccountsNotConfiguredError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except AccountsNotReadableError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    return AbsLinkRun(linked=result.linked, unlinked=result.unlinked, accounts=result.accounts)


@router.put("/{user_id}/abs-link")
@allow(Permission.MANAGE_USERS)
async def set_abs_link(
    user_id: int,
    body: AbsLinkUpdate,
    session: SessionDep,
    store: SettingsStoreDep,
    links: AccountLinksDep,
    actor: CurrentUserDep,
) -> UserOut:
    """Link with an account by hand, with none at all, or back to the rules (``automatic``)."""
    user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Nutzer {user_id} gibt es nicht")
    if body.automatic:
        await clear_manual(session, user, by=actor.name)
        await session.commit()
        with suppress(AccountsNotReadableError):  # Else the next hourly run links.
            await links.link_now()
        await session.refresh(user)
        return await _out(session, user, store.current, utcnow())
    account = None
    if body.abs_user_id is not None:
        accounts = await _read_accounts(links)
        account = next((item for item in accounts if item.id == body.abs_user_id), None)
        if account is None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "Dieses Konto gibt es in Audiobookshelf nicht",
            )
        holder = await session.scalar(
            select(User).where(User.abs_user_id == account.id, User.id != user.id)
        )
        if holder is not None:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"Das Konto „{account.username}“ ist schon mit {holder.login} verknüpft",
            )
    await set_link(session, user, account, by=actor.name)
    await session.commit()
    await session.refresh(user)
    return await _out(session, user, store.current, utcnow())


async def _set_hermes(session: SessionDep, user: User, body: UserUpdate, *, by_admin: bool) -> None:
    """The person in the chat of the agent and what it does for them."""
    name, access = user.chat_name, user.hermes_access
    if "chat_name" in body.model_fields_set:
        name = clean_chat_name(body.chat_name)
    if "hermes_access" in body.model_fields_set:
        access = body.hermes_access or HermesAccess.NONE
    if (name, access) == (user.chat_name, user.hermes_access):
        return
    if not by_admin and HermesAccess.ADMIN in (access, user.hermes_access):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Wer über den Agenten alles darf, legen nur Admins fest",
        )
    if name is not None and name != user.chat_name:
        holder = await session.scalar(
            select(User).where(User.chat_name == name, User.id != user.id)
        )
        if holder is not None:
            raise HTTPException(
                status.HTTP_409_CONFLICT, f"Der Name im Chat gehört schon zu {holder.login}"
            )
    user.chat_name, user.hermes_access = name, access


@router.patch("/{user_id}")
@allow(Permission.MANAGE_USERS)
async def update_user(
    user_id: int,
    body: UserUpdate,
    session: SessionDep,
    store: SettingsStoreDep,
    actor: CurrentUserDep,
) -> UserOut:
    user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Nutzer {user_id} gibt es nicht")
    fields = body.model_fields_set
    if fields & _HERMES_FIELDS:
        await _set_hermes(session, user, body, by_admin=actor.is_admin)
    for name in fields - {"skip_approval", "permission_overrides"} - _HERMES_FIELDS:
        setattr(user, name, getattr(body, name))
    if "permission_overrides" in fields:
        given = body.permission_overrides or {}
        set_overrides(user, {permission.value: allowed for permission, allowed in given.items()})
    if "skip_approval" in fields and body.skip_approval is not None:
        overrides: dict[str, object] = dict(overrides_of(user))
        if body.skip_approval:
            overrides[Permission.AUTO_APPROVE.value] = True
        else:
            overrides.pop(Permission.AUTO_APPROVE.value, None)
        set_overrides(user, overrides)
    await session.commit()
    await session.refresh(user)
    return await _out(session, user, store.current, utcnow())
