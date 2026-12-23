"""Discover page: rows of covers, narrators, favourite narrators (UP-17) and the release
calendar.

Everything here is open to portal users (``@for_users``): it only shows the catalog of the
metadata provider and what AudioARR knows about those books, the same as the catalog search.
What is personal (favourite narrators, own wishes, the rows that follow them) is always the
caller's own.
"""

from collections.abc import Awaitable, Callable
from datetime import date, datetime
from typing import Annotated, Literal

import anyio
import httpx
from fastapi import APIRouter, Header, HTTPException, Query, Response, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.types import Receive, Scope, Send

from audioarr.api.deps import (
    AdaptationsDep,
    AdaptersDep,
    AiDep,
    CurrentUserDep,
    JobsDep,
    ListeningDep,
    MetadataDep,
    OtherLanguagesDep,
    SamplesDep,
    SessionDep,
    SettingsStoreDep,
)
from audioarr.api.roles import for_users
from audioarr.api.v1.catalog import CatalogHit, _hits
from audioarr.api.v1.schemas import RequestProgressOut
from audioarr.api.v1.views import wish_load_options
from audioarr.connections import Adapters
from audioarr.core.abs_accounts import abs_user_id_for
from audioarr.core.adaptation_links import AdaptationLinks, filmarr_links, tmdb_key
from audioarr.core.ai import AiService
from audioarr.core.ai import recommendations as ai_picks
from audioarr.core.auth import Principal
from audioarr.core.discover import (
    TASTE_ROWS,
    CalendarRequest,
    ListeningHistory,
    Reason,
    RowRequest,
    TooManyFavoritesError,
    Viewer,
    author_page,
    clean_name,
    continue_listening,
    editions_of,
    favorite_narrators,
    find_people,
    follow,
    has_taste,
    load_calendar,
    load_row,
    load_taste_row,
    narrator_books,
    similar_to,
    taste_of,
    unfollow,
    viewer_of,
)
from audioarr.core.language_fallback import fallback_language, languages_for
from audioarr.core.permissions import Permission
from audioarr.core.progress import RequestProgress, request_progress
from audioarr.core.settings import AppSettings, DiscoverRow, SettingsStore
from audioarr.core.types import Language
from audioarr.db.base import utcnow
from audioarr.db.models import Job, JobStatus, User, Wish
from audioarr.integrations.base import IntegrationError
from audioarr.integrations.knowledge.base import Adaptation
from audioarr.integrations.library.base import ListeningProgress
from audioarr.integrations.metadata.base import CatalogBrowser, EditionMetadata, MetadataProvider
from audioarr.integrations.metadata.samples import Sample, SampleUnavailableError
from audioarr.jobs import ai as ai_jobs
from audioarr.jobs.queue import JobQueue

router = APIRouter()

FILMARR_TIMEOUT = httpx.Timeout(5.0, connect=2.0)
"""The page of a book does not wait long for Filmarr: without it, the films come without links."""

PersonName = Annotated[str, Query(min_length=2, max_length=200)]
"""A name of a person (narrator or author) or a search for one."""


class DiscoverRowOut(BaseModel):
    key: DiscoverRow


class ListeningOut(BaseModel):
    """How far the caller got with a book in Audiobookshelf (row ``continue_listening``)."""

    progress: float
    """0 to 1."""
    finished: bool
    seconds_left: int | None
    """Listening time to the end; ``None`` for a finished book or one of unknown length."""
    at: datetime | None
    """The last progress."""


class DiscoverHit(CatalogHit):
    """A search hit with where the open request for its book stands (AP-190)."""

    progress: RequestProgressOut | None = None
    reason: str | None = None
    """Why the language model suggests it (row ``ai_recommendations``, UP-27)."""
    listening: ListeningOut | None = None
    """Only in the row ``continue_listening``."""
    next_volume: "DiscoverHit | None" = None
    """The volume after this one in its series, marked like every hit (row
    ``continue_listening``); ``None`` if the series ends here or the caller is further already."""


class AiRowState(BaseModel):
    """How the suggestions of the language model stand (row ``ai_recommendations``)."""

    pending: bool
    """New suggestions are being made; ask for the row again in a few seconds."""
    made_at: datetime | None
    """When the shown suggestions were made; ``None`` before the first run."""
    error: str | None
    """Why the last run brought nothing new. The shown suggestions are the older ones."""
    runs_left: int
    """Runs the person may still start in the next 24 hours ("Neue Vorschläge")."""
    model: str | None


