"""Wishes: create, list, show, cancel, retry, approve, reject.

What someone without admin rights may do depends on their permissions (AP-180): wish books
(``request``) and series (``request_series``), choose the quality profile and monitor a series
(``request_advanced``). Their new wishes wait for approval (setting ``portal.require_approval``)
unless they hold ``auto_approve``. A series wish can follow the series in the same step
(``follow``): volumes that come out later are then requested in the person's name (AP-182).
They see their own wishes only, unless they hold ``view_requests`` or ``manage_requests``; the
latter also approves, rejects, cancels and retries the wishes of everyone. Everything else here
is for admins.

The person who asked can take a request back right after making it (``/undo``), withdraw it
as long as nothing is downloaded (``DELETE``) and take a withdrawal back (``/restore``), see
``core/undo.py``. Messages for people without ``manage_requests`` say "Anfrage", not "Wunsch".

Everyone who may wish can say more than the book: a note, the version, a narrator, and whether
the wish may fall back to the other language (``core.wishes.WishOptions``).

With ``manage_requests`` there is more for approving quickly (AP-181): several wishes at once,
changing a wish before approval, wishing on behalf of someone (it counts for them), and the
number of wishes that wait.
"""

from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime
from typing import Annotated, Literal, NoReturn, Self

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import ColumnElement, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from audioarr.api.deps import (
    CurrentUserDep,
    ImportRunnerDep,
    JobsDep,
    MetadataDep,
    PipelineDep,
    SessionDep,
    SettingsStoreDep,
)
from audioarr.api.roles import allow, for_users
from audioarr.api.v1.personal import own_user
from audioarr.api.v1.schemas import EditionOut, WishOut
from audioarr.api.v1.views import wish_load_options, wish_out, wish_questions
from audioarr.core.attention import Cause, causes_by_wish
from audioarr.core.auth import AuthMethod, Principal
from audioarr.core.auto_approval import wants_presearch
from audioarr.core.catalog import CatalogError, add_edition, add_series
from audioarr.core.hermes.decisions import Option, Reason, case_of, import_options
from audioarr.core.hermes.follow import answering_login
from audioarr.core.imports import ImportDecisionError, restart_import
from audioarr.core.language_fallback import FallbackError, accept_fallback, decline_fallback
from audioarr.core.library.unlocks import locked_books
from audioarr.core.monitoring import set_series_monitoring
from audioarr.core.notifications.personal import notify_flags, set_notify
from audioarr.core.notifications.summary import ARRIVED_EVENTS
from audioarr.core.permissions import Permission
from audioarr.core.progress import RequestProgress, request_progress
from audioarr.core.question_state import admin_counts
from audioarr.core.questions import QuestionError, open_count, turn_down
from audioarr.core.settings import SettingsStore
from audioarr.core.types import FallbackLanguage
from audioarr.core.undo import (
    TOO_LATE,
    UNDO_GRACE,
    UndoError,
    note_created,
    restore_wish,
    undo_request,
)
from audioarr.core.upgrades import UpgradeNotNeededError, wish_upgrade
from audioarr.core.users import (
    LimitReachedError,
    can_request,
    check_limits,
    find_user,
    limits_for,
)
from audioarr.core.watchlist import WatchlistError, find_follow, follow_series
from audioarr.core.wishes import (
    KEEP,
    NARRATOR_MAX_LENGTH,
    NOTE_MAX_LENGTH,
    OPEN_STATUSES,
    RETRYABLE,
    AlreadyOwnedError,
    AlreadyWishedError,
    Keep,
    NotAwaitingApprovalError,
    ProfileNotFoundError,
    WishAction,
    WishError,
    WishOptions,
    approve_wish,
    cancel_wish,
    change_awaiting_wish,
    retry_wish,
    wish_book,
    wish_series,
    withdrawable,
)
from audioarr.db.base import utcnow
from audioarr.db.models import (
    Author,
    Book,
    BookAuthor,
    Edition,
    HistoryEvent,
    QualityProfile,
    Series,
    SeriesBook,
    Wish,
    WishStatus,
    WishVersion,
)
from audioarr.integrations.base import IntegrationError
from audioarr.jobs.kinds import queue_request_tags, search_key, searches_running

router = APIRouter()

NOT_ALLOWED_TO_REQUEST = "Du darfst keine Hörbücher anfragen"


def _one_line(value: str | None) -> str | None:
    return " ".join((value or "").split()) or None


class WishCreate(BaseModel):
    """Exactly one of the four targets.

    ``edition_asin`` and ``series_asin`` come from the catalog search and are taken into the
    catalog first. ``book_id`` and ``series_id`` point at books and series already known.
    """

    edition_asin: str | None = Field(default=None, min_length=10, max_length=10)
    series_asin: str | None = Field(default=None, min_length=10, max_length=10)
    book_id: int | None = None
    series_id: int | None = None
    pin_edition: bool = False
    """Only this edition fulfils the wish (for example the audio drama). Needs
    ``edition_asin``."""
    quality_profile_id: int | None = None
    """``None``: the default profile applies at search time."""
    monitor: bool = False
    """Also wish volumes that appear later (monitor the series, admins only). Needs
    ``series_asin`` or ``series_id``."""
    follow: bool = False
    """The person the wish is for also follows the series ("Neue Bände automatisch anfragen",
    AP-182): volumes that come out from now on are requested in their name on their release
    day, as their permissions allow then. Needs ``series_asin`` or ``series_id``."""
    upgrade: bool = False
    """The book is in the library: look for a better release by the rules of the profile and
    replace it (admins only). Needs ``book_id``. Without ``quality_profile_id`` the profile the
    book was imported with applies, else the default profile."""
    skip_asins: list[Annotated[str, Field(min_length=10, max_length=10)]] = Field(
        default_factory=list, max_length=500
    )
    """Volumes of a series wish to leave out (their edition ASINs), as deselected on the series
    page. Needs ``series_asin`` or ``series_id``."""
    requested_for: str | None = Field(default=None, min_length=1, max_length=255)
    """Login of the person this is for (needs ``manage_requests``, AP-181). The wish counts
    for them and needs no approval; they must have logged in once."""
    note: str | None = Field(default=None, max_length=NOTE_MAX_LENGTH)
    """A few words for whoever approves the wish or picks a release by hand."""
    wanted_version: WishVersion | None = None
    """Only this version fulfils the wish, whatever the profile says about abridged releases.
    ``None``: the profile decides."""
    wanted_narrator: str | None = Field(default=None, max_length=NARRATOR_MAX_LENGTH)
    """A release that names other narrators is not taken."""
    fallback_language: FallbackLanguage | None = None
    """The language this wish falls back to when its book finds no release, ``none`` for
    never. ``None``: the person's own languages apply, else ``general.fallback_language``."""
    undoable: bool = False
    """The request app offers "Rückgängig" for a moment (``POST /wishes/{id}/undo``): the
    first search and the messages about the request wait ``core.undo.UNDO_GRACE``. Only for
    an own request of a person who logs in (not on behalf of someone, not the API key)."""

    @field_validator("note")
    @classmethod
    def _note(cls, value: str | None) -> str | None:
        return (value or "").strip() or None

    @field_validator("wanted_narrator")
    @classmethod
    def _narrator(cls, value: str | None) -> str | None:
        return _one_line(value)

    @property
    def options(self) -> WishOptions:
        return WishOptions(
            note=self.note,
            version=self.wanted_version,
            narrator=self.wanted_narrator,
            fallback=self.fallback_language,
        )

    @model_validator(mode="after")
    def _one_target(self) -> Self:
        targets = [self.edition_asin, self.series_asin, self.book_id, self.series_id]
        if sum(target is not None for target in targets) != 1:
            raise ValueError(
                "exactly one of edition_asin, series_asin, book_id, series_id is required"
            )
        if self.pin_edition and self.edition_asin is None:
            raise ValueError("pin_edition needs edition_asin")
        if self.monitor and self.series_asin is None and self.series_id is None:
            raise ValueError("monitor needs series_asin or series_id")
        if self.follow and self.series_asin is None and self.series_id is None:
            raise ValueError("follow needs series_asin or series_id")
        if self.upgrade and self.book_id is None:
            raise ValueError("upgrade needs book_id")
        if self.skip_asins and self.series_asin is None and self.series_id is None:
            raise ValueError("skip_asins needs series_asin or series_id")
        if self.upgrade and self.options != WishOptions():
            raise ValueError("an upgrade takes no note, version, narrator or fallback language")
        return self


