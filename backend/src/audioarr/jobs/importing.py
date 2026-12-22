"""Import finished downloads as jobs and check the result in Audiobookshelf (AP-063, AP-067).

downloads.poll ──> import_jobs row (pending) ──> import.run ──> import.verify ──> fulfilled
                                                    │ problems         │ not shown / wrong
                                                    └─> needs_attention└─> needs_attention

Once the book is shown in the right place, Audiobookshelf is asked to match it at Audible by its
ASIN (setting ``audiobookshelf.match_after_import``). That is a bonus: it never fails an import.

The file work (``core.importer``) blocks on disk and runs in a thread.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextlib import aclosing
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.connections import Adapters, NotConfiguredError
from audioarr.core import imports
from audioarr.core.covers import ITUNES, FoundCover, find_cover
from audioarr.core.importer import (
    FfprobeNotFoundError,
    ImportErrorCode,
    ImportFailedError,
    ImportPlan,
    ImportTarget,
    SourceAnalysis,
    analyze,
    execute_import,
    plan_import,
)
from audioarr.core.library.scanner import scan_library
from audioarr.core.settings import AudiobookshelfSettings, SettingsStore
from audioarr.core.types import Language
from audioarr.db.base import utcnow
from audioarr.db.models import ImportJob, ImportStatus, Job, JobStatus, LibraryItem
from audioarr.integrations.base import IntegrationError
from audioarr.integrations.library.base import LibraryItem as ServerItem
from audioarr.integrations.library.base import LibrarySearchHit
from audioarr.integrations.metadata.base import Chapter, MetadataProvider
from audioarr.jobs.kinds import IMPORT_RUN, IMPORT_VERIFY, queue_request_tags, queue_search
from audioarr.jobs.m4b import queue_m4b_after_import
from audioarr.jobs.queue import JobQueue
from audioarr.jobs.registry import (
    JobContext,
    JobRegistry,
    JobResult,
    PermanentJobError,
    RetryLater,
)

logger = logging.getLogger(__name__)

__all__ = ["IMPORT_RUN", "IMPORT_VERIFY", "ImportRunner"]

VERIFY_EVERY = timedelta(seconds=20)
VERIFY_GIVE_UP = timedelta(minutes=10)
"""Audiobookshelf scans in the background. After this long without the book, a person looks."""

AUDIBLE_PROVIDERS = {Language.DE: "audible.de", Language.EN: "audible"}
"""Audiobookshelf's names for the Audible marketplaces the catalog uses per language."""

type CoverFetcher = Callable[[str], Awaitable[bytes | None]]
type Analyzer = Callable[[Path], SourceAnalysis]

_UNFINISHED = (ImportStatus.PENDING, ImportStatus.ANALYZING, ImportStatus.IMPORTING)
"""An import in one of these states goes on with (or again from the start of) ``import.run``.
Running twice is safe: nothing reaches the library before the folder is complete, and a folder
that is there already with the same files is left as it is."""


