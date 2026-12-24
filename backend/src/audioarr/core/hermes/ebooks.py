"""E-books through the chat agent (``docs/ebooks.md``): ask for one and take it back.

Only while e-books are switched on (``ebooks.enabled``). An e-book request is not an audiobook
request: it has a number of its own (``ebook_request_id``), so the agent cannot mix the two up.
Its rules are those of the request app (``api/v1/ebooks.py``): the approval and the limits of a
person who may only request, and a book someone else asked for becomes the person's too instead of
being fetched twice.

Below are also the words and facts about an e-book request that the other tools and the search
show (``status.py``, ``tools.py``).
"""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import datetime
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field, model_validator
from sqlalchemy import ColumnElement, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.core.ebooks.people import let_go, people_of
from audioarr.core.ebooks.requests import (
    OPEN_STATUSES,
    WITHDRAWABLE,
    EbookError,
    EbookExistsError,
    WantedEbook,
    cancel_request,
    find_each,
    from_edition,
    request_or_join,
    withdraw,
)
from audioarr.core.hermes.base import Args, ToolError, ToolSpec, compact
from audioarr.core.hermes.caller import Caller, current_caller
from audioarr.core.hermes.decisions import decides
from audioarr.core.hermes.follow import follow_ebook, followed_ebooks, login_of
from audioarr.core.hermes.texts import label, say
from audioarr.core.library.links import ebook_link
from audioarr.core.settings import AppSettings, HermesLanguage, HermesSettings, SettingsStore
from audioarr.core.types import Language
from audioarr.core.users import LimitReachedError, Limits, check_limits
from audioarr.db.models import EbookFollower, EbookRequest, EbookStatus
from audioarr.integrations.base import IntegrationError
from audioarr.integrations.metadata.base import EditionMetadata, MetadataProvider

REQUEST_TOOL = "request_ebook"
CANCEL_EBOOK_TOOL = "cancel_ebook"

_PHRASES = {
    EbookStatus.AWAITING_APPROVAL: "stage.awaiting_approval",
    EbookStatus.SEARCHING: "stage.searching",
    EbookStatus.NOT_FOUND: "stage.searching.not_found",
    EbookStatus.DOWNLOADING: "stage.downloading",
    EbookStatus.DONE: "ebook.done",
    EbookStatus.FAILED: "hint.failed",
    EbookStatus.REJECTED: "stage.rejected",
    EbookStatus.CANCELLED: "stage.cancelled",
}


# ---------------------------------------------------------------------- arguments, tools


class RequestEbookArgs(Args):
    asin: str | None = Field(
        default=None,
        min_length=10,
        max_length=10,
        description="ASIN of a hit of search_audiobooks: the e-book of that book.",
    )
    title: str | None = Field(
        default=None,
        max_length=300,
        description=(
            "Only for a book search_audiobooks does not find (there is no audiobook of it): its "
            "title, with author and language."
        ),
    )
    author: str | None = Field(default=None, max_length=300, description="Goes with title.")
    language: Literal["de", "en"] | None = Field(default=None, description="Goes with title.")

    @model_validator(mode="after")
    def _one_book(self) -> "RequestEbookArgs":
        self.title = " ".join((self.title or "").split()) or None
        self.author = " ".join((self.author or "").split()) or None
        by_hand = (self.title, self.author, self.language)
        if self.asin is not None:
            if any(value is not None for value in by_hand):
                raise ValueError("asin goes without title, author and language")
        elif any(value is None for value in by_hand):
            raise ValueError("give asin, or title, author and language")
        return self


class EbookIdArgs(Args):
    ebook_request_id: int = Field(
        description="Number of the e-book request, from request_ebook, get_status or list_requests."
    )