class WishConflict(BaseModel):
    message: str
    wish_id: int | None = None
    library_item_id: int | None = None
    limit_reached: bool = False
    """A limit of the portal user (open wishes, wishes per week) would be exceeded."""


class WishRejection(BaseModel):
    reason: str | None = Field(default=None, max_length=500)
    """Shown to the person who wished it. Optional."""

    @field_validator("reason")
    @classmethod
    def _strip(cls, value: str | None) -> str | None:
        return (value or "").strip() or None


class WishIds(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=200)


class WishBulkRejection(WishRejection):
    ids: list[int] = Field(min_length=1, max_length=200)


class WishBulkCancellation(WishIds):
    confirm: bool = False
    """Cancelling cannot be undone with one click: the caller says it has asked."""


class BulkFailure(BaseModel):
    wish_id: int
    message: str


class BulkResult(BaseModel):
    """Each wish on its own: one that cannot be decided does not stop the others."""

    done: list[int]
    failed: list[BulkFailure]


class WishSummary(BaseModel):
    awaiting_approval: int
    """Wishes (books and series, not their volumes) that wait for approval."""
    asked: int = 0
    """Wishes (books and series) with a question that waits for the person who asked, without
    "Geht gerade nicht"."""
    answered: int = 0
    """Wishes waiting for approval whose question in own words the person answered: an admin
    decides now."""
    to_decide: int = 0
    """Wishes waiting for approval that wait for an admin, not for an answer of the person
    (``asked``): the number next to "Wünsche" in the navigation."""


class WishCounts(BaseModel):
    """How many wishes (books and series, not their volumes) stand in which status."""

    total: int
    by_status: dict[WishStatus, int]
    """Every status, also those without a wish."""


class WishCauses(BaseModel):
    """How many wishes (books and series, not their volumes) need attention for which cause.
    A series wish counts for every cause of its volumes, so the numbers can add up to more than
    the wishes."""

    by_cause: dict[Cause, int]
    """Every cause, also those without a wish."""


class OwnWishSummary(BaseModel):
    open: int
    """Own wishes (books and series, not their volumes) that are still being worked on."""
    fresh: int
    """Own wishes (books and series) that arrived, imported or found in the library, since the
    person last looked at them (``POST /wishes/mine/seen``). A series counts once."""
    questions: int
    """Questions about the own requests and their volumes that wait for an answer
    (``core/questions.py``), also "Geht gerade nicht" until the person closes it."""


class WishEdit(BaseModel):
    """Changes of a wish before approval (AP-181). Only the fields sent change."""

    edition_asin: str | None = Field(default=None, min_length=10, max_length=10)
    """Ask for the book of this edition instead, from the catalog search: the same work in the
    other language or another edition Audible knows."""
    pin_edition: bool = False
    """With ``edition_asin``: only this edition fulfils the wish."""
    edition_id: int | None = None
    """Pin this edition of the book; ``null``: any edition the profile accepts."""
    quality_profile_id: int | None = None
    """``null``: the default profile."""
    wanted_version: WishVersion | None = None
    """``null``: the profile decides about abridged releases."""
    wanted_narrator: str | None = Field(default=None, max_length=NARRATOR_MAX_LENGTH)
    """``null``: any narrator."""

    @field_validator("wanted_narrator")
    @classmethod
    def _narrator(cls, value: str | None) -> str | None:
        return _one_line(value)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.edition_asin is not None and "edition_id" in self.model_fields_set:
            raise ValueError("edition_asin or edition_id, not both")
        if self.pin_edition and self.edition_asin is None:
            raise ValueError("pin_edition needs edition_asin")
        return self


class FallbackDecision(BaseModel):
    accept: bool
    """``true``: search the suggested edition whenever the wished one is not found.
    ``false``: the wish stays with its book and is not asked again."""


class ProfileChoice(BaseModel):
    id: int
    name: str
    is_default: bool


class WishChoices(BaseModel):
    """What a wish can be changed to before approval."""

    editions: list[EditionOut]
    """Editions of the book; empty for a series wish."""
    quality_profiles: list[ProfileChoice]


async def _load(session: AsyncSession, wish_id: int, user: Principal | None = None) -> Wish:
    """The wish. With a portal user only their own: other wishes answer 404 like missing ones."""
    wish = await session.scalar(
        select(Wish)
        .where(Wish.id == wish_id)
        .options(*wish_load_options())
        .execution_options(populate_existing=True)
    )
    if wish is None or (user is not None and not _may_see(user, wish)):
        noun = "Anfrage" if user is not None and _portal(user) else "Wunsch"
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{noun} {wish_id} gibt es nicht")
    return wish