class ImportRunner:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings_store: SettingsStore,
        adapters: Adapters,
        metadata: MetadataProvider,
        queue: JobQueue,
        fetch_cover: CoverFetcher,
        analyzer: Analyzer = analyze,
    ) -> None:
        self._sessions = session_factory
        self._store = settings_store
        self._adapters = adapters
        self._metadata = metadata
        self._queue = queue
        self._fetch_cover = fetch_cover
        self._analyze = analyzer

    def register(self, registry: JobRegistry) -> None:
        registry.register(IMPORT_RUN, self.run, max_attempts=3, concurrency=1)
        registry.register(IMPORT_VERIFY, self.verify, max_attempts=3)

    async def enqueue(self, import_job_ids: list[int], *, session: AsyncSession | None) -> None:
        for import_job_id in import_job_ids:
            await self._queue.enqueue(
                IMPORT_RUN,
                {"import_job_id": import_job_id},
                dedupe_key=f"{IMPORT_RUN}:{import_job_id}",
                session=session,
            )

    async def resume_interrupted(self) -> None:
        """Queue imports again that stopped half-way and have no job that would go on.

        The job of an interrupted import goes back to the queue by itself. This is for what is
        left over otherwise. An import whose job gave up is ended, not tried once more: it
        could take the process down with it every time.
        """
        async with self._sessions() as session:
            stuck = list(
                await session.scalars(select(ImportJob).where(ImportJob.status.in_(_UNFINISHED)))
            )
            again: list[int] = []
            for found in stuck:
                last = await session.scalar(
                    select(Job.status)
                    .where(Job.dedupe_key == f"{IMPORT_RUN}:{found.id}")
                    .order_by(Job.id.desc())
                    .limit(1)
                )
                if last is JobStatus.FAILED:
                    job = await imports.load_import(session, found.id)
                    if job is not None:
                        await imports.fail(session, job, "Der Import wurde wiederholt abgebrochen")
                else:
                    again.append(found.id)
            await self.enqueue(again, session=session)
            await session.commit()

    # --- import.run ------------------------------------------------------------------------

    async def run(self, context: JobContext) -> JobResult:
        import_job_id = int(context.payload["import_job_id"])
        try:
            return await self._run(import_job_id, context)
        except PermanentJobError:
            raise
        except Exception:
            if context.is_last_attempt:
                await self._give_up(import_job_id)
            raise

    async def _give_up(self, import_job_id: int) -> None:
        """No attempt is left: the import must not stay "running" for good."""
        async with self._sessions() as session:
            job = await imports.load_import(session, import_job_id)
            if job is None or job.status not in _UNFINISHED:
                return
            await imports.fail(session, job, "Unerwarteter Fehler, Details im Protokoll")
            await session.commit()

    async def _run(self, import_job_id: int, context: JobContext) -> JobResult:
        settings = self._store.current
        async with self._sessions() as session:
            job = await imports.load_import(session, import_job_id)
            if job is None or job.status not in _UNFINISHED:
                return {"skipped": True}
            if job.book is None:
                await imports.fail(session, job, "Kein Buch zugeordnet, bitte von Hand importieren")
                await session.commit()
                return {"status": "failed"}
            await imports.start_analysis(session, job)
            await session.commit()

            try:
                analysis = await asyncio.to_thread(self._analyze, Path(job.source_path))
            except FfprobeNotFoundError as exc:
                await imports.fail(session, job, "ffprobe ist nicht installiert")
                await session.commit()
                raise PermanentJobError(str(exc)) from exc
            target, cover = await self._target(job)
            library_root = Path(settings.library.root)
            scan = await asyncio.to_thread(scan_library, library_root)
            plan = await asyncio.to_thread(
                partial(plan_import, target, analysis, settings.library, scan)
            )
            accept = imports.accepted(job)
            blocking = plan.blocking_problems(accept)
            present = await imports.present_at_target(session, job, plan, blocking)
            if present is not None:
                # The book is in that folder already, maybe as another Audible edition.
                await imports.settle_as_present(session, job, plan, present)
                result = {"status": job.status.value, "present": present.path}
                await session.commit()
                return result
            if blocking:
                search_again = await imports.stop_for_problems(session, job, plan, blocking)
                if search_again and job.wish_id is not None:
                    await queue_search(self._queue, [job.wish_id], session=session)
                await session.commit()
                return {"status": job.status.value, "search_again": search_again}

            imports.start_transfer(job, plan)
            imports.step(job, "cover", "done", _cover_text(plan, cover))
            await session.commit()
            try:
                outcome = await asyncio.to_thread(partial(execute_import, plan, accept=accept))
            except ImportFailedError as exc:
                return await self._failed(session, job, plan, exc, context)

            await imports.record_outcome(session, job, plan, outcome, analysis)
            await self._queue.enqueue(
                IMPORT_VERIFY,
                {"import_job_id": job.id, "since": utcnow().isoformat()},
                dedupe_key=f"{IMPORT_VERIFY}:{job.id}",
                session=session,
            )
            await session.commit()
            return {"status": "verifying", "rel_path": outcome.rel_path}

    async def _target(self, job: ImportJob) -> tuple[ImportTarget, FoundCover | None]:
        """Catalog data plus cover and chapters from the internet, both optional."""
        edition = imports.import_edition(job)
        book = job.book
        cover = await find_cover(
            title=book.title if book is not None else "",
            authors=[link.author.name for link in book.author_links] if book is not None else [],
            cover_url=edition.cover_url if edition is not None else None,
            fetch=self._fetch_cover,
            search=self._search_books,
        )
        chapters: list[Chapter] = []
        if edition is not None and edition.asin:
            try:
                chapters = await self._metadata.get_chapters(
                    edition.asin, language=edition.language
                )
            except IntegrationError as exc:
                logger.info("No chapters for %s: %s", edition.asin, exc)
        target = imports.import_target(
            job, cover=cover.data if cover is not None else None, chapters=chapters
        )
        return target, cover

    async def _search_books(self, title: str, author: str | None) -> list[LibrarySearchHit]:
        """Audiobookshelf's iTunes search, for a cover. Nothing without Audiobookshelf."""
        try:
            target = self._adapters.library_target(self._store.current.audiobookshelf)
        except NotConfiguredError:
            return []
        async with aclosing(target) as client:
            return await client.search_books(title, author, provider=ITUNES)

    async def _failed(
        self,
        session: AsyncSession,
        job: ImportJob,
        plan: ImportPlan,
        error: ImportFailedError,
        context: JobContext,
    ) -> JobResult:
        """Disk trouble may pass (retry), the rest needs a person."""
        transient = error.code in {ImportErrorCode.IO_ERROR, ImportErrorCode.NO_SPACE}
        if transient and not context.is_last_attempt:
            job.status = ImportStatus.ANALYZING
            imports.step(job, "transfer", "retry", str(error))
            await session.commit()
            raise error
        if error.problems:
            await imports.stop_for_problems(session, job, plan, error.problems)
        else:
            await imports.fail(session, job, _error_text(error))
        await session.commit()
        return {"status": job.status.value, "error": error.code.value}

    # --- import.verify ---------------------------------------------------------------------

    async def verify(self, context: JobContext) -> JobResult:
        """Ask Audiobookshelf to scan, then wait until it shows the book in the right place."""
        import_job_id = int(context.payload["import_job_id"])
        settings = self._store.current.audiobookshelf
        async with self._sessions() as session:
            job = await imports.load_import(session, import_job_id)
            if job is None or job.status is not ImportStatus.VERIFYING:
                return {"skipped": True}
            item = await session.scalar(
                select(LibraryItem).where(LibraryItem.import_job_id == job.id)
            )
            rel_path = (job.result or {}).get("rel_path") or (item.path if item else "")
            try:
                target_client = self._adapters.library_target(settings)
                if not settings.library_id:
                    raise NotConfiguredError("Audiobookshelf", ["library_id"])
            except NotConfiguredError:
                await imports.complete(
                    session,
                    job,
                    item,
                    server_item=None,
                    message="In der Bibliothek. Audiobookshelf ist nicht eingerichtet, "
                    "nicht geprüft.",
                )
                await session.commit()
                return {"verified": False}

            try:
                async with aclosing(target_client) as target:
                    if not (job.result or {}).get("scan_requested"):
                        await target.scan(settings.library_id)
                        job.result = {**(job.result or {}), "scan_requested": True}
                        imports.step(job, "verify", "started", "Scan in Audiobookshelf angestoßen")
                        await session.commit()
                        raise RetryLater(VERIFY_EVERY, "waiting for the library scan")
                    found = await target.find_item_by_rel_path(settings.library_id, rel_path)
            except IntegrationError as exc:
                if not context.is_last_attempt:
                    raise
                await imports.verification_failed(
                    session, job, f"Audiobookshelf nicht erreichbar: {exc}"
                )
                await session.commit()
                return {"verified": False}

            since = context.payload.get("since")
            waited = utcnow() - datetime.fromisoformat(since) if since else VERIFY_GIVE_UP
            if found is None:
                if waited < VERIFY_GIVE_UP:
                    raise RetryLater(VERIFY_EVERY, "book not shown yet")
                await imports.verification_failed(
                    session,
                    job,
                    f"Audiobookshelf zeigt „{rel_path}“ nach {VERIFY_GIVE_UP.seconds // 60} "
                    "Minuten nicht. Ist die Bibliothek richtig eingestellt?",
                )
                await session.commit()
                return {"verified": False}

            target_data = imports.import_target(job)
            differences = imports.check_server_item(target_data, found)
            if differences:
                await imports.verification_failed(
                    session,
                    job,
                    "Audiobookshelf zeigt das Buch anders als erwartet: " + "; ".join(differences),
                )
                await session.commit()
                return {"verified": False, "differences": differences}
            await imports.complete(
                session,
                job,
                item,
                server_item=found,
                message=f"In der Bibliothek: {rel_path}",
            )
            # Committed first: the match asks Audible through Audiobookshelf and may take a
            # while, and the book counts as imported whatever the match says.
            await session.commit()
            match = await self._match(settings, job, found)
            # M4B (UP-07): the m4b job decides by settings and profile whether to merge.
            await queue_m4b_after_import(self._queue, job.id, found.id, session=session)
            # "Angefragt von …" after the match: a match that overwrites details takes the
            # tags with it.
            if job.book_id is not None:
                await queue_request_tags(self._queue, [job.book_id], session=session)
            await session.commit()
            return {"verified": True, "abs_item_id": found.id, "match": match}

    async def _match(
        self, settings: AudiobookshelfSettings, job: ImportJob, found: ServerItem
    ) -> str:
        """Let Audiobookshelf fill in the book from Audible, like "Match" in its item editor.

        Only by the ASIN of the imported edition: a search by title can land on another edition
        (abridged, dramatized). A failure is noted in the steps and nothing more.
        """
        if not settings.match_after_import:
            return "off"
        edition = imports.import_edition(job)
        if edition is None or not edition.asin:
            return "no_asin"
        provider = AUDIBLE_PROVIDERS.get(edition.language, AUDIBLE_PROVIDERS[Language.EN])
        try:
            async with aclosing(self._adapters.library_target(settings)) as target:
                result = await target.match_item(found.id, provider=provider, asin=edition.asin)
        except (IntegrationError, NotConfiguredError) as exc:
            imports.step(
                job, "match", "failed", f"Abgleich in Audiobookshelf fehlgeschlagen: {exc}"
            )
            return "failed"
        if result.warning:
            imports.step(
                job, "match", "failed", f"Audiobookshelf findet {edition.asin} bei {provider} nicht"
            )
            return "not_found"
        message = (
            f"Mit {provider} abgeglichen" if result.updated else f"{provider}: nichts zu ergänzen"
        )
        imports.step(job, "match", "done", message)
        return "updated" if result.updated else "unchanged"


def _cover_text(plan: ImportPlan, found: FoundCover | None) -> str:
    """Where the cover comes from and its size, for the step log."""
    cover = plan.cover
    if cover is None:
        return "Kein Cover gefunden"
    origin = f"von {found.source}" if cover.from_catalog and found else "aus dem Download"
    if cover.width is None or cover.height is None:
        return f"Cover {origin}"
    return f"Cover {origin}, {cover.width} \u00d7 {cover.height} Pixel"


def _error_text(error: ImportFailedError) -> str:
    texts = {
        ImportErrorCode.TARGET_EXISTS: "Der Zielordner gibt es schon mit anderem Inhalt",
        ImportErrorCode.SOURCE_CHANGED: "Der Download hat sich während des Imports verändert",
        ImportErrorCode.UNSAFE_PATH: "Unsicherer Zielpfad",
        ImportErrorCode.NO_SPACE: "Nicht genug Platz in der Bibliothek",
        ImportErrorCode.IO_ERROR: "Fehler beim Schreiben in die Bibliothek",
        ImportErrorCode.BLOCKED: "Der Plan hat offene Probleme",
    }
    return texts.get(error.code, str(error))
