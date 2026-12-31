"""Jobs of the language model features (``ai.*``) and the wiring of ``AiService``.

A feature runs as a job because one call to a large model can take a minute or more, longer
than a reverse proxy waits for an answer. The API queues the job, the web UI asks for its
result (``GET /api/v1/ai/tasks/{id}``).

A job that ran to the end succeeds even when the model could not help: its result is
``{"ok": false, "error": "..."}`` with a message for the UI. Only unexpected errors fail it.

ai.recommendations_schedule:  every hour ──> people whose suggestions are due
                              (``core/ai/recommendations.background_runs``) ──> ai.recommendations
ai.library_check_ahead:       started by the swipe page ──> the next cards of the deck without
                              a check (``core/library/swipe.waiting``) ──> ai.library_check, a
                              few at a time, until the deck is checked; then the books without
                              a volume number whose series the model decides
ai.library_check:             one folder ──> ``LibraryCheckAdvice``; its ``series_decision``
                              goes to the row and the library is checked again
                              (``keep_series_decision``). A folder without a book is linked
                              when the answer is sure (``core/library/automatch``)
ai.library_match:             queued after the library was read ──> a check of every folder
                              without a book that the rules of ``automatch`` left open, a few
                              at a time; answers from earlier checks are applied without
                              asking again
"""

import asyncio
from collections.abc import Awaitable, Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.connections import Adapters, NotConfiguredError
from audioarr.core.ai import AiError, AiNotConfiguredError, AiService, ClientFactory
from audioarr.core.ai.chapter_names import ChapterNamesError, suggest_chapter_names
from audioarr.core.ai.library_check import (
    REVISION,
    LibraryCheckAdvice,
    LibraryCheckError,
    Prober,
    check_item,
)
from audioarr.core.ai.metadata import MetadataAdviceError, advise_metadata
from audioarr.core.ai.recommendations import (
    Listening,
    RecommendationsError,
    background_runs,
    dedupe_subject,
    recommend,
)
from audioarr.core.ai.release_match import ReleaseAdviceError, advise_release
from audioarr.core.ai.research import WebResearch
from audioarr.core.ai.wish_intent import WishIntentError, understand_wish
from audioarr.core.companion.taste import Films
from audioarr.core.importer.ffprobe import run_ffprobe
from audioarr.core.library import automatch, swipe
from audioarr.core.library.review import (
    check_library,
    clear_ai_series,
    set_ai_series,
    undecided_in_series_folders,
)
from audioarr.core.settings import AiSettings, DiscoverRow, DiscoverSettings
from audioarr.core.settings.schema import LibrarySettings
from audioarr.core.types import Language
from audioarr.db.base import utcnow
from audioarr.db.models import Job, JobStatus, LibraryItem
from audioarr.integrations.ai.base import AiClient
from audioarr.integrations.metadata.base import MetadataProvider
from audioarr.jobs.kinds import LIBRARY_LOOKUP, LIBRARY_MATCH_AI, queue_request_tags
from audioarr.jobs.queue import ACTIVE_STATUSES, JobQueue
from audioarr.jobs.registry import JobContext, JobRegistry, JobResult, RetryLater

PURGE_CALLS = "ai.purge_calls"
RELEASE_MATCH = "ai.release_match"
WISH_INTENT = "ai.wish_intent"
METADATA = "ai.metadata"
CHAPTER_NAMES = "ai.chapter_names"
LIBRARY_CHECK = "ai.library_check"
PARALLEL_CHECKS = 3
"""Folders the model looks at at the same time. What it answers is taken over one at a time."""
RECOMMENDATIONS = "ai.recommendations"
RECOMMENDATIONS_SCHEDULE = "ai.recommendations_schedule"
SCHEDULE_EVERY = timedelta(hours=1)
LIBRARY_CHECK_AHEAD = "ai.library_check_ahead"
AHEAD_CHUNK = 10
"""Checks of the deck that wait in the queue at most."""
AHEAD_LOW = 3
"""More are queued once fewer than this many wait."""
AHEAD_EVERY = timedelta(seconds=30)
RETRY_FAILED_AFTER = timedelta(hours=6)
"""A check that failed is tried again by itself after this long (a limit, an outage)."""
FAILING = 5
"""This many checks failing in a row within ``FAILING_FOR`` stop the checks ahead: the provider
is down or refuses, and every further folder would only fail the same way."""
FAILING_FOR = timedelta(minutes=15)