def _portal(user: Principal) -> bool:
    """Someone who sees only the words of the request portal ("Anfrage", not "Wunsch")."""
    return not user.can(Permission.MANAGE_REQUESTS)


def _sees_all(user: Principal) -> bool:
    return user.can(Permission.VIEW_REQUESTS) or user.can(Permission.MANAGE_REQUESTS)


def _may_see(user: Principal, wish: Wish) -> bool:
    return _sees_all(user) or wish.requested_by == user.name


_MANAGER_ACTIONS = frozenset(
    {WishAction.APPROVE, WishAction.REJECT, WishAction.CANCEL, WishAction.RETRY}
)
"""What ``manage_requests`` offers without admin rights: no searching or importing by hand."""


async def _outs(
    session: AsyncSession, store: SettingsStore, wishes: Sequence[Wish], user: Principal
) -> list[WishOut]:
    """Output with the progress of every wish and volume (AP-190) and "notify me" (AP-192).
    Someone who manages requests without being admin gets only the actions of
    ``_MANAGER_ACTIONS`` (AP-180)."""
    now = utcnow()
    progress = await request_progress(session, wishes, settings=store.current, now=now)
    progress = await _own_links(session, store, wishes, user, progress)
    notify = await notify_flags(session, await find_user(session, user.name), wishes)
    manager = user.can(Permission.MANAGE_REQUESTS)
    questions = await wish_questions(session, wishes, manager=manager, today=now.date())
    outs = [
        wish_out(
            wish,
            admin=manager,
            viewer=user.name,
            progress=progress,
            notify=notify,
            questions=questions,
        )
        for wish in wishes
    ]
    if user.is_admin or not manager:
        return outs
    return [_only(out, _MANAGER_ACTIONS) for out in outs]


async def _own_links(
    session: AsyncSession,
    store: SettingsStore,
    wishes: Sequence[Wish],
    user: Principal,
    progress: dict[int, RequestProgress],
) -> dict[int, RequestProgress]:
    """No link into Audiobookshelf for a book the viewer's account there does not show: who
    sees the requests of others sees only their own books there too (``core/library/
    abs_access.py``). The own requests keep theirs."""
    books = {
        wish.id: wish.book_id
        for root in wishes
        for wish in (root, *(root.children if root.series_id is not None else ()))
        if wish.book_id is not None
        and wish.requested_by != user.name
        and (found := progress.get(wish.id)) is not None
        and found.library_url
    }
    if not books:
        return progress
    locked = await locked_books(
        session, user.name, set(books.values()), lock=can_request(store.current)
    )
    if not locked:
        return progress
    return {
        wish_id: replace(found, library_url=None) if books.get(wish_id) in locked else found
        for wish_id, found in progress.items()
    }


async def _out(session: AsyncSession, store: SettingsStore, wish: Wish, user: Principal) -> WishOut:
    return (await _outs(session, store, [wish], user))[0]


def _only(out: WishOut, actions: frozenset[WishAction]) -> WishOut:
    return out.model_copy(
        update={
            "actions": [action for action in out.actions if action in actions],
            "volumes": [_only(volume, actions) for volume in out.volumes],
        }
    )


def _listed(user: Principal, requested_by: str | None, q: str | None) -> list[ColumnElement[bool]]:
    """The wishes a list shows: books and series, not their volumes, and only what the user
    may see. ``requested_by`` narrows to one person, ``q`` to a text."""
    conditions: list[ColumnElement[bool]] = [Wish.parent_id.is_(None)]
    if not _sees_all(user):
        conditions.append(Wish.requested_by == user.name)
    elif requested_by is not None:
        conditions.append(Wish.requested_by == requested_by)
    if q and q.strip():
        term = q.strip()
        by_author = (
            select(BookAuthor.book_id)
            .join(Author, BookAuthor.author_id == Author.id)
            .where(Author.name.icontains(term, autoescape=True))
        )
        series = select(Series.id).where(Series.name.icontains(term, autoescape=True))
        in_series = select(SeriesBook.book_id).where(SeriesBook.series_id.in_(series))
        books = select(Book.id).where(
            Book.title.icontains(term, autoescape=True)
            | Book.id.in_(by_author)
            | Book.id.in_(in_series)
        )
        # A series wish also matches by the books of its volumes.
        volume = aliased(Wish)
        by_volume = select(volume.parent_id).where(
            volume.parent_id.is_not(None), volume.book_id.in_(books)
        )
        conditions.append(
            Wish.book_id.in_(books)
            | Wish.series_id.in_(series)
            | Wish.id.in_(by_volume)
            | Wish.requested_by.icontains(term, autoescape=True)
        )
    return conditions


_URGENCY = case(
    (Wish.status == WishStatus.AWAITING_APPROVAL, 0),
    (Wish.status.in_((WishStatus.NEEDS_ATTENTION, WishStatus.FAILED)), 1),
    (Wish.status.in_(OPEN_STATUSES), 2),
    else_=3,
)
"""What waits for a person first, then what AudioARR works on, then the rest."""