class DiscoverRowItems(BaseModel):
    key: DiscoverRow
    language: Language
    items: list[DiscoverHit]
    subject: str | None = None
    """Whom or what the row follows from: the author of ``more_by_author``, the narrator of
    ``more_with_narrator``, the title of ``because_requested``."""
    ai: AiRowState | None = None
    """Only for ``ai_recommendations``."""


class CalendarHit(DiscoverHit):
    """A book of the release calendar."""

    release_date: date
    """The day AudioARR acts on: the search of a request for it starts then."""
    reasons: list[Reason]
    """Why it is in the caller's calendar, the most personal first."""
    monitored: bool
    """A monitored series or author covers it: AudioARR wishes it on the release day."""
    narrator: str | None
    """With the reason ``narrator``: the favourite narrator who reads it."""


class ReleaseCalendar(BaseModel):
    language: Language
    today: date
    """The day the calendar starts with, as AudioARR counts it (UTC)."""
    items: list[CalendarHit]
    """By release day, then title."""
    incomplete: bool
    """The metadata provider did not answer: favourite narrators and best sellers are missing."""


class NarratorOut(BaseModel):
    name: str
    language: Language
    favorite: bool
    """The caller follows this narrator."""
    books: list[DiscoverHit]
    """Newest release first, announced books included."""


class BookPage(BaseModel):
    book: DiscoverHit
    description: str | None
    publisher: str | None
    editions: list[DiscoverHit]
    """Every production of this book in its language: this one first, then unabridged
    readings, audio dramas, abridged ones."""
    samples: list[str] = Field(default_factory=list)
    """ASINs among ``editions`` that have a sample to listen to (``/books/{asin}/sample``)."""
    similar: list[DiscoverHit]
    """What the provider considers similar, without the editions."""
    fallback_language: Language | None = None
    """The language a wish of the caller for this book falls back to: their own fallback
    language, else ``general.fallback_language``; ``None`` for none. The request dialog starts
    from it."""


class OtherLanguageOut(BaseModel):
    """The same work in the other language, for asking for that one instead."""

    language: Language
    book: DiscoverHit | None
    """``None``: Audible has no edition in ``language`` that AudioARR can tell is the same
    work."""
    editions: list[DiscoverHit]
    """Every production of ``book``, ``book`` first. Empty without one."""
    sure: bool
    """Same title and author. ``False``: the language model named the title, so the person
    asking should look at the book before taking it."""


class AuthorSeries(BaseModel):
    asin: str | None
    name: str
    books: list[DiscoverHit]
    """In reading order."""


class AuthorPage(BaseModel):
    name: str
    language: Language
    series: list[AuthorSeries]
    """Newest series first."""
    standalone: list[DiscoverHit]
    """Newest first."""
    complete: bool = True
    """``False``: the provider lists more under the name than AudioARR reads, so older books
    can be missing."""


class PersonOut(BaseModel):
    name: str
    books: int
    """Books of theirs among the hits of the provider."""
    cover_url: str | None
    complete: bool = False
    """``books`` counts every book of theirs in the language, as their page lists them."""


class FavoriteNarratorIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)


class DismissIn(BaseModel):
    asin: str = Field(min_length=3, max_length=32)


async def _marked(
    session: AsyncSession,
    store: SettingsStore,
    editions: list[EditionMetadata],
    *,
    viewer: str | None,
) -> list[DiscoverHit]:
    """The editions as hits: in the library (with the link to Audiobookshelf), requested with
    the progress of the request (``wish.mine`` if ``viewer`` asked for it), or missing."""
    hits = await _hits(session, editions, store.current, viewer=viewer)
    wish_ids = {hit.wish.id for hit in hits if hit.wish is not None}
    progress: dict[int, RequestProgress] = {}
    if wish_ids:
        wishes = await session.scalars(
            select(Wish).where(Wish.id.in_(wish_ids)).options(*wish_load_options())
        )
        progress = await request_progress(
            session, list(wishes), settings=store.current, now=utcnow()
        )
    marked = []
    for hit in hits:
        found = progress.get(hit.wish.id) if hit.wish is not None else None
        marked.append(
            DiscoverHit(
                **dict(hit),
                progress=RequestProgressOut.model_validate(found) if found is not None else None,
            )
        )
    return marked