EBOOK_TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name=REQUEST_TOOL,
        title="Request an e-book",
        description=(
            "Request a book as an e-book, to read instead of to listen to. Only when the person "
            "asks for the e-book: “book” alone means the audiobook (request_audiobook). Search "
            "with search_audiobooks first and pass the asin of the fitting hit; its ebook says "
            "when the e-book is there or requested already. AudioARR then searches, downloads and "
            "files it by itself, which can take minutes or days. If someone asked for the same "
            "e-book before, it is not fetched twice and counts for the person too."
        ),
        arguments=RequestEbookArgs,
        read_only=False,
        switch="ebooks",
    ),
    ToolSpec(
        name=CANCEL_EBOOK_TOOL,
        title="Cancel an e-book request",
        description=(
            "Take back an e-book request (ebook_request_id, not the number of an audiobook "
            "request). If others asked for the same e-book, it goes on for them. Only call it "
            "when the person asks for it."
        ),
        arguments=EbookIdArgs,
        read_only=False,
        switch="ebooks",
    ),
)


# ------------------------------------------------------------------------ words and facts


def ebook_label(language: HermesLanguage, request: EbookRequest) -> str:
    return say(language, "label.ebook", label=label(language, request.title, list(request.authors)))


def ebook_phrase(language: HermesLanguage, request: EbookRequest) -> str:
    """Where it stands, as the end of a sentence."""
    if request.status is EbookStatus.DONE and request.abs_item_id is not None:
        return say(language, "stage.available")
    return say(language, _PHRASES[request.status])


def ebook_url(settings: AppSettings, request: EbookRequest) -> str | None:
    """Its page in Audiobookshelf, once the book is there."""
    if request.status is not EbookStatus.DONE:
        return None
    return ebook_link(settings.audiobookshelf, request.abs_item_id)


def visible_ebooks(caller: Caller) -> list[ColumnElement[bool]]:
    """The e-book requests the caller sees: a person who may only request sees what they asked
    for, also when someone else asked first (``core/ebooks/people.py``)."""
    if not caller.only_own:
        return []
    followed = select(EbookFollower.request_id).where(EbookFollower.login == caller.login)
    return [or_(EbookRequest.requested_by == caller.login, EbookRequest.id.in_(followed))]


def shown_requester(caller: Caller, login: str | None) -> str | None:
    """Who asked. A person who may only request does not learn who else did."""
    return None if caller.only_own and login != caller.login else login


def ebook_view(settings: AppSettings, request: EbookRequest, caller: Caller) -> dict[str, Any]:
    """An e-book request as every tool shows it: ``text`` and the facts."""
    language = settings.hermes.language
    # Its words can name releases: a person who may only request sees them as in the app.
    detail = (
        request.status_message
        if not caller.only_own or request.status is EbookStatus.REJECTED
        else None
    )
    return compact(
        {
            "text": say(
                language,
                "state",
                title=ebook_label(language, request),
                state=ebook_phrase(language, request),
            ),
            "kind": "ebook",
            "ebook_request_id": request.id,
            "title": request.title,
            "authors": list(request.authors),
            "language": request.language.value,
            "status": request.status.value,
            "detail": detail,
            "library_url": ebook_url(settings, request),
            "requested_by": shown_requester(caller, request.requested_by),
        }
    )


def moves_on(request: EbookRequest) -> bool:
    """Something still becomes of it that the agent can report."""
    return request.status in OPEN_STATUSES or (
        request.status is EbookStatus.DONE and request.ready_at is None
    )


async def ebooks_of_hits(
    session: AsyncSession, settings: AppSettings, editions: Sequence[EditionMetadata]
) -> list[dict[str, Any] | None]:
    """What a search hit says about the e-book of its book, in the order of ``editions``.
    ``None``: nobody asked for it."""
    wanted: list[WantedEbook | None] = []
    for edition in editions:
        try:
            wanted.append(from_edition(edition))
        except EbookError:  # in a language AudioARR does not handle
            wanted.append(None)
    asked = [book for book in wanted if book is not None]
    if not asked:
        return [None] * len(editions)
    found = iter(await find_each(session, asked))
    requests = [next(found) if book is not None else None for book in wanted]
    known = [request.id for request in requests if request is not None]
    own = set(
        await session.scalars(
            select(EbookRequest.id).where(
                EbookRequest.id.in_(known), *visible_ebooks(current_caller())
            )
        )
    )
    return [
        compact(
            {
                "state": "available" if request.status is EbookStatus.DONE else "requested",
                "ebook_request_id": request.id if request.id in own else None,
                "library_url": ebook_url(settings, request) if request.id in own else None,
            }
        )
        if request is not None
        else None
        for request in requests
    ]


