"""Lists from Goodreads, Hardcover and Audible (UP-20, ``docs/listen.md``).

Admins see and change every list and connect lists for anyone who logged in once. Whoever holds
``request_advanced`` (like "follow a series") connects own lists: they see and change only
those, and the books are requested in their name with their limits and approval (AP-205).
Credentials (feed key, own Hardcover token, Audible device) go in, never out.
"""

import logging
from datetime import date, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.api.deps import (
    AdaptersDep,
    CipherDep,
    CurrentUserDep,
    MetadataDep,
    SessionDep,
    SettingsStoreDep,
)
from audioarr.api.roles import allow
from audioarr.core.auth import AuthMethod, Principal
from audioarr.core.lists.sources import (
    FETCHED,
    ListSourceError,
    audible_device,
    audible_marketplace,
    hardcover_client,
    read_secret,
    write_secret,
)
from audioarr.core.lists.sync import merge_entries, process_items
from audioarr.core.permissions import Permission
from audioarr.core.types import Language
from audioarr.core.users import find_user
from audioarr.db.base import utcnow
from audioarr.db.models import (
    ImportList,
    ImportListItem,
    Job,
    JobStatus,
    ListAction,
    ListItemState,
    ListSourceKind,
    QualityProfile,
    User,
    Wish,
)
from audioarr.integrations.base import IntegrationError
from audioarr.integrations.lists.audible import AudibleLogin, AudibleLoginError
from audioarr.integrations.lists.audible import authorization_code as audible_code
from audioarr.integrations.lists.audible import deregister as deregister_device
from audioarr.integrations.lists.audible import register as register_device
from audioarr.integrations.lists.audible import start_login as start_audible_login
from audioarr.integrations.lists.goodreads import (
    MAX_EXPORT_BYTES,
    GoodreadsExportError,
    GoodreadsLinkError,
    GoodreadsShelf,
    parse_export,
    parse_link,
)
from audioarr.integrations.lists.hardcover import HardcoverListSource, HardcoverStatus
from audioarr.jobs.lists import LISTS_SYNC, ListRunner

logger = logging.getLogger(__name__)
router = APIRouter()

MAX_LISTS_PER_PERSON = 10
AUDIBLE_LOGIN_VALID = timedelta(minutes=30)
"""How long a started Amazon login can be finished."""
SHELF_PATTERN = r"^[^\s/?&#]{1,100}$"


def get_lists(request: Request) -> ListRunner:
    runner: ListRunner = request.app.state.lists
    return runner


# --- Schemas -------------------------------------------------------------------------------


class GoodreadsIn(BaseModel):
    link: str = Field(min_length=1, max_length=1000)
    """Profile, shelf page or RSS link (with ``key=`` for a private profile), or the user id."""
    shelf: Annotated[str, Field(pattern=SHELF_PATTERN)] | None = None
    """Wins over the shelf in the link. Default ``to-read``."""


class GoodreadsOut(BaseModel):
    user_id: str
    shelf: str
    has_key: bool
    url: str


class HardcoverIn(BaseModel):
    status: Literal[1, 2] = 1
    """1 "Want to Read", 2 "Currently Reading". Ignored with ``list_id``."""
    list_id: int | None = Field(default=None, ge=1)
    """An own list of the token's user (see ``POST /lists/hardcover/lists``)."""
    list_name: str | None = Field(default=None, max_length=200)
    token: SecretStr | None = None
    """Own token, for someone else's Hardcover account. Empty: the one from the settings.
    On a change, leave it out to keep it, send ``""`` to remove it."""


class HardcoverOut(BaseModel):
    status: int
    list_id: int | None
    list_name: str | None
    has_token: bool


class AudibleIn(BaseModel):
    marketplace: Literal["de", "us", "uk"] = "de"
    """Audible shop whose wishlist it is: audible.de, audible.com or audible.co.uk."""


class AudibleOut(BaseModel):
    marketplace: str
    connected: bool
    """A device is registered; before that the list waits for the login at Amazon."""
    customer_name: str | None
    device_name: str | None
    connected_at: datetime | None


class AudibleLoginOut(BaseModel):
    url: str
    """Open in the browser, sign in at Amazon, then paste the address it ends on."""


