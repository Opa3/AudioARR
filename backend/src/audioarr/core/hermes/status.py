"""The tools that tell the agent where things stand: the requests, one title, the downloads, what
is new, what comes out soon, and whether the services answer.

They only read what AudioARR knows anyway: its requests and downloads, the library, the release
calendar (``core/discover/calendar.py``) and the health checks of the system page
(``core/system/checks.py``). Filmarr has the same tools for films and series
(``docs/hermes.md``), with the same names and the same shape of answers.

``get_status`` lets the agent follow a request it asked about (``follow.py``): from then on it
hears what becomes of it (``reports.py``).

For a person who may only request (``caller.py``) the requests and downloads are only their
own, the agent follows nothing for them, and messages meant for an admin stay out.
"""

import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal

from pydantic import Field
from sqlalchemy import ColumnElement, and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import InstrumentedAttribute, aliased, selectinload

from audioarr.core.discover.calendar import CalendarEntry, CalendarRequest, Reason, load_calendar
from audioarr.core.discover.rows import book_options, viewer_of
from audioarr.core.downloads import ACTIVE_STAGES, CLIENT_NAMES
from audioarr.core.ebooks.people import followers_of
from audioarr.core.ebooks.requests import OPEN_STATUSES as OPEN_EBOOKS
from audioarr.core.hermes.base import Args, NoArgs, ToolError, ToolSpec, compact, iso
from audioarr.core.hermes.caller import Caller, current_caller
from audioarr.core.hermes.deletion import deletes
from audioarr.core.hermes.ebooks import (
    ebook_label,
    ebook_url,
    ebook_view,
    moves_on,
    shown_requester,
    visible_ebooks,
)
from audioarr.core.hermes.follow import follow, follow_ebook
from audioarr.core.hermes.texts import day, duration, label, listing, percent, say
from audioarr.core.hermes.words import quoted
from audioarr.core.library.links import book_links
from audioarr.core.library.unlocks import locked_books
from audioarr.core.progress import Hint, RequestProgress, Stage, request_progress
from audioarr.core.service_names import SERVICE_NAMES
from audioarr.core.settings import AppSettings, HermesLanguage, HermesSettings, SettingsStore
from audioarr.core.system.checks import CheckStatus, HealthReport
from audioarr.core.system.outages import service_states
from audioarr.core.types import Language
from audioarr.core.users import can_request, find_user
from audioarr.core.wishes import OPEN_STATUSES
from audioarr.db.models import (
    Author,
    Book,
    BookAuthor,
    Download,
    DownloadStage,
    EbookRequest,
    EbookStatus,
    LibraryItem,
    Series,
    SeriesBook,
    Wish,
    WishStatus,
)
from audioarr.db.text import fold

PROBLEMS = (WishStatus.NEEDS_ATTENTION, WishStatus.FAILED)
MAX_DETAIL = 200
"""The words of a service about a problem are cut there."""
_ARRIVALS = 500
"""Library items read at most for ``whats_new``: a first scan of a library adds thousands."""
_CANDIDATES = 40
_SEVERAL = 10
"""Titles named at most when a name fits several."""

_NEEDED = frozenset({"prowlarr", "qbittorrent", "sabnzbd", "audiobookshelf"})
"""Named when they are not set up; the others are extras."""

_QUEUE_ORDER = (
    "downloading",
    "stalled",
    "importing",
    "converting",
    "import_blocked",
    "queued",
    "paused",
)
_DOWNLOAD_STATES = {
    DownloadStage.PENDING: "queued",
    DownloadStage.QUEUED: "queued",
    DownloadStage.DOWNLOADING: "downloading",
    DownloadStage.CHECKING: "downloading",
    DownloadStage.STALLED: "stalled",
    DownloadStage.PAUSED: "paused",
}

type Kind = Literal["audiobook", "ebook"]
type Health = Callable[[], Awaitable[HealthReport]]
type Summaries = Callable[[AsyncSession, Sequence[Wish]], Awaitable[list[dict[str, Any]]]]
"""The requests as every tool shows them (``HermesTools._summaries``)."""


# ---------------------------------------------------------------------------- arguments


class ListArgs(Args):
    filter: Literal["open", "problems", "all"] = Field(
        default="open",
        description=(
            "open: still being worked on. problems: need a person. all: also finished, "
            "cancelled and rejected ones."
        ),
    )
    query: str | None = Field(
        default=None, max_length=200, description="Only requests matching this title or author."
    )
    kind: Kind | None = Field(default=None, description="Only audiobooks or only e-books.")
    limit: int = Field(default=10, ge=1, le=50, description="How many requests at most.")


class StatusArgs(Args):
    query: str = Field(
        min_length=2,
        max_length=200,
        description="Name of the book or series as the person said it, also with its author.",
    )
    language: Literal["de", "en"] | None = Field(
        default=None, description="Only the edition in this language, if the person named one."
    )


class QueueArgs(Args):
    limit: int = Field(default=20, ge=1, le=50, description="How many downloads at most.")