FEATURE_KINDS = (
    RELEASE_MATCH,
    WISH_INTENT,
    METADATA,
    CHAPTER_NAMES,
    LIBRARY_CHECK,
    RECOMMENDATIONS,
)
"""Jobs whose result the web UI reads through ``/api/v1/ai/tasks``."""

TIMEOUT = timedelta(minutes=10)

_EXPECTED = (
    AiError,
    ChapterNamesError,
    LibraryCheckError,
    MetadataAdviceError,
    RecommendationsError,
    ReleaseAdviceError,
    WishIntentError,
)


def client_factory(adapters: Adapters) -> ClientFactory:
    """Builds clients through ``adapters``; incomplete settings become ``AiNotConfiguredError``."""

    def build(settings: AiSettings) -> AiClient:
        try:
            return adapters.ai_client(settings)
        except NotConfiguredError as exc:
            raise AiNotConfiguredError(exc.missing) from exc

    return build


def dedupe_key(kind: str, subject: int | str) -> str:
    """One running job per feature and subject; also how the API finds the last result."""
    return f"{kind}:{subject}"


class CheckState(StrEnum):
    """How far the check of one book folder by the language model is."""

    READY = "ready"
    """Checked, and the result is about the folder as it is now."""
    FAILED = "failed"
    """The newest check did not work out (limit, outage, unreadable folder)."""
    RUNNING = "running"
    """Queued or running."""
    NONE = "none"
    """Never checked, or checked before the folder was linked to another book."""


@dataclass(frozen=True)
class LastCheck:
    job_id: int
    state: CheckState
    finished_at: datetime | None

    def due(self, now: datetime) -> bool:
        """Worth queueing (again)."""
        if self.state is CheckState.NONE:
            return True
        return (
            self.state is CheckState.FAILED
            and self.finished_at is not None
            and now - self.finished_at >= RETRY_FAILED_AFTER
        )


async def last_library_checks(
    session: AsyncSession, items: Sequence[LibraryItem], *, series_for: Collection[int] = ()
) -> dict[int, LastCheck]:
    """The newest ``ai.library_check`` per folder, without its (large) result. Folders never
    checked are left out.

    A result counts for the folder as it is now when path and linked book are the ones that
    were checked: linking a folder anew makes its check stale. ``series_for``: ids of folders
    whose series the model has to decide (books without a volume number). For them a result
    from before the model was asked for that (``library_check.REVISION``) is stale as well.
    """
    by_key = {dedupe_key(LIBRARY_CHECK, item.id): item for item in items}
    if not by_key:
        return {}
    rows = await session.execute(
        select(
            Job.id,
            Job.dedupe_key,
            Job.status,
            Job.finished_at,
            func.json_extract(Job.result, "$.ok"),
            func.json_extract(Job.result, "$.value.path"),
            func.json_extract(Job.result, "$.value.catalog.book_id"),
            func.json_extract(Job.result, "$.value.revision"),
        )
        .where(Job.dedupe_key.in_(list(by_key)))
        .order_by(Job.id.desc())
    )
    found: dict[int, LastCheck] = {}
    for job_id, key, status, finished_at, ok, path, book_id, revision in rows:
        item = by_key[key]
        if item.id in found:
            continue
        if status in ACTIVE_STATUSES:
            state = CheckState.RUNNING
        elif status is not JobStatus.SUCCEEDED or not ok:
            state = CheckState.FAILED
        elif (
            path == item.path
            and book_id == item.book_id
            and not (item.id in series_for and int(revision or 1) < REVISION)
        ):
            state = CheckState.READY
        else:
            state = CheckState.NONE
        found[item.id] = LastCheck(job_id=job_id, state=state, finished_at=finished_at)
    return found