@router.get("")
@for_users
async def list_wishes(
    session: SessionDep,
    store: SettingsStoreDep,
    user: CurrentUserDep,
    status_filter: Annotated[list[WishStatus] | None, Query(alias="status")] = None,
    requested_by: Annotated[str | None, Query(max_length=255)] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    cause: Annotated[Cause | None, Query()] = None,
    sort: Literal["newest", "urgency"] = "newest",
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[WishOut]:
    """Wishes for books and series, newest first. Volumes of a series wish are nested.

    Without ``view_requests`` or ``manage_requests`` only the own wishes; ``requested_by``
    filters for the others. ``q`` matches the title, the author, the series and the person
    who asked. ``cause`` keeps the wishes that need attention for that cause (``/causes``).
    ``sort=urgency`` puts first what waits for approval, then what needs a decision, then what
    is being worked on; newest first within each.
    """
    conditions = _listed(user, requested_by, q)
    query = select(Wish).where(*conditions).options(*wish_load_options())
    if status_filter:
        query = query.where(Wish.status.in_(status_filter))
    if cause is not None:
        found = await causes_by_wish(session, conditions)
        query = query.where(Wish.id.in_([wish for wish, held in found.items() if cause in held]))
    newest_first = (Wish.created_at.desc(), Wish.id.desc())
    query = query.order_by(*((_URGENCY, *newest_first) if sort == "urgency" else newest_first))
    query = query.limit(limit).offset(offset)
    return await _outs(session, store, list(await session.scalars(query)), user)


@router.get("/counts")
@allow(Permission.VIEW_REQUESTS, Permission.MANAGE_REQUESTS)
async def counts(
    session: SessionDep,
    user: CurrentUserDep,
    requested_by: Annotated[str | None, Query(max_length=255)] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
) -> WishCounts:
    """How many wishes of the list stand in which status, for the same person and the same
    text as the list. For those who see the wishes of everyone (AP-181)."""
    rows = await session.execute(
        select(Wish.status, func.count(Wish.id))
        .where(*_listed(user, requested_by, q))
        .group_by(Wish.status)
    )
    found = dict(rows.all())
    by_status = {status: found.get(status, 0) for status in WishStatus}
    return WishCounts(total=sum(by_status.values()), by_status=by_status)


@router.get("/causes")
@allow(Permission.VIEW_REQUESTS, Permission.MANAGE_REQUESTS)
async def causes(
    session: SessionDep,
    user: CurrentUserDep,
    requested_by: Annotated[str | None, Query(max_length=255)] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
) -> WishCauses:
    """How many wishes of the list need attention for which cause, for the same person and
    the same text as the list: the numbers next to the filter of "Eingriff nötig"."""
    found = await causes_by_wish(session, _listed(user, requested_by, q))
    return WishCauses(
        by_cause={cause: sum(cause in held for held in found.values()) for cause in Cause}
    )


@router.get("/summary")
@allow(Permission.VIEW_REQUESTS, Permission.MANAGE_REQUESTS)
async def summary(session: SessionDep, store: SettingsStoreDep) -> WishSummary:
    """Counts for the navigation of the admin area (AP-181)."""
    waiting = await session.scalar(
        select(func.count(Wish.id)).where(
            Wish.parent_id.is_(None), Wish.status == WishStatus.AWAITING_APPROVAL
        )
    )
    counts = await admin_counts(
        session, today=utcnow().date(), agent=answering_login(store.current.hermes)
    )
    return WishSummary(
        awaiting_approval=waiting or 0,
        asked=counts.asked,
        answered=counts.answered,
        to_decide=counts.to_decide,
    )


@router.get("/mine")
@for_users
async def own_summary(session: SessionDep, user: CurrentUserDep) -> OwnWishSummary:
    """Counts of the own wishes, for the navigation of the request app. Also for admins only
    what they asked for themselves."""
    still_open = await session.scalar(
        select(func.count(Wish.id)).where(
            Wish.parent_id.is_(None),
            Wish.requested_by == user.name,
            Wish.status.in_(OPEN_STATUSES),
        )
    )
    row = await find_user(session, user.name)
    return OwnWishSummary(
        open=still_open or 0,
        fresh=await _arrived_since(session, user.name, row.mine_seen_at if row else None),
        questions=await open_count(session, user.name, today=utcnow().date()),
    )


async def _arrived_since(session: AsyncSession, login: str, since: datetime | None) -> int:
    """Own books and series that arrived after ``since`` (``None``: ever), as in the weekly
    summary: imported or found in the library, upgrades left out, a series once. Only what is
    still fulfilled: "Ja, jetzt hören" taken back is no arrival."""
    volume = aliased(Wish)
    root = aliased(Wish)
    query = (
        select(func.count(func.distinct(root.id)))
        .select_from(HistoryEvent)
        .join(volume, volume.id == HistoryEvent.wish_id)
        .join(root, root.id == func.coalesce(volume.parent_id, volume.id))
        .where(
            HistoryEvent.event_type.in_(ARRIVED_EVENTS),
            root.requested_by == login,
            volume.replaces_item_id.is_(None),
            volume.status == WishStatus.FULFILLED,
        )
    )
    if since is not None:
        query = query.where(HistoryEvent.occurred_at > since)
    return await session.scalar(query) or 0


@router.post("/mine/seen", status_code=status.HTTP_204_NO_CONTENT)
@for_users
async def own_seen(session: SessionDep, user: CurrentUserDep) -> Response:
    """The person looked at their requests: what arrived until now leaves ``fresh``. Only for
    people who log in (400 for the API key)."""
    row = await own_user(session, user, refusal="Das gibt es nur für angemeldete Personen")
    row.mine_seen_at = utcnow()
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{wish_id}")
@for_users
async def get_wish(
    wish_id: int, session: SessionDep, store: SettingsStoreDep, user: CurrentUserDep
) -> WishOut:
    return await _out(session, store, await _load(session, wish_id, user), user)


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses={
        status.HTTP_409_CONFLICT: {
            "model": WishConflict,
            "description": "owned, wished, or nothing to upgrade",
        },
        status.HTTP_502_BAD_GATEWAY: {"description": "metadata provider failed"},
    },
)
@for_users
async def create_wish(
    body: WishCreate,
    session: SessionDep,
    metadata: MetadataDep,
    pipeline: PipelineDep,
    store: SettingsStoreDep,
    jobs: JobsDep,
    user: CurrentUserDep,
) -> WishOut:
    """Create the wish and queue a search for the book or for every missing volume.

    Without admin rights the permissions decide (403 otherwise), the wish waits for approval
    (``awaiting_approval``) unless approval is switched off in the settings or the user holds
    ``auto_approve``, and the limits apply (409 when one is reached). On behalf of someone
    (``requested_for``) the wish is theirs and needs neither approval nor fits their limits:
    whoever manages requests decided already.

    With ``follow`` the person the wish is for follows the series from now on; without a row
    in ``users`` (the API key) that is refused (400).

    With ``undoable`` (own requests of people who log in only) the request can be taken back
    for a moment (``/undo``): its first search and the messages about it wait a little.
    """
    on_behalf = body.requested_for is not None and body.requested_for != user.name
    undoable = body.undoable and not on_behalf and user.method is not AuthMethod.API_KEY
    if on_behalf:
        await _check_on_behalf(session, body, user)
    elif body.follow and user.method is AuthMethod.API_KEY:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Einer Serie folgen können nur angemeldete Personen"
        )
    requested_by = body.requested_for if on_behalf and body.requested_for else user.name
    limits = None
    if not user.is_admin:
        _check_permissions(body, user)
        if not on_behalf:
            limits = limits_for(await find_user(session, user.name), store.current.portal)
    needs_approval = (
        not on_behalf
        and not user.is_admin
        and store.current.portal.require_approval
        and not user.can(Permission.AUTO_APPROVE)
    )
    try:
        wish_id, to_search, unlocked = await _create(
            body,
            session,
            metadata,
            requested_by,
            needs_approval=needs_approval,
            created_by=user.name if on_behalf else None,
        )
    except AlreadyWishedError as exc:
        message = exc.portal if _portal(user) else str(exc)
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            WishConflict(message=message, wish_id=exc.wish_id).model_dump(),
        ) from None
    except (AlreadyOwnedError, UpgradeNotNeededError) as exc:
        conflict = WishConflict(message=str(exc), library_item_id=exc.library_item_id)
        raise HTTPException(status.HTTP_409_CONFLICT, conflict.model_dump()) from None
    except ProfileNotFoundError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    except (CatalogError, WishError) as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    except IntegrationError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
    if limits is not None:
        try:
            await check_limits(session, user.name, limits, added=len(to_search), now=utcnow())
        except LimitReachedError as exc:
            await session.rollback()
            conflict = WishConflict(message=str(exc), limit_reached=True)
            raise HTTPException(status.HTTP_409_CONFLICT, conflict.model_dump()) from None
    if body.monitor:
        await _monitor_series(session, wish_id, profile_id=body.quality_profile_id, by=user.name)
    created: dict[str, object] = {"undoable": True} if undoable else {}
    if body.follow:
        # Taking the request back stops following only if the request started it.
        created["follow_created"] = await _follow_series(session, wish_id, requested_by)
    if undoable and unlocked:
        created["unlocked"] = unlocked  # taking the request back takes these back too
    if created:
        await note_created(session, wish_id, created)
    delay = UNDO_GRACE if undoable else None
    # Volumes that are there already: the own account in Audiobookshelf shows them soon.
    await queue_request_tags(jobs, unlocked, session=session, delay=delay)
    # Same transaction: the searches exist exactly if the wish does. A single book waiting for
    # approval may be searched beforehand to approve it by itself (core.auto_approval).
    if not needs_approval:
        await pipeline.enqueue_search(to_search, session=session, delay=delay)
    else:
        wish = await session.get(Wish, wish_id)
        if wish is not None and wants_presearch(wish, store.current):
            await pipeline.enqueue_search([wish.id], session=session, delay=delay)
    await session.commit()
    return await _out(session, store, await _load(session, wish_id), user)