def _browser(metadata: MetadataProvider) -> CatalogBrowser | None:
    return metadata if isinstance(metadata, CatalogBrowser) else None


async def _language(
    session: SessionDep, store: SettingsStoreDep, viewer: Viewer, language: Language | None
) -> Language:
    """The language asked for, else the viewer's own, else the general default."""
    if language is not None:
        return language
    if viewer.user_id is not None:
        user = await session.get(User, viewer.user_id)
        if user is not None and user.default_language is not None:
            return user.default_language
    return store.current.general.default_language


async def _viewer(session: SessionDep, user: Principal) -> Viewer:
    return await viewer_of(session, user.name, is_admin=user.is_admin)


def _needs_account(viewer: Viewer) -> int:
    if viewer.user_id is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Lieblingssprecher gibt es nur für angemeldete Nutzer"
        )
    return viewer.user_id


@router.get("/rows")
@for_users
async def rows(
    session: SessionDep, store: SettingsStoreDep, ai: AiDep, user: CurrentUserDep
) -> list[DiscoverRowOut]:
    """The rows of the discover page in the order an admin set. The row of favourite
    narrators only appears for someone who follows at least one, the rows that follow own
    requests for someone who requested a book or is linked with Audiobookshelf, the row of
    the language model also only with a provider set up, the row of the listening progress
    only for someone linked with Audiobookshelf."""
    viewer = await _viewer(session, user)
    follows = viewer.user_id is not None and bool(await favorite_narrators(session, viewer.user_id))
    requested = viewer.user_id is not None and await has_taste(session, viewer.login)
    linked = viewer.user_id is not None and bool(await abs_user_id_for(session, viewer.login))
    shown = []
    for row in store.current.discover.rows:
        if row is DiscoverRow.CONTINUE_LISTENING and not linked:
            continue
        if row is DiscoverRow.FAVORITE_NARRATORS and not follows:
            continue
        if row in TASTE_ROWS and not requested:
            continue
        if row is DiscoverRow.AI_RECOMMENDATIONS and not (requested and ai.configured):
            continue
        shown.append(DiscoverRowOut(key=row))
    return shown


async def _heard(
    session: AsyncSession,
    store: SettingsStore,
    adapters: Adapters,
    listening: ListeningHistory,
    viewer: Viewer,
) -> list[ListeningProgress]:
    """The viewer's listening progress in Audiobookshelf, empty without a linked account."""
    if viewer.user_id is None:
        return []
    abs_user_id = await abs_user_id_for(session, viewer.login)
    if abs_user_id is None:
        return []
    return await listening.of(
        abs_user_id, lambda: adapters.library_accounts(store.current.audiobookshelf)
    )