async def keep_series_decision(
    session: AsyncSession, advice: LibraryCheckAdvice, settings: LibrarySettings
) -> bool:
    """Hand what the model decided about the series of a book to the check of the library
    (``review.shelf_entry``) and check the library again, so that the proposal follows.
    ``True`` when the decision is new. Commits then.

    Without a decision (the model does not take the link for right) an older one is dropped.
    """
    # The row as it is now: the answer of the model took a while.
    item = await session.get(LibraryItem, advice.library_item_id, populate_existing=True)
    if item is None or advice.catalog is None or advice.catalog.book_id != item.book_id:
        # Linked anew in the meantime: the answer is about another book.
        return False
    decision = advice.series_decision
    if decision is None:
        changed = clear_ai_series(item)
    else:
        changed = set_ai_series(item, decision.series, decision.position)
    if not changed:
        return False
    await session.flush()
    await check_library(session, settings, now=utcnow())
    await session.commit()
    return True


async def series_decisions_due(session: AsyncSession, *, now: datetime) -> bool:
    """Whether a book without a card waits for the model to decide its series
    (``review.undecided_in_series_folders``)."""
    others = await undecided_in_series_folders(session)
    last = await last_library_checks(session, others, series_for={item.id for item in others})
    return any(item.id not in last or last[item.id].due(now) for item in others)


async def queue_library_check(queue: JobQueue, item_id: int, *, actor: str) -> Job:
    """Check one book folder; a check of it that waits or runs already is returned."""
    return await queue.enqueue(
        LIBRARY_CHECK,
        {"library_item_id": item_id, "actor": actor},
        dedupe_key=dedupe_key(LIBRARY_CHECK, item_id),
    )


async def queue_check_ahead(queue: JobQueue, *, actor: str) -> Job:
    """Check the cards of the swipe deck in the background, the next ones first. One at a
    time: while it runs, another call changes nothing."""
    return await queue.enqueue(
        LIBRARY_CHECK_AHEAD, {"actor": actor}, dedupe_key=LIBRARY_CHECK_AHEAD
    )


def recommendations_key(user_id: int, language: Language) -> str:
    return dedupe_key(RECOMMENDATIONS, dedupe_subject(user_id, language))


async def queue_recommendations(
    queue: JobQueue, user_id: int, language: Language, *, actor: str, trigger: str
) -> Job:
    """A run for one person and language; a run that waits or runs already is returned.
    ``trigger``: ``visit``, ``button`` or ``schedule``, for the job list."""
    return await queue.enqueue(
        RECOMMENDATIONS,
        {"user_id": user_id, "language": language.value, "actor": actor, "trigger": trigger},
        dedupe_key=recommendations_key(user_id, language),
    )