class NewArgs(Args):
    days: int = Field(default=7, ge=1, le=60, description="How many days back.")
    kind: Kind | None = Field(default=None, description="Only audiobooks or only e-books.")
    limit: int = Field(default=15, ge=1, le=50, description="How many titles at most.")


class ComingArgs(Args):
    days: int = Field(default=14, ge=1, le=60, description="How many days ahead.")
    language: Literal["de", "en"] | None = Field(
        default=None,
        description=(
            "Only books in this language. Leave out for the person's own language, plus what is "
            "requested in the other one."
        ),
    )
    limit: int = Field(default=20, ge=1, le=50, description="How many books at most.")


LIST_SPEC = ToolSpec(
    name="list_requests",
    title="List requests",
    description=(
        "List the requests with where each stands, newest first: what is still open, what "
        "has a problem, or everything. total says how many there are. E-book requests stand in "
        "ebooks, with numbers of their own (ebook_request_id). Use it for 'what did I "
        "request?' or 'what is still missing?'."
    ),
    arguments=ListArgs,
    read_only=True,
)
STATUS_TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="get_status",
        title="Where a title stands",
        description=(
            "Where one audiobook, series or e-book stands, by its name: in the library (with the "
            "link), requested (stage, download progress, a problem, an open question) or "
            "unknown. If several titles fit, the answer lists them with where each stands: ask "
            "which one is meant. Only when the text of an answer says that AudioARR will report "
            "does it tell the agent on its own what becomes of a title; without that, look "
            "again when the person asks. Do not poll."
        ),
        arguments=StatusArgs,
        read_only=True,
    ),
    ToolSpec(
        name="queue",
        title="What is downloading",
        description=(
            "What AudioARR is downloading, filing into the library or converting right now, "
            "across qBittorrent and SABnzbd: progress, time left, and what is stuck."
        ),
        arguments=QueueArgs,
        read_only=True,
    ),
    ToolSpec(
        name="whats_new",
        title="New in Audiobookshelf",
        description=(
            "Audiobooks that arrived in the library in the last days (default 7), newest first, "
            "with the link into Audiobookshelf, and e-books that arrived."
        ),
        arguments=NewArgs,
        read_only=True,
    ),
    ToolSpec(
        name="whats_coming",
        title="Coming soon",
        description=(
            "Audiobooks that come out in the next days (default 14) and concern the library: "
            "requested ones, the next volumes of its series, books of authors it watches. "
            "automatic true: AudioARR fetches it by itself on the release day."
        ),
        arguments=ComingArgs,
        read_only=True,
    ),
    ToolSpec(
        name="service_status",
        title="State of the services",
        description=(
            "Whether Prowlarr, the download clients and Audiobookshelf are reachable, as "
            "AudioARR checks them now. Use it when something does not seem to work or the "
            "person asks whether everything is running."
        ),
        arguments=NoArgs,
        read_only=True,
    ),
)


# ------------------------------------------------------------------------------ sentences


def wish_label(language: HermesLanguage, wish: Wish) -> str:
    """``„Dune“ von Frank Herbert`` or ``„Das Rad der Zeit“ (Serie)``."""
    if wish.book is not None:
        return book_label(language, wish.book)
    name = wish.series.name if wish.series is not None else f"#{wish.id}"
    return say(language, "label.series", title=quoted(name))


def book_label(language: HermesLanguage, book: Book) -> str:
    return label(language, book.title, [link.author.name for link in book.author_links])


def progress_phrase(language: HermesLanguage, progress: RequestProgress) -> str:
    """Where a request stands, as the end of a sentence: ``lädt (45 %)``."""
    volumes = progress.volumes
    if volumes is not None and progress.stage not in (
        Stage.AWAITING_APPROVAL,
        Stage.REJECTED,
        Stage.CANCELLED,
    ):
        return listing(
            language,
            [
                say(language, "volumes", available=volumes.available, total=volumes.total),
                *(
                    say(language, f"volumes.{key}", count=count)
                    for key, count in (
                        ("downloading", volumes.downloading),
                        ("searching", volumes.searching),
                        ("problems", volumes.problems),
                    )
                    if count
                ),
            ],
        )
    share = progress.percent or 0
    if progress.hint in (Hint.ADMIN_CHECKING, Hint.FAILED, Hint.QUEUED):
        return say(language, f"hint.{progress.hint.value}")
    if progress.hint in (Hint.PAUSED, Hint.STALLED):
        return say(language, f"hint.{progress.hint.value}", percent=share)
    if progress.stage is Stage.SEARCHING and progress.hint is Hint.WAITING_FOR_RELEASE:
        if progress.release_date is not None:
            return say(
                language,
                "stage.searching.waiting_for_release",
                date=day(language, progress.release_date),
            )
    elif progress.stage is Stage.SEARCHING and progress.hint is not None:
        return say(language, f"stage.searching.{progress.hint.value}")
    if progress.stage is Stage.DOWNLOADING and progress.percent is not None:
        if progress.eta_seconds:
            return say(
                language,
                "stage.downloading.eta",
                percent=share,
                eta=duration(language, progress.eta_seconds),
            )
        return say(language, "stage.downloading.percent", percent=share)
    return say(language, f"stage.{progress.stage.value}")