@router.get("/rows/{row}", responses={status.HTTP_502_BAD_GATEWAY: {"description": "provider"}})
@for_users
async def row_items(
    row: DiscoverRow,
    session: SessionDep,
    metadata: MetadataDep,
    store: SettingsStoreDep,
    adapters: AdaptersDep,
    listening: ListeningDep,
    ai: AiDep,
    jobs: JobsDep,
    user: CurrentUserDep,
    language: Language | None = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> DiscoverRowItems:
    """The covers of one row, each with what AudioARR knows about the book.

    ``ai_recommendations`` shows the stored suggestions, usually made in the background
    already, and starts a new run when one is due (``ai.pending``); it never waits for the
    model. ``continue_listening`` shows the caller's books of every language, each with
    ``listening`` and, if its series goes on, ``next_volume``.
    """
    if row not in store.current.discover.rows and not user.is_admin:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Diese Reihe ist ausgeblendet")
    viewer = await _viewer(session, user)
    wanted = await _language(session, store, viewer, language)
    if row is DiscoverRow.AI_RECOMMENDATIONS:
        tastes = _taste_check(session, store, adapters, listening, viewer, wanted)
        return await _ai_row(session, store, ai, jobs, viewer, wanted, limit, tastes)
    if row is DiscoverRow.CONTINUE_LISTENING:
        heard = await _heard(session, store, adapters, listening, viewer)
        items = await _listening_items(session, store, metadata, heard, limit, viewer)
        return DiscoverRowItems(key=row, language=wanted, items=items)
    request = RowRequest(row=row, language=wanted, viewer=viewer, today=date.today(), limit=limit)
    subject = None
    try:
        if row in TASTE_ROWS:
            heard = await _heard(session, store, adapters, listening, viewer)
            found = await load_taste_row(session, metadata, request, heard)
            editions, subject = found.editions, found.subject
        else:
            editions = await load_row(session, _browser(metadata), request)
    except IntegrationError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
    items = await _marked(session, store, editions, viewer=user.name)
    return DiscoverRowItems(key=row, language=wanted, items=items, subject=subject)


async def _listening_items(
    session: AsyncSession,
    store: SettingsStore,
    metadata: MetadataProvider,
    heard: list[ListeningProgress],
    limit: int,
    viewer: Viewer,
) -> list[DiscoverHit]:
    """The row ``continue_listening``: the books the caller is in, each with the next volume."""
    found = await continue_listening(session, metadata, heard, now=utcnow(), limit=limit)
    books = await _marked(session, store, [entry.edition for entry in found], viewer=viewer.login)
    following = iter(
        await _marked(
            session,
            store,
            [entry.next_volume for entry in found if entry.next_volume is not None],
            viewer=viewer.login,
        )
    )
    return [
        hit.model_copy(
            update={
                "listening": ListeningOut(
                    progress=entry.progress,
                    finished=entry.finished,
                    seconds_left=entry.seconds_left,
                    at=entry.at,
                ),
                "next_volume": next(following) if entry.next_volume is not None else None,
            }
        )
        for entry, hit in zip(found, books, strict=True)
    ]


# --- Release calendar ------------------------------------------------------------------------


@router.get("/calendar")
@for_users
async def release_calendar(
    session: SessionDep,
    metadata: MetadataDep,
    store: SettingsStoreDep,
    user: CurrentUserDep,
    language: Language | None = None,
    days_ahead: Annotated[int, Query(ge=1, le=730)] = 365,
) -> ReleaseCalendar:
    """What comes out from today on in one language, for the caller: own requests and
    watchlist, the next volumes of series in the library, favourite narrators and announced
    best sellers (``core/discover/calendar.py``). Books in the library are left out."""
    viewer = await _viewer(session, user)
    wanted = await _language(session, store, viewer, language)
    today = utcnow().date()
    found = await load_calendar(
        session,
        _browser(metadata),
        CalendarRequest(language=wanted, viewer=viewer, today=today, days_ahead=days_ahead),
    )
    hits = await _marked(
        session, store, [entry.edition for entry in found.entries], viewer=user.name
    )
    items = [
        CalendarHit(
            **{**dict(hit), "release_date": entry.release_date},
            reasons=list(entry.reasons),
            monitored=entry.monitored,
            narrator=entry.narrator,
        )
        for hit, entry in zip(hits, found.entries, strict=True)
        if not hit.owned
    ]
    return ReleaseCalendar(language=wanted, today=today, items=items, incomplete=found.incomplete)


# --- Suggestions of the language model (UP-27) ---------------------------------------------


async def _running_run(session: AsyncSession, user_id: int, language: Language) -> Job | None:
    """A run that waits or runs, also one the background started."""
    key = ai_jobs.recommendations_key(user_id, language)
    found: Job | None = await session.scalar(
        select(Job)
        .where(Job.dedupe_key == key, Job.status.in_((JobStatus.QUEUED, JobStatus.RUNNING)))
        .limit(1)
    )
    return found


async def _ai_state(
    session: AsyncSession,
    store: SettingsStore,
    ai: AiService,
    jobs: JobQueue,
    viewer: Viewer,
    user_id: int,
    language: Language,
    *,
    start: Callable[[], Awaitable[bool]] | None,
) -> tuple[AiRowState, list[ai_picks.Recommended]]:
    """The state of the row. With ``start``, a due run is queued (within the runs per day) if
    ``start`` says the viewer has a taste in ``language``."""
    settings = store.current.discover
    now = utcnow()
    stored = await ai_picks.stored_recommendations(session, user_id, language)
    running = await _running_run(session, user_id, language)
    left = max(0, settings.ai_runs_per_day - await ai_picks.runs_today(session, viewer.login, now))
    if (
        start is not None
        and running is None
        and left > 0
        and ai.configured
        and ai_picks.is_due(stored, now, settings)
        and await start()
    ):
        running = await ai_jobs.queue_recommendations(
            jobs, user_id, language, actor=viewer.login, trigger="visit"
        )
    made = stored is not None and (stored.status == "ok" or bool(stored.items))
    state = AiRowState(
        pending=running is not None,
        made_at=stored.made_at if stored is not None and made else None,
        error=stored.error if stored is not None and stored.status != "ok" else None,
        runs_left=left,
        model=(stored.model or None) if stored is not None and made else None,
    )
    return state, ai_picks.recommended(stored)


def _taste_check(
    session: AsyncSession,
    store: SettingsStore,
    adapters: Adapters,
    listening: ListeningHistory,
    viewer: Viewer,
    language: Language,
) -> Callable[[], Awaitable[bool]]:
    """Whether the viewer requested or heard something in ``language``; asked only when a run
    is due."""

    async def check() -> bool:
        heard = await _heard(session, store, adapters, listening, viewer)
        return bool(await taste_of(session, viewer.login, language, heard))

    return check


async def _ai_row(
    session: AsyncSession,
    store: SettingsStore,
    ai: AiService,
    jobs: JobQueue,
    viewer: Viewer,
    language: Language,
    limit: int,
    tastes: Callable[[], Awaitable[bool]],
) -> DiscoverRowItems:
    key = DiscoverRow.AI_RECOMMENDATIONS
    if viewer.user_id is None or not ai.configured:
        return DiscoverRowItems(key=key, language=language, items=[])
    state, found = await _ai_state(
        session, store, ai, jobs, viewer, viewer.user_id, language, start=tastes
    )
    # Someone who looks gets new suggestions in the background (``background_runs``).
    if await ai_picks.mark_seen(session, viewer.user_id, language, utcnow()):
        await session.commit()
    hidden = {entry.asin for entry in await ai_picks.dismissed(session, viewer.user_id)}
    shown = [
        entry
        for entry in found
        if entry.edition.provider_id not in hidden and entry.edition.language is language
    ][:limit]
    hits = await _marked(session, store, [entry.edition for entry in shown], viewer=viewer.login)
    reasons = {entry.edition.provider_id: entry.reason for entry in shown}
    items = [hit.model_copy(update={"reason": reasons.get(hit.asin)}) for hit in hits]
    return DiscoverRowItems(key=key, language=language, items=items, ai=state)


def _needs_ai_account(viewer: Viewer, ai: AiService) -> int:
    if viewer.user_id is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "KI-Vorschläge gibt es nur für angemeldete Nutzer"
        )
    if not ai.configured:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Es ist kein KI-Anbieter eingerichtet (Einstellungen, KI und Websuche)",
        )
    return viewer.user_id