def register(
    registry: JobRegistry,
    service: AiService,
    *,
    session_factory: async_sessionmaker[AsyncSession],
    metadata: MetadataProvider,
    research: WebResearch,
    library_settings: Callable[[], LibrarySettings] = LibrarySettings,
    discover_settings: Callable[[], DiscoverSettings] = DiscoverSettings,
    listening: Listening | None = None,
    films: Films | None = None,
    catalog: Callable[[], MetadataProvider] | None = None,
    queue: JobQueue | None = None,
    default_language: Callable[[], Language] = lambda: Language.DE,
    probe: Prober = run_ffprobe,
) -> None:
    """For the suggestions of UP-27: ``listening`` reads the progress of an Audiobookshelf
    account (without it they follow the requests alone), ``films`` the films and series a person
    watched in Filmarr (``docs/vorschlaege-gemeinsam.md``), ``catalog`` returns the metadata
    provider at the time of the run (default: ``metadata``). With ``queue`` they are made in
    the background as well, in ``default_language`` for people who set none."""

    # Checks run side by side, but what they change in the library is written by one at a time:
    # each of them checks the whole library again and may create the book of a folder.
    writing = asyncio.Lock()

    async def purge(_context: JobContext) -> JobResult:
        return {"deleted": await service.purge()}

    def feature(
        run: Callable[[AsyncSession, Mapping[str, Any]], Awaitable[BaseModel]],
    ) -> Callable[[JobContext], Awaitable[JobResult]]:
        async def handle(context: JobContext) -> JobResult:
            try:
                async with session_factory() as session:
                    value = await run(session, context.payload)
            except _EXPECTED as exc:
                return {"ok": False, "error": str(exc)}
            return {"ok": True, "value": value.model_dump(mode="json")}

        return handle

    async def release_match(session: AsyncSession, payload: Mapping[str, Any]) -> BaseModel:
        return await advise_release(
            session, service, int(payload["wish_id"]), actor=str(payload.get("actor", "system"))
        )

    async def wish_intent(_session: AsyncSession, payload: Mapping[str, Any]) -> BaseModel:
        language = payload.get("language")
        return await understand_wish(
            service,
            metadata,
            str(payload["text"]),
            language=Language(language) if language else None,
            actor=str(payload.get("actor", "system")),
        )

    async def metadata_advice(session: AsyncSession, payload: Mapping[str, Any]) -> BaseModel:
        return await advise_metadata(
            session,
            service,
            research,
            int(payload["series_id"]),
            actor=str(payload.get("actor", "system")),
        )

    async def chapter_names(session: AsyncSession, payload: Mapping[str, Any]) -> BaseModel:
        return await suggest_chapter_names(
            session,
            service,
            research,
            int(payload["conversion_id"]),
            actor=str(payload.get("actor", "system")),
        )

    async def library_check(session: AsyncSession, payload: Mapping[str, Any]) -> BaseModel:
        settings = library_settings()
        advice = await check_item(
            session,
            service,
            metadata,
            settings,
            int(payload["library_item_id"]),
            actor=str(payload.get("actor", "system")),
            probe=probe,
        )
        async with writing:
            await keep_series_decision(session, advice, settings)
            if settings.auto_match and await automatch.apply_advice(session, advice, metadata):
                advice.linked_automatically = True
                await _after_links(session, settings, queue)
        return advice

    async def recommendations(session: AsyncSession, payload: Mapping[str, Any]) -> BaseModel:
        return await recommend(
            session,
            service,
            catalog() if catalog is not None else metadata,
            research,
            discover_settings(),
            user_id=int(payload["user_id"]),
            language=Language(payload["language"]),
            listening=listening,
            films=films,
        )

    registry.register(PURGE_CALLS, purge, max_attempts=1)
    registry.add_recurring(PURGE_CALLS, PURGE_CALLS, every=timedelta(days=1))
    registry.register(
        RELEASE_MATCH, feature(release_match), max_attempts=1, concurrency=2, timeout=TIMEOUT
    )
    registry.register(
        WISH_INTENT, feature(wish_intent), max_attempts=1, concurrency=2, timeout=TIMEOUT
    )
    registry.register(
        METADATA, feature(metadata_advice), max_attempts=1, concurrency=1, timeout=TIMEOUT
    )
    registry.register(
        CHAPTER_NAMES, feature(chapter_names), max_attempts=1, concurrency=1, timeout=TIMEOUT
    )
    # One job per folder (AP-263), a few of them at once.
    registry.register(
        LIBRARY_CHECK,
        feature(library_check),
        max_attempts=1,
        concurrency=PARALLEL_CHECKS,
        timeout=TIMEOUT,
    )
    # Suggestions for the discover page (UP-27): one person after the other.
    registry.register(
        RECOMMENDATIONS, feature(recommendations), max_attempts=1, concurrency=1, timeout=TIMEOUT
    )
    if queue is not None:
        # The cards of the swipe deck are checked before they are shown.
        registry.register(
            LIBRARY_CHECK_AHEAD,
            _check_ahead(service, queue, session_factory=session_factory),
            max_attempts=1,
            concurrency=1,
        )
        # Folders without a book that the rules of the automatic matching left open.
        registry.register(
            LIBRARY_MATCH_AI,
            _library_match(
                service,
                queue,
                session_factory=session_factory,
                library_settings=library_settings,
                metadata=metadata,
                writing=writing,
            ),
            max_attempts=1,
            concurrency=1,
        )
        # Ready before the person comes: due runs are queued every hour, one after the other.
        registry.register(
            RECOMMENDATIONS_SCHEDULE,
            _scheduler(
                service,
                queue,
                session_factory=session_factory,
                discover_settings=discover_settings,
                default_language=default_language,
                listening=listening,
            ),
            max_attempts=1,
            concurrency=1,
        )
        registry.add_recurring(
            RECOMMENDATIONS_SCHEDULE,
            RECOMMENDATIONS_SCHEDULE,
            every=SCHEDULE_EVERY,
            run_at_start=True,
        )


