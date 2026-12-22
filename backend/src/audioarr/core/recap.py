"""The recap "Seit deinem letzten Besuch" of the request app: what happened to the own requests
since the person last looked.

One entry per request, in this order (the idea page: first the nice thing, then what needs the
person, then progress, then new things), within a kind the newest first, at most
``MAX_ITEMS``:

- ``ready``: a book of the request arrived (imported or found in the library) and the request
  is fulfilled. Also for requests of others the person follows ("Benachrichtige mich").
- ``question``: a question waits for the person (``core/questions.py``). Not bound to the last
  visit: it comes back until it is answered.
- ``progress``: an admin approved it, a release is being loaded, imported or converted.
- ``not_found``: the search found nothing (``wish.not_found``, ``core/hermes/reports.py``) and
  still looks.
- ``offer``: a new volume of a series the person requested from came out. Not for a series the
  person follows (that requests new volumes by itself), nor for a volume that is owned,
  requested, on the watchlist or turned down ("Nein, danke", stored like "Nicht interessiert"
  of the AI row).

The last visit is ``users.recap_seen_at`` (one per account, ``mark_seen``), at most
``MAX_AGE`` back.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from enum import StrEnum

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, selectinload

from audioarr.core.catalog import is_omnibus_position, page_asin
from audioarr.core.hermes.reports import NOT_FOUND_EVENT
from audioarr.core.notifications.summary import ARRIVED_EVENTS
from audioarr.core.progress import RequestProgress, Stage, request_progress
from audioarr.core.question_state import still_open
from audioarr.core.questions import question_load_options, questions_of
from audioarr.core.settings import AppSettings
from audioarr.core.wishes import owned_elsewhere
from audioarr.db.models import (
    Book,
    BookAuthor,
    DismissedRecommendation,
    HistoryEvent,
    LibraryItem,
    QuestionState,
    Series,
    SeriesBook,
    SeriesFollow,
    User,
    WatchlistItem,
    Wish,
    WishFollower,
    WishQuestion,
    WishStatus,
)

MAX_AGE = timedelta(days=30)
"""The recap looks back at most this far, also for someone who never looked."""

MAX_ITEMS = 20

PROGRESS_EVENTS = frozenset(
    {"wish.approved", "release.grabbed", "download.completed", "import.transferred"}
)
"""What moves a request on towards "Bereit zum Hören"."""

_WORKING = frozenset({Stage.SEARCHING, Stage.DOWNLOADING, Stage.IMPORTING, Stage.CONVERTING})


class RecapKind(StrEnum):
    READY = "ready"
    QUESTION = "question"
    PROGRESS = "progress"
    NOT_FOUND = "not_found"
    OFFER = "offer"


_ORDER = tuple(RecapKind)


@dataclass(slots=True)
class Offer:
    """A new volume of a series the person requested from."""

    book: Book
    series: Series
    position: str | None
    requested: str
    """What the person requested from the series: a book title or the series name."""


@dataclass(slots=True)
class RecapEntry:
    kind: RecapKind
    occurred_at: datetime
    wish: Wish | None = None
    """The request (the series wish for a volume). ``None`` for an offer."""
    book_id: int | None = None
    """The book the entry shows: the volume that arrived or moved, the book offered."""
    mine: bool = True
    """``False``: a request of someone else the person follows."""
    question: WishQuestion | None = None
    offer: Offer | None = None

    @property
    def key(self) -> str:
        """Stable while the entry means the same thing, for "seen" in the app."""
        if self.question is not None:
            return f"question:{self.question.id}"
        if self.offer is not None:
            return f"offer:{self.offer.book.id}"
        return f"{self.kind}:{self.wish.id if self.wish is not None else self.book_id}"


def recap_since(user: User, *, now: datetime) -> datetime:
    """Where the recap starts: the last time the person looked, at most ``MAX_AGE`` back."""
    start = user.recap_seen_at or user.created_at or now
    return max(start, now - MAX_AGE)


def mark_seen(user: User, until: datetime, *, now: datetime) -> None:
    """The person saw the recap up to ``until``: it starts there next time. Never goes back,
    never into the future."""
    seen = min(until, now)
    if user.recap_seen_at is None or seen > user.recap_seen_at:
        user.recap_seen_at = seen


@dataclass(slots=True)
class Recap:
    entries: list[RecapEntry]
    progress: dict[int, RequestProgress]
    """Of the requests of ``entries`` and their volumes, by wish id."""


async def build_recap(
    session: AsyncSession, user: User, *, settings: AppSettings, since: datetime, now: datetime
) -> Recap:
    """What happened since ``since``, ordered and cut to ``MAX_ITEMS``."""
    today = now.date()
    ready = await _ready(session, user, since=since, now=now)
    asking = await _questions(session, user, today=today)
    moving = await _moving(session, user, since=since, now=now)
    requests = await _load(
        session,
        {entry.wish.id for entry in (*ready, *asking) if entry.wish is not None}
        | {request.wish_id for request in moving},
    )
    progress = await request_progress(session, list(requests.values()), settings=settings, now=now)
    entries = [*ready, *asking]
    for request in moving:
        wish, found = requests.get(request.wish_id), progress.get(request.wish_id)
        if wish is None or found is None or found.stage not in _WORKING:
            continue
        if request.not_found is not None and found.stage is Stage.SEARCHING:
            at, book_id = request.not_found
            entries.append(RecapEntry(RecapKind.NOT_FOUND, at, wish, book_id))
        elif request.moved is not None:
            at, book_id = request.moved
            entries.append(RecapEntry(RecapKind.PROGRESS, at, wish, book_id))
        elif request.not_found is not None:
            # Nothing found for some volumes while others are on their way since before.
            entries.append(RecapEntry(RecapKind.PROGRESS, request.not_found[0], wish, None))
    entries += await _offers(session, user, since=since, today=today)
    return Recap(_ordered(entries), progress)


async def _load(session: AsyncSession, ids: Iterable[int]) -> dict[int, Wish]:
    """Requests with what ``request_progress`` reads."""
    wanted = list(ids)
    if not wanted:
        return {}
    rows = await session.scalars(
        select(Wish)
        .where(Wish.id.in_(wanted))
        .options(
            selectinload(Wish.book),
            selectinload(Wish.series),
            selectinload(Wish.children).selectinload(Wish.book),
        )
    )
    return {wish.id: wish for wish in rows}


def step_of(progress: RequestProgress | None) -> int | None:
    """Where the request stands in "Du fragst an / Ein Admin gibt frei / AudioARR besorgt es /
    Du hörst es"."""
    if progress is None:
        return None
    if progress.stage is Stage.AWAITING_APPROVAL:
        return 2
    if progress.stage in _WORKING:
        return 3
    if progress.stage is Stage.AVAILABLE:
        return 4
    return None