@router.post(
    "/ai-recommendations",
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        status.HTTP_409_CONFLICT: {"description": "no AI provider, no account, nothing heard"},
        status.HTTP_429_TOO_MANY_REQUESTS: {"description": "no runs left today"},
    },
)
@for_users
async def renew_ai_recommendations(
    session: SessionDep,
    store: SettingsStoreDep,
    ai: AiDep,
    jobs: JobsDep,
    adapters: AdaptersDep,
    listening: ListeningDep,
    user: CurrentUserDep,
    language: Language | None = None,
) -> AiRowState:
    """Ask the language model for new suggestions now ("Neue Vorschläge"). Runs in the
    background; a run that is already going is returned."""
    viewer = await _viewer(session, user)
    user_id = _needs_ai_account(viewer, ai)
    wanted = await _language(session, store, viewer, language)
    state, _found = await _ai_state(session, store, ai, jobs, viewer, user_id, wanted, start=None)
    if state.pending:
        return state
    if state.runs_left <= 0:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Für heute sind keine neuen KI-Vorschläge mehr frei, morgen wieder",
        )
    if not await _taste_check(session, store, adapters, listening, viewer, wanted)():
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Für Vorschläge braucht die KI etwas, das du gehört oder angefragt hast",
        )
    await ai_jobs.queue_recommendations(jobs, user_id, wanted, actor=viewer.login, trigger="button")
    return state.model_copy(update={"pending": True})


async def _suggested(session: AsyncSession, user_id: int, asin: str) -> EditionMetadata | None:
    for language in Language:
        stored = await ai_picks.stored_recommendations(session, user_id, language)
        for entry in ai_picks.recommended(stored):
            if entry.edition.provider_id == asin:
                return entry.edition
    return None


