"""Read the existing library and find gaps in series as a job (AP-060, AP-061).

library.sync:  folder scan ──> library_items ──> link to catalog ──> look up unknown ASINs
               + Audiobookshelf                                  ├─> fetch all volumes of
                                                                 │    owned series (gaps)
                                                                 └─> search Audible for the
                                                                      folders still open
                                                                      (``core/library/automatch``)
library.lookup: the ASINs and searches the sync did not get to, all of them, in batches; links
               after each batch. Queued by the sync when more remain, or from the page "Ordner
               ohne Buch".

What neither finds is handed to the language model (``ai.library_match``, ``jobs/ai.py``). The
book of a folder Audible does not sell is created (``core/library/unsold``).

Runs at start, every six hours and when asked through the API. Reads the library only: the
scan lists folders and reads ``metadata.json``, Audiobookshelf is only asked, never told. With
the setting ``library.auto_sort_new`` it queues a run of ``library.move`` for new folders whose
place is certain (UP-25); the moving happens there.
"""

import asyncio
import logging
from collections.abc import Callable
from contextlib import aclosing
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.connections import Adapters, NotConfiguredError
from audioarr.core.ai.library_check import Prober, read_folder
from audioarr.core.catalog import CatalogError, OwnBook, add_edition, add_series
from audioarr.core.hardcover import check_series
from audioarr.core.history import record
from audioarr.core.importer.ffprobe import run_ffprobe
from audioarr.core.library import automatch, inventory, sorting, split_books, unsold, wrong_asin
from audioarr.core.library.other_sources import find_book
from audioarr.core.library.review import check_library
from audioarr.core.library.scanner import LibraryScanError, ScanResult, scan_library
from audioarr.core.settings import AiProvider, SettingsStore
from audioarr.core.settings.schema import AudiobookshelfSettings, LibrarySettings
from audioarr.core.types import Language
from audioarr.db.base import utcnow
from audioarr.db.models import Job, LibraryItem, Series, SeriesBook
from audioarr.integrations.base import IntegrationError, IntegrationUnavailableError
from audioarr.integrations.library.base import LibraryItem as ServerItem
from audioarr.integrations.metadata.base import EditionMetadata, MetadataProvider
from audioarr.jobs.kinds import (
    LIBRARY_LOOKUP,
    LIBRARY_SYNC,
    queue_library_match,
    queue_moves,
    queue_request_tags,
)
from audioarr.jobs.queue import JobQueue
from audioarr.jobs.registry import JobContext, JobRegistry, JobResult, PermanentJobError

logger = logging.getLogger(__name__)

__all__ = ["LIBRARY_LOOKUP", "LIBRARY_SYNC", "LibrarySync"]

SYNC_EVERY = timedelta(hours=6)
LOOKUPS_PER_RUN = 25
"""ASINs looked up at the metadata provider per batch. The sync does one batch, the rest
follows right away in ``library.lookup``; the provider's own rate limiter paces the requests."""
SERIES_PER_RUN = 10
SERIES_RECHECK = timedelta(days=7)
"""How long the volume list of a series counts as fresh. New volumes appear rarely."""

type Scanner = Callable[[Path], ScanResult]


@dataclass
class Searched:
    """What one batch of searches for folders without a book did."""

    done: int = 0
    linked: int = 0
    settled: list[int] = field(default_factory=list)
    more: bool = False
    error: str | None = None


@dataclass(frozen=True)
class Found:
    """What the search says about one folder: the edition it holds, the book to create for it,
    or why it stays open."""

    edition: EditionMetadata | None = None
    own: OwnBook | None = None
    why: str | None = None
    waits: bool = False
    again: bool = False


async def _rows_with_asin(session: AsyncSession, asin: str) -> list[LibraryItem]:
    """Present rows without a book whose folder names ``asin``."""
    rows = await session.scalars(
        select(LibraryItem).where(LibraryItem.book_id.is_(None), LibraryItem.is_missing.is_(False))
    )
    return [row for row in rows if inventory.folder_asin(row) == asin]