# ---------------------------------------------------------------------------------- tools


class Rules(Protocol):
    """What a request has to pass (``HermesTools._rules``)."""

    @property
    def needs_approval(self) -> bool: ...

    @property
    def limits(self) -> Limits | None: ...


class QueueSearch(Protocol):
    """``jobs.ebooks.queue_ebook_search``."""

    def __call__(
        self, request_ids: Sequence[int], *, session: AsyncSession | None = None
    ) -> Awaitable[None]: ...


class QueueTags(Protocol):
    """``jobs.kinds.queue_request_tags`` for these books, ``None``: for everything."""

    def __call__(
        self, book_ids: Sequence[int] | None, *, session: AsyncSession | None = None
    ) -> Awaitable[None]: ...


class EbookTools:
    """The tools of ``EBOOK_TOOLS``. ``HermesTools`` serves them while e-books are on."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings_store: SettingsStore,
        metadata: Callable[[], MetadataProvider],
        rules: Callable[[AsyncSession], Awaitable[Rules]],
        promised: Callable[[str], str],
        queue_search: QueueSearch | None,
        queue_tags: QueueTags | None,
        clock: Callable[[], datetime],
    ) -> None:
        """``rules``: what the person who asks has to pass. ``promised``: a sentence with the
        promise to report, when the agent will."""
        self._sessions = session_factory
        self._store = settings_store
        self._metadata = metadata
        self._rules = rules
        self._promised = promised
        self._queue_search = queue_search
        self._queue_tags = queue_tags
        self._clock = clock

    def handlers(
        self,
    ) -> Mapping[str, tuple[type[BaseModel], Callable[[Any], Awaitable[dict[str, Any]]]]]:
        return {
            REQUEST_TOOL: (RequestEbookArgs, self.request_ebook),
            CANCEL_EBOOK_TOOL: (EbookIdArgs, self.cancel_ebook),
        }

    @property
    def _hermes(self) -> HermesSettings:
        return self._store.current.hermes

    def _say(self, key: str, **params: Any) -> str:
        return say(self._hermes.language, key, **params)

    def _view(self, request: EbookRequest) -> dict[str, Any]:
        return ebook_view(self._store.current, request, current_caller())

    # --- request ---------------------------------------------------------------------------

    async def request_ebook(self, args: RequestEbookArgs) -> dict[str, Any]:
        caller = current_caller()
        login = caller.acting_login(self._hermes)
        async with self._sessions() as session:
            rules = await self._rules(session)
            joined = True
            asked_before = False
            try:
                request, joined = await request_or_join(
                    session,
                    await self._wanted(args),
                    login=login,
                    needs_approval=rules.needs_approval,
                )
            except EbookExistsError as exc:
                known = await session.get(EbookRequest, exc.request_id)
                if known is None:  # pragma: no cover - it was there a moment ago
                    raise ToolError(str(exc)) from None
                request, asked_before = known, True
            except EbookError as exc:
                raise ToolError(str(exc)) from None
            if rules.limits is not None and not joined:
                try:
                    await check_limits(session, login, rules.limits, added=1, now=self._clock())
                except LimitReachedError as exc:
                    await session.rollback()
                    raise ToolError(self._say("error.limit", error=str(exc))) from None
            if not caller.only_own and moves_on(request):
                # The reports go to the agent's one room, not to a person who may only request.
                await follow_ebook(session, request, by=login, created=not joined)
            if (
                request.status is EbookStatus.SEARCHING
                and request.searched_at is None
                and self._queue_search is not None
            ):
                await self._queue_search([request.id], session=session)
            if (
                joined
                and not asked_before
                and request.abs_item_id is not None
                and self._queue_tags is not None
            ):
                # Theirs from now on: the account of someone who sees only their own books in
                # Audiobookshelf needs the tag.
                await self._queue_tags(None, session=session)
            await session.commit()
            result, text = self._answer(request, caller, joined=joined, before=asked_before)
            return {"result": result, "text": text, "request": self._view(request)}

    async def _wanted(self, args: RequestEbookArgs) -> WantedEbook:
        if args.asin is None:
            return WantedEbook(
                title=args.title or "",
                authors=[args.author or ""],
                language=Language(args.language or Language.DE),  # the arguments require it
            )
        asin = args.asin.upper()
        try:
            found = await self._metadata().get_edition(asin)
        except IntegrationError as exc:
            raise ToolError(f"Audible could not be asked: {exc}") from None
        if found is None:
            raise ToolError(f"Audible does not know the ASIN {asin}")
        return from_edition(found)

    def _answer(
        self, request: EbookRequest, caller: Caller, *, joined: bool, before: bool
    ) -> tuple[str, str]:
        title = ebook_label(self._hermes.language, request)
        if request.status is EbookStatus.DONE:
            key = "request.already_available" if request.abs_item_id else "ebook.already_there"
            return "already_available", self._say(key, title=title)
        if request.status is EbookStatus.AWAITING_APPROVAL:
            return "waiting_for_approval", self._say("request.waiting", title=title)
        if not joined:
            return "requested", self._promised(self._say("request.requested", title=title))
        if caller.is_person and not before:
            text = self._say("ebook.joined", title=title, name=caller.name)
        else:
            text = self._say("request.already_requested", title=title)
        return "already_requested", self._promised(text)

    # --- cancel ----------------------------------------------------------------------------

    async def cancel_ebook(self, args: EbookIdArgs) -> dict[str, Any]:
        """A person takes back what they asked for; it goes on while others want it. An admin
        without a part in it ends it for everyone, as with an audiobook only while decisions
        through the agent are on."""
        caller = current_caller()
        async with self._sessions() as session:
            request = await session.scalar(
                select(EbookRequest).where(
                    EbookRequest.id == args.ebook_request_id, *visible_ebooks(caller)
                )
            )
            if request is None:
                raise ToolError(self._say("error.no_ebook", request_id=args.ebook_request_id))
            people = await people_of(session, request)
            own = await self._own_login(session, request, caller, people)
            if caller.only_own:
                if request.status not in WITHDRAWABLE or own is None:
                    raise ToolError(self._say("error.not_withdrawable", request_id=request.id))
                ended = await withdraw(session, request, own)
            else:
                if request.status not in OPEN_STATUSES:
                    raise ToolError(self._say("error.ebook_closed", request_id=request.id))
                if own is None and not decides(self._hermes):
                    raise ToolError(self._say("error.ebook_not_agents"))
                ended = own is None or not await let_go(session, request, own)
                if ended:
                    login = caller.acting_login(self._hermes)
                    await cancel_request(session, request, by=login)
            await session.commit()
            title = ebook_label(self._hermes.language, request)
            if not ended:
                return {"result": "left", "text": self._say("ebook.left", title=title)}
            return {
                "result": "cancelled",
                "text": self._say("cancel.done", title=title),
                "request": self._view(request),
            }

    async def _own_login(
        self, session: AsyncSession, request: EbookRequest, caller: Caller, people: Sequence[str]
    ) -> str | None:
        """The login of ``people`` the caller may let go of: their own, for an admin also the
        agent's, if the request came through it."""
        if caller.login is not None and caller.login in people:
            return caller.login
        agent = login_of(self._hermes)
        if caller.only_own or agent not in people:
            return None
        return agent if await followed_ebooks(session, [request.id]) else None