def _ordered(entries: Iterable[RecapEntry]) -> list[RecapEntry]:
    """By kind, then newest first; one entry per request, the first kind wins."""
    ranked = sorted(entries, key=lambda entry: (_ORDER.index(entry.kind), -_stamp(entry)))
    kept: list[RecapEntry] = []
    requests: set[int] = set()
    books: set[int] = set()
    for entry in ranked:
        if entry.wish is not None:
            if entry.wish.id in requests:
                continue
            requests.add(entry.wish.id)
        elif entry.book_id is not None:
            if entry.book_id in books:
                continue
            books.add(entry.book_id)
        kept.append(entry)
    return kept[:MAX_ITEMS]


def _stamp(entry: RecapEntry) -> float:
    at = entry.occurred_at
    return (at if at.tzinfo else at.replace(tzinfo=UTC)).timestamp()


# --- the kinds -----------------------------------------------------------------------------


async def _ready(
    session: AsyncSession, user: User, *, since: datetime, now: datetime
) -> list[RecapEntry]:
    rows = (
        await session.execute(
            select(HistoryEvent.wish_id, HistoryEvent.book_id, HistoryEvent.occurred_at)
            .where(
                HistoryEvent.event_type.in_(ARRIVED_EVENTS),
                HistoryEvent.occurred_at > since,
                HistoryEvent.occurred_at <= now,
                HistoryEvent.wish_id.is_not(None),
            )
            .order_by(HistoryEvent.id.desc())
        )
    ).all()
    if not rows:
        return []
    wishes = {
        wish.id: wish
        for wish in await session.scalars(
            select(Wish)
            .where(Wish.id.in_({wish_id for wish_id, _, _ in rows}))
            .options(selectinload(Wish.parent))
        )
    }
    followed = set(
        await session.scalars(
            select(WishFollower.wish_id).where(
                WishFollower.user_id == user.id, WishFollower.notify.is_(True)
            )
        )
    )
    found: dict[int, RecapEntry] = {}
    for wish_id, book_id, at in rows:
        wish = wishes.get(wish_id) if wish_id is not None else None
        if wish is None or wish.replaces_item_id is not None:
            continue  # gone, or a better release of a book that was there already
        if wish.status is not WishStatus.FULFILLED:
            continue
        root = wish.parent if wish.parent is not None else wish
        mine = user.login in (root.requested_by, wish.requested_by)
        if root.id in found or not (mine or root.id in followed):
            continue
        found[root.id] = RecapEntry(RecapKind.READY, at, root, book_id or wish.book_id, mine)
    return list(found.values())