async def _check_on_behalf(session: AsyncSession, body: WishCreate, user: Principal) -> None:
    if not user.can(Permission.MANAGE_REQUESTS):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Im Namen anderer fragt nur an, wer Anfragen verwaltet"
        )
    if body.upgrade:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Upgrades gibt es nicht im Namen anderer"
        )
    if body.requested_for and await find_user(session, body.requested_for) is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"{body.requested_for} hat sich noch nie bei AudioARR angemeldet",
        )


def _check_permissions(body: WishCreate, user: Principal) -> None:
    def refuse(message: str) -> NoReturn:
        raise HTTPException(status.HTTP_403_FORBIDDEN, message)

    if not user.can(Permission.REQUEST):
        refuse(NOT_ALLOWED_TO_REQUEST)
    if (body.series_asin or body.series_id) and not user.can(Permission.REQUEST_SERIES):
        refuse("Du darfst keine ganzen Serien anfragen")
    if body.quality_profile_id is not None and not user.can(Permission.REQUEST_ADVANCED):
        refuse("Das Qualitätsprofil wählt ein Admin")
    if body.monitor and not user.can(Permission.REQUEST_ADVANCED):
        refuse("Serien überwacht nur ein Admin")
    if body.upgrade:
        refuse("Upgrades fragt nur ein Admin an")


async def _monitor_series(
    session: AsyncSession, wish_id: int, *, profile_id: int | None, by: str
) -> None:
    wish = await session.get(Wish, wish_id)
    series = await session.get(Series, wish.series_id) if wish and wish.series_id else None
    if series is not None:
        await set_series_monitoring(
            session, series, monitored=True, profile_id=profile_id, by=by, now=utcnow()
        )


async def _follow_series(session: AsyncSession, wish_id: int, login: str) -> bool:
    """``login`` follows the series of the new series wish (AP-182). Nothing is saved if that
    is not possible: the wish and the following belong together. ``True`` if the following
    starts now, ``False`` if it was there already."""
    wish = await session.get(Wish, wish_id)
    series = await session.get(Series, wish.series_id) if wish and wish.series_id else None
    person = await find_user(session, login)
    if series is None or person is None:
        await session.rollback()
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Einer Serie folgen können nur angemeldete Personen"
        )
    started = await find_follow(session, person, series.id) is None
    try:
        await follow_series(session, person, series, today=utcnow().date())
    except WatchlistError as exc:
        await session.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    return started


async def _create(
    body: WishCreate,
    session: AsyncSession,
    metadata: MetadataDep,
    requested_by: str,
    *,
    needs_approval: bool,
    created_by: str | None = None,
) -> tuple[int, list[int], list[int]]:
    """The new wish, the book wishes to search for (once approved) and the books a series
    request unlocked for the person (``core/library/unlocks.py``)."""
    if body.edition_asin is not None or body.book_id is not None:
        edition_id = None
        if body.edition_asin is not None:
            found = await metadata.get_edition(body.edition_asin)
            if found is None:
                raise HTTPException(
                    status.HTTP_404_NOT_FOUND, f"Audible kennt {body.edition_asin} nicht"
                )
            edition = await add_edition(session, found)
            book = edition.book
            edition_id = edition.id if body.pin_edition else None
        else:
            maybe_book = await session.get(Book, body.book_id)
            if maybe_book is None:
                raise HTTPException(status.HTTP_404_NOT_FOUND, f"Buch {body.book_id} gibt es nicht")
            book = maybe_book
        if body.upgrade:
            upgrade = await wish_upgrade(
                session, book, profile_id=body.quality_profile_id, requested_by=requested_by
            )
            return upgrade.id, [upgrade.id], []
        wish = await wish_book(
            session,
            book,
            profile_id=body.quality_profile_id,
            edition_id=edition_id,
            requested_by=requested_by,
            needs_approval=needs_approval,
            created_by=created_by,
            options=body.options,
        )
        return wish.id, [wish.id], []

    if body.series_asin is not None:
        found_series = await metadata.get_series(body.series_asin)
        if found_series is None:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, f"Audible kennt die Serie {body.series_asin} nicht"
            )
        series = await add_series(session, found_series)
    else:
        maybe_series = await session.get(Series, body.series_id)
        if maybe_series is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"Serie {body.series_id} gibt es nicht")
        series = maybe_series
    skip: set[int] = set()
    if body.skip_asins:
        wanted = {asin.strip().upper() for asin in body.skip_asins}
        skip = set(await session.scalars(select(Edition.book_id).where(Edition.asin.in_(wanted))))
    result = await wish_series(
        session,
        series,
        profile_id=body.quality_profile_id,
        requested_by=requested_by,
        needs_approval=needs_approval,
        skip_book_ids=skip,
        created_by=created_by,
        options=body.options,
    )
    return result.wish.id, [child.id for child in result.created], result.unlocked