def progress_sentence(language: HermesLanguage, wish: Wish, progress: RequestProgress) -> str:
    title = wish_label(language, wish)
    phrase = progress_phrase(language, progress)
    if progress.volumes is not None and phrase[:1].isdigit():
        return f"{title}: {phrase}."
    return say(language, "state", title=title, state=phrase)


def cut(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= MAX_DETAIL else text[: MAX_DETAIL - 1].rstrip() + "…"


def sentence(text: str) -> str:
    """With a capital letter at the start and a full stop at the end."""
    text = f"{text[:1].upper()}{text[1:]}"
    return text if text.endswith((".", "!", "?", "…")) else f"{text}."


# ---------------------------------------------------------------------------------- tools


@dataclass(frozen=True)
class _Target:
    """Something a name may mean: a book, a series request or an e-book request."""

    name: str
    """Compared with what the person said."""
    book: Book | None = None
    wish: Wish | None = None
    """The request for it: an open one, else the newest."""
    ebook: EbookRequest | None = None
    owned: bool = False


class StatusTools:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings_store: SettingsStore,
        summaries: Summaries,
        health: Health | None,
        clock: Callable[[], datetime],
    ) -> None:
        self._sessions = session_factory
        self._store = settings_store
        self._summaries = summaries
        self._health = health
        self._clock = clock

    @property
    def _settings(self) -> AppSettings:
        return self._store.current

    @property
    def _hermes(self) -> HermesSettings:
        return self._store.current.hermes

    @property
    def _language(self) -> HermesLanguage:
        return self._store.current.hermes.language

    def _say(self, key: str, **params: Any) -> str:
        return say(self._language, key, **params)

    # --- list_requests ---------------------------------------------------------------------

    async def list_requests(self, args: ListArgs) -> dict[str, Any]:
        caller = current_caller()
        query = (args.query or "").strip()
        requests: list[dict[str, Any]] = []
        ebooks: list[dict[str, Any]] = []
        total = ebooks_total = 0
        async with self._sessions() as session:
            if args.kind != "ebook":
                requests, total = await self._requests(session, args, query, caller)
            if args.kind != "audiobook":
                ebooks, ebooks_total = await self._ebook_requests(session, args, query, caller)
        sentences = [self._say("requests.own", name=caller.name)] if caller.only_own else []
        if not requests and not ebooks:
            sentences.append(
                self._say("requests.none.query", query=query)
                if query
                else self._say(f"requests.none.{args.filter}")
            )
        if requests:
            sentences.append(self._say(f"requests.{args.filter}", total=total))
            if total > len(requests):
                sentences.append(self._say("requests.newest", shown=len(requests)))
            sentences += [request["text"] for request in requests]
        if ebooks:
            sentences.append(self._say(f"requests.ebooks.{args.filter}", total=ebooks_total))
            if ebooks_total > len(ebooks):
                sentences.append(self._say("requests.newest", shown=len(ebooks)))
            sentences += [request["text"] for request in ebooks]
        answer = {"text": " ".join(sentences), "requests": requests, "total": total}
        if ebooks:
            answer |= {"ebooks": ebooks, "ebooks_total": ebooks_total}
        return answer

    async def _requests(
        self, session: AsyncSession, args: ListArgs, query: str, caller: Caller
    ) -> tuple[list[dict[str, Any]], int]:
        conditions: list[ColumnElement[bool]] = [Wish.parent_id.is_(None)]
        if args.filter == "open":
            conditions.append(Wish.status.in_(OPEN_STATUSES))
        elif args.filter == "problems":
            conditions.append(Wish.status.in_(PROBLEMS))
        if caller.only_own:
            conditions.append(Wish.requested_by == caller.login)
        if query:
            conditions.append(matches(query))
        total = await session.scalar(select(func.count(Wish.id)).where(*conditions)) or 0
        wishes = list(
            await session.scalars(
                select(Wish)
                .where(*conditions)
                .options(*wish_options())
                .order_by(Wish.created_at.desc(), Wish.id.desc())
                .limit(args.limit)
            )
        )
        return await self._summaries(session, wishes), total

    async def _ebook_requests(
        self, session: AsyncSession, args: ListArgs, query: str, caller: Caller
    ) -> tuple[list[dict[str, Any]], int]:
        conditions = visible_ebooks(caller)
        if args.filter == "open":
            conditions.append(EbookRequest.status.in_(OPEN_EBOOKS))
        elif args.filter == "problems":
            conditions.append(EbookRequest.status == EbookStatus.FAILED)
        if query:
            conditions.append(_ebook_matches(query))
        total = await session.scalar(select(func.count(EbookRequest.id)).where(*conditions)) or 0
        rows = await session.scalars(
            select(EbookRequest)
            .where(*conditions)
            .order_by(EbookRequest.created_at.desc(), EbookRequest.id.desc())
            .limit(args.limit)
        )
        return [ebook_view(self._settings, row, caller) for row in rows], total

    # --- get_status ------------------------------------------------------------------------

    async def get_status(self, args: StatusArgs) -> dict[str, Any]:
        caller = current_caller()
        query = args.query.strip()
        language = Language(args.language) if args.language else None
        async with self._sessions() as session:
            targets = await self._targets(session, query, language, caller)
            if not targets:
                return {"result": "unknown", "text": self._say("title.unknown", query=query)}
            if len(targets) > 1:
                return await self._several(session, query, targets, caller)
            answer = await self._target_view(session, targets[0], caller, volumes=True)
            follows = await self._follow(session, targets[0], caller)
        text = [answer.pop("text")]
        if follows:
            text.append(self._say("title.follow"))
        return {"result": "found", "text": " ".join(text), **answer, "followed": follows}

    async def _follow(self, session: AsyncSession, target: _Target, caller: Caller) -> bool:
        """The agent hears from now on what becomes of an open request someone asked it
        about, while it hears reports at all."""
        wish, ebook = target.wish, target.ebook
        if ebook is not None:
            if caller.only_own or not self._hermes.webhook_enabled or not moves_on(ebook):
                return False
            login = caller.acting_login(self._hermes)
            if await follow_ebook(session, ebook, by=login, created=False):
                await session.commit()
            return True
        if (
            wish is None
            or target.owned
            or wish.status not in OPEN_STATUSES
            or caller.only_own
            or not self._hermes.webhook_enabled
        ):
            return False
        if await follow(session, wish, by=caller.acting_login(self._hermes), created=False):
            await session.commit()
        return True

    async def _several(
        self, session: AsyncSession, query: str, targets: Sequence[_Target], caller: Caller
    ) -> dict[str, Any]:
        shown = [await self._target_view(session, target, caller) for target in targets[:_SEVERAL]]
        key = "title.several" if len(targets) <= _SEVERAL else "title.several_more"
        names = listing(self._language, [self._name(target) for target in targets[:_SEVERAL]])
        return {
            "result": "several",
            "text": self._say(key, query=query, titles=names),
            "titles": shown,
        }

    def _name(self, target: _Target) -> str:
        if target.ebook is not None:
            return ebook_label(self._language, target.ebook)
        if target.book is not None:
            return book_label(self._language, target.book)
        return wish_label(self._language, target.wish) if target.wish is not None else target.name

    async def _target_view(
        self,
        session: AsyncSession,
        target: _Target,
        caller: Caller,
        *,
        volumes: bool = False,
    ) -> dict[str, Any]:
        """What a name means and where it stands: ``text`` and the facts."""
        name = self._name(target)
        if target.ebook is not None:
            return ebook_view(self._settings, target.ebook, caller)
        book, wish = target.book, target.wish
        facts: dict[str, Any] = {
            "kind": "audiobook" if book is not None else "series",
            "title": target.name,
        }
        if book is not None:
            facts["authors"] = [link.author.name for link in book.author_links]
            facts["language"] = book.language.value
        if target.owned and book is not None:
            links = await book_links(session, self._settings.audiobookshelf, [book.id])
            locked = await locked_books(
                session,
                caller.acting_login(self._hermes),
                [book.id],
                lock=can_request(self._settings),
            )
            text = [self._say("state", title=name, state=self._say("stage.available"))]
            if locked:
                text.append(self._say("title.locked"))
            facts |= {
                "status": Stage.AVAILABLE.value,
                "locked": True if locked else None,
                "library_url": None if locked else links.get(book.id),
                # What delete_audiobook wants.
                "book_id": book.id if caller.admin and deletes(self._hermes) else None,
            }
            return {"text": " ".join(text), **compact(facts)}
        if wish is None:  # pragma: no cover - a target is there, requested or an e-book
            raise ToolError(self._say("title.unknown", query=target.name))
        if caller.only_own and wish.requested_by != caller.login:
            # Someone else's request: that it exists says the search too, no more than that.
            facts["status"] = "requested"
            return {
                "text": self._say("request.already_requested_other", title=name),
                **compact(facts),
            }
        [request] = await self._summaries(session, [wish])
        if not volumes:
            facts |= {"status": request["status"], "request_id": request["request_id"]}
            return {"text": request["text"], **compact(facts)}
        facts |= {"status": request["status"], "library_url": request.get("library_url")}
        return {"text": request["text"], **compact(facts), "request": request}

    async def _targets(
        self, session: AsyncSession, query: str, language: Language | None, caller: Caller
    ) -> list[_Target]:
        """What ``query`` may mean among what is in the library or requested. A title that is
        exactly it stands for itself; books only found through their author or series count
        only when nothing carries the name in its title."""
        by_title = await self._books(session, _title_matches(query), language, caller)
        series = await self._series(session, query, language, caller)
        ebooks = await self._ebooks(session, _holds(EbookRequest.title, query), language, caller)
        found = [*series, *by_title, *ebooks]
        if not found:
            found = [
                *await self._books(session, _related(query), language, caller),
                *await self._ebooks(session, _ebook_matches(query), language, caller),
            ]
        wanted = fold(query)
        same = [target for target in found if fold(target.name) == wanted]
        return same or found

    async def _books(
        self,
        session: AsyncSession,
        condition: ColumnElement[bool],
        language: Language | None,
        caller: Caller,
    ) -> list[_Target]:
        in_library = select(LibraryItem.book_id).where(
            LibraryItem.book_id.is_not(None), LibraryItem.is_missing.is_(False)
        )
        wished = select(Wish.book_id).where(Wish.book_id.is_not(None))
        if caller.only_own:
            wished = wished.where(
                or_(Wish.requested_by == caller.login, Wish.status.in_(OPEN_STATUSES))
            )
        conditions = [condition, or_(Book.id.in_(in_library), Book.id.in_(wished))]
        if language is not None:
            conditions.append(Book.language == language)
        books = list(
            await session.scalars(
                select(Book)
                .where(*conditions)
                .options(*book_options())
                .order_by(func.length(Book.title), Book.title, Book.id)
                .limit(_CANDIDATES)
            )
        )
        ids = [book.id for book in books]
        owned = set(
            await session.scalars(
                select(LibraryItem.book_id).where(
                    LibraryItem.book_id.in_(ids), LibraryItem.is_missing.is_(False)
                )
            )
        )
        wishes: dict[int, Wish] = {}
        for wish in await session.scalars(
            select(Wish).where(Wish.book_id.in_(ids)).options(*wish_options()).order_by(Wish.id)
        ):
            mine = not caller.only_own or wish.requested_by == caller.login
            if wish.book_id is None or not (mine or wish.status in OPEN_STATUSES):
                continue
            known = wishes.get(wish.book_id)
            # The newest one, but an open one before a closed one.
            if known is None or wish.status in OPEN_STATUSES or known.status not in OPEN_STATUSES:
                wishes[wish.book_id] = wish
        return [
            _Target(name=book.title, book=book, wish=wishes.get(book.id), owned=book.id in owned)
            for book in books
            if book.id in owned or book.id in wishes
        ]

    async def _series(
        self, session: AsyncSession, query: str, language: Language | None, caller: Caller
    ) -> list[_Target]:
        """Requests for a whole series with this name, one per series."""
        conditions = [
            Wish.series_id.is_not(None),
            _holds(Series.name, query),
        ]
        if language is not None:
            conditions.append(Series.language == language)
        if caller.only_own:
            conditions.append(
                or_(Wish.requested_by == caller.login, Wish.status.in_(OPEN_STATUSES))
            )
        found: dict[int, Wish] = {}
        for wish in await session.scalars(
            select(Wish)
            .join(Series, Series.id == Wish.series_id)
            .where(*conditions)
            .options(*wish_options())
            .order_by(Wish.id.desc())
            .limit(_CANDIDATES)
        ):
            if wish.series_id is None:  # pragma: no cover - the query asks for it
                continue
            known = found.get(wish.series_id)
            if known is None or (
                wish.status in OPEN_STATUSES and known.status not in OPEN_STATUSES
            ):
                found[wish.series_id] = wish
        return [
            _Target(name=wish.series.name if wish.series is not None else "", wish=wish)
            for wish in found.values()
        ]

    async def _ebooks(
        self,
        session: AsyncSession,
        condition: ColumnElement[bool],
        language: Language | None,
        caller: Caller,
    ) -> list[_Target]:
        conditions = [condition, *visible_ebooks(caller)]
        if language is not None:
            conditions.append(EbookRequest.language == language)
        rows = await session.scalars(
            select(EbookRequest)
            .where(*conditions)
            .order_by(EbookRequest.id.desc())
            .limit(_CANDIDATES)
        )
        return [_Target(name=row.title, ebook=row) for row in rows]

    # --- queue -----------------------------------------------------------------------------

    async def queue(self, args: QueueArgs) -> dict[str, Any]:
        caller = current_caller()
        async with self._sessions() as session:
            items = await self._downloads(session, caller)
            items += await self._processing(session, caller)
        items.sort(key=lambda item: _QUEUE_ORDER.index(item["state"]))
        total = len(items)
        items = items[: args.limit]
        if not items:
            text = (
                self._say("queue.none.own", name=caller.name)
                if caller.only_own
                else self._say("queue.none")
            )
            return {"text": text, "downloads": [], "total": 0}
        sentences = [self._say("queue.own", name=caller.name)] if caller.only_own else []
        sentences.append(self._say("queue.some", count=total))
        if total > len(items):
            sentences.append(self._say("queue.shown", shown=len(items)))
        sentences += [item["text"] for item in items]
        return {"text": " ".join(sentences), "downloads": items, "total": total}

    async def _downloads(self, session: AsyncSession, caller: Caller) -> list[dict[str, Any]]:
        """What the download clients still load for AudioARR."""
        rows = list(
            await session.scalars(
                select(Download)
                .where(Download.stage.in_(ACTIVE_STAGES), Download.removed_at.is_(None))
                .options(selectinload(Download.wish).options(*wish_options()))
                .order_by(Download.id)
            )
        )
        ebooks = {
            request.download_id: request
            for request in await session.scalars(
                select(EbookRequest).where(
                    EbookRequest.download_id.in_([download.id for download in rows])
                )
            )
        }
        also = await followers_of(session, [request.id for request in ebooks.values()])
        items = []
        for download in rows:
            wish, ebook = download.wish, ebooks.get(download.id)
            requested_by = (
                wish.requested_by
                if wish is not None
                else ebook.requested_by
                if ebook is not None
                else None
            )
            joined = ebook is not None and caller.login in also.get(ebook.id, ())
            if caller.only_own and requested_by != caller.login and not joined:
                continue
            if wish is not None:
                name, title = wish_label(self._language, wish), _plain_title(wish)
            elif ebook is not None:
                name, title = ebook_label(self._language, ebook), ebook.title
            else:
                name, title = self._say("label.plain", title=download.name), None
            state = _DOWNLOAD_STATES[download.stage]
            eta = download.eta_seconds if state == "downloading" else None
            items.append(
                self._queue_item(
                    name,
                    state,
                    progress=download.progress,
                    eta=eta,
                    facts={
                        "kind": "ebook" if ebook is not None else "audiobook",
                        "request_id": wish.id if wish is not None else None,
                        "ebook_request_id": ebook.id if ebook is not None else None,
                        "title": title,
                        "requested_by": shown_requester(caller, requested_by),
                        # A person who may only request never sees releases, as in the app.
                        "release": None if caller.only_own else download.name,
                        "client": CLIENT_NAMES.get(download.client, download.client),
                        "size_bytes": download.size_bytes,
                        "since": iso(download.created_at),
                    },
                )
            )
        return items

    async def _processing(self, session: AsyncSession, caller: Caller) -> list[dict[str, Any]]:
        """What is loaded and on its way into the library, or stopped there."""
        conditions: list[ColumnElement[bool]] = [
            Wish.book_id.is_not(None),
            Wish.status.in_(
                (WishStatus.IMPORTING, WishStatus.CONVERTING, WishStatus.NEEDS_ATTENTION)
            ),
        ]
        if caller.only_own:
            conditions.append(Wish.requested_by == caller.login)
        wishes = list(
            await session.scalars(
                select(Wish).where(*conditions).options(*wish_options()).order_by(Wish.id)
            )
        )
        progress = await request_progress(
            session, wishes, settings=self._settings, now=self._clock()
        )
        items = []
        for wish in wishes:
            stage = progress[wish.id].stage
            if wish.status is WishStatus.NEEDS_ATTENTION:
                if stage is not Stage.IMPORTING:
                    continue  # a download that failed: a problem, nothing on its way
                state = "import_blocked"
            else:
                state = stage.value
            items.append(
                self._queue_item(
                    wish_label(self._language, wish),
                    state,
                    facts={
                        "kind": "audiobook",
                        "request_id": wish.id,
                        "title": _plain_title(wish),
                        "requested_by": wish.requested_by,
                        "since": iso(wish.updated_at),
                    },
                )
            )
        return items

    def _queue_item(
        self,
        name: str,
        state: str,
        *,
        facts: dict[str, Any],
        progress: float | None = None,
        eta: int | None = None,
    ) -> dict[str, Any]:
        if state == "downloading" and eta:
            phrase = self._say(
                "queue_state.downloading_eta",
                percent=percent(progress),
                eta=duration(self._language, eta),
            )
        else:
            phrase = self._say(f"queue_state.{state}", percent=percent(progress))
        return compact(
            {
                **facts,
                "state": state,
                "progress": round(progress, 4) if progress is not None else None,
                "eta_seconds": eta,
                "text": self._say("state", title=name, state=phrase),
            }
        )

    # --- whats_new -------------------------------------------------------------------------

    async def whats_new(self, args: NewArgs) -> dict[str, Any]:
        caller = current_caller()
        since = self._clock() - timedelta(days=args.days)
        found: list[tuple[datetime, dict[str, Any]]] = []
        async with self._sessions() as session:
            if args.kind != "ebook":
                found += await self._new_books(session, since, caller)
            if args.kind != "audiobook":
                found += await self._new_ebooks(session, since, caller)
        found.sort(key=lambda entry: entry[0], reverse=True)
        items = [item for _at, item in found[: args.limit]]
        if not items:
            return {"text": self._say("new.none", days=args.days), "titles": [], "total": 0}
        sentences = [
            self._say("new.some", days=args.days, titles="; ".join(item["text"] for item in items))
        ]
        if len(found) > len(items):
            sentences.append(self._say("new.more", total=len(found)))
        return {"text": " ".join(sentences), "titles": items, "total": len(found)}

    async def _new_books(
        self, session: AsyncSession, since: datetime, caller: Caller
    ) -> list[tuple[datetime, dict[str, Any]]]:
        arrived: dict[int, tuple[datetime, Book]] = {}
        for item in await session.scalars(
            select(LibraryItem)
            .where(
                LibraryItem.is_missing.is_(False),
                LibraryItem.book_id.is_not(None),
                LibraryItem.created_at >= since,
            )
            .options(selectinload(LibraryItem.book).options(*book_options()))
            .order_by(LibraryItem.created_at.desc(), LibraryItem.id.desc())
            .limit(_ARRIVALS)
        ):
            if item.book is not None:
                arrived.setdefault(item.book.id, (item.created_at, item.book))
        links = await book_links(session, self._settings.audiobookshelf, arrived)
        locked = await locked_books(
            session,
            caller.acting_login(self._hermes),
            arrived.keys(),
            lock=can_request(self._settings),
        )
        found = []
        for at, book in arrived.values():
            hidden = book.id in locked
            facts = {
                "kind": "audiobook",
                **_book_facts(book),
                "arrived_at": iso(at),
                "locked": True if hidden else None,
                "library_url": None if hidden else links.get(book.id),
                "text": book_label(self._language, book),
            }
            found.append((at, compact(facts)))
        return found

    async def _new_ebooks(
        self, session: AsyncSession, since: datetime, caller: Caller
    ) -> list[tuple[datetime, dict[str, Any]]]:
        found = []
        for request in await session.scalars(
            select(EbookRequest)
            .where(
                EbookRequest.status == EbookStatus.DONE,
                EbookRequest.done_at >= since,
                *visible_ebooks(caller),
            )
            .order_by(EbookRequest.done_at.desc())
            .limit(_ARRIVALS)
        ):
            if request.done_at is None:  # pragma: no cover - the query asks for it
                continue
            facts = {
                "kind": "ebook",
                "ebook_request_id": request.id,
                "title": request.title,
                "authors": list(request.authors),
                "language": request.language.value,
                "arrived_at": iso(request.done_at),
                "library_url": ebook_url(self._settings, request),
                "text": ebook_label(self._language, request),
            }
            found.append((request.done_at, compact(facts)))
        return found

    # --- whats_coming ----------------------------------------------------------------------

    async def whats_coming(self, args: ComingArgs) -> dict[str, Any]:
        caller = current_caller()
        today = self._clock().date()
        async with self._sessions() as session:
            login = caller.acting_login(self._hermes)
            viewer = await viewer_of(session, login, is_admin=caller.admin)
            if args.language is not None:
                own = Language(args.language)
            else:
                user = await find_user(session, login)
                own = (
                    user.default_language if user is not None else None
                ) or self._settings.general.default_language
            entries: list[CalendarEntry] = []
            for language in Language:
                if language is not own and args.language is not None:
                    continue
                calendar = await load_calendar(
                    session,
                    # Only what concerns the library: no best sellers, no question to Audible.
                    None,
                    CalendarRequest(
                        language=language, viewer=viewer, today=today, days_ahead=args.days
                    ),
                )
                entries += [
                    entry for entry in calendar.entries if language is own or _fetched(entry)
                ]
        entries.sort(key=lambda entry: (entry.release_date, entry.edition.title.casefold()))
        items = [self._coming(entry) for entry in entries[: args.limit]]
        if not items:
            return {"text": self._say("coming.none", days=args.days), "entries": [], "total": 0}
        sentences = [
            self._say(
                "coming.some", days=args.days, items="; ".join(item["text"] for item in items)
            )
        ]
        if len(entries) > len(items):
            sentences.append(self._say("coming.more", total=len(entries)))
        return {"text": " ".join(sentences), "entries": items, "total": len(entries)}

    def _coming(self, entry: CalendarEntry) -> dict[str, Any]:
        edition = entry.edition
        series = edition.series[0] if edition.series else None
        if Reason.REQUESTED in entry.reasons:
            why: str | None = self._say("why.requested")
        elif Reason.WATCHLIST in entry.reasons:
            why = self._say("why.watchlist")
        elif entry.monitored:
            why = self._say("why.monitored")
        elif series is not None:
            position = f" {series.position}" if series.position else ""
            why = self._say("why.series", series=f"{series.name}{position}")
        else:
            why = None
        title = label(self._language, edition.title, list(edition.authors))
        date = day(self._language, entry.release_date)
        return compact(
            {
                "asin": edition.asin,
                "title": edition.title,
                "authors": list(edition.authors),
                "narrators": list(edition.narrators),
                "series": series.name if series is not None else None,
                "position": series.position if series is not None else None,
                "language": edition.language.value if edition.language else None,
                "date": iso(entry.release_date),
                "reasons": [reason.value for reason in entry.reasons],
                "automatic": _fetched(entry),
                "text": self._say("coming.item_why", date=date, title=title, why=why)
                if why
                else self._say("coming.item", date=date, title=title),
            }
        )

    # --- service_status --------------------------------------------------------------------

    async def service_status(self, _args: NoArgs) -> dict[str, Any]:
        if self._health is None:  # pragma: no cover - main.py always gives it
            raise ToolError("AudioARR cannot check its services from here.")
        report = await self._health()
        async with self._sessions() as session:
            states = {state.name: state for state in await service_states(session)}
        # What a service answered can name addresses of the network: only for admins.
        in_detail = not current_caller().only_own
        services, problems, missing, details = [], [], [], []
        for check in report.checks:
            name = SERVICE_NAMES.get(check.name)
            if name is None:
                continue
            if check.status is CheckStatus.SKIPPED:
                if check.name in _NEEDED:
                    missing.append(name)
                continue
            down = check.status is not CheckStatus.OK
            state = states.get(check.name)
            detail = cut(check.message) if down and in_detail else None
            if down:
                problems.append(self._say("status.down", name=name))
            if detail:
                details.append(sentence(self._say("status.detail", name=name, error=detail)))
            services.append(
                compact(
                    {
                        "kind": check.name,
                        "name": name,
                        "state": "down" if down else "ok",
                        "version": check.version,
                        "checked_at": iso(check.checked_at),
                        # Since when it fails and when it last answered, from the regular checks.
                        "since": iso(state.failing_since) if down and state else None,
                        "last_ok_at": iso(state.last_ok_at) if down and state else None,
                        "problem": detail,
                    }
                )
            )
        if not services:
            sentences = [self._say("status.nothing")]
        elif not problems:
            sentences = [self._say("status.ok")]
        else:
            ok = len(services) - len(problems)
            sentences = [
                self._say("status.some", ok=ok, count=len(services)),
                sentence(listing(self._language, problems)),
                *details,
            ]
        if services and missing:
            sentences.append(self._say("status.not_set_up", names=", ".join(missing)))
        return compact({"text": " ".join(sentences), "services": services, "not_set_up": missing})