class AudibleConnectBody(BaseModel):
    url: str = Field(min_length=1, max_length=8000)
    """The address the browser shows after the login, with ``openid.oa2.authorization_code``."""


class ExportOut(BaseModel):
    shelf: str
    file_name: str | None
    imported_at: datetime | None
    entries: int


class ListBase(BaseModel):
    action: ListAction = ListAction.REQUEST
    language: Language | None = None
    quality_profile_id: int | None = None
    enabled: bool = True
    interval_hours: int = Field(default=6, ge=1, le=168)


class ListCreate(ListBase):
    name: str = Field(min_length=1, max_length=100)
    source: ListSourceKind
    owner: str | None = Field(default=None, max_length=255)
    """Login of the person whose list it is. Default: whoever creates it. Only admins may
    name someone else, who must have logged in once."""
    only_new: bool = False
    """Entries on the list at the first sync are only remembered, not requested."""
    goodreads: GoodreadsIn | None = None
    hardcover: HardcoverIn | None = None
    audible: AudibleIn | None = None
    export_shelf: Annotated[str, Field(pattern=SHELF_PATTERN)] = "to-read"
    """Shelf taken from an uploaded Goodreads export."""


class ListUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    action: ListAction | None = None
    language: Language | None = None
    clear_language: bool = False
    quality_profile_id: int | None = None
    clear_quality_profile: bool = False
    enabled: bool | None = None
    interval_hours: int | None = Field(default=None, ge=1, le=168)
    goodreads: GoodreadsIn | None = None
    hardcover: HardcoverIn | None = None
    export_shelf: Annotated[str, Field(pattern=SHELF_PATTERN)] | None = None


class ListOut(BaseModel):
    id: int
    name: str
    source: ListSourceKind
    owner: str
    owner_name: str | None
    action: ListAction
    language: Language | None
    effective_language: Language
    quality_profile_id: int | None
    enabled: bool
    interval_hours: int
    only_new: bool
    synced_at: datetime | None
    sync_error: str | None
    next_sync_at: datetime | None
    """``None`` for lists that are not read by themselves (off, or the export)."""
    syncing: bool
    """A sync is queued or running."""
    counts: dict[str, int]
    """Entries by state, without the ones that left the list."""
    removed: int
    """Entries no longer on the list."""
    goodreads: GoodreadsOut | None = None
    hardcover: HardcoverOut | None = None
    export: ExportOut | None = None
    audible: AudibleOut | None = None
    created_at: datetime


class Candidate(BaseModel):
    asin: str
    title: str
    subtitle: str | None = None
    authors: list[str] = []
    narrators: list[str] = []
    language: str | None = None
    abridged: bool | None = None
    runtime_minutes: int | None = None
    release_date: date | None = None
    cover_url: str | None = None
    series: list[dict[str, Any]] = []


class ItemOut(BaseModel):
    id: int
    external_id: str
    title: str
    authors: list[str]
    isbn: str | None
    url: str | None
    cover_url: str | None
    added_at: datetime | None
    state: ListItemState
    detail: str | None
    edition_asin: str | None
    matched_by: str | None
    book_id: int | None
    wish_id: int | None
    wish_status: str | None
    candidates: list[Candidate]
    removed: bool
    handled_at: datetime | None


class ItemPage(BaseModel):
    items: list[ItemOut]
    total: int


class MatchBody(BaseModel):
    asin: str = Field(min_length=10, max_length=10)


class TestOut(BaseModel):
    ok: bool
    message: str
    entries: int = 0
    sample: list[str] = []
    """The first titles, to see it is the right list."""


class HardcoverListsBody(BaseModel):
    token: SecretStr | None = None
    list_id: int | None = None
    """With an existing list: its own token."""


class HardcoverListOut(BaseModel):
    id: int
    name: str
    books_count: int


class ImportOut(BaseModel):
    entries: int
    added: int
    removed: int


# --- Access --------------------------------------------------------------------------------


async def _person(session: AsyncSession, principal: Principal) -> User | None:
    if principal.method is AuthMethod.API_KEY:
        return None
    return await find_user(session, principal.name)


def _sees_all(principal: Principal) -> bool:
    return principal.is_admin