async def _questions(session: AsyncSession, user: User, *, today: date) -> list[RecapEntry]:
    rows = await questions_of(
        session,
        login=user.login,
        states=[QuestionState.OPEN],
        options=question_load_options(),
    )
    found: dict[int, RecapEntry] = {}
    for question in reversed(rows):  # the oldest open question of a request first
        wish = question.wish
        if not still_open(question, wish, today=today):
            continue
        root = wish.parent if wish.parent is not None else wish
        if root.id in found:
            continue
        found[root.id] = RecapEntry(
            RecapKind.QUESTION, question.asked_at, root, wish.book_id, question=question
        )
    return list(found.values())


@dataclass(frozen=True, slots=True)
class _Moving:
    wish_id: int
    """The request."""
    moved: tuple[datetime, int | None] | None
    """When it last moved on, and the book of that event (the volume that moved)."""
    not_found: tuple[datetime, int | None] | None
    """When nothing was found, and the book of that event (``None`` for a series)."""


async def _moving(
    session: AsyncSession, user: User, *, since: datetime, now: datetime
) -> list[_Moving]:
    """Own requests with progress or "nothing found" since ``since``. Only the first
    ``wish.not_found`` of a request counts: a later one is written for the chat agent only
    (``core/hermes/reports.py``). Withdrawn and turned down requests are left out by their
    progress."""
    volume = aliased(Wish)
    root = aliased(Wish)
    first_not_found = (
        select(func.min(HistoryEvent.id))
        .where(HistoryEvent.event_type == NOT_FOUND_EVENT, HistoryEvent.wish_id.is_not(None))
        .group_by(HistoryEvent.wish_id)
    )
    rows = (
        await session.execute(
            select(
                root.id,
                HistoryEvent.event_type,
                HistoryEvent.occurred_at,
                func.coalesce(HistoryEvent.book_id, volume.book_id),
            )
            .select_from(HistoryEvent)
            .join(volume, volume.id == HistoryEvent.wish_id)
            .join(root, root.id == func.coalesce(volume.parent_id, volume.id))
            .where(
                or_(
                    HistoryEvent.event_type.in_(PROGRESS_EVENTS),
                    HistoryEvent.id.in_(first_not_found),
                ),
                HistoryEvent.occurred_at > since,
                HistoryEvent.occurred_at <= now,
                root.requested_by == user.login,
                root.replaces_item_id.is_(None),
            )
            .order_by(HistoryEvent.id.desc())
        )
    ).all()
    moved: dict[int, tuple[datetime, int | None]] = {}
    not_found: dict[int, tuple[datetime, int | None]] = {}
    for root_id, event_type, at, book_id in rows:
        target = not_found if event_type == NOT_FOUND_EVENT else moved
        target.setdefault(root_id, (at, book_id))  # the newest first
    return [
        _Moving(root_id, moved.get(root_id), not_found.get(root_id))
        for root_id in dict.fromkeys([*moved, *not_found])
    ]