@router.post("/ai-recommendations/dismissed", status_code=status.HTTP_204_NO_CONTENT)
@for_users
async def dismiss_ai_recommendation(
    body: DismissIn, session: SessionDep, ai: AiDep, user: CurrentUserDep
) -> Response:
    """Not interested: hide a suggestion; the model is told not to suggest it again."""
    user_id = _needs_ai_account(await _viewer(session, user), ai)
    edition = await _suggested(session, user_id, body.asin)
    if edition is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"{body.asin} ist kein Vorschlag der KI für dich"
        )
    await ai_picks.dismiss(session, user_id, edition)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/ai-recommendations/dismissed/{asin}", status_code=status.HTTP_204_NO_CONTENT)
@for_users
async def undo_dismiss_ai_recommendation(
    asin: str, session: SessionDep, ai: AiDep, user: CurrentUserDep
) -> Response:
    """Show a hidden suggestion again (undo of "Nicht interessiert")."""
    user_id = _needs_ai_account(await _viewer(session, user), ai)
    await ai_picks.undo_dismiss(session, user_id, asin)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/narrator", responses={status.HTTP_502_BAD_GATEWAY: {"description": "provider"}})
@for_users
async def narrator(
    name: PersonName,
    session: SessionDep,
    metadata: MetadataDep,
    store: SettingsStoreDep,
    user: CurrentUserDep,
    language: Language | None = None,
) -> NarratorOut:
    """Everything a narrator reads in one language (AP-176)."""
    viewer = await _viewer(session, user)
    wanted = await _language(session, store, viewer, language)
    browser = _browser(metadata)
    clean = clean_name(name)
    try:
        editions = await narrator_books(browser, clean, wanted) if browser else []
    except IntegrationError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
    favorites = (
        await favorite_narrators(session, viewer.user_id) if viewer.user_id is not None else []
    )
    return NarratorOut(
        name=clean,
        language=wanted,
        favorite=clean in favorites,
        books=await _marked(session, store, editions, viewer=user.name),
    )


@router.get(
    "/books/{asin}",
    responses={
        status.HTTP_404_NOT_FOUND: {"description": "unknown ASIN"},
        status.HTTP_502_BAD_GATEWAY: {"description": "provider"},
    },
)
@for_users
async def book_page(
    asin: str,
    session: SessionDep,
    metadata: MetadataDep,
    store: SettingsStoreDep,
    user: CurrentUserDep,
    language: Language | None = None,
) -> BookPage:
    """One edition with its other productions and similar titles (AP-171). Saves nothing.
    ``fallback_language`` follows the languages of the caller (``languages_for``)."""
    try:
        edition = await metadata.get_edition(asin, language=language)
    except IntegrationError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
    if edition is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Audible kennt {asin} nicht")
    editions = await editions_of(metadata, edition)
    similar = await similar_to(
        _browser(metadata), edition, exclude=[e.provider_id for e in editions]
    )
    hits = await _marked(session, store, [*editions, *similar], viewer=user.name)
    productions = _same_book(hits[: len(editions)])
    return BookPage(
        book=productions[0],
        description=edition.description,
        publisher=edition.publisher,
        editions=productions,
        samples=[e.provider_id for e in editions if e.sample_url],
        similar=hits[len(editions) :],
        fallback_language=(
            fallback_language(
                await languages_for(session, store.current.general, user.name), edition.language
            )
            if edition.language is not None
            else None
        ),
    )


@router.get(
    "/books/{asin}/other-language",
    responses={
        status.HTTP_403_FORBIDDEN: {"description": "may not request"},
        status.HTTP_404_NOT_FOUND: {"description": "unknown ASIN, or no language known"},
        status.HTTP_502_BAD_GATEWAY: {"description": "provider"},
    },
)
@for_users
async def other_language(
    asin: str,
    session: SessionDep,
    metadata: MetadataDep,
    ai: AiDep,
    store: SettingsStoreDep,
    lookup: OtherLanguagesDep,
    user: CurrentUserDep,
) -> OtherLanguageOut:
    """The same work in the other language with its productions, for the request dialog.
    Saves nothing. Only for those who may request: the lookup can ask the language model."""
    if not user.can(Permission.REQUEST):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Du darfst keine Hörbücher anfragen")
    try:
        edition = await metadata.get_edition(asin)
        if edition is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"Audible kennt {asin} nicht")
        asker = None if user.is_admin else user.name
        found = await lookup.of(edition, metadata, ai, asker=asker)
        if found is None:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, f"Die Sprache von {asin} ist nicht bekannt"
            )
        editions = await editions_of(metadata, found.edition) if found.edition else []
    except IntegrationError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
    productions = _same_book(await _marked(session, store, editions, viewer=user.name))
    return OtherLanguageOut(
        language=found.language,
        book=productions[0] if productions else None,
        editions=productions,
        sure=found.sure,
    )