async def _load(session: AsyncSession, principal: Principal, list_id: int) -> ImportList:
    found = await session.get(ImportList, list_id)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Diese Liste gibt es nicht")
    if not _sees_all(principal):
        me = await _person(session, principal)
        if me is None or found.user_id != me.id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Diese Liste gibt es nicht")
    return found


async def _owner_for(session: AsyncSession, principal: Principal, login: str | None) -> User:
    me = await _person(session, principal)
    if login is None or (me is not None and login == me.login):
        if me is None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "Bitte angeben, wessen Liste es ist (owner): mit dem API-Schlüssel gibt es "
                "keine eigene",
            )
        return me
    if not _sees_all(principal):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Listen für andere verbinden nur Admins")
    owner = await find_user(session, login)
    if owner is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"{login} hat sich noch nie bei AudioARR angemeldet",
        )
    return owner


async def _check_profile(session: AsyncSession, profile_id: int | None) -> None:
    if profile_id is not None and await session.get(QualityProfile, profile_id) is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"Qualitätsprofil {profile_id} gibt es nicht"
        )


# --- Source settings -----------------------------------------------------------------------


def _goodreads(body: GoodreadsIn) -> GoodreadsShelf:
    try:
        return parse_link(body.link, shelf=body.shelf)
    except GoodreadsLinkError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None


def _apply_source(
    import_list: ImportList,
    cipher: Any,
    *,
    goodreads: GoodreadsIn | None,
    hardcover: HardcoverIn | None,
    export_shelf: str | None,
    creating: bool,
    audible: AudibleIn | None = None,
) -> None:
    secret = read_secret(cipher, import_list) if import_list.secret else {}
    config = dict(import_list.config or {})
    match import_list.source:
        case ListSourceKind.GOODREADS:
            if goodreads is None:
                if creating:
                    raise HTTPException(
                        status.HTTP_422_UNPROCESSABLE_CONTENT,
                        "Bitte den Link zum Goodreads-Profil oder -Regal eintragen",
                    )
                return
            shelf = _goodreads(goodreads)
            if shelf.user_id != config.get("user_id") or shelf.key:
                secret["key"] = shelf.key
            config.update(user_id=shelf.user_id, shelf=shelf.shelf)
        case ListSourceKind.HARDCOVER:
            if hardcover is None:
                if not creating:
                    return
                hardcover = HardcoverIn()
            config.update(
                status=hardcover.status,
                list_id=hardcover.list_id,
                list_name=hardcover.list_name if hardcover.list_id else None,
            )
            if hardcover.token is not None:
                secret["token"] = hardcover.token.get_secret_value().strip() or None
        case ListSourceKind.GOODREADS_EXPORT:
            if export_shelf is not None:
                config["shelf"] = export_shelf.casefold()
            config.setdefault("shelf", "to-read")
        case ListSourceKind.AUDIBLE:
            # The shop stays with the device registered there; it is set once.
            if creating:
                config["marketplace"] = (audible or AudibleIn()).marketplace
    import_list.config = config
    import_list.secret = write_secret(cipher, secret)


# --- Output --------------------------------------------------------------------------------