def _scheduler(
    service: AiService,
    queue: JobQueue,
    *,
    session_factory: async_sessionmaker[AsyncSession],
    discover_settings: Callable[[], DiscoverSettings],
    default_language: Callable[[], Language],
    listening: Listening | None,
) -> Callable[[JobContext], Awaitable[JobResult]]:
    """``ai.recommendations_schedule``: queue the suggestions that are due. Nothing while the
    row is hidden or switched to "only on a visit", without a provider or at a limit."""

    async def schedule(_context: JobContext) -> JobResult:
        settings = discover_settings()
        if not settings.ai_background:
            return {"skipped": "ai_background is off"}
        if DiscoverRow.AI_RECOMMENDATIONS not in settings.rows:
            return {"skipped": "the row is hidden"}
        if not service.configured:
            return {"skipped": "no AI provider"}
        limit = await service.limit_reason()
        if limit is not None:
            return {"skipped": limit}
        async with session_factory() as session:
            due = await background_runs(
                session,
                settings,
                now=utcnow(),
                default_language=default_language(),
                listening=listening,
            )
        for run in due:
            await queue_recommendations(
                queue, run.user_id, run.language, actor=run.login, trigger="schedule"
            )
        return {"queued": [f"{run.login}:{run.language.value}" for run in due]}

    return schedule


def _check_ahead(
    service: AiService,
    queue: JobQueue,
    *,
    session_factory: async_sessionmaker[AsyncSession],
) -> Callable[[JobContext], Awaitable[JobResult]]:
    """``ai.library_check_ahead``: keep a few checks of the swipe deck queued, in the order of
    the deck, until every card is checked, and after them the books whose series the model
    has to decide although they have no card (``review.undecided_in_series_folders``). Stops
    without a provider, at a limit of the AI settings and when the checks only fail; the swipe
    page starts it again."""

    async def ahead(context: JobContext) -> JobResult:
        if not service.configured:
            return {"skipped": "no AI provider"}
        limit = await service.limit_reason()
        if limit is not None:
            return {"skipped": limit}
        now = utcnow()
        async with session_factory() as session:
            cards = await swipe.waiting(session)
            # After the deck: books that lie unnumbered in a series folder. The model decides
            # whether that is their series, the same way for all of them.
            others = await undecided_in_series_folders(session)
            items = [*(item for _check, item in cards), *others]
            last = await last_library_checks(
                session,
                items,
                series_for=swipe.unnumbered(cards) | {item.id for item in others},
            )
        if _failing(last.values(), now):
            return {"skipped": "the last checks all failed"}
        actor = str(context.payload.get("actor", "system"))
        queued, _running, left = await _queue_some(queue, items, last, now=now, actor=actor)
        if left:
            raise RetryLater(AHEAD_EVERY, f"{left} folders left to check")
        return {"cards": len(cards), "others": len(others), "queued": queued}

    return ahead


