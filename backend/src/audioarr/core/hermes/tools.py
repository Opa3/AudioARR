"""The tools a chat agent calls: search, request, look, answer, cancel, and, while decisions
through the agent are switched on, what an admin decides (``decisions.py``).

Plain functions over the same core the web UI uses, so a request made in a chat is a request
like any other. They return JSON-ready dictionaries with English keys; ``api/mcp.py`` serves
them over the Model Context Protocol. Texts AudioARR wrote itself (the status of a request)
stay German, the agent words its own answer anyway.

Requests of the agent count for the login in the settings (``hermes.user``, else ``hermes``),
need no approval and fit no limit: whoever may write to the agent is decided there. While each
person sees only their own books in Audiobookshelf (``audiobookshelf.only_own_books``), a book
asked for that is there already, and the volumes there of a series asked for, are unlocked for
that login (``core/library/unlocks.py``); a search says which ones its account does not show.
"""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import datetime
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field, ValidationError, model_validator
from sqlalchemy import ColumnElement, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased, selectinload
from sqlalchemy.sql.base import ExecutableOption

from audioarr.core.auth.principal import Role
from audioarr.core.catalog import CatalogError, add_edition, add_series
from audioarr.core.hermes.base import Args, ToolError, ToolSpec, compact, iso
from audioarr.core.hermes.decisions import (
    CANCEL_TOOL,
    DECISION_TOOLS,
    GET_TOOL,
    Connections,
    Decisions,
    decides,
)
from audioarr.core.hermes.follow import follow, followed_ids, login_of, root_id
from audioarr.core.hermes.reports import (
    ANSWER_QUESTION_TOOL,
    ANSWER_TOOL,
    asked_facts,
    asked_text,
    for_agent,
    question_facts,
    question_text,
    waiting_suggestion,
)
from audioarr.core.language_fallback import (
    FallbackError,
    accept_fallback,
    decline_fallback,
    fallback_obstacle,
)
from audioarr.core.library.links import book_links
from audioarr.core.library.unlocks import UnlockReason, locked_books, unlock_for
from audioarr.core.notifications.messages import wish_title
from audioarr.core.progress import RequestProgress, request_progress
from audioarr.core.question_words import answer_words
from audioarr.core.questions import (
    MAX_TEXT,
    QuestionError,
    answer_question,
    open_questions_by_wish,
)
from audioarr.core.settings import AppSettings, HermesSettings, SettingsStore
from audioarr.core.types import Language, known_day
from audioarr.core.users import can_request, find_user
from audioarr.core.wishes import (
    OPEN_STATUSES,
    AlreadyOwnedError,
    AlreadyWishedError,
    WishError,
    cancel_wish,
    owned_item,
    wish_book,
    wish_series,
)
from audioarr.db.base import utcnow
from audioarr.db.models import (
    Author,
    Book,
    BookAuthor,
    Edition,
    FallbackState,
    LibraryItem,
    QuestionAnswer,
    QuestionReason,
    Series,
    SeriesBook,
    User,
    Wish,
    WishStatus,
)
from audioarr.integrations.base import IntegrationError
from audioarr.integrations.metadata.base import EditionMetadata, MetadataProvider

_PROBLEMS = (WishStatus.NEEDS_ATTENTION, WishStatus.FAILED)
_QUESTION_STATUSES = frozenset({WishStatus.PENDING, WishStatus.NOT_FOUND})
"""A suggested edition in the other language is decided while the request finds nothing."""


_DECIDE_STATUSES = frozenset(
    {WishStatus.NEEDS_ATTENTION, WishStatus.FAILED, WishStatus.AWAITING_APPROVAL}
)
"""A request in one of these states may wait for a decision (``get_decision``)."""


class SearchArgs(Args):
    query: str = Field(
        min_length=2, max_length=200, description="Title, author, series, or a mix of them."
    )
    language: Literal["de", "en"] | None = Field(
        default=None,
        description="Only editions in this language. Leave out to search German and English.",
    )
    limit: int = Field(default=8, ge=1, le=20, description="How many hits at most.")