async def _out(
    session: AsyncSession, import_list: ImportList, cipher: Any, store: Any, syncing: set[int]
) -> ListOut:
    owner = await session.get(User, import_list.user_id)
    rows = await session.execute(
        select(ImportListItem.state, func.count(ImportListItem.id))
        .where(ImportListItem.list_id == import_list.id, ImportListItem.removed_at.is_(None))
        .group_by(ImportListItem.state)
    )
    counts = {str(state): count for state, count in rows}
    removed = await session.scalar(
        select(func.count(ImportListItem.id)).where(
            ImportListItem.list_id == import_list.id, ImportListItem.removed_at.is_not(None)
        )
    )
    settings = store.current
    language = (
        import_list.language
        or (owner.default_language if owner else None)
        or settings.general.default_language
    )
    config = import_list.config or {}
    try:
        secret = read_secret(cipher, import_list)
    except ListSourceError:
        secret = {}
    next_sync = None
    waits_for_login = import_list.source is ListSourceKind.AUDIBLE and not config.get(
        "connected_at"
    )
    if import_list.enabled and import_list.source in FETCHED and not waits_for_login:
        next_sync = (
            import_list.synced_at + timedelta(hours=import_list.interval_hours)
            if import_list.synced_at
            else utcnow()
        )
    out = ListOut(
        id=import_list.id,
        name=import_list.name,
        source=import_list.source,
        owner=owner.login if owner else "?",
        owner_name=owner.display_name if owner else None,
        action=import_list.action,
        language=import_list.language,
        effective_language=language,
        quality_profile_id=import_list.quality_profile_id,
        enabled=import_list.enabled,
        interval_hours=import_list.interval_hours,
        only_new=import_list.only_new,
        synced_at=import_list.synced_at,
        sync_error=import_list.sync_error,
        next_sync_at=next_sync,
        syncing=import_list.id in syncing,
        counts=counts,
        removed=removed or 0,
        created_at=import_list.created_at,
    )
    match import_list.source:
        case ListSourceKind.GOODREADS:
            shelf = GoodreadsShelf(
                user_id=str(config.get("user_id") or ""), shelf=str(config.get("shelf") or "")
            )
            out.goodreads = GoodreadsOut(
                user_id=shelf.user_id,
                shelf=shelf.shelf,
                has_key=bool(secret.get("key")),
                url=shelf.page_url,
            )
        case ListSourceKind.HARDCOVER:
            out.hardcover = HardcoverOut(
                status=int(config.get("status") or HardcoverStatus.WANT_TO_READ),
                list_id=config.get("list_id"),
                list_name=config.get("list_name"),
                has_token=bool(secret.get("token")),
            )
        case ListSourceKind.GOODREADS_EXPORT:
            imported = config.get("imported_at")
            out.export = ExportOut(
                shelf=str(config.get("shelf") or "to-read"),
                file_name=config.get("file_name"),
                imported_at=datetime.fromisoformat(imported) if imported else None,
                entries=sum(counts.values()),
            )
        case ListSourceKind.AUDIBLE:
            connected = config.get("connected_at")
            out.audible = AudibleOut(
                marketplace=str(config.get("marketplace") or "de"),
                connected=bool(connected) and isinstance(secret.get("device"), dict),
                customer_name=config.get("customer_name"),
                device_name=config.get("device_name"),
                connected_at=datetime.fromisoformat(connected) if connected else None,
            )
    return out


async def _syncing(session: AsyncSession) -> set[int]:
    jobs = await session.scalars(
        select(Job).where(
            Job.kind == LISTS_SYNC, Job.status.in_((JobStatus.QUEUED, JobStatus.RUNNING))
        )
    )
    return {int(job.payload.get("list_id", 0)) for job in jobs}


async def _item_out(session: AsyncSession, item: ImportListItem) -> ItemOut:
    wish = await session.get(Wish, item.wish_id) if item.wish_id else None
    return ItemOut(
        id=item.id,
        external_id=item.external_id,
        title=item.title,
        authors=list(item.authors or []),
        isbn=item.isbn,
        url=item.url,
        cover_url=item.cover_url,
        added_at=item.added_at,
        state=item.state,
        detail=item.detail,
        edition_asin=item.edition_asin,
        matched_by=item.matched_by,
        book_id=item.book_id,
        wish_id=item.wish_id,
        wish_status=str(wish.status) if wish else None,
        candidates=[Candidate.model_validate(found) for found in item.candidates or []],
        removed=item.removed_at is not None,
        handled_at=item.handled_at,
    )


# --- Routes --------------------------------------------------------------------------------


@router.get("")
@allow(Permission.REQUEST_ADVANCED)
async def list_lists(
    request: Request,
    session: SessionDep,
    cipher: CipherDep,
    store: SettingsStoreDep,
    user: CurrentUserDep,
    mine: bool = False,
) -> list[ListOut]:
    """Admins: every list (``mine=true``: only their own). Others: their own."""
    query = select(ImportList).order_by(ImportList.name, ImportList.id)
    if mine or not _sees_all(user):
        me = await _person(session, user)
        if me is None:
            return []
        query = query.where(ImportList.user_id == me.id)
    syncing = await _syncing(session)
    return [
        await _out(session, found, cipher, store, syncing) for found in await session.scalars(query)
    ]