# ------------------------------------------------------------------------------ helpers


def _plain_title(wish: Wish) -> str | None:
    if wish.book is not None:
        return wish.book.title
    return wish.series.name if wish.series is not None else None


def _book_facts(book: Book) -> dict[str, Any]:
    primary = next((link for link in book.series_links if link.is_primary), None)
    return {
        "title": book.title,
        "authors": [link.author.name for link in book.author_links],
        "series": primary.series.name if primary is not None else None,
        "position": primary.position if primary is not None else None,
        "language": book.language.value,
    }


def _fetched(entry: CalendarEntry) -> bool:
    """AudioARR gets the book by itself once it is out."""
    return entry.monitored or bool({Reason.REQUESTED, Reason.WATCHLIST} & set(entry.reasons))


def _holds(column: InstrumentedAttribute[str], term: str) -> ColumnElement[bool]:
    """``term`` stands somewhere in the text, whatever its capitals and umlauts."""
    return func.instr(func.fold(column), fold(term)) > 0


def _ebook_matches(term: str) -> ColumnElement[bool]:
    """E-book requests whose title, author or series holds ``term``."""
    author = func.json_each(EbookRequest.authors).table_valued("value")
    return or_(
        _holds(EbookRequest.title, term),
        func.coalesce(func.instr(func.fold(EbookRequest.series), fold(term)), 0) > 0,
        exists().select_from(author).where(func.instr(func.fold(author.c.value), fold(term)) > 0),
    )