class RequestArgs(Args):
    asin: str | None = Field(
        default=None,
        min_length=10,
        max_length=10,
        description="ASIN of the edition to request, from search_audiobooks.",
    )
    series_asin: str | None = Field(
        default=None,
        min_length=10,
        max_length=10,
        description=(
            "ASIN of a series, from the series of a search hit: requests every volume that "
            "is missing. Use it only when the person asks for the whole series."
        ),
    )
    only_this_edition: bool = Field(
        default=False,
        description=(
            "With asin: accept only exactly this edition (this narrator, this audio drama). "
            "Default: any unabridged edition of the book in that language will do."
        ),
    )

    @model_validator(mode="after")
    def _one_target(self) -> "RequestArgs":
        if (self.asin is None) == (self.series_asin is None):
            raise ValueError("give exactly one of asin and series_asin")
        if self.only_this_edition and self.asin is None:
            raise ValueError("only_this_edition needs asin")
        return self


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
    limit: int = Field(default=10, ge=1, le=50, description="How many requests at most.")


class RequestIdArgs(Args):
    request_id: int = Field(description="Number of the request, as the other tools return it.")


class AnswerArgs(Args):
    request_id: int = Field(description="Number of the request the question belongs to.")
    accept: bool = Field(
        description=(
            "true: take the offered edition in the other language. false: keep waiting for "
            "the edition that was asked for."
        )
    )


class AnswerQuestionArgs(Args):
    request_id: int = Field(description="Number of the request the question belongs to.")
    answer: Literal["yes", "no"] = Field(
        description=(
            "yes or no, as the answers of the question say (question.answers): yes is the "
            "first answer, no the second."
        )
    )
    text: str | None = Field(
        default=None,
        max_length=MAX_TEXT,
        description=(
            "Only for a question an admin asked in own words (yes_needs_text): the person's "
            "answer in their words. Needed with yes."
        ),
    )


_TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="search_audiobooks",
        title="Search audiobooks",
        description=(
            "Search the Audible catalog for audiobooks. Each hit tells whether the book is "
            "already in the library (state available; locked: the person's own account in "
            "Audiobookshelf does not show it yet, requesting it unlocks it), already "
            "requested (state requested, with request_id) or can be requested (state "
            "not_requested). Call this first when someone asks for a book, then request the "
            "fitting hit by its asin."
        ),
        arguments=SearchArgs,
        read_only=True,
    ),
    ToolSpec(
        name="request_audiobook",
        title="Request an audiobook",
        description=(
            "Request one audiobook (asin) or every missing volume of a series (series_asin). "
            "AudioARR then searches, downloads and files it into Audiobookshelf by itself, "
            "which can take minutes or days, and reports back on its own when it is "
            "available or when something is wrong. If the book is already requested or "
            "already in the library, nothing new is created and the answer says so; a book "
            "in the library is unlocked for the person, their account in Audiobookshelf "
            "shows it within a minute."
        ),
        arguments=RequestArgs,
        read_only=False,
    ),
    ToolSpec(
        name="list_requests",
        title="List requests",
        description=(
            "List audiobook requests with their status, newest first: what is still open, "
            "what has a problem, or everything."
        ),
        arguments=ListArgs,
        read_only=True,
    ),
    ToolSpec(
        name="get_request",
        title="Show one request",
        description=(
            "Show how one request stands: stage, download progress, problems, an open "
            "question, the link into Audiobookshelf once it is available, and for a series "
            "request every volume."
        ),
        arguments=RequestIdArgs,
        read_only=True,
    ),
    ToolSpec(
        name=ANSWER_TOOL,
        title="Answer a language question",
        description=(
            "Answer AudioARR's question whether a request may take the edition in the other "
            "language because the wished one cannot be found. Only call it after the person "
            "answered that question."
        ),
        arguments=AnswerArgs,
        read_only=False,
    ),
    ToolSpec(
        name=ANSWER_QUESTION_TOOL,
        title="Answer a question",
        description=(
            "Answer a question AudioARR asked about a request of the agent's login, for "
            "example whether the abridged version will do, whether to get a book once it is "
            "out, whether the copy already in the library is enough, or whether to keep "
            "searching (question of get_request, or of a report). Only call it after the "
            "person answered that question; the answer no can end the request."
        ),
        arguments=AnswerQuestionArgs,
        read_only=False,
    ),
    ToolSpec(
        name=CANCEL_TOOL,
        title="Cancel a request",
        description=(
            "Cancel a request that was made through this agent and is still open. A series "
            "request cancels all its open volumes. While AudioARR lets the agent decide "
            "(list_decisions is there), any open request, also one volume of a series "
            "request. Only call it when the person asks for it."
        ),
        arguments=RequestIdArgs,
        read_only=False,
    ),
)