@router.post("", status_code=status.HTTP_201_CREATED)
@allow(Permission.REQUEST_ADVANCED)
async def create_list(
    request: Request,
    body: ListCreate,
    session: SessionDep,
    cipher: CipherDep,
    store: SettingsStoreDep,
    user: CurrentUserDep,
) -> ListOut:
    """Connect a list. Lists that are read by themselves get their first sync at once."""
    owner = await _owner_for(session, user, body.owner)
    count = await session.scalar(
        select(func.count(ImportList.id)).where(ImportList.user_id == owner.id)
    )
    if (count or 0) >= MAX_LISTS_PER_PERSON:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Höchstens {MAX_LISTS_PER_PERSON} Listen pro Person",
        )
    await _check_profile(session, body.quality_profile_id)
    import_list = ImportList(
        name=body.name.strip(),
        source=body.source,
        user_id=owner.id,
        config={},
        action=body.action,
        language=body.language,
        quality_profile_id=body.quality_profile_id,
        enabled=body.enabled,
        interval_hours=body.interval_hours,
        only_new=body.only_new,
    )
    _apply_source(
        import_list,
        cipher,
        goodreads=body.goodreads,
        hardcover=body.hardcover,
        export_shelf=body.export_shelf,
        creating=True,
        audible=body.audible,
    )
    session.add(import_list)
    await session.flush()
    runner = get_lists(request)
    # An Audible list waits for the login at Amazon, its first sync comes with it.
    if import_list.enabled and import_list.source in FETCHED - {ListSourceKind.AUDIBLE}:
        await runner.enqueue(import_list.id, session=session)
    await session.commit()
    return await _out(session, import_list, cipher, store, await _syncing(session))


@router.post("/test")
@allow(Permission.REQUEST_ADVANCED)
async def test_list(
    request: Request,
    body: ListCreate,
    session: SessionDep,
    cipher: CipherDep,
    store: SettingsStoreDep,
    adapters: AdaptersDep,
    user: CurrentUserDep,
) -> TestOut:
    """Read a list as it would be set up, without saving anything."""
    if body.source not in FETCHED:
        return TestOut(ok=True, message="Der Goodreads-Export wird als Datei hochgeladen")
    if body.source is ListSourceKind.AUDIBLE:
        return TestOut(
            ok=True, message="Nach dem Anlegen auf der Seite der Liste bei Amazon anmelden"
        )
    probe = ImportList(id=0, name=body.name, source=body.source, user_id=0, config={})
    _apply_source(
        probe,
        cipher,
        goodreads=body.goodreads,
        hardcover=body.hardcover,
        export_shelf=None,
        creating=True,
    )
    try:
        source = get_lists(request).build_source(
            probe, cipher=cipher, settings=store.current, adapters=adapters
        )
        if source is None:
            return TestOut(ok=True, message="Nichts zu lesen")
        try:
            entries = await source.entries()
        finally:
            await source.aclose()
    except (ListSourceError, IntegrationError) as exc:
        return TestOut(ok=False, message=str(exc))
    return TestOut(
        ok=True,
        message=f"{len(entries)} Einträge gefunden",
        entries=len(entries),
        sample=[entry.title for entry in entries[:5]],
    )


@router.post("/hardcover/lists")
@allow(Permission.REQUEST_ADVANCED)
async def hardcover_lists(
    body: HardcoverListsBody,
    session: SessionDep,
    cipher: CipherDep,
    store: SettingsStoreDep,
    adapters: AdaptersDep,
    user: CurrentUserDep,
) -> list[HardcoverListOut]:
    """The own lists of a Hardcover token: the given one, the list's own, or the one from the
    settings."""
    secret: dict[str, Any] = {}
    if body.token is not None and body.token.get_secret_value().strip():
        secret = {"token": body.token.get_secret_value().strip()}
    elif body.list_id is not None:
        secret = read_secret(cipher, await _load(session, user, body.list_id))
    try:
        client = hardcover_client(secret, store.current, adapters)
    except ListSourceError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    source = HardcoverListSource(client, owns_client=True)
    try:
        found = await source.lists()
    except IntegrationError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
    finally:
        await source.aclose()
    return [
        HardcoverListOut(id=list_id, name=name, books_count=count) for list_id, name, count in found
    ]