class AdaptationOut(BaseModel):
    """A film or series that is based on the book."""

    id: str
    """The item at Wikidata (``Q1234``)."""
    url: str
    """Its page at Wikidata."""
    kind: Literal["movie", "series"]
    tmdb_id: int
    """The number at TMDB: how Seerr and Filmarr know the title."""
    names: dict[str, str]
    """The title by language (``de``, ``en``); one language may be missing."""
    year: int | None
    via: Literal["work", "series"]
    """``work``: based on this very book. ``series``: on the series of books it is part of."""
    links: AdaptationLinks | None = None
    """Where to watch or ask for it, from Filmarr (``docs/verfilmungen.md``). ``None`` while
    Filmarr is not set up or does not answer."""


class AdaptationsOut(BaseModel):
    state: Literal["off", "none", "found", "unavailable"]
    """``off``: the switch is off, nobody was asked. ``none``: no film known. ``unavailable``:
    Wikidata did not answer."""
    items: list[AdaptationOut]


@router.get(
    "/books/{asin}/adaptations",
    responses={
        status.HTTP_404_NOT_FOUND: {"description": "unknown ASIN"},
        status.HTTP_502_BAD_GATEWAY: {"description": "provider"},
    },
)
@for_users
async def book_adaptations(
    asin: str,
    metadata: MetadataDep,
    store: SettingsStoreDep,
    lookup: AdaptationsDep,
    adapters: AdaptersDep,
    user: CurrentUserDep,
) -> AdaptationsOut:
    """The films and series based on the book, from Wikidata (``docs/verfilmungen.md``).
    Only with the switch ``adaptations.enabled`` on; off, nobody is asked. With Filmarr set up,
    each comes with where to watch or ask for it; Filmarr's own page only for admins."""
    if not store.current.adaptations.enabled:
        return AdaptationsOut(state="off", items=[])
    try:
        edition = await metadata.get_edition(asin)
    except IntegrationError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
    if edition is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Audible kennt {asin} nicht")
    found = await lookup.of(
        edition.title, edition.authors, edition.language.value if edition.language else None
    )
    links = await _links_of(adapters, store.current, found.items, admin=user.is_admin)
    return AdaptationsOut(
        state=found.state,
        items=[
            AdaptationOut(
                id=one.id,
                url=f"https://www.wikidata.org/wiki/{one.id}",
                kind=one.kind,
                tmdb_id=one.tmdb_id,
                names=dict(one.names),
                year=one.year,
                via=one.via,
                links=links.get(tmdb_key(one)),
            )
            for one in found.items
        ],
    )


async def _links_of(
    adapters: AdaptersDep, settings: AppSettings, items: tuple[Adaptation, ...], *, admin: bool
) -> dict[str, AdaptationLinks]:
    """What Filmarr says about the films, empty without Filmarr or when it does not answer."""
    if not items:
        return {}
    client = adapters.filmarr_or_none(settings.filmarr, timeout=FILMARR_TIMEOUT)
    if client is None:
        return {}
    async with client:
        return await filmarr_links(client, items, admin=admin)


class _PassedOn(StreamingResponse):
    """A sample on its way to the browser. Lets go of Audible however the answer ends."""

    def __init__(self, sample: Sample, *, headers: dict[str, str]) -> None:
        super().__init__(
            sample.chunks(),
            status_code=sample.status,
            headers=headers,
            media_type=sample.media_type,
        )
        self._sample = sample

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            # Also when the listener closes the page in the middle of the sample.
            with anyio.CancelScope(shield=True):
                await self._sample.aclose()