TOOLS: tuple[ToolSpec, ...] = (*_TOOLS, *DECISION_TOOLS)
"""Every tool. Those marked ``admin`` only while ``decides``."""
_SPECS = {spec.name: spec for spec in TOOLS}


class _EnqueueSearch(Protocol):
    def __call__(
        self, wish_ids: Sequence[int], *, session: AsyncSession | None = None
    ) -> Awaitable[None]: ...


class _QueueTags(Protocol):
    """``jobs.kinds.queue_request_tags`` for these books."""

    def __call__(
        self, book_ids: Sequence[int], *, session: AsyncSession | None = None
    ) -> Awaitable[None]: ...


def _load_options() -> list[ExecutableOption]:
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


class HermesTools:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings_store: SettingsStore,
        metadata: Callable[[], MetadataProvider],
        enqueue_search: _EnqueueSearch,
        queue_tags: _QueueTags | None = None,
        connections: Connections | None = None,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        """``connections``: what the decisions reach beyond the database (``decisions.py``)."""
        self._sessions = session_factory
        self._store = settings_store
        self._metadata = metadata
        self._enqueue_search = enqueue_search
        self._queue_tags = queue_tags
        self._clock = clock
        decisions = Decisions(
            session_factory=session_factory,
            settings_store=settings_store,
            metadata=metadata,
            enqueue_search=enqueue_search,
            connections=connections,
            summary=self._one,
        )
        self._handlers: dict[
            str, tuple[type[BaseModel], Callable[[Any], Awaitable[dict[str, Any]]]]
        ] = {
            "search_audiobooks": (SearchArgs, self.search),
            "request_audiobook": (RequestArgs, self.request),
            "list_requests": (ListArgs, self.list_requests),
            "get_request": (RequestIdArgs, self.get_request),
            ANSWER_TOOL: (AnswerArgs, self.answer),
            ANSWER_QUESTION_TOOL: (AnswerQuestionArgs, self.answer_question),
            CANCEL_TOOL: (RequestIdArgs, self.cancel),
            **decisions.handlers(),
        }

    def available(self) -> list[ToolSpec]:
        """The tools the agent gets now: those for decisions only while ``decides``."""
        return [spec for spec in TOOLS if not spec.admin or self._decides]

    async def call(self, name: str, arguments: Mapping[str, Any] | None) -> dict[str, Any]:
        """Run the tool ``name``. Raises ``ToolError`` with a message for the agent."""
        entry = self._handlers.get(name)
        if entry is None:
            raise ToolError(f"Unknown tool: {name}")
        if _SPECS[name].admin and not self._decides:
            raise ToolError(
                f"The tool {name} is switched off: AudioARR does not let the agent decide what "
                "waits for an admin (settings, chat agent)."
            )
        model, handler = entry
        try:
            args = model.model_validate(dict(arguments or {}))
        except ValidationError as exc:
            problems = "; ".join(
                f"{'.'.join(str(part) for part in error['loc']) or 'arguments'}: {error['msg']}"
                for error in exc.errors()
            )
            raise ToolError(f"Invalid arguments: {problems}") from None
        return await handler(args)

    @property
    def _settings(self) -> AppSettings:
        return self._store.current

    @property
    def _hermes(self) -> HermesSettings:
        return self._store.current.hermes

    @property
    def _decides(self) -> bool:
        return decides(self._store.current.hermes)

    # --- search ----------------------------------------------------------------------------

    async def search(self, args: SearchArgs) -> dict[str, Any]:
        language = Language(args.language) if args.language else None
        try:
            editions = await self._metadata().search(
                args.query, language=language, limit=args.limit
            )
        except IntegrationError as exc:
            raise ToolError(f"The catalog search failed: {exc}") from None
        async with self._sessions() as session:
            return {"results": await self._hits(session, editions)}

    async def _hits(
        self, session: AsyncSession, editions: Sequence[EditionMetadata]
    ) -> list[dict[str, Any]]:
        asins = [edition.asin or edition.provider_id for edition in editions]
        known = {
            row.asin: row.book_id
            for row in await session.scalars(select(Edition).where(Edition.asin.in_(asins)))
        }
        book_ids = set(known.values())
        open_wishes: dict[int, Wish] = {}
        owned: set[int] = set()
        if book_ids:
            for wish in await session.scalars(
                select(Wish)
                .where(Wish.book_id.in_(book_ids), Wish.status.in_(OPEN_STATUSES))
                .order_by(Wish.id)
            ):
                if wish.book_id is not None:
                    open_wishes.setdefault(wish.book_id, wish)
            owned = {
                book_id
                for book_id in await session.scalars(
                    select(LibraryItem.book_id).where(
                        LibraryItem.book_id.in_(book_ids), LibraryItem.is_missing.is_(False)
                    )
                )
                if book_id is not None
            }
        links = await book_links(session, self._settings.audiobookshelf, owned)
        # Not shown by the person's account in Audiobookshelf yet: requesting unlocks it.
        locked = await locked_books(
            session, login_of(self._hermes), owned, lock=can_request(self._settings)
        )
        hits = []
        for edition, asin in zip(editions, asins, strict=True):
            book_id = known.get(asin)
            requested = open_wishes.get(book_id) if book_id is not None else None
            hit: dict[str, Any] = {
                "asin": asin,
                "title": edition.title,
                "subtitle": edition.subtitle,
                "authors": edition.authors,
                "narrators": edition.narrators,
                "series": [
                    {"name": ref.name, "position": ref.position, "series_asin": ref.provider_id}
                    for ref in edition.series
                ],
                "language": edition.language.value if edition.language else None,
                "abridged": edition.abridged,
                "kind": edition.kind.value if edition.kind else None,
                "runtime_minutes": edition.runtime_minutes,
                "release_date": iso(known_day(edition.release_date)),
                "state": "not_requested",
            }
            if book_id is not None and book_id in owned:
                hit["state"] = "available"
                if book_id in locked:
                    hit["locked"] = True
                else:
                    hit["library_url"] = links.get(book_id)
            elif requested is not None:
                hit["state"] = "requested"
                hit["request_id"] = requested.parent_id or requested.id
            hits.append(compact(hit))
        return hits

    # --- request ---------------------------------------------------------------------------

    async def request(self, args: RequestArgs) -> dict[str, Any]:
        login = login_of(self._hermes)
        async with self._sessions() as session:
            book_id: int | None = None
            try:
                if args.asin is not None:
                    found = await self._metadata().get_edition(args.asin.upper())
                    if found is None:
                        raise ToolError(f"Audible does not know the ASIN {args.asin}")
                    edition = await add_edition(session, found)
                    book_id = edition.book_id
                    wish = await wish_book(
                        session,
                        edition.book,
                        edition_id=edition.id if args.only_this_edition else None,
                        requested_by=login,
                    )
                    to_search = [wish.id]
                else:
                    asin = (args.series_asin or "").upper()
                    series_found = await self._metadata().get_series(asin)
                    if series_found is None:
                        raise ToolError(f"Audible does not know the series {asin}")
                    series = await add_series(session, series_found)
                    result = await wish_series(session, series, requested_by=login)
                    wish = result.wish
                    to_search = [child.id for child in result.created]
                    if result.unlocked and self._queue_tags is not None:
                        # Volumes that are there already: the own account in Audiobookshelf
                        # shows them soon (core/library/unlocks.py).
                        await self._queue_tags(result.unlocked, session=session)
            except AlreadyWishedError as exc:
                await session.rollback()
                return await self._already_requested(session, exc.wish_id, login)
            except AlreadyOwnedError as exc:
                await session.rollback()
                if book_id is not None:
                    # Asked for, so unlocked for the person: while each person sees only their
                    # own books, their account in Audiobookshelf shows it soon.
                    unlocked = await unlock_for(session, login, [book_id], UnlockReason.BUTTON)
                    if unlocked and self._queue_tags is not None:
                        await self._queue_tags(unlocked, session=session)
                    await session.commit()
                links = (
                    await book_links(session, self._settings.audiobookshelf, [book_id])
                    if book_id is not None
                    else {}
                )
                return compact(
                    {
                        "result": "already_available",
                        "message": str(exc),
                        "library_url": links.get(book_id) if book_id is not None else None,
                    }
                )
            except (CatalogError, WishError) as exc:
                raise ToolError(str(exc)) from None
            except IntegrationError as exc:
                raise ToolError(f"Audible could not be asked: {exc}") from None

            wish_id = wish.id
            if to_search:
                await follow(session, wish, by=login, created=True)
                await self._enqueue_search(to_search, session=session)
            await session.commit()
            summary = await self._one(session, wish_id)
            if not to_search:
                return {
                    "result": "nothing_to_request",
                    "message": summary.get("detail")
                    or "Every volume is already in the library or requested.",
                    "request": summary,
                }
            return {
                "result": "requested",
                "message": (
                    "Requested. AudioARR searches now and reports back when it is available "
                    "or when something is wrong."
                ),
                "request": summary,
            }

    async def _already_requested(
        self, session: AsyncSession, wish_id: int, login: str
    ) -> dict[str, Any]:
        wish = await session.get(Wish, wish_id)
        if wish is None:  # pragma: no cover - it was there a moment ago
            raise ToolError("The request is gone, please try again")
        await follow(session, wish, by=login, created=False)
        await session.commit()
        summary = await self._one(session, root_id(wish))
        return {
            "result": "already_requested",
            "message": (
                "This is already requested. AudioARR reports back when it is available or "
                "when something is wrong."
            ),
            "request": summary,
        }

    # --- look ------------------------------------------------------------------------------

    async def list_requests(self, args: ListArgs) -> dict[str, Any]:
        conditions: list[ColumnElement[bool]] = [Wish.parent_id.is_(None)]
        if args.filter == "open":
            conditions.append(Wish.status.in_(OPEN_STATUSES))
        elif args.filter == "problems":
            conditions.append(Wish.status.in_(_PROBLEMS))
        if args.query and args.query.strip():
            conditions.append(_matches(args.query.strip()))
        async with self._sessions() as session:
            wishes = list(
                await session.scalars(
                    select(Wish)
                    .where(*conditions)
                    .options(*_load_options())
                    .order_by(Wish.created_at.desc(), Wish.id.desc())
                    .limit(args.limit)
                )
            )
            return {"requests": await self._summaries(session, wishes)}

    async def get_request(self, args: RequestIdArgs) -> dict[str, Any]:
        async with self._sessions() as session:
            return await self._one(session, args.request_id, volumes=True)

    async def _load(self, session: AsyncSession, wish_id: int) -> Wish:
        wish = await session.scalar(
            select(Wish)
            .where(Wish.id == wish_id)
            .options(*_load_options())
            .execution_options(populate_existing=True)
        )
        if wish is None:
            raise ToolError(f"There is no request {wish_id}")
        return wish

    async def _one(
        self, session: AsyncSession, wish_id: int, *, volumes: bool = False
    ) -> dict[str, Any]:
        wish = await self._load(session, wish_id)
        return (await self._summaries(session, [wish], volumes=volumes))[0]

    async def _summaries(
        self, session: AsyncSession, wishes: Sequence[Wish], *, volumes: bool = False
    ) -> list[dict[str, Any]]:
        now = self._clock()
        progress = await request_progress(session, wishes, settings=self._settings, now=now)
        followed = await followed_ids(session, [root_id(wish) for wish in wishes])
        asked = await open_questions_by_wish(session, wishes, today=now.date())
        volumes_of = [
            child for wish in wishes if wish.series_id is not None for child in wish.children
        ]
        takes = {wish.id for wish in [*wishes, *volumes_of] if await self._takes(session, wish)}
        summaries = []
        for wish in wishes:
            summary = self._summary(wish, progress, ask=wish.id in takes)
            summary["followed_by_agent"] = root_id(wish) in followed
            question = asked.get(wish.id)
            if "question" not in summary and question is not None:
                asked_wish = wish if question.wish_id == wish.id else question.wish
                if for_agent(question, asked_wish, self._hermes):
                    text = asked_text(self._hermes, question, asked_wish)
                    summary["question"] = asked_facts(self._hermes, question, text)
            if wish.series_id is not None:
                children = sorted(wish.children, key=_reading_order(wish.series_id))
                questions = [
                    self._summary(child, progress, ask=True)
                    for child in children
                    if child.id in takes
                ]
                if questions:
                    summary["volumes_with_question"] = questions
                if volumes:
                    summary["volumes"] = [
                        self._summary(child, progress, ask=child.id in takes) for child in children
                    ]
            summaries.append(summary)
        return summaries

    async def _takes(self, session: AsyncSession, wish: Wish) -> bool:
        """``True`` while the language suggestion of ``wish`` waits for an answer
        (``waiting_suggestion``). Not when the edition is in the library already: then the
        question ``in_library`` of the request app, if AudioARR asked it, is the one to
        answer."""
        return (
            wish.status in _QUESTION_STATUSES
            and wish.fallback_book is not None
            and await waiting_suggestion(session, wish) is not None
        )

    def _summary(
        self, wish: Wish, progress: Mapping[int, RequestProgress], *, ask: bool
    ) -> dict[str, Any]:
        """``ask``: the language suggestion of ``wish`` waits (``_takes``)."""
        state = progress.get(wish.id)
        summary: dict[str, Any] = {
            "request_id": wish.id,
            "type": "series" if wish.series_id is not None else "book",
            "title": wish_title(wish),
            "language": wish.language.value,
            "status": state.stage.value if state is not None else wish.status.value,
            "problem": wish.status in _PROBLEMS or None,
            "detail": wish.status_message,
            "requested_by": wish.requested_by,
            "requested_at": iso(wish.created_at),
        }
        book = wish.book
        if book is not None:
            summary["authors"] = [link.author.name for link in book.author_links]
            primary = next((link for link in book.series_links if link.is_primary), None)
            if primary is not None:
                summary["series"] = primary.series.name
                summary["position"] = primary.position
        if state is not None:
            summary["hint"] = state.hint.value if state.hint else None
            summary["percent"] = state.percent
            if state.eta_seconds is not None:
                summary["eta_minutes"] = max(1, round(state.eta_seconds / 60))
            summary["next_search_at"] = iso(state.next_search_at)
            summary["release_date"] = iso(known_day(state.release_date))
            summary["library_url"] = state.library_url
            if state.volumes is not None:
                counts = state.volumes
                summary["volume_counts"] = {
                    "total": counts.total,
                    "available": counts.available,
                    "downloading": counts.downloading,
                    "searching": counts.searching,
                    "problems": counts.problems,
                }
        if ask and wish.fallback_book is not None:
            offered = wish.fallback_book
            summary["question"] = question_facts(
                offered, question_text(self._hermes, wish, offered)
            )
        if (
            self._decides
            and wish.status in _DECIDE_STATUSES
            and (wish.series_id is None or wish.status is WishStatus.AWAITING_APPROVAL)
            and (wish.parent_id is None or wish.status is not WishStatus.AWAITING_APPROVAL)
        ):
            summary["decide_with"] = GET_TOOL
        return compact(summary)

    # --- answer and cancel -----------------------------------------------------------------

    async def answer(self, args: AnswerArgs) -> dict[str, Any]:
        login = login_of(self._hermes)
        async with self._sessions() as session:
            wish = await self._load(session, args.request_id)
            if wish.series_id is not None:
                asking = [child for child in wish.children if await self._takes(session, child)]
                if len(asking) != 1:
                    raise ToolError(
                        "This is a series request. Answer for the volume the question is "
                        "about (see volumes_with_question of get_request)."
                    )
                wish = await self._load(session, asking[0].id)
            if not self._decides and wish.requested_by != login:
                raise ToolError(
                    "This is someone else's request. Its question can only be answered by "
                    "them, in AudioARR itself."
                )
            today = self._clock().date()
            question = (await open_questions_by_wish(session, [wish], today=today)).get(wish.id)
            mine = (
                question is not None and question.wish_id == wish.id and wish.requested_by == login
            )
            owned = (
                mine
                and question is not None
                and question.reason is QuestionReason.IN_LIBRARY
                and question.offer_book_id is not None
                and question.offer_book_id == wish.fallback_book_id
            )
            if (
                mine
                and question is not None
                and (question.reason is QuestionReason.OTHER_LANGUAGE or owned)
            ):
                # The same question waits in the request app: answer it there too. The edition
                # in the other language may be in the library already (``in_library``): "yes"
                # takes it, "no" keeps searching the one asked for.
                answer = QuestionAnswer.YES if args.accept else QuestionAnswer.NO
                try:
                    done = await answer_question(
                        session,
                        question,
                        answer,
                        user=await _answerer(session, login),
                        today=today,
                    )
                except QuestionError as exc:
                    raise ToolError(str(exc)) from None
                await self._tag_listened_now(session, done.question.wish)
                if owned and not args.accept and wish.fallback_state is FallbackState.SUGGESTED:
                    await decline_fallback(session, wish, by=login)
                to_search = done.to_search
            else:
                try:
                    if args.accept:
                        await accept_fallback(session, wish, by=login)
                    else:
                        await decline_fallback(session, wish, by=login)
                except FallbackError as exc:
                    raise ToolError(str(exc)) from None
                to_search = [wish.id] if args.accept and wish.status in _QUESTION_STATUSES else []
            # A yes the search cannot act on: the edition is in the library or wished by
            # someone else.
            offered = wish.fallback_book
            obstacle = (
                await fallback_obstacle(session, wish, offered)
                if args.accept and not owned and offered is not None
                else None
            )
            kept = (
                obstacle is not None
                and await owned_item(session, wish.fallback_book_id or 0) is not None
            )
            wish_id = wish.id
            if to_search:
                await self._enqueue_search(to_search, session=session)
            await session.commit()
            if owned and args.accept:
                message = (
                    "The edition in the other language is in Audiobookshelf already: the "
                    "request is fulfilled with it."
                )
            elif obstacle is not None and kept:
                message = (
                    "The edition in the other language is in Audiobookshelf already, so "
                    "AudioARR does not load it again."
                )
            elif obstacle is not None:
                message = (
                    "Someone else requested the edition in the other language already. This "
                    "request waits for that one: then AudioARR takes the edition, or asks "
                    "whether the copy in Audiobookshelf will do."
                )
            elif args.accept:
                message = "AudioARR now also searches the edition in the other language."
            else:
                message = "AudioARR keeps searching the edition that was asked for."
            return {
                "result": "accepted" if args.accept else "declined",
                "message": message,
                "request": await self._one(session, wish_id),
            }

    async def answer_question(self, args: AnswerQuestionArgs) -> dict[str, Any]:
        login = login_of(self._hermes)
        today = self._clock().date()
        async with self._sessions() as session:
            wish = await self._load(session, args.request_id)
            question = (await open_questions_by_wish(session, [wish], today=today)).get(wish.id)
            if question is None:
                raise ToolError("There is no open question about this request.")
            asked = question.wish
            if question.reason is QuestionReason.NOT_POSSIBLE:
                raise ToolError(
                    "That is no question but a note from an admin; it needs no answer here."
                )
            if asked.requested_by != login:
                raise ToolError(
                    "This question is for the person who made the request; they answer it in "
                    "AudioARR itself."
                )
            answer = QuestionAnswer(args.answer)
            try:
                done = await answer_question(
                    session,
                    question,
                    answer,
                    user=await _answerer(session, login),
                    text=args.text,
                    today=today,
                )
            except QuestionError as exc:
                raise ToolError(str(exc)) from None
            if done.to_search:
                await self._enqueue_search(done.to_search, session=session)
            await self._tag_listened_now(session, done.question.wish)
            words = answer_words(question.reason, self._hermes.language.value)[answer]
            await session.commit()
            return {
                "result": "answered",
                "answer": args.answer,
                "message": f"AudioARR took the answer “{words}” and goes on with it.",
                "request": await self._one(session, root_id(asked)),
            }

    async def cancel(self, args: RequestIdArgs) -> dict[str, Any]:
        login = login_of(self._hermes)
        admin = self._decides
        async with self._sessions() as session:
            wish = await self._load(session, args.request_id)
            if wish.parent_id is not None and not admin:
                raise ToolError(
                    f"This is a volume of the series request {wish.parent_id}. Only the "
                    "whole series request can be cancelled here."
                )
            # Asking for a book somebody else requested makes the agent follow that request,
            # it does not make it the agent's to cancel.
            if not admin and (
                wish.requested_by != login or not await followed_ids(session, [wish.id])
            ):
                raise ToolError(
                    "This request was not made through the agent. It can only be cancelled "
                    "in AudioARR itself."
                )
            if wish.status not in OPEN_STATUSES:
                raise ToolError("This request is not open any more.")
            await cancel_wish(session, wish, by=login)
            wish_id = wish.id
            await session.commit()
            return {"result": "cancelled", "request": await self._one(session, wish_id)}

    async def _tag_listened_now(self, session: AsyncSession, wish: Wish) -> None:
        """ "Ja, jetzt hören" took the book in the library: the person's own account in
        Audiobookshelf shows it soon, as with the answer in the request app."""
        if (
            wish.status == WishStatus.FULFILLED
            and wish.book_id is not None
            and self._queue_tags is not None
        ):
            await self._queue_tags([wish.book_id], session=session)


async def _answerer(session: AsyncSession, login: str) -> User:
    """Who answers in the name of the agent: the row of its login if that person logged in
    once, else one only for the answer. An answer reads no more than the login of it; only
    "Für später merken" needs the row, and that is not answered here."""
    return await find_user(session, login) or User(login=login, role=Role.USER.value)


def _matches(term: str) -> ColumnElement[bool]:
    """Requests whose book, author or series holds ``term``, also through their volumes."""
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
    volume = aliased(Wish)
    by_volume = select(volume.parent_id).where(
        volume.parent_id.is_not(None), volume.book_id.in_(books)
    )
    return Wish.book_id.in_(books) | Wish.series_id.in_(series) | Wish.id.in_(by_volume)


def _reading_order(series_id: int) -> Callable[[Wish], tuple[bool, float, int]]:
    def key(wish: Wish) -> tuple[bool, float, int]:
        links = wish.book.series_links if wish.book is not None else []
        link = next((entry for entry in links if entry.series_id == series_id), None)
        position = link.position_sort if link is not None else None
        return (position is None, position or 0.0, wish.id)

    return key
