"""Merge books into one M4B with Audiobookshelf's encoder (UP-07, ``docs/m4b.md``).

import.verify ──> m4b.convert ──> pending ──> encoding ──> verifying ──> completed
                                  │  │  │                     └─> failed (book stays playable)
                                  │  │  └─> review (chapter names, if wanted)
                                  │  └────> waiting (until the download is no longer seeded)
                                  └───────> skipped (profile, one file)

One job kind does every step. It keeps its state in ``m4b_conversions`` and comes back with
``RetryLater`` while the encoder runs, so a restart of AudioARR loses nothing. The recurring
``m4b.sweep`` restarts conversions that waited for the end of seeding.

Two encoders (``engine``): Audiobookshelf's own (the default) and AudioARR's ffmpeg pipeline
(AP-079, ``core/m4b/ffmpeg.py``), which never writes into an existing file. If Audiobookshelf
fails before it touched the files, the job tries once more with ffmpeg (``ffmpeg_fallback``).

Whatever happens here never touches the import: it stays completed, and the book stays a
playable multi-file book unless the encoder finished.
"""

import asyncio
import logging
import os
from collections.abc import Callable, Sequence
from contextlib import aclosing
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.connections import Adapters, NotConfiguredError
from audioarr.core.importer.ffprobe import FfprobeError, ProbeResult, find_ffprobe, run_ffprobe
from audioarr.core.importer.naming import normalize_position
from audioarr.core.m4b import conversions, ffmpeg
from audioarr.core.m4b.chapters import (
    ChapterFile,
    ChapterPlan,
    PreparedChapter,
    prepare_chapters,
    rename_chapters,
)
from audioarr.core.m4b.conversions import CatalogDetails, SeedState
from audioarr.core.m4b.existing import item_title
from audioarr.core.m4b.ffmpeg import FfmpegMerger, MergeRequest, MergeTags
from audioarr.core.m4b.protect import (
    FileState,
    LocalFile,
    ProtectionError,
    book_folder,
    break_link,
    can_embed,
    changed_files,
    check_space,
    free_space,
    locate_files,
    snapshot,
)
from audioarr.core.m4b.rules import Decision, ProfileRules, decide, estimated_size
from audioarr.core.m4b.verify import Expected, check_result, duration_matches
from audioarr.core.settings import M4bEngine, M4bTiming, SettingsStore
from audioarr.db.base import utcnow
from audioarr.db.models import (
    ACTIVE_M4B_STATUSES,
    AudioFormat,
    ImportJob,
    LibraryItem,
    M4bConversion,
    M4bStatus,
)
from audioarr.integrations.base import IntegrationError, IntegrationUnavailableError
from audioarr.integrations.library.base import (
    LibraryChapter,
    LibraryItemDetail,
    LibraryTask,
    LibraryTools,
)
from audioarr.integrations.metadata.base import Chapter, MetadataProvider
from audioarr.jobs.queue import JobQueue
from audioarr.jobs.registry import JobContext, JobRegistry, JobResult, RetryLater

logger = logging.getLogger(__name__)

M4B_CONVERT = "m4b.convert"
M4B_SWEEP = "m4b.sweep"
ENCODE_TASK = "encode-m4b"
EMBED_TASK = "embed-metadata"

POLL_EVERY = timedelta(seconds=30)
BUSY_WAIT = timedelta(minutes=2)
SWEEP_EVERY = timedelta(hours=1)
SOON = timedelta(seconds=5)
MAX_FFMPEG_RESTARTS = 2
"""ffmpeg runs in AudioARR's process: after a restart it starts again, at most this often."""

type Prober = Callable[[Path], ProbeResult]


class ProgressSource(Protocol):
    """Live progress of Audiobookshelf's encoder (``integrations/library/abs_events.py``)."""

    def watch(self) -> None:
        """Somebody waits for progress: listen to the server for the next minutes."""

    def progress(self, item_id: str) -> float | None:
        """Percent of the running encode of the item, if the server reported it lately."""


RETRYABLE = frozenset({M4bStatus.FAILED, M4bStatus.CANCELLED, M4bStatus.SKIPPED, M4bStatus.WAITING})


class M4bRequestError(Exception):
    """An action from the API is not possible in the current state. German, for the UI."""


class _NotInLibraryError(Exception):
    """Audiobookshelf does not know the item."""


_PROTECTION_TEXTS = {
    "unsafe_path": "Der Buchordner ist kein normaler Ordner in der Bibliothek",
    "missing": "AudioARR findet die Dateien nicht im Bibliotheksordner. Stimmt der "
    "Bibliotheksordner in den Einstellungen?",
    "not_a_file": "Im Buchordner liegt keine normale Datei",
    "other_file": "AudioARR und Audiobookshelf sehen unterschiedliche Dateien. Stimmt der "
    "Bibliotheksordner in den Einstellungen?",
    "no_space": "Nicht genug Platz in der Bibliothek",
    "io_error": "Fehler beim Kopieren in der Bibliothek",
    "no_ffmpeg": "ffmpeg ist nicht installiert",
    "not_writable": "AudioARR darf im Buchordner nicht schreiben",
    "target_exists": "Im Buchordner liegt schon eine M4B mit dem Namen des Ordners",
}


@dataclass
class Inspection:
    """What a merge of one book would do, before anything changes (also the dry run)."""

    detail: LibraryItemDetail
    rel_path: str
    decision: Decision
    folder: Path | None = None
    local: list[LocalFile] | None = None
    copy_first: bool = False
    needed: int = 0
    problem: str | None = None
    """Why it cannot start, German. ``None``: it can (if ``decision.merge``)."""


def engine_of(conversion: M4bConversion) -> M4bEngine:
    try:
        return M4bEngine(conversion.engine) if conversion.engine else M4bEngine.AUDIOBOOKSHELF
    except ValueError:
        return M4bEngine.AUDIOBOOKSHELF


async def queue_m4b_after_import(
    queue: JobQueue, import_job_id: int, abs_item_id: str, *, session: AsyncSession | None = None
) -> None:
    """Called at the end of ``import.verify``. The job decides by settings and profile whether
    anything happens."""
    await queue.enqueue(
        M4B_CONVERT,
        {"import_job_id": import_job_id, "abs_item_id": abs_item_id},
        dedupe_key=f"{M4B_CONVERT}:import:{import_job_id}",
        session=session,
    )


def _protection_text(error: ProtectionError) -> str:
    return f"{_PROTECTION_TEXTS.get(error.code, 'Dateifehler')} ({error})"