async def _queue_some(
    queue: JobQueue,
    items: Sequence[LibraryItem],
    last: Mapping[int, LastCheck],
    *,
    now: datetime,
    actor: str,
) -> tuple[int, int, int]:
    """Queue a few of the checks that are due, so that a check somebody asks for does not wait
    behind hundreds. Returns how many were queued, how many ran already and how many are left."""
    running = sum(check.state is CheckState.RUNNING for check in last.values())
    due = [item.id for item in items if item.id not in last or last[item.id].due(now)]
    queued = due[: max(AHEAD_CHUNK - running, 0)] if running < AHEAD_LOW else []
    for item_id in queued:
        await queue_library_check(queue, item_id, actor=actor)
    return len(queued), running, len(due) - len(queued)


async def _after_links(
    session: AsyncSession, settings: LibrarySettings, queue: JobQueue | None
) -> None:
    """Folders were linked: where they belong, and the tags of the people who asked for them."""
    await check_library(session, settings, now=utcnow())
    await session.commit()
    if queue is not None:
        await queue_request_tags(queue)


def _library_match(
    service: AiService,
    queue: JobQueue,
    *,
    session_factory: async_sessionmaker[AsyncSession],
    library_settings: Callable[[], LibrarySettings],
    metadata: MetadataProvider,
    writing: asyncio.Lock,
) -> Callable[[JobContext], Awaitable[JobResult]]:
    """``ai.library_match``: let the model look at the folders without a book, a few at a time,
    and link those it is sure about (``library_check``). It stays until the last check is done,
    so the page knows that something is going on. Stops like ``_check_ahead``."""

    async def match(context: JobContext) -> JobResult:
        settings = library_settings()
        if not settings.auto_match:
            return {"skipped": "switched off"}
        async with session_factory() as session:
            items = await automatch.unasked(session)
            last = await last_library_checks(session, items)
        # Checked before, for example from the swipe page: nothing to ask again.
        linked = 0
        for item in items:
            check = last.get(item.id)
            if check is not None and check.state is CheckState.FAILED:
                async with writing, session_factory() as session:
                    row = await session.get(LibraryItem, item.id)
                    if row is not None and automatch.note_failure(row, check.job_id):
                        # Somebody asked for another try: not only hours after the failure.
                        del last[item.id]
                    await session.commit()
                continue
            if check is None or check.state is not CheckState.READY:
                continue
            async with writing, session_factory() as session:
                job = await session.get(Job, check.job_id)
                if job is None or job.result is None:
                    continue
                advice = LibraryCheckAdvice.model_validate(job.result["value"])
                if await automatch.apply_advice(session, advice, metadata):
                    linked += 1
        if linked:
            async with writing, session_factory() as session:
                await _after_links(session, settings, queue)
        if not service.configured:
            return {"skipped": "no AI provider"}
        limit = await service.limit_reason()
        if limit is not None:
            return {"skipped": limit}
        now = utcnow()
        if _failing(last.values(), now):
            return {"skipped": "the last checks all failed"}
        actor = str(context.payload.get("actor", "system"))
        queued, running, left = await _queue_some(queue, items, last, now=now, actor=actor)
        if queued or running or left:
            raise RetryLater(AHEAD_EVERY, f"{queued + running + left} folders being checked")
        async with session_factory() as session:
            waiting = await automatch.waiting(session)
        if waiting:
            # Audible does not sell their books: now they are created (``library/unsold``).
            await queue.enqueue(LIBRARY_LOOKUP, {}, dedupe_key=LIBRARY_LOOKUP)
        return {"folders": len(items), "linked": linked}

    return match


def _failing(checks: Iterable[LastCheck], now: datetime) -> bool:
    """The newest finished checks all failed, just now."""
    finished = sorted(
        (check for check in checks if check.finished_at is not None),
        key=lambda check: check.job_id,
        reverse=True,
    )[:FAILING]
    return len(finished) == FAILING and all(
        check.state is CheckState.FAILED
        and check.finished_at is not None
        and now - check.finished_at < FAILING_FOR
        for check in finished
    )