class LibrarySync:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings_store: SettingsStore,
        adapters: Adapters,
        metadata: MetadataProvider,
        queue: JobQueue,
        scanner: Scanner = scan_library,
        lock: asyncio.Lock | None = None,
        probe: Prober = run_ffprobe,
    ) -> None:
        self._sessions = session_factory
        self._store = settings_store
        self._adapters = adapters
        self._metadata = metadata
        self._queue = queue
        self._scan = scanner
        self.probe = probe
        self._lock = lock or asyncio.Lock()
        """Shared with ``library.move``: no scan while folders are being moved."""

    def register(self, registry: JobRegistry) -> None:
        registry.register(LIBRARY_SYNC, self.run, max_attempts=2, concurrency=1)
        registry.register(LIBRARY_LOOKUP, self.look_up, max_attempts=2, concurrency=1)
        registry.add_recurring(LIBRARY_SYNC, LIBRARY_SYNC, every=SYNC_EVERY, run_at_start=True)

    async def enqueue(self) -> Job:
        """Read the library soon. A run that is queued already is returned instead."""
        return await self._queue.enqueue(LIBRARY_SYNC, {"manual": True}, dedupe_key=LIBRARY_SYNC)

    async def enqueue_lookup(self, *, retry_failed: bool = False) -> Job:
        """Look up all unknown ASINs soon. ``retry_failed`` also tries those that failed before,
        and searches again for the folders without an ASIN."""
        if retry_failed:
            async with self._sessions() as session:
                await inventory.clear_lookup_failed(session)
                await automatch.forget_searches(session)
                await session.commit()
        return await self._queue.enqueue(LIBRARY_LOOKUP, {}, dedupe_key=LIBRARY_LOOKUP)

    async def run(self, context: JobContext) -> JobResult:
        settings = self._store.current
        root = Path(settings.library.root)
        async with self._lock:
            try:
                scan = await asyncio.to_thread(self._scan, root)
            except LibraryScanError as exc:
                raise PermanentJobError(f"Der Bibliotheksordner ist nicht lesbar: {exc}") from exc
            server_items, server_note = await self._server_items(settings.audiobookshelf)

            async with self._sessions() as session:
                result = await inventory.apply_scan(session, scan, server_items, now=utcnow())
                await session.commit()
        looked_up, more, _error = await self._look_up_unknown(set())
        linked, settled = await self._link()
        refreshed = await self._refresh_series()
        if refreshed:
            # New volumes in the catalog: folders without ASIN may match them now.
            linked_now, settled_now = await self._link()
            linked += linked_now
            settled += settled_now
        searched = await self._search_open(set())
        linked += searched.linked
        settled += searched.settled
        more = more or searched.more

        summary: dict[str, Any] = {
            **result.as_dict(),
            "audiobookshelf": server_note,
            "looked_up": looked_up,
            "searched": searched.done,
            "linked": linked,
            "wishes_fulfilled": settled,
            "series_refreshed": refreshed,
        }
        if more:
            # A large library: the other ASINs follow right away, not six hours later.
            await self.enqueue_lookup()
            summary["lookup_queued"] = True
        else:
            await self._ask_model()
        # Wishes found in the library, folders linked to a book, new items in Audiobookshelf:
        # tag the books with the people who asked (``jobs/request_tags.py``).
        await queue_request_tags(self._queue)
        async with self._sessions() as session:
            summary["unmatched"] = await _count_unmatched(session)
        # Where each book belongs by the name templates (UP-24). Only reads the database.
        async with self._sessions() as session:
            review = await check_library(session, settings.library, now=utcnow())
            await session.commit()
        summary["review"] = review.as_dict()
        if settings.library.auto_sort_new:
            summary["auto_sort"] = await self._auto_sort(settings.library)
        logger.info(
            "Library read: %d books, %d new, %d missing, %d linked",
            result.books,
            result.added,
            result.missing,
            linked,
        )
        return summary

    async def _search_open(self, tried: set[int]) -> "Searched":
        """Search Audible for one batch of folders without a book, skipping ``tried``, and link
        those it names for certain (``core/library/automatch``)."""
        settings = self._store.current.library
        result = Searched()
        if not settings.auto_match:
            return result
        async with self._sessions() as session:
            pending = [
                row
                for row in await automatch.unsearched(session, ai=self._has_model())
                if row.id not in tried
            ]
        result.more = len(pending) > LOOKUPS_PER_RUN
        for pending_row in pending[:LOOKUPS_PER_RUN]:
            tried.add(pending_row.id)
            async with self._sessions() as session:
                row = await session.get(LibraryItem, pending_row.id)
                if row is None or row.book_id is not None or row.is_missing:
                    continue
                try:
                    found = await self._search_folder(Path(settings.root), row)
                    if found.edition is not None:
                        result.settled += await automatch.link(
                            session, row, found.edition, by="search"
                        )
                        result.linked += 1
                    elif found.own is not None:
                        result.settled += await unsold.create(session, row, found.own)
                        result.linked += 1
                    else:
                        automatch.note_search(row, found.why, waits=found.waits, again=found.again)
                except IntegrationError as exc:
                    await session.rollback()
                    logger.warning("Folders not searched, trying again next run: %s", exc)
                    result.error = str(exc)
                    result.more = True
                    break
                except CatalogError as exc:
                    await session.rollback()
                    logger.info("A folder was not linked: %s", exc)
                    row = await session.get(LibraryItem, pending_row.id)
                    if row is not None:
                        automatch.note_search(row, str(exc))
                result.done += 1
                await session.commit()
        return result

    async def _search_folder(self, root: Path, row: LibraryItem) -> Found:
        detected = row.detected or {}
        language = wrong_asin.folder_language(detected)
        seen: list[EditionMetadata] = []
        hits: list[EditionMetadata] = []
        # The length of the folder is only read when there is something to compare it with.
        minutes: int | None = None
        measured = False
        for query in wrong_asin.search_queries(detected):
            seen += await self._metadata.search(
                query, language=language, limit=wrong_asin.SEARCH_LIMIT
            )
            hits = automatch.fitting(seen, detected)
            if not hits and not any(wrong_asin.resembles(hit, detected) for hit in seen):
                continue
            if not measured:
                minutes, measured = await self._folder_minutes(root, row), True
            if any(automatch.same_length(minutes, hit.runtime_minutes) for hit in hits):
                sure = automatch.sure_edition(hits, minutes)
                return Found(sure, why=None if sure else unsold.unclear_edition(hits, minutes))
            # Another version of it, under a longer title for example.
            if (other := automatch.by_length(seen, detected, minutes)) is not None:
                return Found(other)
        # A book sold in parts has another title there.
        parts: list[EditionMetadata] = []
        folder = row.path.split("/")[-1]
        if parts_query := split_books.parts_query(detected):
            results = await self._metadata.search(
                parts_query, language=language, limit=split_books.SEARCH_LIMIT
            )
            parts = split_books.folder_parts(results, detected, language, folder)
        if parts:
            if not measured:
                minutes = await self._folder_minutes(root, row)
            if (part := automatch.sure_part(parts, minutes)) is not None:
                return Found(part)
            if not unsold.holds_whole_book(parts, minutes):
                return Found(why=unsold.unclear_part(parts, minutes))
            return await self._own_book(root, row, language or parts[0].language, whole=True)
        if hits:
            return Found(why=unsold.unclear_edition(hits, minutes))
        return await self._own_book(root, row, language, seen=seen)

    async def _own_book(
        self,
        root: Path,
        row: LibraryItem,
        language: Language | None,
        *,
        seen: list[EditionMetadata] | None = None,
        whole: bool = False,
    ) -> Found:
        """The book of a folder Audible does not sell. ``whole``: Audible sells it in parts,
        that is settled; otherwise ``seen``, the hits so far, may still speak against it."""
        detected = row.detected or {}
        settings = self._store.current
        authors = unsold.named_authors(detected, row.path)
        query = wrong_asin.search_query({**detected, "authors": authors}) or ""
        try:
            hit = await find_book(
                query,
                language,
                lambda found: unsold.is_book(found, detected, row.path),
                settings=settings.hardcover,
                adapters=self._adapters,
            )
        except IntegrationUnavailableError as exc:
            logger.warning("Other sources not reachable, trying again next run: %s", exc)
            return Found(why=unsold.SOURCES_DOWN, again=True)
        ask_model = self._has_model() and not automatch.judged(row)
        language = language or (hit.language if hit else None)
        if language is None and detected.get("ai_language"):
            language = Language(detected["ai_language"])
        if language is None:
            if ask_model:
                return Found(why=unsold.WAITS_FOR_AI, waits=True)
            return Found(why=unsold.LANGUAGE_UNKNOWN)
        misnumbered = False
        if not whole:
            results = seen or []
            if volume_query := unsold.volume_query(detected):
                results = results + await self._metadata.search(
                    volume_query, language=language, limit=split_books.SEARCH_LIMIT
                )
            minutes = None
            if unsold.lists_volume(results, detected):
                minutes = await self._folder_minutes(root, row)
            why, misnumbered = unsold.listed(results, detected, language, row.path, minutes)
            if why:
                return Found(why=why)
        if hit is None and not whole and ask_model:
            return Found(why=unsold.WAITS_FOR_AI, waits=True)
        own = unsold.own_book(detected, row.path, language, hit, numbered=not misnumbered)
        return Found(own=own, why=None if own else unsold.DATA_MISSING)

    def _has_model(self) -> bool:
        return self._store.current.ai.provider is not AiProvider.NONE

    async def _folder_minutes(self, root: Path, row: LibraryItem) -> int | None:
        """The length of a folder: as Audiobookshelf shows it, else from its files."""
        minutes = inventory.server_minutes(row.detected)
        if minutes is not None:
            return minutes
        look = await asyncio.to_thread(
            read_folder, root, row.path, probe=self.probe, max_probed=automatch.MAX_PROBED
        )
        return look.duration_minutes

    async def _ask_model(self) -> None:
        """Hand the folders still without a book to the language model, if one is set up."""
        if not self._store.current.library.auto_match or not self._has_model():
            return
        async with self._sessions() as session:
            left = bool(await automatch.unasked(session))
        if left:
            await queue_library_match(self._queue)

    async def _link(self) -> tuple[int, list[int]]:
        """Link rows to the catalog. Returns how many, and the wishes fulfilled by that."""
        async with self._sessions() as session:
            linked = await inventory.match_items(session)
            await inventory.remember_item_folders(session, linked)
            settled = await inventory.settle_wishes(session, linked)
            await session.commit()
        return len(linked), settled

    async def _auto_sort(self, settings: LibrarySettings) -> dict[str, Any]:
        """Move new folders whose identity is certain (setting ``auto_sort_new``, AP-254)."""
        async with self._sessions() as session:
            ids = await sorting.auto_candidates(session, now=utcnow())
            if not ids:
                return {"queued": 0}
            steps = await sorting.plan(session, settings, ids)
            run_id, rows = await sorting.start_run(
                session, steps, requested_by="automatisch", auto=True
            )
            if rows:
                await queue_moves(self._queue, run_id, session=session)
            await session.commit()
        return {
            "run_id": run_id if rows else None,
            "queued": len(rows),
            "refused": len(steps) - len(rows),
        }

    async def _server_items(
        self, settings: AudiobookshelfSettings
    ) -> tuple[list[ServerItem] | None, str]:
        """What Audiobookshelf shows, and a note for the result."""
        try:
            target_client = self._adapters.library_target(settings)
            if not settings.library_id:
                raise NotConfiguredError("Audiobookshelf", ["library_id"])
        except NotConfiguredError:
            return None, "nicht eingerichtet"
        try:
            async with aclosing(target_client) as target:
                items = await target.list_items(settings.library_id)
        except IntegrationError as exc:
            logger.warning("Audiobookshelf not reachable while reading the library: %s", exc)
            return None, f"nicht erreichbar: {exc}"
        return items, "gelesen"

    async def look_up(self, context: JobContext) -> JobResult:
        """Look up every unknown ASIN of the library, batch by batch, and link the folders; then
        search for the folders still open."""
        tried: set[str] = set()
        looked_up = linked = 0
        settled: list[int] = []
        error: str | None = None
        more = True
        while more and error is None:
            done, more, error = await self._look_up_unknown(tried)
            looked_up += done
            if done:
                count, fulfilled = await self._link()
                linked += count
                settled += fulfilled
        tried_folders: set[int] = set()
        searched = 0
        more = True
        while more and error is None:
            batch = await self._search_open(tried_folders)
            searched += batch.done
            linked += batch.linked
            settled += batch.settled
            more, error = batch.more, batch.error
        if linked:
            settings = self._store.current
            async with self._sessions() as session:
                await check_library(session, settings.library, now=utcnow())
                await session.commit()
        if linked:
            await queue_request_tags(self._queue)
        async with self._sessions() as session:
            remaining = len(await inventory.unmatched_asins(session))
            unmatched = await _count_unmatched(session)
        logger.info(
            "ASINs looked up: %d, folders searched: %d, linked: %d", looked_up, searched, linked
        )
        await self._ask_model()
        return {
            "looked_up": looked_up,
            "searched": searched,
            "linked": linked,
            "wishes_fulfilled": settled,
            "remaining": remaining,
            "unmatched": unmatched,
            "stopped": error,
        }

    async def _look_up_unknown(self, tried: set[str]) -> tuple[int, bool, str | None]:
        """Take one batch of unknown ASINs into the catalog, skipping ``tried``.

        Returns how many were looked up, whether more are waiting, and why it stopped early.
        """
        async with self._sessions() as session:
            pending = [
                asin for asin in await inventory.unmatched_asins(session) if asin not in tried
            ]
        batch = pending[:LOOKUPS_PER_RUN]
        done = 0
        for asin in batch:
            tried.add(asin)
            async with self._sessions() as session:
                try:
                    found = await self._metadata.get_edition(asin)
                    await self._take_edition(session, asin, found)
                except IntegrationError as exc:
                    await session.rollback()
                    logger.warning("Lookup of %s failed, trying again next run: %s", asin, exc)
                    return done, True, str(exc)
                done += 1
                await session.commit()
        return done, len(pending) > len(batch), None

    async def _take_edition(
        self, session: AsyncSession, asin: str, found: EditionMetadata | None
    ) -> None:
        """Put what Audible says about ``asin`` into the catalog, or search instead.

        Folders for which Audible's answer cannot be right (unknown ASIN, another language)
        are searched by title, author and language. Flushes, does not commit.
        """
        rows = await _rows_with_asin(session, asin)
        wrong = {row.id for row in rows if wrong_asin.contradicts(found, row.detected or {})}
        if found is not None and len(wrong) < len(rows):
            try:
                await add_edition(session, found)
            except CatalogError as exc:
                await session.rollback()
                rows = await _rows_with_asin(session, asin)
                inventory.mark_lookup_failed(rows, asin, str(exc))
        for row in rows:
            if row.id in wrong:
                await self._search_instead(session, row, asin, found)
        await session.flush()

    async def _search_instead(
        self,
        session: AsyncSession,
        row: LibraryItem,
        asin: str,
        found: EditionMetadata | None,
    ) -> None:
        detected = row.detected or {}
        replacement = None
        for query in wrong_asin.search_queries(detected):
            results = await self._metadata.search(
                query,
                language=wrong_asin.folder_language(detected),
                limit=wrong_asin.SEARCH_LIMIT,
            )
            replacement = wrong_asin.pick_replacement(results, detected, asin)
            if replacement is not None:
                break
        if replacement is not None:
            await add_edition(session, replacement)
            record(
                session,
                "library.asin_replaced",
                f"Falsche ASIN {asin} in {row.path}"
                + (f" („{found.title}“)" if found is not None else "")
                + f", stattdessen „{replacement.title}“ "
                + f"({replacement.asin or replacement.provider_id})",
                data={"library_item_id": row.id, "wrong": asin},
            )
        row.detected = inventory.with_lookup_revision(
            wrong_asin.note(detected, asin, found, replacement)
        )

    async def _refresh_series(self) -> int:
        """Fetch all volumes of owned series not checked lately. Returns how many."""
        now = utcnow()
        async with self._sessions() as session:
            ids = await inventory.owned_series_ids(session)
            due = list(
                await session.scalars(
                    select(Series)
                    .where(Series.id.in_(ids), Series.audible_id.is_not(None))
                    .order_by(Series.volumes_checked_at.is_not(None), Series.volumes_checked_at)
                )
            )
            work = [
                (series.id, series.audible_id or "", series.language)
                for series in due
                if series.volumes_checked_at is None
                or now - series.volumes_checked_at >= SERIES_RECHECK
            ][:SERIES_PER_RUN]
        done = 0
        for series_id, audible_id, language in work:
            try:
                found = await self._metadata.get_series(audible_id, language=language)
            except IntegrationError as exc:
                logger.warning("Volumes of series %s not fetched: %s", audible_id, exc)
                break
            async with self._sessions() as session:
                if found is not None and found.language in {None, language}:
                    try:
                        await add_series(session, found)
                    except CatalogError as exc:
                        await session.rollback()
                        logger.info("Volumes of series %s not taken over: %s", audible_id, exc)
                await self._fill_positions(session, series_id)
                series = await session.get(Series, series_id)
                if series is not None:
                    series.volumes_checked_at = now
                await session.commit()
            done += 1
        return done

    async def _fill_positions(self, session: AsyncSession, series_id: int) -> None:
        """Volumes Audible lists without a position get Hardcover's, if Hardcover is on."""
        settings = self._store.current.hardcover
        if not settings.enabled:
            return
        unnumbered = await session.scalar(
            select(SeriesBook.book_id)
            .where(
                SeriesBook.series_id == series_id,
                SeriesBook.position.is_(None),
                SeriesBook.position_locked.is_(False),
            )
            .limit(1)
        )
        if unnumbered is None:
            return
        try:
            async with self._adapters.hardcover(settings) as client:
                await check_series(session, series_id, client, works=False)
        except (NotConfiguredError, IntegrationError) as exc:
            logger.info("Series %s not compared with Hardcover: %s", series_id, exc)


async def _count_unmatched(session: AsyncSession) -> int:
    rows = await session.scalars(
        select(LibraryItem.id).where(
            LibraryItem.book_id.is_(None), LibraryItem.is_missing.is_(False)
        )
    )
    return len(list(rows))