@router.delete(
    "/{wish_id}",
    responses={status.HTTP_409_CONFLICT: {"model": WishConflict, "description": "not possible"}},
)
@for_users
async def cancel(
    wish_id: int, session: SessionDep, store: SettingsStoreDep, user: CurrentUserDep
) -> WishOut:
    """Cancel a wish. A series wish cancels all its open volumes.

    Without ``manage_requests`` only the own wish ("zurückziehen"), and only as long as
    nothing is downloaded: the wish and every volume wait for approval, wait for the search,
    are searched or were not found (``core.wishes.WITHDRAWABLE``). ``/restore`` takes it back
    for a moment.
    """
    wish = await _load(session, wish_id, user)
    manager = user.can(Permission.MANAGE_REQUESTS)
    if not manager and wish.requested_by != user.name:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Nur eigene Anfragen lassen sich zurückziehen"
        )
    if not manager and not withdrawable(wish):
        message = "Diese Anfrage lässt sich nicht mehr zurückziehen"
        raise HTTPException(status.HTTP_409_CONFLICT, WishConflict(message=message).model_dump())
    await cancel_wish(session, wish, by=user.name)
    await session.commit()
    return await _out(session, store, await _load(session, wish_id), user)


@router.post(
    "/{wish_id}/undo",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={status.HTTP_409_CONFLICT: {"model": WishConflict, "description": "too late"}},
)
@for_users
async def undo(wish_id: int, session: SessionDep, jobs: JobsDep, user: CurrentUserDep) -> Response:
    """Take back the own request right after making it ("Rückgängig", ``core/undo.py``): for
    30 seconds, while it and its volumes still wait and nothing is downloaded. The wish goes
    as if it was never made, with its volumes, their history and queued searches, and a
    series follow it started. 409 when that is no longer possible."""
    wish = await _load(session, wish_id, user)
    try:
        wish_ids = await undo_request(session, wish, by=user.name, now=utcnow())
    except UndoError as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT, WishConflict(message=str(exc)).model_dump()
        ) from None
    for target in wish_ids:
        await jobs.cancel_queued(search_key(target), session=session)
    # Checked after the writes above: a worker cannot start one of these searches any more
    # before the commit.
    if await searches_running(session, wish_ids):
        await session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, WishConflict(message=TOO_LATE).model_dump())
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{wish_id}/restore",
    responses={status.HTTP_409_CONFLICT: {"model": WishConflict, "description": "too late"}},
)
@for_users
async def restore(
    wish_id: int,
    session: SessionDep,
    store: SettingsStoreDep,
    pipeline: PipelineDep,
    user: CurrentUserDep,
) -> WishOut:
    """Take back the own withdrawal (``DELETE``) within 30 seconds, if it came before
    anything was downloaded: the wish and its volumes go back where they stood, and are
    searched again unless they wait for approval. The limits apply as to a new request (409
    with ``limit_reached``): the room the withdrawal freed may be taken meanwhile. 409 when
    that is no longer possible."""
    wish = await _load(session, wish_id, user)
    limits = None
    if not user.is_admin:
        limits = limits_for(await find_user(session, user.name), store.current.portal)
    try:
        to_search = await restore_wish(session, wish, by=user.name, limits=limits, now=utcnow())
    except UndoError as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT, WishConflict(message=str(exc)).model_dump()
        ) from None
    except LimitReachedError as exc:
        await session.rollback()
        conflict = WishConflict(message=str(exc), limit_reached=True)
        raise HTTPException(status.HTTP_409_CONFLICT, conflict.model_dump()) from None
    await pipeline.enqueue_search(to_search, session=session)
    await session.commit()
    return await _out(session, store, await _load(session, wish_id), user)


@router.post(
    "/{wish_id}/approve",
    responses={status.HTTP_409_CONFLICT: {"model": WishConflict, "description": "not possible"}},
)
@allow(Permission.MANAGE_REQUESTS)
async def approve(
    wish_id: int,
    session: SessionDep,
    store: SettingsStoreDep,
    pipeline: PipelineDep,
    user: CurrentUserDep,
) -> WishOut:
    """Approve the wish of a portal user and start the search (for a series every volume)."""
    wish = await _load(session, wish_id)
    try:
        to_search = await approve_wish(session, wish, by=user.name)
    except WishError as exc:
        conflict = WishConflict(message=str(exc), wish_id=wish.parent_id)
        raise HTTPException(status.HTTP_409_CONFLICT, conflict.model_dump()) from None
    await pipeline.enqueue_search(to_search, session=session)
    await session.commit()
    return await _out(session, store, await _load(session, wish_id), user)


@router.post(
    "/{wish_id}/reject",
    responses={status.HTTP_409_CONFLICT: {"model": WishConflict, "description": "not possible"}},
)
@allow(Permission.MANAGE_REQUESTS)
async def reject(
    wish_id: int,
    session: SessionDep,
    store: SettingsStoreDep,
    user: CurrentUserDep,
    body: WishRejection | None = None,
) -> WishOut:
    """Turn the wish of a portal user down. The reason is shown to them: the person gets the
    question "Geht gerade nicht" with it (``POST /questions`` with ``not_possible``)."""
    wish = await _load(session, wish_id)
    try:
        await turn_down(session, wish, by=user.name, reason=body.reason if body else None)
    except (WishError, QuestionError) as exc:
        conflict = WishConflict(message=str(exc), wish_id=wish.parent_id)
        raise HTTPException(status.HTTP_409_CONFLICT, conflict.model_dump()) from None
    await session.commit()
    return await _out(session, store, await _load(session, wish_id), user)