@router.get("/{list_id}")
@allow(Permission.REQUEST_ADVANCED)
async def get_list(
    list_id: int,
    session: SessionDep,
    cipher: CipherDep,
    store: SettingsStoreDep,
    user: CurrentUserDep,
) -> ListOut:
    import_list = await _load(session, user, list_id)
    return await _out(session, import_list, cipher, store, await _syncing(session))


@router.patch("/{list_id}")
@allow(Permission.REQUEST_ADVANCED)
async def update_list(
    request: Request,
    list_id: int,
    body: ListUpdate,
    session: SessionDep,
    cipher: CipherDep,
    store: SettingsStoreDep,
    user: CurrentUserDep,
) -> ListOut:
    """Change a list. What the source reads changes with ``goodreads``/``hardcover``; the
    entries seen so far stay and are compared at the next sync."""
    import_list = await _load(session, user, list_id)
    if body.name is not None:
        import_list.name = body.name.strip()
    if body.action is not None:
        import_list.action = body.action
    if body.clear_language:
        import_list.language = None
    elif body.language is not None:
        import_list.language = body.language
    if body.clear_quality_profile:
        import_list.quality_profile_id = None
    elif body.quality_profile_id is not None:
        await _check_profile(session, body.quality_profile_id)
        import_list.quality_profile_id = body.quality_profile_id
    if body.enabled is not None:
        import_list.enabled = body.enabled
    if body.interval_hours is not None:
        import_list.interval_hours = body.interval_hours
    reads_other = body.goodreads is not None or body.hardcover is not None
    _apply_source(
        import_list,
        cipher,
        goodreads=body.goodreads,
        hardcover=body.hardcover,
        export_shelf=body.export_shelf,
        creating=False,
    )
    if reads_other and import_list.enabled and import_list.source in FETCHED:
        await get_lists(request).enqueue(import_list.id, session=session)
    await session.commit()
    return await _out(session, import_list, cipher, store, await _syncing(session))


@router.delete("/{list_id}", status_code=status.HTTP_204_NO_CONTENT)
@allow(Permission.REQUEST_ADVANCED)
async def delete_list(
    list_id: int, session: SessionDep, cipher: CipherDep, user: CurrentUserDep
) -> Response:
    """Disconnect a list. Its wishes and the watchlist stay as they are. An Audible list also
    removes its device from the Amazon account (if that fails, it stays there to remove by
    hand)."""
    import_list = await _load(session, user, list_id)
    if import_list.source is ListSourceKind.AUDIBLE:
        await _forget_device(import_list, cipher)
    await session.delete(import_list)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{list_id}/sync", status_code=status.HTTP_202_ACCEPTED)
@allow(Permission.REQUEST_ADVANCED)
async def sync_now(
    request: Request, list_id: int, session: SessionDep, user: CurrentUserDep
) -> dict[str, bool]:
    """Read the list now (the export: work on its entries)."""
    import_list = await _load(session, user, list_id)
    await get_lists(request).enqueue(
        import_list.id, fetch=import_list.source in FETCHED, session=session
    )
    await session.commit()
    return {"queued": True}