def _by_author(term: str) -> Any:
    return (
        select(BookAuthor.book_id)
        .join(Author, BookAuthor.author_id == Author.id)
        .where(_holds(Author.name, term))
    )


def _in_series(term: str) -> Any:
    series = select(Series.id).where(_holds(Series.name, term))
    return select(SeriesBook.book_id).where(SeriesBook.series_id.in_(series))


def _title_matches(term: str) -> ColumnElement[bool]:
    return _holds(Book.title, term)


def _related(query: str) -> ColumnElement[bool]:
    """Books that hold every word of ``query`` in their title, author or series; a number may
    also be the position in the series ("Rad der Zeit 2")."""
    words = [word for word in re.split(r"[\s,;:\u2013-]+", query) if word] or [query]
    conditions = []
    for word in words:
        places = [
            _holds(Book.title, word),
            Book.id.in_(_by_author(word)),
            Book.id.in_(_in_series(word)),
        ]
        if word.isdigit():
            places.append(
                Book.id.in_(select(SeriesBook.book_id).where(SeriesBook.position == word))
            )
        conditions.append(or_(*places))
    return and_(*conditions)


def matches(term: str) -> ColumnElement[bool]:
    """Requests whose book, author or series holds ``term``, also through their volumes."""
    books = select(Book.id).where(
        or_(
            _holds(Book.title, term),
            Book.id.in_(_by_author(term)),
            Book.id.in_(_in_series(term)),
        )
    )
    series = select(Series.id).where(_holds(Series.name, term))
    volume = aliased(Wish)
    by_volume = select(volume.parent_id).where(
        volume.parent_id.is_not(None), volume.book_id.in_(books)
    )
    return Wish.book_id.in_(books) | Wish.series_id.in_(series) | Wish.id.in_(by_volume)


def wish_options() -> list[Any]:
    """What a request needs loaded to be shown."""
    book = (
        selectinload(Book.author_links).selectinload(BookAuthor.author),
        selectinload(Book.series_links).selectinload(SeriesBook.series),
    )
    return [
        selectinload(Wish.book).options(*book),
        selectinload(Wish.series),
        selectinload(Wish.fallback_book),
        selectinload(Wish.children).selectinload(Wish.book).options(*book),
        selectinload(Wish.children).selectinload(Wish.fallback_book),
    ]