@router.get(
    "/books/{asin}/sample",
    response_class=Response,
    responses={
        status.HTTP_200_OK: {"content": {"audio/mpeg": {}}},
        status.HTTP_206_PARTIAL_CONTENT: {"content": {"audio/mpeg": {}}},
        status.HTTP_404_NOT_FOUND: {"description": "unknown ASIN, or no sample"},
        status.HTTP_502_BAD_GATEWAY: {"description": "provider"},
    },
)
@for_users
async def book_sample(
    asin: str,
    metadata: MetadataDep,
    samples: SamplesDep,
    byte_range: Annotated[str | None, Header(alias="Range")] = None,
) -> Response:
    """A few minutes of the recording, to listen to before requesting. Saves nothing.

    AudioARR fetches the sample at Audible and passes it on, so the browser only talks to
    AudioARR. ``Range`` is passed on too: browsers seek with it, Safari does not play without.
    """
    try:
        edition = await metadata.get_edition(asin)
    except IntegrationError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
    if edition is None or not edition.sample_url:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Keine Hörprobe für {asin}")
    try:
        sample = await samples.open(edition.sample_url, byte_range=byte_range)
    except SampleUnavailableError as exc:
        code = status.HTTP_404_NOT_FOUND if exc.missing else status.HTTP_502_BAD_GATEWAY
        raise HTTPException(code, str(exc)) from None
    # The sample of an edition never changes; the browser may keep it for the day.
    return _PassedOn(sample, headers={**sample.headers, "Cache-Control": "private, max-age=86400"})


def _same_book(editions: list[DiscoverHit]) -> list[DiscoverHit]:
    """Productions of one book share its state: AudioARR wishes and owns books, not editions.

    Only editions AudioARR has not seen yet take it over; a known one keeps its own book.
    """
    known = next((hit for hit in editions if hit.book_id is not None), None)
    if known is None:
        return editions
    shared = {
        "book_id": known.book_id,
        "wish": known.wish,
        "owned": known.owned,
        "locked": known.locked,
        "library_url": known.library_url,
        "progress": known.progress,
    }
    return [hit if hit.book_id is not None else hit.model_copy(update=shared) for hit in editions]


@router.get("/author", responses={status.HTTP_502_BAD_GATEWAY: {"description": "provider"}})
@for_users
async def author(
    name: PersonName,
    session: SessionDep,
    metadata: MetadataDep,
    store: SettingsStoreDep,
    user: CurrentUserDep,
    language: Language | None = None,
) -> AuthorPage:
    """The books of an author in one language, by series (AP-171)."""
    wanted = await _language(session, store, await _viewer(session, user), language)
    try:
        works = await author_page(metadata, name, wanted)
    except IntegrationError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
    series = []
    for group in works.series:
        series.append(
            AuthorSeries(
                asin=group.asin,
                name=group.name,
                books=await _marked(session, store, group.editions, viewer=user.name),
            )
        )
    return AuthorPage(
        name=works.name,
        language=wanted,
        series=series,
        standalone=await _marked(session, store, works.standalone, viewer=user.name),
        complete=works.complete,
    )


@router.get("/people", responses={status.HTTP_502_BAD_GATEWAY: {"description": "provider"}})
@for_users
async def people(
    q: PersonName,
    session: SessionDep,
    metadata: MetadataDep,
    store: SettingsStoreDep,
    user: CurrentUserDep,
    kind: Literal["author", "narrator"] = "author",
    language: Language | None = None,
) -> list[PersonOut]:
    """Search authors or narrators by name, most books first."""
    wanted = await _language(session, store, await _viewer(session, user), language)
    try:
        found = await find_people(
            metadata, _browser(metadata), q, narrators=kind == "narrator", language=wanted
        )
    except IntegrationError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
    return [
        PersonOut(name=p.name, books=p.books, cover_url=p.cover_url, complete=p.complete)
        for p in found
    ]


@router.get("/favorite-narrators")
@for_users
async def list_favorite_narrators(session: SessionDep, user: CurrentUserDep) -> list[str]:
    """The narrators the caller follows, the one followed last first."""
    viewer = await _viewer(session, user)
    if viewer.user_id is None:
        return []
    return await favorite_narrators(session, viewer.user_id)


@router.post("/favorite-narrators", status_code=status.HTTP_201_CREATED)
@for_users
async def add_favorite_narrator(
    body: FavoriteNarratorIn, session: SessionDep, user: CurrentUserDep
) -> list[str]:
    """Follow a narrator: their new books get a row on the discover page."""
    user_id = _needs_account(await _viewer(session, user))
    try:
        await follow(session, user_id, body.name)
    except TooManyFavoritesError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    await session.commit()
    return await favorite_narrators(session, user_id)


@router.delete("/favorite-narrators", status_code=status.HTTP_204_NO_CONTENT)
@for_users
async def remove_favorite_narrator(
    name: PersonName, session: SessionDep, user: CurrentUserDep
) -> Response:
    """Stop following a narrator. Not following them is no error."""
    user_id = _needs_account(await _viewer(session, user))
    await unfollow(session, user_id, name)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