@router.get("/{list_id}/items")
@allow(Permission.REQUEST_ADVANCED)
async def list_items(
    list_id: int,
    session: SessionDep,
    user: CurrentUserDep,
    state: Annotated[list[ListItemState] | None, Query()] = None,
    removed: bool = False,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> ItemPage:
    """Entries of the list, newest at the source first. ``removed=true``: the ones that left."""
    import_list = await _load(session, user, list_id)
    query = select(ImportListItem).where(ImportListItem.list_id == import_list.id)
    query = query.where(
        ImportListItem.removed_at.is_not(None) if removed else ImportListItem.removed_at.is_(None)
    )
    if state:
        query = query.where(ImportListItem.state.in_(state))
    total = await session.scalar(select(func.count()).select_from(query.subquery()))
    items = await session.scalars(
        query.order_by(
            ImportListItem.added_at.is_(None),
            ImportListItem.added_at.desc(),
            ImportListItem.id.desc(),
        )
        .offset(offset)
        .limit(limit)
    )
    return ItemPage(items=[await _item_out(session, item) for item in items], total=total or 0)


async def _item(session: AsyncSession, import_list: ImportList, item_id: int) -> ImportListItem:
    item = await session.get(ImportListItem, item_id)
    if item is None or item.list_id != import_list.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Diesen Eintrag gibt es nicht")
    return item


@router.post("/{list_id}/items/{item_id}/match")
@allow(Permission.REQUEST_ADVANCED)
async def match_item(
    request: Request,
    list_id: int,
    item_id: int,
    body: MatchBody,
    session: SessionDep,
    metadata: MetadataDep,
    store: SettingsStoreDep,
    user: CurrentUserDep,
) -> ItemOut:
    """Decide by hand which Audible edition an entry means, and act on it at once. The
    decision stays at every sync."""
    import_list = await _load(session, user, list_id)
    item = await _item(session, import_list, item_id)
    if item.state in (ListItemState.REQUESTED, ListItemState.WISHED, ListItemState.OWNED):
        raise HTTPException(status.HTTP_409_CONFLICT, "Der Eintrag ist schon erledigt")
    owner = await session.get(User, import_list.user_id)
    if owner is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Die Person der Liste gibt es nicht mehr")
    item.edition_asin = body.asin.upper()
    item.book_id = None
    item.matched_by = "manual"
    item.state = ListItemState.PENDING
    result = await process_items(
        session,
        import_list,
        owner,
        metadata=metadata,
        settings=store.current,
        now=utcnow(),
        only=[item.id],
    )
    await get_lists(request).queue_follow_ups(result, session=session)
    await session.commit()
    await session.refresh(item)
    return await _item_out(session, item)


@router.post("/{list_id}/items/{item_id}/ignore")
@allow(Permission.REQUEST_ADVANCED)
async def ignore_item(
    list_id: int, item_id: int, session: SessionDep, user: CurrentUserDep
) -> ItemOut:
    """This entry gets nothing, also at later syncs. A wish it has stays."""
    import_list = await _load(session, user, list_id)
    item = await _item(session, import_list, item_id)
    if item.state in (ListItemState.REQUESTED, ListItemState.WISHED):
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Der Eintrag ist schon angefragt: die Anfrage zurückziehen"
        )
    item.state = ListItemState.IGNORED
    item.detail = f"Ignoriert von {user.name}"
    await session.commit()
    return await _item_out(session, item)


@router.post("/{list_id}/items/{item_id}/retry")
@allow(Permission.REQUEST_ADVANCED)
async def retry_item(
    request: Request, list_id: int, item_id: int, session: SessionDep, user: CurrentUserDep
) -> ItemOut:
    """Look the entry up again at the next sync (unmatched, ignored, skipped ones)."""
    import_list = await _load(session, user, list_id)
    item = await _item(session, import_list, item_id)
    if item.state in (ListItemState.REQUESTED, ListItemState.WISHED, ListItemState.OWNED):
        raise HTTPException(status.HTTP_409_CONFLICT, "Der Eintrag ist schon erledigt")
    item.state = ListItemState.PENDING
    item.detail = None
    item.candidates = None
    if item.matched_by != "manual":
        item.edition_asin = None
        item.book_id = None
        item.matched_by = None
    await get_lists(request).enqueue(import_list.id, fetch=False, session=session)
    await session.commit()
    return await _item_out(session, item)


# --- Audible ------------------------------------------------------------------------------


async def _forget_device(import_list: ImportList, cipher: Any) -> None:
    """Deregister the list's device at Amazon, best effort."""
    try:
        device = audible_device(read_secret(cipher, import_list))
        if device is not None:
            await deregister_device(audible_marketplace(import_list), device)
    except (ListSourceError, IntegrationError) as exc:
        logger.warning("Audible device of list %s not deregistered: %s", import_list.id, exc)


def _login_fresh(started: object) -> bool:
    try:
        when = datetime.fromisoformat(str(started))
    except ValueError:
        return False
    return utcnow() - when <= AUDIBLE_LOGIN_VALID


def _audible_list(import_list: ImportList) -> None:
    if import_list.source is not ListSourceKind.AUDIBLE:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Das ist keine Liste vom Audible-Merkzettel"
        )