@router.post("/approve")
@allow(Permission.MANAGE_REQUESTS)
async def approve_many(
    body: WishIds, session: SessionDep, pipeline: PipelineDep, user: CurrentUserDep
) -> BulkResult:
    """Approve several wishes at once and start their searches (AP-181)."""
    done: list[int] = []
    failed: list[BulkFailure] = []
    to_search: list[int] = []
    for wish_id in dict.fromkeys(body.ids):
        wish = await session.get(Wish, wish_id)
        if wish is None:
            failed.append(BulkFailure(wish_id=wish_id, message=f"Wunsch {wish_id} gibt es nicht"))
            continue
        try:
            to_search += await approve_wish(session, wish, by=user.name)
        except WishError as exc:
            failed.append(BulkFailure(wish_id=wish_id, message=str(exc)))
            continue
        done.append(wish_id)
    if to_search:
        await pipeline.enqueue_search(to_search, session=session)
    await session.commit()
    return BulkResult(done=done, failed=failed)


@router.post("/reject")
@allow(Permission.MANAGE_REQUESTS)
async def reject_many(
    body: WishBulkRejection, session: SessionDep, user: CurrentUserDep
) -> BulkResult:
    """Turn several wishes down at once, all with the same optional reason (AP-181)."""
    done: list[int] = []
    failed: list[BulkFailure] = []
    for wish_id in dict.fromkeys(body.ids):
        wish = await session.get(Wish, wish_id)
        if wish is None:
            failed.append(BulkFailure(wish_id=wish_id, message=f"Wunsch {wish_id} gibt es nicht"))
            continue
        try:
            await turn_down(session, wish, by=user.name, reason=body.reason)
        except (WishError, QuestionError) as exc:
            failed.append(BulkFailure(wish_id=wish_id, message=str(exc)))
            continue
        done.append(wish_id)
    await session.commit()
    return BulkResult(done=done, failed=failed)


class _Refused(Exception):
    """One wish of a bulk action cannot be done; the message says why."""


async def _retry_one(session: AsyncSession, wish: Wish, user: Principal) -> tuple[str, int]:
    """Do what "Erneut versuchen" means for ``wish`` and say what to queue afterwards:
    ``("search", wish id)`` or ``("import", import id)``. Raises ``_Refused`` for a wish that
    needs a decision of its own."""
    if wish.series_id is not None:
        raise _Refused("Bei einer Serie die Bände einzeln erneut versuchen")
    if wish.status in RETRYABLE:
        try:
            await retry_wish(session, wish, by=user.name)
        except WishError as exc:
            raise _Refused(str(exc)) from None
        return "search", wish.id
    if wish.status is not WishStatus.NEEDS_ATTENTION:
        raise _Refused("Nur fehlgeschlagene und abgebrochene Wünsche und angehaltene Importe")
    if not user.is_admin:
        raise _Refused("Einen Import starten nur Admins neu")
    case = await case_of(session, wish)
    if case is None:
        raise _Refused("Hier gibt es nichts zu entscheiden")
    if case.reason is not Reason.IMPORT or case.job is None:
        raise _Refused("Der Download braucht eine Entscheidung auf der Wunschseite")
    if Option.RUN_AGAIN not in import_options(case.job):
        raise _Refused("Der Import braucht eine Entscheidung auf der Wunschseite")
    try:
        restart_import(session, case.job, by=user.name)
    except ImportDecisionError as exc:
        raise _Refused(str(exc)) from None
    return "import", case.job.id


@router.post("/retry")
@allow(Permission.MANAGE_REQUESTS)
async def retry_many(
    body: WishIds,
    session: SessionDep,
    pipeline: PipelineDep,
    runner: ImportRunnerDep,
    user: CurrentUserDep,
) -> BulkResult:
    """Try several wishes again at once: failed and cancelled book wishes are opened and
    searched, imports that stopped run again (admins; only those the "Erneut ausführen" of the
    wish page fits, not those that need a confirmed problem or a folder). Each wish on its own;
    the answer says which did not and why."""
    done: list[int] = []
    failed: list[BulkFailure] = []
    to_search: list[int] = []
    to_import: list[int] = []
    for wish_id in dict.fromkeys(body.ids):
        wish = await session.get(Wish, wish_id)
        if wish is None:
            failed.append(BulkFailure(wish_id=wish_id, message=f"Wunsch {wish_id} gibt es nicht"))
            continue
        try:
            queue, target = await _retry_one(session, wish, user)
        except _Refused as exc:
            failed.append(BulkFailure(wish_id=wish_id, message=str(exc)))
            continue
        (to_search if queue == "search" else to_import).append(target)
        done.append(wish_id)
    if to_search:
        await pipeline.enqueue_search(to_search, session=session)
    if to_import:
        await runner.enqueue(to_import, session=session)
    await session.commit()
    return BulkResult(done=done, failed=failed)


@router.post("/cancel")
@allow(Permission.MANAGE_REQUESTS)
async def cancel_many(
    body: WishBulkCancellation, session: SessionDep, user: CurrentUserDep
) -> BulkResult:
    """Cancel several wishes at once. Only with ``confirm``: the caller has asked.

    Only open wishes; one that waits for approval is approved or rejected instead (the person
    gets an answer then). Running downloads stay in the client, like with one wish. A cancelled
    wish can be tried again (``/retry``).
    """
    if not body.confirm:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Mehrere Wünsche abbrechen braucht confirm"
        )
    done: list[int] = []
    failed: list[BulkFailure] = []
    for wish_id in dict.fromkeys(body.ids):
        wish = await session.get(Wish, wish_id)
        if wish is None:
            failed.append(BulkFailure(wish_id=wish_id, message=f"Wunsch {wish_id} gibt es nicht"))
            continue
        if wish.status is WishStatus.AWAITING_APPROVAL:
            message = "Wartet auf Freigabe: freigeben oder absagen, damit die Person Bescheid weiß"
            failed.append(BulkFailure(wish_id=wish_id, message=message))
            continue
        if wish.status not in OPEN_STATUSES:
            message = "Der Wunsch ist nicht offen, es gibt nichts abzubrechen"
            failed.append(BulkFailure(wish_id=wish_id, message=message))
            continue
        await cancel_wish(session, wish, by=user.name)
        done.append(wish_id)
    await session.commit()
    return BulkResult(done=done, failed=failed)