async def _offers(
    session: AsyncSession, user: User, *, since: datetime, today: date
) -> list[RecapEntry]:
    requested = await _requested_series(session, user.login)
    if not requested:
        return []
    followed = set(
        await session.scalars(select(SeriesFollow.series_id).where(SeriesFollow.user_id == user.id))
    )
    series_ids = [series_id for series_id in requested if series_id not in followed]
    if not series_ids:
        return []
    rows = (
        await session.execute(
            select(Book, SeriesBook)
            .join(SeriesBook, SeriesBook.book_id == Book.id)
            .where(
                SeriesBook.series_id.in_(series_ids),
                Book.release_date.is_not(None),
                Book.release_date > since.date(),
                Book.release_date <= today,
            )
            .options(
                selectinload(Book.editions),
                selectinload(Book.author_links).selectinload(BookAuthor.author),
                selectinload(SeriesBook.series),
            )
            .order_by(Book.release_date.desc(), Book.id)
        )
    ).all()
    candidates = [
        (book, link)
        for book, link in rows
        if not is_omnibus_position(link.position) and page_asin(book.editions) is not None
    ]
    if not candidates:
        return []
    ids = [book.id for book, _ in candidates]
    taken = set(
        await session.scalars(
            select(Wish.book_id).where(
                Wish.book_id.in_(ids),
                (Wish.status.not_in((WishStatus.CANCELLED, WishStatus.REJECTED)))
                | (Wish.requested_by == user.login),
            )
        )
    )
    taken |= set(
        await session.scalars(
            select(LibraryItem.book_id).where(
                LibraryItem.book_id.in_(ids), LibraryItem.is_missing.is_(False)
            )
        )
    )
    taken |= set(
        await session.scalars(
            select(WatchlistItem.book_id).where(
                WatchlistItem.user_id == user.id, WatchlistItem.book_id.in_(ids)
            )
        )
    )
    taken |= set(await owned_elsewhere(session, [book for book, _ in candidates]))
    dismissed = set(
        await session.scalars(
            select(DismissedRecommendation.asin).where(DismissedRecommendation.user_id == user.id)
        )
    )
    found: list[RecapEntry] = []
    seen: set[int] = set()
    for book, link in candidates:
        if book.id in taken or book.id in seen:
            continue
        if any(edition.asin in dismissed for edition in book.editions if edition.asin):
            continue
        seen.add(book.id)
        found.append(
            RecapEntry(
                RecapKind.OFFER,
                _midnight(book.release_date or today),
                book_id=book.id,
                offer=Offer(book, link.series, link.position, requested[link.series_id]),
            )
        )
    return found


async def _requested_series(session: AsyncSession, login: str) -> dict[int, str]:
    """Series the person requested from, with what they requested last: a series wish (its
    name) or a book of the series (its title). Withdrawn and turned down requests count
    not."""
    alive = Wish.status.not_in((WishStatus.CANCELLED, WishStatus.REJECTED))
    found: dict[int, tuple[datetime, str]] = {}
    for series_id, name, created in await session.execute(
        select(Wish.series_id, Series.name, Wish.created_at)
        .join(Series, Series.id == Wish.series_id)
        .where(Wish.requested_by == login, Wish.parent_id.is_(None), alive)
    ):
        if series_id is not None:
            _keep(found, series_id, created, name)
    for series_id, title, created in await session.execute(
        select(SeriesBook.series_id, Book.title, Wish.created_at)
        .join(Book, Book.id == Wish.book_id)
        .join(SeriesBook, SeriesBook.book_id == Book.id)
        .where(Wish.requested_by == login, Wish.parent_id.is_(None), alive)
    ):
        _keep(found, series_id, created, title)
    return {series_id: title for series_id, (_, title) in found.items()}


def _keep(found: dict[int, tuple[datetime, str]], series_id: int, at: datetime, title: str) -> None:
    if series_id not in found or at > found[series_id][0]:
        found[series_id] = (at, title)


def _midnight(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=UTC)
