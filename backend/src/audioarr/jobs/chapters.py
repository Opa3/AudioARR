"""Check the chapter marks of the library and repair them from Audible (``docs/kapitel.md``).

chapters.check:  every book Audiobookshelf knows ──> chapter_checks (ok, missing, broken, tracks)
                 └─> look up what Audible offers for the books with a finding
chapters.lookup: the lookups the check did not get to, in batches
chapters.repair: write Audible's chapters into Audiobookshelf for the books where they fit
                 exactly (a person asked for it, or the setting ``library.chapters_auto_repair``)

The check only reads. A repair changes the chapters Audiobookshelf keeps for the book, never a
file, and remembers the chapters it replaced, so it can be taken back.
"""

import logging
import re
from collections.abc import Callable, Sequence
from contextlib import aclosing
from datetime import datetime, timedelta
from itertools import batched
from typing import Any

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from audioarr.connections import Adapters, NotConfiguredError
from audioarr.core.chapters import store
from audioarr.core.chapters.check import ChapterStatus, audio_duration, inspect_chapters
from audioarr.core.chapters.proposal import Fit, Proposal, fit_chapters
from audioarr.core.history import record
from audioarr.core.m4b import conversions
from audioarr.core.settings import SettingsStore
from audioarr.db.base import utcnow
from audioarr.db.models import Book, BookAuthor, ChapterCheck, Job, LibraryItem
from audioarr.integrations.base import IntegrationError
from audioarr.integrations.library.base import LibraryChapter, LibraryItemDetail, LibraryTools
from audioarr.integrations.metadata.base import ChapterSet, ChapterTimings, MetadataProvider
from audioarr.jobs.queue import JobQueue
from audioarr.jobs.registry import JobContext, JobRegistry, JobResult

logger = logging.getLogger(__name__)

CHAPTERS_CHECK = "chapters.check"
CHAPTERS_LOOKUP = "chapters.lookup"
CHAPTERS_REPAIR = "chapters.repair"

CHECK_EVERY = timedelta(hours=12)
BATCH = 25
"""Books per request to Audiobookshelf."""
LOOKUPS_PER_RUN = 60
"""Books looked up at Audible per batch. The rest follows right away in ``chapters.lookup``;
the provider's own rate limiter paces the requests."""
PROPOSAL_FRESH = timedelta(days=30)
"""After this long a stored answer of Audible is asked for again."""

SYSTEM = "system"
"""Who repaired, when no person asked for it (``library.chapters_auto_repair``)."""

_ASIN = re.compile(r"[A-Z0-9]{10}")
_FIT_RANK = {Fit.EXACT: 0, Fit.CLOSE: 1, Fit.MISMATCH: 2, Fit.NO_CHAPTERS: 3}


class ChapterError(Exception):
    """An action from the API is not possible. German, for the UI."""