@router.post(
    "/{wish_id}/fallback",
    responses={
        status.HTTP_409_CONFLICT: {"model": WishConflict, "description": "no suggestion waits"}
    },
)
async def decide_fallback(
    wish_id: int,
    body: FallbackDecision,
    session: SessionDep,
    pipeline: PipelineDep,
    store: SettingsStoreDep,
    user: CurrentUserDep,
) -> WishOut:
    """Accept or decline the edition in the fallback language that the language model
    suggested for a wish (``fallback.state`` ``suggested``). Admins only.

    Accepted, it is searched whenever the wished book finds no release, starting now, and the
    wish becomes a wish for it when one of its releases is downloaded.
    """
    wish = await _load(session, wish_id)
    try:
        if body.accept:
            await accept_fallback(session, wish, by=user.name)
        else:
            await decline_fallback(session, wish, by=user.name)
    except FallbackError as exc:
        conflict = WishConflict(message=str(exc), wish_id=wish.id)
        raise HTTPException(status.HTTP_409_CONFLICT, conflict.model_dump()) from None
    if body.accept and wish.status in (WishStatus.PENDING, WishStatus.NOT_FOUND):
        await pipeline.enqueue_search([wish.id], session=session)
    await session.commit()
    return await _out(session, store, await _load(session, wish_id), user)


@router.get("/{wish_id}/choices")
@allow(Permission.MANAGE_REQUESTS)
async def choices(wish_id: int, session: SessionDep) -> WishChoices:
    """Editions of the book and quality profiles, for changing the wish before approval."""
    wish = await _load(session, wish_id)
    editions: Sequence[Edition] = []
    if wish.book_id is not None and wish.series_id is None:
        editions = list(
            await session.scalars(
                select(Edition)
                .where(Edition.book_id == wish.book_id)
                .order_by(Edition.release_date.desc().nulls_last(), Edition.id)
            )
        )
    profiles = await session.scalars(
        select(QualityProfile).order_by(QualityProfile.is_default.desc(), QualityProfile.name)
    )
    return WishChoices(
        editions=[EditionOut.model_validate(edition) for edition in editions],
        quality_profiles=[
            ProfileChoice(id=profile.id, name=profile.name, is_default=profile.is_default)
            for profile in profiles
        ],
    )


@router.patch(
    "/{wish_id}",
    responses={
        status.HTTP_409_CONFLICT: {
            "model": WishConflict,
            "description": "not awaiting approval, or the other book is owned or wished",
        },
        status.HTTP_502_BAD_GATEWAY: {"description": "metadata provider failed"},
    },
)
@allow(Permission.MANAGE_REQUESTS)
async def change(
    wish_id: int,
    body: WishEdit,
    session: SessionDep,
    metadata: MetadataDep,
    store: SettingsStoreDep,
    user: CurrentUserDep,
) -> WishOut:
    """Change a wish that waits for approval (AP-181): another book, for example in the other
    language, an edition, the quality profile, the wished version or narrator. The history
    records what changed."""
    wish = await _load(session, wish_id)
    if wish.parent_id is None and wish.status is not WishStatus.AWAITING_APPROVAL:
        conflict = WishConflict(message="Der Wunsch wartet nicht auf eine Freigabe")
        raise HTTPException(status.HTTP_409_CONFLICT, conflict.model_dump())
    sent = body.model_fields_set
    book: Book | None = None
    edition_id: int | Literal[Keep.KEEP] | None = body.edition_id if "edition_id" in sent else KEEP
    profile_id = body.quality_profile_id if "quality_profile_id" in sent else KEEP
    version = body.wanted_version if "wanted_version" in sent else KEEP
    narrator = body.wanted_narrator if "wanted_narrator" in sent else KEEP
    try:
        if body.edition_asin is not None:
            found = await metadata.get_edition(body.edition_asin)
            if found is None:
                raise HTTPException(
                    status.HTTP_404_NOT_FOUND, f"Audible kennt {body.edition_asin} nicht"
                )
            edition = await add_edition(session, found)
            book = edition.book
            if body.pin_edition:
                edition_id = edition.id
        await change_awaiting_wish(
            session,
            wish,
            book=book,
            edition_id=edition_id,
            profile_id=profile_id,
            version=version,
            narrator=narrator,
            by=user.name,
        )
    except NotAwaitingApprovalError as exc:
        conflict = WishConflict(message=str(exc), wish_id=wish.parent_id)
        raise HTTPException(status.HTTP_409_CONFLICT, conflict.model_dump()) from None
    except AlreadyWishedError as exc:
        conflict = WishConflict(message=str(exc), wish_id=exc.wish_id)
        raise HTTPException(status.HTTP_409_CONFLICT, conflict.model_dump()) from None
    except AlreadyOwnedError as exc:
        conflict = WishConflict(message=str(exc), library_item_id=exc.library_item_id)
        raise HTTPException(status.HTTP_409_CONFLICT, conflict.model_dump()) from None
    except (CatalogError, WishError) as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    except IntegrationError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
    await session.commit()
    return await _out(session, store, await _load(session, wish_id), user)


@router.post(
    "/{wish_id}/retry",
    responses={status.HTTP_409_CONFLICT: {"model": WishConflict, "description": "not possible"}},
)
@allow(Permission.MANAGE_REQUESTS)
async def retry(
    wish_id: int,
    session: SessionDep,
    store: SettingsStoreDep,
    pipeline: PipelineDep,
    user: CurrentUserDep,
) -> WishOut:
    """Open a failed or cancelled book wish again and search for it."""
    wish = await _load(session, wish_id)
    try:
        await retry_wish(session, wish, by=user.name)
    except AlreadyWishedError as exc:
        conflict = WishConflict(message=str(exc), wish_id=exc.wish_id)
        raise HTTPException(status.HTTP_409_CONFLICT, conflict.model_dump()) from None
    except AlreadyOwnedError as exc:
        conflict = WishConflict(message=str(exc), library_item_id=exc.library_item_id)
        raise HTTPException(status.HTTP_409_CONFLICT, conflict.model_dump()) from None
    except WishError as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT, WishConflict(message=str(exc)).model_dump()
        ) from None
    await pipeline.enqueue_search([wish.id], session=session)
    await session.commit()
    return await _out(session, store, await _load(session, wish_id), user)


class NotifyIn(BaseModel):
    notify: bool


@router.put("/{wish_id}/notify")
@for_users
async def set_notify_me(
    wish_id: int,
    body: NotifyIn,
    session: SessionDep,
    store: SettingsStoreDep,
    user: CurrentUserDep,
) -> WishOut:
    """Switch "notify me" for this request on or off (AP-192). Volumes switch their series."""
    wish = await _load(session, wish_id, user)
    root = wish if wish.parent_id is None else await _load(session, wish.parent_id)
    await set_notify(session, await own_user(session, user), root, notify=body.notify)
    await session.commit()
    return await _out(session, store, await _load(session, root.id), user)