def _chapter_files(detail: LibraryItemDetail) -> list[ChapterFile]:
    return [
        ChapterFile(
            duration=audio.duration or 0.0,
            name=audio.rel_path,
            tag_title=audio.tag_title,
            chapters=[
                PreparedChapter(start=chapter.start, end=chapter.end, title=chapter.title)
                for chapter in audio.chapters
            ],
        )
        for audio in detail.audio_files
    ]


def _running(tasks: Sequence[LibraryTask], item_id: str | None = None) -> LibraryTask | None:
    return next(
        (
            task
            for task in tasks
            if task.action == ENCODE_TASK
            and not task.is_finished
            and (item_id is None or task.item_id == item_id)
        ),
        None,
    )


class M4bRunner:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings_store: SettingsStore,
        adapters: Adapters,
        metadata: MetadataProvider,
        queue: JobQueue,
        prober: Prober = run_ffprobe,
        progress: ProgressSource | None = None,
        merger: FfmpegMerger | None = None,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._sessions = session_factory
        self._store = settings_store
        self._adapters = adapters
        self._metadata = metadata
        self._queue = queue
        self._probe = prober
        self._progress = progress
        self._merger = merger or FfmpegMerger()
        self._now = clock

    async def aclose(self) -> None:
        """Stop a running ffmpeg (shutdown). The job starts it again after the restart."""
        await self._merger.aclose()

    def live_progress(self, conversion: M4bConversion) -> float | None:
        """Percent of a running encode, fresher than the stored value if the encoder told."""
        if conversion.status is not M4bStatus.ENCODING:
            return conversion.progress
        live: float | None = None
        if engine_of(conversion) is M4bEngine.FFMPEG:
            live = self._merger.progress(conversion.id)
        elif self._progress is not None:
            live = self._progress.progress(conversion.abs_item_id)
        return round(live, 1) if live is not None else conversion.progress

    def register(self, registry: JobRegistry) -> None:
        registry.register(M4B_CONVERT, self.convert, max_attempts=5, concurrency=1)
        registry.register(M4B_SWEEP, self.sweep, max_attempts=1)
        registry.add_recurring(M4B_SWEEP, M4B_SWEEP, every=SWEEP_EVERY)

    async def enqueue(self, conversion_id: int, *, session: AsyncSession | None = None) -> None:
        await self._queue.enqueue(
            M4B_CONVERT,
            {"conversion_id": conversion_id},
            dedupe_key=f"{M4B_CONVERT}:{conversion_id}",
            session=session,
        )

    # --- m4b.convert -----------------------------------------------------------------------

    async def convert(self, context: JobContext) -> JobResult:
        async with self._sessions() as session:
            if "conversion_id" in context.payload:
                conversion = await conversions.load(session, int(context.payload["conversion_id"]))
            else:
                conversion = await self._from_import(
                    session,
                    int(context.payload["import_job_id"]),
                    str(context.payload["abs_item_id"]),
                )
            if conversion is None:
                return {"skipped": True}
            try:
                return await self._advance(session, conversion)
            except IntegrationError as exc:
                if not context.is_last_attempt or conversion.status in {
                    M4bStatus.WAITING,
                    M4bStatus.REVIEW,
                }:
                    raise
                conversions.finish(
                    session,
                    conversion,
                    M4bStatus.FAILED,
                    "Audiobookshelf war nicht erreichbar",
                    error=str(exc),
                )
                await session.commit()
                return {"status": conversion.status.value}

    async def _from_import(
        self, session: AsyncSession, import_job_id: int, abs_item_id: str
    ) -> M4bConversion | None:
        existing = await session.scalar(
            select(M4bConversion.id)
            .where(M4bConversion.import_job_id == import_job_id)
            .order_by(M4bConversion.id.desc())
        )
        if existing is not None:
            return await conversions.load(session, existing)
        if self._store.current.m4b.timing is M4bTiming.MANUAL:
            return None
        job = await session.get(ImportJob, import_job_id)
        if job is None:
            return None
        if await conversions.active_for_item(session, abs_item_id) is not None:
            return None
        created = await conversions.create(
            session,
            abs_item_id=abs_item_id,
            import_job=job,
            engine=self._store.current.m4b.engine.value,
        )
        await session.commit()
        return await conversions.load(session, created.id)

    async def _advance(self, session: AsyncSession, conversion: M4bConversion) -> JobResult:
        match conversion.status:
            case M4bStatus.PENDING | M4bStatus.WAITING:
                return await self._start(session, conversion)
            case M4bStatus.ENCODING:
                return await self._watch(session, conversion)
            case M4bStatus.VERIFYING:
                return await self._verify(session, conversion)
            case _:
                return {"status": conversion.status.value}

    def _tools(self) -> LibraryTools:
        return self._adapters.library_tools(self._store.current.audiobookshelf)

    # --- pending: checks, chapters, protection, start ---------------------------------------

    def _must_wait(self, conversion: M4bConversion) -> bool:
        """``after_seeding``: wait while the torrent is in the download client."""
        settings = self._store.current.m4b
        if conversion.requested_by != "system" or settings.timing is not M4bTiming.AFTER_SEEDING:
            return False
        if conversions.seed_state(conversion) is not SeedState.SEEDING:
            return False
        now = self._now()
        if conversion.wait_until is None and settings.max_wait_days:
            conversion.wait_until = now + timedelta(days=settings.max_wait_days)
        return conversion.wait_until is None or now < conversion.wait_until

    async def _start(self, session: AsyncSession, conversion: M4bConversion) -> JobResult:
        if self._must_wait(conversion):
            if conversion.status is not M4bStatus.WAITING:
                conversions.set_status(
                    conversion,
                    M4bStatus.WAITING,
                    "Wartet, bis der Download nicht mehr geseedet wird",
                )
                conversions.step(conversion, "wait", "started", conversion.message)
            await session.commit()
            return {"status": "waiting"}
        if conversion.status is M4bStatus.WAITING:
            conversions.set_status(conversion, M4bStatus.PENDING, "Umwandlung wird vorbereitet")
        try:
            tools = self._tools()
        except NotConfiguredError:
            conversions.finish(
                session, conversion, M4bStatus.FAILED, "Audiobookshelf ist nicht eingerichtet"
            )
            await session.commit()
            return {"status": "failed"}
        async with aclosing(tools):
            return await self._prepare_and_encode(session, conversion, tools)

    async def _inspect(
        self,
        tools: LibraryTools,
        *,
        abs_item_id: str,
        rel_path: str | None,
        rules: ProfileRules,
        allow_reencode: bool,
        engine: M4bEngine,
        seed: SeedState,
    ) -> Inspection | str:
        """Look at the book before a merge. A string: nothing to merge (skipped), and why."""
        settings = self._store.current
        detail = await tools.get_item_detail(abs_item_id)
        if detail is None:
            raise _NotInLibraryError
        rel_path = rel_path or detail.item.rel_path
        if detail.is_file or not rel_path:
            return "Einzelne Datei ohne eigenen Ordner, nichts zusammenzufügen"
        decision = decide(detail.audio_files, rules, allow_reencode=allow_reencode)
        if not decision.merge or decision.options is None:
            return decision.reason
        inspection = Inspection(detail=detail, rel_path=rel_path, decision=decision)
        library_root = Path(settings.library.root)
        try:
            folder = await asyncio.to_thread(book_folder, library_root, rel_path)
            local = await asyncio.to_thread(locate_files, folder, detail.audio_files)
            inspection.folder, inspection.local = folder, local
            first = local[0]
            # Audiobookshelf writes the result into the first file; ffmpeg writes a new one.
            inspection.copy_first = (
                engine is M4bEngine.AUDIOBOOKSHELF
                and first.is_linked
                and (seed is not SeedState.GONE or settings.m4b.always_copy)
            )
            inspection.needed = estimated_size(detail.audio_files, decision) + (
                first.size if inspection.copy_first else 0
            )
            await asyncio.to_thread(check_space, folder, inspection.needed)
            if engine is M4bEngine.FFMPEG:
                await asyncio.to_thread(self._ffmpeg_ready, folder, detail)
        except ProtectionError as exc:
            inspection.problem = _protection_text(exc)
        return inspection

    def _ffmpeg_ready(self, folder: Path, detail: LibraryItemDetail) -> None:
        """What the own pipeline needs in the book folder. Blocking."""
        if not self._merger.available():
            raise ProtectionError("no_ffmpeg", "ffmpeg is not installed")
        if not os.access(folder, os.W_OK | os.X_OK):
            raise ProtectionError("not_writable", f"AudioARR may not write in {folder.name}")
        ffmpeg.check_target_free(folder, [audio.rel_path for audio in detail.audio_files])

    async def _prepare_and_encode(
        self, session: AsyncSession, conversion: M4bConversion, tools: LibraryTools
    ) -> JobResult:
        settings = self._store.current
        engine = engine_of(conversion)
        try:
            found = await self._inspect(
                tools,
                abs_item_id=conversion.abs_item_id,
                rel_path=conversion.rel_path,
                rules=await conversions.profile_rules(session, conversion),
                allow_reencode=conversion.allow_reencode,
                engine=engine,
                seed=conversions.seed_state(conversion),
            )
        except _NotInLibraryError:
            return await self._fail(session, conversion, "Audiobookshelf kennt das Buch nicht")
        if isinstance(found, str):
            conversions.finish(session, conversion, M4bStatus.SKIPPED, found)
            await session.commit()
            return {"status": "skipped", "reason": found}
        conversion.rel_path = found.rel_path
        if found.problem is not None or found.local is None or found.folder is None:
            return await self._fail(session, conversion, found.problem or "Dateifehler")
        detail, decision, local = found.detail, found.decision, found.local
        options = decision.options
        if options is None:  # pragma: no cover - decide() always gives options with merge
            return await self._fail(session, conversion, "Keine Optionen für den Encoder")

        if await self._encoder_busy(session, conversion, tools):
            conversion.message = "Wartet, bis eine andere Umwandlung fertig ist"
            await session.commit()
            raise RetryLater(BUSY_WAIT, "another encode is running")

        details = await conversions.details_for(session, conversion)
        plan = await self._chapters(conversion, detail, details)
        conversion.chapters = plan.model_dump(mode="json")
        if (
            settings.m4b.review_generic_chapters
            and plan.chapters
            and plan.all_generic
            and not conversion.chapters_confirmed
        ):
            conversions.set_status(
                conversion,
                M4bStatus.REVIEW,
                "Die Kapitel haben nur Nummern als Namen. Bitte prüfen und bestätigen.",
            )
            conversions.step(conversion, "chapters", "review", conversion.message)
            conversions.note(session, conversion, "m4b.review", conversion.message or "")
            await session.commit()
            return {"status": "review"}

        conversion.started_at = conversion.started_at or self._now()
        conversion.source_files = [
            {
                "rel_path": audio.rel_path,
                "size": audio.size,
                "duration": audio.duration,
                "codec": audio.codec,
                "ino": audio.ino,
                "linked": file.is_linked,
            }
            for audio, file in zip(detail.audio_files, local, strict=True)
        ]
        states = await asyncio.to_thread(snapshot, conversions.seed_sources(conversion))
        if states or not conversion.seed_files:
            conversion.seed_files = [state.model_dump(mode="json") for state in states]

        first = local[0]
        if found.copy_first:
            try:
                copied = await asyncio.to_thread(
                    break_link, first, mode=int(settings.library.file_mode, 8)
                )
            except ProtectionError as exc:
                return await self._fail(session, conversion, _protection_text(exc))
            conversions.step(
                conversion,
                "protect",
                "done",
                f"{first.rel_path} kopiert, die Datei im Download-Ordner bleibt unberührt",
            )
            await session.commit()
            rescanned = await self._rescanned(tools, conversion, copied)
            if rescanned is None:
                return await self._fail(
                    session,
                    conversion,
                    "Audiobookshelf sieht die Kopie der ersten Datei nicht. Die Umwandlung "
                    "startet nicht, damit die geseedete Datei sicher bleibt.",
                )
        elif first.is_linked and engine is M4bEngine.AUDIOBOOKSHELF:
            conversions.step(
                conversion,
                "protect",
                "skipped",
                "Der Torrent ist nicht mehr im Download-Client, keine Kopie nötig",
            )

        if details is not None:
            await tools.update_metadata(conversion.abs_item_id, details.metadata_update())
        if plan.chapters:
            await tools.set_chapters(
                conversion.abs_item_id,
                [
                    LibraryChapter(start=chapter.start, end=chapter.end, title=chapter.title)
                    for chapter in plan.chapters
                ],
            )
        conversions.step(conversion, "metadata", "done", f"{len(plan.chapters)} Kapitel gesetzt")

        if engine is M4bEngine.FFMPEG:
            request = await self._merge_request(found, details, plan)
            work = await asyncio.to_thread(
                ffmpeg.prepare, Path(settings.library.root), conversion.id, request
            )
            self._merger.start(conversion.id, request, work)
            reason = f"{decision.reason} (eigene ffmpeg-Pipeline)"
        else:
            await tools.start_m4b_encode(conversion.abs_item_id, options)
            if self._progress is not None:
                self._progress.watch()
            reason = decision.reason
        conversion.mode = decision.mode.value if decision.mode else None
        conversion.encode_options = options.model_dump(mode="json")
        conversion.encode_started_at = self._now()
        conversion.progress = 0.0
        conversions.set_status(conversion, M4bStatus.ENCODING, reason)
        conversions.step(conversion, "encode", "started", reason)
        conversions.note(session, conversion, "m4b.started", reason)
        await session.commit()
        raise RetryLater(POLL_EVERY, "encoding")

    async def _merge_request(
        self, found: Inspection, details: CatalogDetails | None, plan: ChapterPlan
    ) -> MergeRequest:
        """What ffmpeg needs: the files, the chapters, tags like Audiobookshelf writes them."""
        local, folder = found.local or [], found.folder or Path()
        mode, options = found.decision.mode, found.decision.options
        if not local or mode is None or options is None:  # pragma: no cover - checked before
            raise ProtectionError("missing", "nothing to merge")
        item = found.detail.item
        if details is not None:
            position = normalize_position(details.position)
            series = details.series
            tags = MergeTags(
                title=details.title,
                subtitle=details.subtitle,
                authors=details.authors,
                narrators=details.narrators,
                grouping=(f"{series} #{position}" if position else series) if series else None,
                year=details.year,
                description=details.description,
                publisher=details.publisher,
                genres=found.detail.genres,
            )
        else:
            ref = item.series[0] if item.series else None
            tags = MergeTags(
                title=item.title,
                subtitle=item.subtitle,
                authors=item.authors,
                narrators=item.narrators,
                grouping=(f"{ref.name} #{ref.sequence}" if ref.sequence else ref.name)
                if ref
                else None,
                year=found.detail.published_year,
                description=found.detail.description,
                publisher=found.detail.publisher,
                genres=found.detail.genres,
            )
        sample_rate = 44100
        try:
            probe = await asyncio.to_thread(self._probe, Path(local[0].path))
            sample_rate = probe.sample_rate or sample_rate
        except FfprobeError as exc:
            logger.info("No sample rate for %s: %s", local[0].path, exc)
        return MergeRequest(
            inputs=[file.path for file in local],
            durations=[audio.duration for audio in found.detail.audio_files],
            mode=mode,
            options=options,
            sample_rate=sample_rate,
            chapters=plan.chapters,
            tags=tags,
            cover=await asyncio.to_thread(ffmpeg.find_cover, folder),
        )

    async def _encoder_busy(
        self, session: AsyncSession, conversion: M4bConversion, tools: LibraryTools
    ) -> bool:
        if await conversions.encoding_elsewhere(session, conversion):
            return True
        try:
            tasks = await tools.list_tasks()
        except IntegrationUnavailableError as exc:
            if exc.status_code is not None and exc.status_code >= 500:
                # The task list may fail while the server encodes (docs/m4b.md); then it is busy.
                return True
            raise
        return _running(tasks) is not None

    async def _rescanned(
        self, tools: LibraryTools, conversion: M4bConversion, copied: LocalFile
    ) -> LibraryItemDetail | None:
        """Let the server read the folder again and check it sees the copy, not the link."""
        await tools.rescan_item(conversion.abs_item_id)
        detail = await tools.get_item_detail(conversion.abs_item_id)
        if detail is None or not detail.audio_files:
            return None
        first = detail.audio_files[0]
        if first.rel_path != copied.rel_path:
            return None
        if first.ino is not None and first.ino.isdigit() and int(first.ino) != copied.ino:
            return None
        return detail

    async def _chapters(
        self,
        conversion: M4bConversion,
        detail: LibraryItemDetail,
        details: CatalogDetails | None,
    ) -> ChapterPlan:
        """Confirmed chapters stay. Otherwise prepared from the files and Audible (AP-076)."""
        if conversion.chapters_confirmed and conversion.chapters:
            return ChapterPlan.model_validate(conversion.chapters)
        return await self._prepared_chapters(detail, details)

    async def _prepared_chapters(
        self, detail: LibraryItemDetail, details: CatalogDetails | None
    ) -> ChapterPlan:
        catalog: list[Chapter] = []
        if details is not None and details.asin:
            try:
                catalog = await self._metadata.get_chapters(details.asin, language=details.language)
            except IntegrationError as exc:
                logger.info("No chapters for %s: %s", details.asin, exc)
        return prepare_chapters(
            _chapter_files(detail),
            catalog=catalog,
            language=details.language if details else None,
            context=details.context if details else [detail.item.title],
        )

    async def _fail(
        self, session: AsyncSession, conversion: M4bConversion, message: str
    ) -> JobResult:
        conversions.finish(
            session,
            conversion,
            M4bStatus.FAILED,
            "Nicht umgewandelt, das Buch bleibt wie es ist",
            error=message,
        )
        await session.commit()
        return {"status": "failed", "error": message}

    # --- encoding --------------------------------------------------------------------------

    async def _watch(self, session: AsyncSession, conversion: M4bConversion) -> JobResult:
        try:
            tools = self._tools()
        except NotConfiguredError:
            conversions.finish(
                session, conversion, M4bStatus.FAILED, "Audiobookshelf ist nicht eingerichtet"
            )
            await session.commit()
            return {"status": "failed"}
        async with aclosing(tools):
            if engine_of(conversion) is M4bEngine.FFMPEG:
                return await self._watch_ffmpeg(session, conversion, tools)
            try:
                tasks: list[LibraryTask] | None = await tools.list_tasks()
            except IntegrationUnavailableError as exc:
                if exc.status_code is None or exc.status_code < 500:
                    raise
                tasks = None
            task = _running(tasks, conversion.abs_item_id) if tasks is not None else None
            failed = next(
                (
                    found
                    for found in tasks or []
                    if found.action == ENCODE_TASK
                    and found.item_id == conversion.abs_item_id
                    and found.is_failed
                ),
                None,
            )
            if failed is not None:
                error = failed.error or "Fehler in Audiobookshelf"
                await self._fall_back(session, conversion, tools, error)
                conversions.finish(
                    session,
                    conversion,
                    M4bStatus.FAILED,
                    "Audiobookshelf hat die Umwandlung abgebrochen",
                    error=error,
                )
                await session.commit()
                return {"status": "failed"}

            if task is not None or tasks is None:
                if tasks is None and await self._looks_done(tools, conversion):
                    return await self._to_verify(session, conversion, tools)
                return await self._still_encoding(session, conversion, tools)
            return await self._to_verify(session, conversion, tools)

    async def _looks_done(self, tools: LibraryTools, conversion: M4bConversion) -> bool:
        detail = await tools.get_item_detail(conversion.abs_item_id)
        return detail is not None and [file.extension for file in detail.audio_files] == ["m4b"]

    async def _still_encoding(
        self, session: AsyncSession, conversion: M4bConversion, tools: LibraryTools
    ) -> JobResult:
        limit = timedelta(hours=self._store.current.m4b.max_hours)
        started = conversion.encode_started_at or self._now()
        ffmpeg_engine = engine_of(conversion) is M4bEngine.FFMPEG
        if self._now() - started > limit:
            if ffmpeg_engine:
                await self._stop_ffmpeg(conversion)
            else:
                await tools.cancel_m4b_encode(conversion.abs_item_id)
            conversions.finish(
                session,
                conversion,
                M4bStatus.FAILED,
                "Abgebrochen, das Buch bleibt als Mehrdatei-Buch",
                error=f"Die Umwandlung lief länger als {limit.seconds // 3600 + limit.days * 24} "
                "Stunden",
            )
            await session.commit()
            return {"status": "failed"}
        if not ffmpeg_engine and self._progress is not None:
            self._progress.watch()
        progress = self.live_progress(conversion)
        if progress is not None:
            conversion.progress = progress
        await session.commit()
        raise RetryLater(POLL_EVERY, "encoding")

    # --- encoding with the own ffmpeg pipeline (AP-079) ---------------------------------------

    def _ffmpeg_paths(self, conversion: M4bConversion) -> tuple[Path, Path, Path]:
        """Library folder, work folder and recycle folder of the conversion."""
        root = Path(self._store.current.library.root)
        return (
            root,
            ffmpeg.work_folder(root, conversion.id),
            ffmpeg.recycle_folder(root, conversion.id),
        )

    async def _stop_ffmpeg(self, conversion: M4bConversion) -> None:
        await self._merger.cancel(conversion.id)
        _, work, _ = self._ffmpeg_paths(conversion)
        await asyncio.to_thread(ffmpeg.discard, work)

    async def _watch_ffmpeg(
        self, session: AsyncSession, conversion: M4bConversion, tools: LibraryTools
    ) -> JobResult:
        root, work, holder = self._ffmpeg_paths(conversion)
        originals = [str(entry["rel_path"]) for entry in conversion.source_files]
        try:
            folder = await asyncio.to_thread(book_folder, root, conversion.rel_path or "")
        except ProtectionError as exc:
            await self._stop_ffmpeg(conversion)
            return await self._fail(session, conversion, _protection_text(exc))
        state = self._merger.state(conversion.id)
        if state is None:
            # AudioARR was restarted while ffmpeg ran, or after it ended.
            if await asyncio.to_thread(ffmpeg.finalized, folder, originals, holder):
                return await self._after_finalize(session, conversion, tools)
            if not await asyncio.to_thread(ffmpeg.output_ready, work):
                return await self._restart_ffmpeg(session, conversion, work)
        elif state.running:
            return await self._still_encoding(session, conversion, tools)
        elif not state.done:
            self._merger.forget(conversion.id)
            await asyncio.to_thread(ffmpeg.discard, work)
            return await self._fail(session, conversion, f"ffmpeg: {state.error or 'Fehler'}")
        self._merger.forget(conversion.id)

        problems = await self._precheck(conversion, work)
        if problems:
            await asyncio.to_thread(ffmpeg.discard, work)
            return await self._fail(session, conversion, "; ".join(problems))
        try:
            name = await asyncio.to_thread(
                lambda: ffmpeg.finalize(
                    folder=folder,
                    work=work,
                    originals=originals,
                    holder=holder,
                    mode=int(self._store.current.library.file_mode, 8),
                )
            )
        except ProtectionError as exc:
            await asyncio.to_thread(ffmpeg.discard, work)
            return await self._fail(session, conversion, _protection_text(exc))
        backup = holder.relative_to(root).as_posix()
        conversions.step(
            conversion,
            "finalize",
            "done",
            f"{name} im Buchordner, die Originale liegen in {backup}",
        )
        await session.commit()
        return await self._after_finalize(session, conversion, tools)

    async def _precheck(self, conversion: M4bConversion, work: Path) -> list[str]:
        """The new file before it replaces anything: length and chapters (AP-075)."""
        try:
            probe = await asyncio.to_thread(self._probe, work / ffmpeg.OUTPUT_NAME)
        except FfprobeError as exc:
            return [f"ffprobe kann die neue M4B nicht lesen: {exc}"]
        problems: list[str] = []
        durations = [entry.get("duration") for entry in conversion.source_files]
        known = [float(value) for value in durations if value is not None]
        expected = sum(known) if known and len(known) == len(durations) else None
        # The audio, not the container: chapters past the end would make the container longer.
        found = probe.audio_duration if probe.audio_duration is not None else probe.duration
        if not duration_matches(found, expected):
            problems.append(
                f"Die neue M4B ist {(found or 0) / 60:.1f} min lang statt "
                f"{(expected or 0) / 60:.1f} min"
            )
        plan = ChapterPlan.model_validate(conversion.chapters) if conversion.chapters else None
        if plan and plan.chapters and len(probe.chapters) != len(plan.chapters):
            problems.append(
                f"{len(probe.chapters)} Kapitel in der neuen M4B statt {len(plan.chapters)}"
            )
        return problems

    async def _restart_ffmpeg(
        self, session: AsyncSession, conversion: M4bConversion, work: Path
    ) -> JobResult:
        restarts = sum(
            1
            for entry in conversion.steps or []
            if entry.get("name") == "encode" and entry.get("status") == "restarted"
        )
        await asyncio.to_thread(ffmpeg.discard, work)
        if restarts >= MAX_FFMPEG_RESTARTS:
            return await self._fail(session, conversion, "ffmpeg lief mehrmals nicht zu Ende")
        conversions.step(conversion, "encode", "restarted", "AudioARR wurde neu gestartet")
        conversions.set_status(conversion, M4bStatus.PENDING, "ffmpeg startet neu")
        conversion.encode_started_at = None
        await session.commit()
        raise RetryLater(SOON, "ffmpeg restarts")

    async def _after_finalize(
        self, session: AsyncSession, conversion: M4bConversion, tools: LibraryTools
    ) -> JobResult:
        """Audiobookshelf reads the folder again; the chapters are the prepared ones."""
        await tools.rescan_item(conversion.abs_item_id)
        plan = ChapterPlan.model_validate(conversion.chapters) if conversion.chapters else None
        if plan and plan.chapters:
            await tools.set_chapters(
                conversion.abs_item_id,
                [
                    LibraryChapter(start=chapter.start, end=chapter.end, title=chapter.title)
                    for chapter in plan.chapters
                ],
            )
        return await self._to_verify(session, conversion, tools)

    async def _fall_back(
        self, session: AsyncSession, conversion: M4bConversion, tools: LibraryTools, error: str
    ) -> None:
        """Audiobookshelf failed. If the files are untouched, try once with ffmpeg.

        Raises ``RetryLater`` when it does; returns when the conversion just fails.
        """
        if (
            engine_of(conversion) is not M4bEngine.AUDIOBOOKSHELF
            or not self._store.current.m4b.ffmpeg_fallback
            or not self._merger.available()
            or not conversion.source_files
        ):
            return
        detail = await tools.get_item_detail(conversion.abs_item_id)
        before = [(entry.get("rel_path"), entry.get("size")) for entry in conversion.source_files]
        now = [(audio.rel_path, audio.size) for audio in detail.audio_files] if detail else []
        if now != before:
            return
        conversion.engine = M4bEngine.FFMPEG.value
        conversion.encode_started_at = None
        conversion.progress = None
        conversion.result = None
        message = "Audiobookshelf hat es nicht geschafft, AudioARR versucht es mit ffmpeg"
        conversions.set_status(conversion, M4bStatus.PENDING, message)
        conversions.step(conversion, "fallback", "started", f"{message}: {error}")
        conversions.note(session, conversion, "m4b.fallback", f"{message}: {error}")
        await session.commit()
        raise RetryLater(SOON, "fallback to ffmpeg")

    async def _to_verify(
        self, session: AsyncSession, conversion: M4bConversion, tools: LibraryTools
    ) -> JobResult:
        conversions.set_status(conversion, M4bStatus.VERIFYING, "Ergebnis wird geprüft")
        conversion.progress = 100.0
        conversions.step(conversion, "encode", "done")
        await session.commit()
        return await self._check(session, conversion, tools)

    # --- verifying -------------------------------------------------------------------------

    async def _verify(self, session: AsyncSession, conversion: M4bConversion) -> JobResult:
        try:
            tools = self._tools()
        except NotConfiguredError:
            conversions.finish(
                session, conversion, M4bStatus.FAILED, "Audiobookshelf ist nicht eingerichtet"
            )
            await session.commit()
            return {"status": "failed"}
        async with aclosing(tools):
            return await self._check(session, conversion, tools)

    async def _check(
        self, session: AsyncSession, conversion: M4bConversion, tools: LibraryTools
    ) -> JobResult:
        """AP-075: one M4B, length, chapters, series in the file, download untouched."""
        await tools.rescan_item(conversion.abs_item_id)
        detail = await tools.get_item_detail(conversion.abs_item_id)
        if detail is None:
            return await self._fail(session, conversion, "Audiobookshelf kennt das Buch nicht mehr")

        probe: ProbeResult | None = None
        local: list[LocalFile] = []
        problems: list[str] = []
        try:
            folder = await asyncio.to_thread(
                book_folder, Path(self._store.current.library.root), conversion.rel_path or ""
            )
            local = await asyncio.to_thread(locate_files, folder, detail.audio_files)
        except ProtectionError as exc:
            problems.append(_protection_text(exc))
        if len(local) == 1:
            try:
                probe = await asyncio.to_thread(self._probe, Path(local[0].path))
            except FfprobeError as exc:
                problems.append(f"ffprobe kann die M4B nicht lesen: {exc}")
            if local[0].is_linked:
                problems.append("Die M4B teilt ihre Daten mit einer anderen Datei")

        details = await conversions.details_for(session, conversion)
        plan = ChapterPlan.model_validate(conversion.chapters) if conversion.chapters else None
        durations = [entry.get("duration") for entry in conversion.source_files]
        expected = Expected(
            duration=sum(durations) if durations and None not in durations else None,
            chapters=len(plan.chapters) if plan else 0,
            title=details.title if details else detail.item.title,
            series=details.series if details else None,
            position=normalize_position(details.position) if details else None,
        )
        problems = check_result(detail, probe, expected) + problems

        states = [FileState.model_validate(entry) for entry in conversion.seed_files]
        changed = await asyncio.to_thread(changed_files, states)
        if changed:
            names = ", ".join(Path(path).name for path in changed[:3])
            alarm = f"Dateien im Download-Ordner haben sich verändert: {names}"
            problems.insert(0, alarm)
            conversions.note(session, conversion, "m4b.seed_changed", alarm)

        conversion.result = {
            "files": [file.rel_path for file in detail.audio_files],
            "duration": (probe.audio_duration or probe.duration) if probe else None,
            "chapters": len(probe.chapters) if probe else None,
            "tags": {
                key: value
                for key, value in (probe.tags if probe else {}).items()
                if key in {"title", "album", "artist", "grouping"}
            },
            "problems": problems,
        }
        if problems:
            if len(detail.audio_files) > 1 and not changed:
                await self._fall_back(session, conversion, tools, "; ".join(problems))
            message = (
                "Nicht umgewandelt, das Buch bleibt als Mehrdatei-Buch"
                if len(detail.audio_files) > 1
                else "Die M4B hat Mängel, bitte prüfen"
            )
            conversions.finish(
                session, conversion, M4bStatus.FAILED, message, error="; ".join(problems)
            )
            await session.commit()
            return {"status": "failed", "problems": problems}

        chapters = len(probe.chapters) if probe else 0
        conversions.finish(
            session,
            conversion,
            M4bStatus.COMPLETED,
            f"Eine M4B mit {chapters} Kapiteln: {detail.audio_files[0].rel_path}",
        )
        await self._update_library_item(session, conversion, detail, local)
        await session.commit()
        await self._purge(session, conversion, tools)
        return {"status": "completed"}

    async def _update_library_item(
        self,
        session: AsyncSession,
        conversion: M4bConversion,
        detail: LibraryItemDetail,
        local: Sequence[LocalFile],
    ) -> None:
        """The library row shows one M4B now, before the next reading of the library."""
        if conversion.library_item_id is None:
            return
        item = await session.get(LibraryItem, conversion.library_item_id)
        if item is None:
            return
        item.file_count = len(detail.audio_files)
        item.audio_format = AudioFormat.M4B
        if local:
            item.size_bytes = sum(file.size for file in local)

    async def _purge(
        self, session: AsyncSession, conversion: M4bConversion, tools: LibraryTools
    ) -> None:
        """Delete the encoder's backups, if wanted and nothing else is working right now."""
        if not self._store.current.m4b.purge_backups:
            return
        if engine_of(conversion) is M4bEngine.FFMPEG:
            _, _, holder = self._ffmpeg_paths(conversion)
            await asyncio.to_thread(ffmpeg.remove_backup, holder)
            conversions.step(conversion, "purge", "done", "Originale im Papierkorb gelöscht")
            await session.commit()
            return
        try:
            tasks = await tools.list_tasks()
            busy = any(
                task.action in {ENCODE_TASK, EMBED_TASK} and not task.is_finished for task in tasks
            )
            if busy:
                conversions.step(conversion, "purge", "skipped", "Audiobookshelf arbeitet noch")
            else:
                await tools.purge_item_cache()
                conversions.step(conversion, "purge", "done", "Sicherungen gelöscht")
        except IntegrationError as exc:
            conversions.step(conversion, "purge", "failed", str(exc))
        await session.commit()

    # --- actions from the API --------------------------------------------------------------

    async def start(
        self,
        session: AsyncSession,
        library_item: LibraryItem,
        *,
        requested_by: str,
        allow_reencode: bool = False,
        engine: M4bEngine | None = None,
        commit: bool = True,
    ) -> M4bConversion:
        """Merge a book in the library now, whatever ``m4b.timing`` says."""
        if not library_item.abs_item_id:
            raise M4bRequestError("Audiobookshelf kennt dieses Buch noch nicht")
        active = await conversions.active_for_item(session, library_item.abs_item_id)
        if active is not None:
            raise M4bRequestError(f"Für dieses Buch läuft schon eine Umwandlung ({active.id})")
        conversion = await conversions.create(
            session,
            abs_item_id=library_item.abs_item_id,
            library_item=library_item,
            requested_by=requested_by,
            allow_reencode=allow_reencode,
            engine=(engine or self._store.current.m4b.engine).value,
        )
        await self.enqueue(conversion.id, session=session)
        if not commit:
            return conversion
        await session.commit()
        loaded = await conversions.load(session, conversion.id)
        if loaded is None:  # pragma: no cover - just committed
            raise M4bRequestError("Die Umwandlung wurde nicht gespeichert")
        return loaded

    @staticmethod
    async def _reloaded(session: AsyncSession, conversion: M4bConversion) -> M4bConversion:
        """The conversion with the import job and download it reads (no lazy loads)."""
        loaded = await conversions.load(session, conversion.id)
        if loaded is None:
            raise M4bRequestError("Diese Umwandlung gibt es nicht mehr")
        return loaded

    async def retry(
        self,
        session: AsyncSession,
        conversion: M4bConversion,
        *,
        requested_by: str,
        allow_reencode: bool | None = None,
        engine: M4bEngine | None = None,
    ) -> None:
        """Start a failed, cancelled, skipped or waiting conversion again, now."""
        conversion = await self._reloaded(session, conversion)
        if conversion.status not in RETRYABLE:
            raise M4bRequestError("Diese Umwandlung läuft oder ist fertig")
        active = await conversions.active_for_item(session, conversion.abs_item_id)
        if active is not None and active.id != conversion.id:
            raise M4bRequestError(f"Für dieses Buch läuft schon eine Umwandlung ({active.id})")
        conversion.requested_by = requested_by
        if allow_reencode is not None:
            conversion.allow_reencode = allow_reencode
        if engine is not None:
            conversion.engine = engine.value
        conversion.error = None
        conversion.result = None
        conversion.started_at = None
        conversion.encode_started_at = None
        conversion.finished_at = None
        conversion.wait_until = None
        conversions.set_status(conversion, M4bStatus.PENDING, "Erneut eingereiht")
        conversions.step(conversion, "m4b", "retry", f"von {requested_by}")
        await self.enqueue(conversion.id, session=session)
        await session.commit()

    async def cancel(
        self, session: AsyncSession, conversion: M4bConversion, *, requested_by: str
    ) -> None:
        conversion = await self._reloaded(session, conversion)
        if conversion.status not in ACTIVE_M4B_STATUSES:
            raise M4bRequestError("Diese Umwandlung läuft nicht")
        if conversion.status is M4bStatus.ENCODING and engine_of(conversion) is M4bEngine.FFMPEG:
            await self._stop_ffmpeg(conversion)
        elif conversion.status in {M4bStatus.ENCODING, M4bStatus.VERIFYING}:
            async with aclosing(self._tools()) as tools:
                await tools.cancel_m4b_encode(conversion.abs_item_id)
        conversions.finish(
            session,
            conversion,
            M4bStatus.CANCELLED,
            f"Abgebrochen von {requested_by}, das Buch bleibt wie es ist",
        )
        await session.commit()

    async def rename_chapters(
        self,
        session: AsyncSession,
        conversion: M4bConversion,
        titles: Sequence[str],
        *,
        requested_by: str,
    ) -> None:
        """Names a person confirmed (perhaps suggested by the AI, AP-102).

        Before the encode they go into the M4B. After it, Audiobookshelf gets them, and the
        file too, as long as it shares its data with no other file (AP-077).
        """
        conversion = await self._reloaded(session, conversion)
        if not conversion.chapters:
            raise M4bRequestError("Für diese Umwandlung gibt es noch keine Kapitel")
        if conversion.status in {M4bStatus.ENCODING, M4bStatus.VERIFYING}:
            raise M4bRequestError("Während der Umwandlung lassen sich die Kapitel nicht ändern")
        details = await conversions.details_for(session, conversion)
        plan = ChapterPlan.model_validate(conversion.chapters)
        try:
            renamed = rename_chapters(plan, titles, context=details.context if details else ())
        except ValueError as exc:
            raise M4bRequestError(str(exc)) from exc
        conversion.chapters = renamed.model_dump(mode="json")
        conversion.chapters_confirmed = True
        conversions.step(conversion, "chapters", "renamed", f"von {requested_by}")
        if conversion.status is M4bStatus.COMPLETED:
            await self._apply_chapters(conversion, renamed)
        elif conversion.status is M4bStatus.REVIEW:
            conversions.set_status(conversion, M4bStatus.PENDING, "Kapitel bestätigt")
            await self.enqueue(conversion.id, session=session)
        await session.commit()

    async def _apply_chapters(self, conversion: M4bConversion, plan: ChapterPlan) -> None:
        async with aclosing(self._tools()) as tools:
            await tools.set_chapters(
                conversion.abs_item_id,
                [
                    LibraryChapter(start=chapter.start, end=chapter.end, title=chapter.title)
                    for chapter in plan.chapters
                ],
            )
            detail = await tools.get_item_detail(conversion.abs_item_id)
            paths: list[str] = []
            if detail is not None and conversion.rel_path:
                try:
                    folder = await asyncio.to_thread(
                        book_folder, Path(self._store.current.library.root), conversion.rel_path
                    )
                    found = await asyncio.to_thread(locate_files, folder, detail.audio_files)
                    paths = [file.path for file in found]
                except ProtectionError:
                    paths = []
            embeddable = False
            if paths:
                embeddable = await asyncio.to_thread(can_embed, paths)
            if embeddable:
                await tools.embed_metadata(conversion.abs_item_id, force_chapters=True)
                conversions.step(conversion, "chapters", "embedded", "Auch in die M4B geschrieben")
            else:
                conversions.step(
                    conversion,
                    "chapters",
                    "not_embedded",
                    "Nur in Audiobookshelf geändert: die Datei teilt ihre Daten mit dem Download",
                )

    # --- the existing library (AP-078) -------------------------------------------------------

    async def plan(
        self,
        session: AsyncSession,
        items: Sequence[LibraryItem],
        *,
        allow_reencode: bool = False,
        engine: M4bEngine | None = None,
    ) -> list[dict[str, Any]]:
        """Dry run: what a merge of each book would do. Changes nothing anywhere.

        ``items`` need their book, edition and import job with download loaded
        (``core.m4b.existing.load_items``).
        """
        chosen = engine or self._store.current.m4b.engine
        async with aclosing(self._tools()) as tools:
            return [
                await self._plan_one(
                    session, tools, item, allow_reencode=allow_reencode, engine=chosen
                )
                for item in items
            ]

    async def _plan_one(
        self,
        session: AsyncSession,
        tools: LibraryTools,
        item: LibraryItem,
        *,
        allow_reencode: bool,
        engine: M4bEngine,
    ) -> dict[str, Any]:
        entry: dict[str, Any] = {
            "library_item_id": item.id,
            "rel_path": item.path,
            "title": item_title(item),
            "engine": engine,
            "action": "blocked",
            "reason": "",
            "files": 0,
            "codecs": [],
            "source_bytes": 0,
            "needed_bytes": 0,
            "linked_files": 0,
            "copies_first": False,
            "chapters": None,
            "chapter_source": None,
            "all_generic": None,
            "active_conversion_id": None,
        }
        if not item.abs_item_id:
            entry["reason"] = "Audiobookshelf kennt dieses Buch noch nicht"
            return entry
        active = await conversions.active_for_item(session, item.abs_item_id)
        if active is not None:
            entry["active_conversion_id"] = active.id
            entry["reason"] = f"Für dieses Buch läuft schon eine Umwandlung ({active.id})"
            return entry
        try:
            found = await self._inspect(
                tools,
                abs_item_id=item.abs_item_id,
                rel_path=item.path,
                rules=await conversions.rules_for_import(session, item.import_job_id),
                allow_reencode=allow_reencode,
                engine=engine,
                seed=conversions.seed_state_of(item.import_job),
            )
        except _NotInLibraryError:
            entry["reason"] = "Audiobookshelf kennt das Buch nicht"
            return entry
        except IntegrationError as exc:
            entry["reason"] = f"Audiobookshelf ist nicht erreichbar: {exc}"
            return entry
        if isinstance(found, str):
            entry.update(action="skip", reason=found)
            return entry
        files = found.detail.audio_files
        entry.update(
            files=len(files),
            codecs=sorted({(file.codec or "?").upper() for file in files}),
            source_bytes=sum(file.size or 0 for file in files),
            needed_bytes=found.needed,
            linked_files=sum(1 for file in found.local or [] if file.is_linked),
            copies_first=found.copy_first,
        )
        if found.problem is not None:
            entry["reason"] = found.problem
            return entry
        details: CatalogDetails | None = None
        if item.book_id is not None:
            book = await conversions.load_book(session, item.book_id)
            if book is not None:
                details = conversions.catalog_details(book, item.edition)
        plan = await self._prepared_chapters(found.detail, details)
        entry.update(
            action=found.decision.mode.value if found.decision.mode else "skip",
            reason=found.decision.reason,
            chapters=len(plan.chapters),
            chapter_source=plan.source,
            all_generic=plan.all_generic if plan.chapters else None,
        )
        return entry

    async def start_many(
        self,
        session: AsyncSession,
        items: Sequence[LibraryItem],
        *,
        requested_by: str,
        allow_reencode: bool = False,
        engine: M4bEngine | None = None,
    ) -> tuple[list[int], list[dict[str, Any]]]:
        """Queue a small group. They run one after the other. Returns the new conversion ids
        and the books that were refused, with the reason."""
        started: list[int] = []
        refused: list[dict[str, Any]] = []
        for item in items:
            try:
                conversion = await self.start(
                    session,
                    item,
                    requested_by=requested_by,
                    allow_reencode=allow_reencode,
                    engine=engine,
                    commit=False,
                )
            except M4bRequestError as exc:
                refused.append({"library_item_id": item.id, "reason": str(exc)})
                continue
            conversions.step(conversion, "m4b", "group", f"{len(items)} Bücher auf einmal")
            started.append(conversion.id)
        await session.commit()
        return started, refused

    async def free_bytes(self) -> int | None:
        """Free space in the library folder, ``None`` if it is not there."""
        root = Path(self._store.current.library.root)
        if not await asyncio.to_thread(root.is_dir):
            return None
        return await asyncio.to_thread(free_space, root)

    async def prerequisites(self) -> dict[str, Any]:
        """What AP-071 needs: an admin token, the library folder, free space, ffprobe (and
        ffmpeg for the own pipeline)."""
        settings = self._store.current
        result: dict[str, Any] = {}
        try:
            async with aclosing(self._adapters.library_target(settings.audiobookshelf)) as target:
                test = await target.test()
            result["audiobookshelf"] = test.model_dump(mode="json")
        except NotConfiguredError as exc:
            result["audiobookshelf"] = {"ok": False, "message": str(exc), "version": None}
        root = Path(settings.library.root)
        exists = await asyncio.to_thread(root.is_dir)
        result["library"] = {
            "root": str(root),
            "exists": exists,
            "writable": exists and await asyncio.to_thread(os.access, root, os.W_OK),
            "free_bytes": await asyncio.to_thread(free_space, root) if exists else None,
        }
        try:
            await asyncio.to_thread(find_ffprobe)
            result["ffprobe"] = True
        except FfprobeError:
            result["ffprobe"] = False
        result["ffmpeg"] = await asyncio.to_thread(self._merger.available)
        return result

    # --- m4b.sweep -------------------------------------------------------------------------

    async def sweep(self, context: JobContext) -> JobResult:
        """Start the conversions that waited for the end of seeding, once it came."""
        settings = self._store.current.m4b
        started = 0
        async with self._sessions() as session:
            waiting = list(
                await session.scalars(
                    select(M4bConversion.id).where(M4bConversion.status == M4bStatus.WAITING)
                )
            )
            for conversion_id in waiting:
                conversion = await conversions.load(session, conversion_id)
                if conversion is None or settings.timing is M4bTiming.MANUAL:
                    continue
                if self._must_wait(conversion):
                    continue
                conversions.set_status(conversion, M4bStatus.PENDING, "Seeden beendet")
                conversions.step(conversion, "wait", "done")
                await self.enqueue(conversion.id, session=session)
                started += 1
            await session.commit()
        return {"started": started}