class ChapterDoctor:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings_store: SettingsStore,
        adapters: Callable[[], Adapters],
        metadata: Callable[[], MetadataProvider],
        queue: JobQueue,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._sessions = session_factory
        self._store = settings_store
        self._adapters = adapters
        self._metadata = metadata
        self._queue = queue
        self._now = clock

    def register(self, registry: JobRegistry) -> None:
        registry.register(CHAPTERS_CHECK, self.check, max_attempts=2, concurrency=1)
        registry.register(CHAPTERS_LOOKUP, self.look_up_pending, max_attempts=2, concurrency=1)
        registry.register(CHAPTERS_REPAIR, self.repair_sure, max_attempts=1, concurrency=1)
        registry.add_recurring(CHAPTERS_CHECK, CHAPTERS_CHECK, every=CHECK_EVERY, run_at_start=True)

    async def enqueue_check(self) -> Job:
        """Check all books soon. A check that is queued already is returned instead."""
        return await self._queue.enqueue(
            CHAPTERS_CHECK, {"manual": True}, dedupe_key=CHAPTERS_CHECK
        )

    async def enqueue_repair(self, statuses: Sequence[str], *, requested_by: str) -> Job:
        """Repair every book of these states whose chapters from Audible fit exactly."""
        return await self._queue.enqueue(
            CHAPTERS_REPAIR,
            {"statuses": list(statuses), "requested_by": requested_by},
            dedupe_key=CHAPTERS_REPAIR,
        )

    def _tools(self) -> LibraryTools:
        """Raises ``NotConfiguredError`` while Audiobookshelf is not set up."""
        return self._adapters().library_tools(self._store.current.audiobookshelf)

    # --- chapters.check ----------------------------------------------------------------------

    async def check(self, context: JobContext) -> JobResult:
        try:
            tools = self._tools()
        except NotConfiguredError:
            return {"status": "not_configured"}
        async with self._sessions() as session:
            known = [
                (item_id, abs_id)
                for item_id, abs_id in await session.execute(
                    select(LibraryItem.id, LibraryItem.abs_item_id)
                    .where(store.present())
                    .order_by(LibraryItem.id)
                )
                if abs_id
            ]
        checked = 0
        unknown = 0
        async with aclosing(tools) as client:
            for batch in batched(known, BATCH, strict=False):
                details = {
                    detail.item.id: detail
                    for detail in await client.get_item_details([abs_id for _id, abs_id in batch])
                }
                async with self._sessions() as session:
                    items = {
                        item.id: item
                        for item in await session.scalars(
                            self._items().where(
                                LibraryItem.id.in_([item_id for item_id, _ in batch])
                            )
                        )
                    }
                    for item_id, abs_id in batch:
                        item, detail = items.get(item_id), details.get(abs_id)
                        if item is None:
                            continue
                        if detail is None:
                            unknown += 1
                            continue
                        if await self._record(session, item, detail) is not None:
                            checked += 1
                    await session.commit()
        async with self._sessions() as session:
            # Books that are gone or that Audiobookshelf no longer lists have nothing to repair.
            await session.execute(
                delete(ChapterCheck).where(
                    ChapterCheck.library_item_id.not_in(
                        select(LibraryItem.id).where(store.present())
                    )
                )
            )
            await session.commit()
        summary: dict[str, Any] = {"checked": checked, "unknown": unknown}
        summary.update(await self._finish())
        return summary

    @staticmethod
    def _items() -> Any:
        return select(LibraryItem).options(
            selectinload(LibraryItem.book)
            .selectinload(Book.author_links)
            .selectinload(BookAuthor.author),
            selectinload(LibraryItem.edition),
        )

    async def _record(
        self, session: AsyncSession, item: LibraryItem, detail: LibraryItemDetail
    ) -> ChapterCheck | None:
        """Judge the chapters of one book and store the result. ``None``: it has no audio."""
        row = await session.get(ChapterCheck, item.id)
        if not detail.audio_files:
            if row is not None:
                await session.delete(row)
            return None
        verdict = inspect_chapters(
            detail.chapters,
            file_durations=[audio.duration for audio in detail.audio_files],
            duration=detail.item.duration_seconds,
            context=store.context_of(item),
        )
        row = store.record(session, row, item.id, verdict)
        row.checked_at = self._now()
        return row

    async def _finish(self) -> dict[str, Any]:
        """Look up what Audible offers, then repair what needs no person if the setting says so."""
        looked_up, more = await self._look_up_batch()
        summary: dict[str, Any] = {"looked_up": looked_up}
        if more:
            await self._queue.enqueue(CHAPTERS_LOOKUP, {}, dedupe_key=CHAPTERS_LOOKUP)
            summary["lookup_queued"] = True
        if self._store.current.library.chapters_auto_repair:
            summary.update(await self._repair_all(store.PROBLEMS, requested_by=SYSTEM))
        return summary

    # --- chapters.lookup ---------------------------------------------------------------------

    async def look_up_pending(self, context: JobContext) -> JobResult:
        return await self._finish()

    async def _look_up_batch(self) -> tuple[int, bool]:
        """One batch of lookups. Returns how many were done and whether more wait."""
        now = self._now()
        async with self._sessions() as session:
            pending = list(
                await session.scalars(
                    select(ChapterCheck.library_item_id)
                    .join(LibraryItem, LibraryItem.id == ChapterCheck.library_item_id)
                    .where(
                        store.present(),
                        ChapterCheck.status != ChapterStatus.OK.value,
                        ChapterCheck.ignored.is_(False),
                        or_(
                            ChapterCheck.fit.is_(None),
                            ChapterCheck.fit == Fit.UNAVAILABLE.value,
                            ChapterCheck.looked_up_at < now - PROPOSAL_FRESH,
                        ),
                    )
                    # Never asked first, then the longest ago: one book Audible keeps failing
                    # on does not hold up the others.
                    .order_by(
                        ChapterCheck.looked_up_at.is_not(None),
                        ChapterCheck.looked_up_at,
                        ChapterCheck.library_item_id,
                    )
                    .limit(LOOKUPS_PER_RUN + 1)
                )
            )
        done = 0
        for item_id in pending[:LOOKUPS_PER_RUN]:
            async with self._sessions() as session:
                found = await store.load(session, item_id)
                if found is None:
                    continue
                row, item = found
                reachable = await self._propose(row, item)
                await session.commit()
            if not reachable:
                # Audible does not answer: the rest waits for the next check.
                return done, False
            done += 1
        return done, len(pending) > LOOKUPS_PER_RUN

    async def _chapter_set(self, asin: str, item: LibraryItem) -> ChapterSet | None:
        provider = self._metadata()
        if isinstance(provider, ChapterTimings):
            return await provider.get_chapter_set(asin, language=item.language)
        chapters = await provider.get_chapters(asin, language=item.language)
        return ChapterSet(provider_id=asin, chapters=chapters) if chapters else None

    async def _propose(self, row: ChapterCheck, item: LibraryItem) -> bool:
        """Store what Audible offers for the book. ``False``: Audible could not be asked."""
        now = self._now()
        candidates = [asin for asin in store.candidate_asins(row, item) if _ASIN.fullmatch(asin)]
        if not candidates:
            store.set_proposal(row, Proposal(fit=Fit.NO_ASIN), now)
            return True
        if not row.duration:
            # Without a length nothing can be laid over the audio.
            store.set_proposal(row, Proposal(asin=candidates[0], fit=Fit.MISMATCH), now)
            return True
        best = Proposal(asin=candidates[0], fit=Fit.NO_CHAPTERS)
        for index, asin in enumerate(candidates):
            try:
                found = await self._chapter_set(asin, item)
            except IntegrationError as exc:
                logger.info("No chapters for %s: %s", asin, exc)
                store.set_proposal(row, Proposal(asin=asin, fit=Fit.UNAVAILABLE), now)
                return False
            proposal = (
                fit_chapters(
                    found, row.duration, language=item.language, context=store.context_of(item)
                )
                if found is not None
                else Proposal(asin=asin, fit=Fit.NO_CHAPTERS)
            )
            if index == 0 or _rank(proposal) < _rank(best):
                best = proposal
            if proposal.fit is Fit.EXACT:
                break
        store.set_proposal(row, best, now)
        return True

    # --- actions of a person (API) -----------------------------------------------------------

    async def _loaded(
        self, session: AsyncSession, item_id: int
    ) -> tuple[ChapterCheck, LibraryItem]:
        found = await store.load(session, item_id)
        if found is None:
            raise ChapterError(f"Buch {item_id} wurde nicht geprüft")
        return found

    async def current_chapters(self, item: LibraryItem) -> list[LibraryChapter]:
        """The chapters Audiobookshelf plays right now."""
        async with aclosing(self._tools()) as client:
            detail = await client.get_item_detail(item.abs_item_id or "")
        if detail is None:
            raise ChapterError("Audiobookshelf kennt das Buch nicht mehr")
        return detail.chapters

    async def look_up(
        self,
        session: AsyncSession,
        item_id: int,
        *,
        asin: str | None = None,
        keep_asin: bool = True,
    ) -> ChapterCheck:
        """Read the book again and ask Audible now.

        ``asin``: an edition a person names for this book; it is asked first from now on.
        ``keep_asin=False`` forgets an edition named before.
        """
        row, item = await self._loaded(session, item_id)
        if asin is not None:
            cleaned = asin.strip().upper()
            if not _ASIN.fullmatch(cleaned):
                raise ChapterError("Eine ASIN hat zehn Zeichen aus Buchstaben und Ziffern")
            row.asin_by_hand = cleaned
        elif not keep_asin:
            row.asin_by_hand = None
        async with aclosing(self._tools()) as client:
            detail = await client.get_item_detail(item.abs_item_id or "")
        if detail is None:
            raise ChapterError("Audiobookshelf kennt das Buch nicht mehr")
        checked = await self._record(session, item, detail)
        if checked is None:
            raise ChapterError("Das Buch hat keine Audiodateien")
        if not await self._propose(checked, item):
            await session.commit()
            raise ChapterError("Audible antwortet gerade nicht. Bitte später noch einmal versuchen")
        await session.commit()
        return checked

    async def repair(
        self, session: AsyncSession, item_id: int, *, requested_by: str, allow_close: bool = False
    ) -> ChapterCheck:
        """Give the book the chapters Audible offers. Only Audiobookshelf changes, no file."""
        row, item = await self._loaded(session, item_id)
        proposal = store.proposal_of(row)
        if proposal is None or not proposal.usable:
            raise ChapterError("Für dieses Buch gibt es keine passenden Kapitel von Audible")
        if proposal.fit is not Fit.EXACT and not allow_close:
            raise ChapterError(
                "Die Laufzeit passt nur ungefähr. Die Kapitel können daneben liegen und werden "
                "nur übernommen, wenn du das bestätigst"
            )
        abs_id = item.abs_item_id or ""
        if await conversions.active_for_item(session, abs_id) is not None:
            raise ChapterError("Für das Buch läuft gerade eine M4B-Umwandlung")
        chapters = [
            LibraryChapter(start=chapter.start, end=chapter.end, title=chapter.title)
            for chapter in proposal.chapters
        ]
        async with aclosing(self._tools()) as client:
            before = await client.get_item_detail(abs_id)
            if before is None:
                raise ChapterError("Audiobookshelf kennt das Buch nicht mehr")
            length = audio_duration(
                [audio.duration for audio in before.audio_files], before.item.duration_seconds
            )
            if length is None or abs(length - (row.duration or 0.0)) > store.DURATION_TOLERANCE:
                # Other files than the proposal was made for: judge them anew, change nothing.
                await self._record(session, item, before)
                await session.commit()
                raise ChapterError(
                    "Die Audiodateien haben sich seit der Prüfung geändert. Das Buch wurde neu "
                    "geprüft, bitte den Vorschlag noch einmal ansehen"
                )
            await client.set_chapters(abs_id, chapters)
            after = await client.get_item_detail(abs_id)
        row.previous = [chapter.model_dump(mode="json") for chapter in before.chapters]
        row.repaired_at = self._now()
        row.repaired_by = requested_by
        if after is not None:
            await self._record(session, item, after)
        record(
            session,
            "chapters.repaired",
            f"Kapitel repariert: „{store.title_of(item)}“ hat jetzt {len(chapters)} Kapitel "
            "von Audible",
            actor=_actor(requested_by),
            book_id=item.book_id,
            data={
                "library_item_id": item.id,
                "asin": proposal.asin,
                "fit": proposal.fit.value,
                "chapters": len(chapters),
                "before": len(before.chapters),
            },
        )
        await session.commit()
        return row

    async def undo(self, session: AsyncSession, item_id: int, *, requested_by: str) -> ChapterCheck:
        """Give the book the chapters back it had before the repair."""
        row, item = await self._loaded(session, item_id)
        if row.previous is None or row.repaired_at is None:
            raise ChapterError("Für dieses Buch gibt es nichts zurückzunehmen")
        abs_id = item.abs_item_id or ""
        previous = [LibraryChapter.model_validate(chapter) for chapter in row.previous]
        async with aclosing(self._tools()) as client:
            await client.set_chapters(abs_id, previous)
            after = await client.get_item_detail(abs_id)
        row.previous = None
        row.repaired_at = None
        row.repaired_by = None
        if after is not None:
            await self._record(session, item, after)
        record(
            session,
            "chapters.restored",
            f"Reparatur zurückgenommen: „{store.title_of(item)}“ hat wieder die Kapitel von vorher",
            actor=_actor(requested_by),
            book_id=item.book_id,
            data={"library_item_id": item.id, "chapters": len(previous)},
        )
        await session.commit()
        return row

    async def ignore(
        self, session: AsyncSession, item_id: int, *, ignored: bool, requested_by: str
    ) -> ChapterCheck:
        row, _item = await self._loaded(session, item_id)
        row.ignored = ignored
        row.ignored_by = requested_by if ignored else None
        row.ignored_at = self._now() if ignored else None
        await session.commit()
        return row

    # --- chapters.repair ---------------------------------------------------------------------

    async def repair_sure(self, context: JobContext) -> JobResult:
        statuses = [str(status) for status in context.payload.get("statuses") or store.PROBLEMS]
        requested_by = str(context.payload.get("requested_by") or SYSTEM)
        return await self._repair_all(statuses, requested_by=requested_by)

    async def _repair_all(self, statuses: Sequence[str], *, requested_by: str) -> dict[str, Any]:
        """Repair every book where Audible's chapters fit exactly. One failure stops nothing."""
        async with self._sessions() as session:
            item_ids = list(
                await session.scalars(
                    select(ChapterCheck.library_item_id)
                    .join(LibraryItem, LibraryItem.id == ChapterCheck.library_item_id)
                    .where(store.present(), *store.sure(statuses))
                    .order_by(ChapterCheck.library_item_id)
                )
            )
        repaired = 0
        failed: list[dict[str, Any]] = []
        for item_id in item_ids:
            async with self._sessions() as session:
                try:
                    await self.repair(session, item_id, requested_by=requested_by)
                    repaired += 1
                except NotConfiguredError:
                    return {"repaired": repaired, "status": "not_configured"}
                except (ChapterError, IntegrationError) as exc:
                    logger.info("Chapters of library item %s not repaired: %s", item_id, exc)
                    failed.append({"library_item_id": item_id, "error": str(exc)})
        return {"repaired": repaired, "failed": failed[:50], "failed_count": len(failed)}


def _actor(requested_by: str) -> str:
    """Who the history names: a person as ``user:<login>``, the automatic repair as ``system``."""
    return SYSTEM if requested_by == SYSTEM else f"user:{requested_by}"


def _rank(proposal: Proposal) -> tuple[int, float]:
    return _FIT_RANK.get(proposal.fit, 9), abs(proposal.difference or 0.0)