@router.post("/{list_id}/audible/login")
@allow(Permission.REQUEST_ADVANCED)
async def audible_login(
    list_id: int, session: SessionDep, cipher: CipherDep, user: CurrentUserDep
) -> AudibleLoginOut:
    """Start the login at Amazon for the list's Audible wishlist (step 1 of 2). The browser
    opens the address; what it ends on goes to ``/audible/connect``."""
    import_list = await _load(session, user, list_id)
    _audible_list(import_list)
    login = start_audible_login(audible_marketplace(import_list))
    secret = read_secret(cipher, import_list) if import_list.secret else {}
    secret["login"] = {
        "verifier": login.verifier,
        "serial": login.serial,
        "started_at": utcnow().isoformat(),
    }
    import_list.secret = write_secret(cipher, secret)
    await session.commit()
    return AudibleLoginOut(url=login.url)


@router.post("/{list_id}/audible/connect")
@allow(Permission.REQUEST_ADVANCED)
async def audible_connect(
    request: Request,
    list_id: int,
    body: AudibleConnectBody,
    session: SessionDep,
    cipher: CipherDep,
    store: SettingsStoreDep,
    user: CurrentUserDep,
) -> ListOut:
    """Finish the login (step 2 of 2): register AudioARR as a device of the Amazon account
    and read the wishlist right away. A device from an earlier login is removed."""
    import_list = await _load(session, user, list_id)
    _audible_list(import_list)
    secret = read_secret(cipher, import_list) if import_list.secret else {}
    pending = secret.get("login")
    if not isinstance(pending, dict) or not _login_fresh(pending.get("started_at")):
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Bitte zuerst „Bei Amazon anmelden“ (erneut) drücken"
        )
    marketplace = audible_marketplace(import_list)
    try:
        code = audible_code(body.url)
        device = await register_device(
            marketplace,
            AudibleLogin(url="", verifier=str(pending["verifier"]), serial=str(pending["serial"])),
            code,
        )
    except AudibleLoginError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    except IntegrationError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
    previous = audible_device(secret)
    if previous is not None and previous.serial != device.serial:
        await _forget_device(import_list, cipher)
    secret.pop("login", None)
    secret["device"] = device.to_secret()
    import_list.secret = write_secret(cipher, secret)
    import_list.config = {
        **(import_list.config or {}),
        "connected_at": utcnow().isoformat(),
        "customer_name": device.customer_name,
        "device_name": device.device_name,
    }
    import_list.sync_error = None
    await get_lists(request).enqueue(import_list.id, session=session)
    await session.commit()
    return await _out(session, import_list, cipher, store, await _syncing(session))


async def _read_upload(request: Request) -> bytes:
    """The body, but no more than a Goodreads export may be (also without Content-Length)."""
    too_big = HTTPException(
        status.HTTP_413_CONTENT_TOO_LARGE, "Die Datei ist größer als 10 MB, ein Export ist kleiner"
    )
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_EXPORT_BYTES:
        raise too_big
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > MAX_EXPORT_BYTES:
            raise too_big
    return bytes(data)


@router.post("/{list_id}/import")
@allow(Permission.REQUEST_ADVANCED)
async def import_export(
    request: Request,
    list_id: int,
    session: SessionDep,
    user: CurrentUserDep,
    file_name: Annotated[str | None, Query(max_length=255)] = None,
) -> ImportOut:
    """Upload a Goodreads export (CSV, body as is) into a list of the source
    ``goodreads_export``. Its books of the list's shelf are worked on in the background."""
    import_list = await _load(session, user, list_id)
    if import_list.source is not ListSourceKind.GOODREADS_EXPORT:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Nur Listen aus dem Goodreads-Export nehmen Dateien",
        )
    data = await _read_upload(request)
    shelf = str((import_list.config or {}).get("shelf") or "to-read")
    try:
        entries = parse_export(data, shelf=shelf)
    except GoodreadsExportError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    now = utcnow()
    result = await merge_entries(session, import_list, entries, now=now)
    import_list.synced_at = now
    import_list.sync_error = None
    import_list.config = {
        **(import_list.config or {}),
        "file_name": file_name,
        "imported_at": now.isoformat(),
    }
    await get_lists(request).enqueue(import_list.id, fetch=False, session=session)
    await session.commit()
    return ImportOut(entries=len(entries), added=result.added, removed=result.removed)
