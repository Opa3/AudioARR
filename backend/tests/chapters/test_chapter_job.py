"""The chapter check and its repairs against an in-memory Audiobookshelf and Audible."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.connections import Adapters
from audioarr.core.chapters.check import ChapterStatus
from audioarr.core.chapters.proposal import Fit
from audioarr.core.crypto import SecretCipher
from audioarr.core.settings import SettingsStore
from audioarr.core.types import Language
from audioarr.db.models import (
    ChapterCheck,
    HistoryEvent,
    Job,
    LibraryItem,
    M4bConversion,
    M4bStatus,
)
from audioarr.integrations.base import IntegrationUnavailableError
from audioarr.integrations.metadata.base import ChapterSet
from audioarr.jobs import JobQueue, JobRegistry
from audioarr.jobs import chapters as chapter_jobs
from audioarr.jobs.chapters import (
    CHAPTERS_CHECK,
    CHAPTERS_LOOKUP,
    CHAPTERS_REPAIR,
    ChapterDoctor,
    ChapterError,
)
from audioarr.jobs.registry import JobContext

from ..fakes import FakeMetadata
from .fakes import HOUR, FakeChapterAdapters, FakeChapterTools, audible, chapters

type Sessions = async_sessionmaker[AsyncSession]

GOOD = "B0GOOD0001"
BARE = "B0BARE0001"
OTHER = "B0OTHER001"
NAMES = ["Prolog", "Der Auftrag", "Die Reise", "Heimkehr"]


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 11, 23, 8, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


@dataclass
class Env:
    sessions: Sessions
    store: SettingsStore
    tools: FakeChapterTools
    metadata: FakeMetadata
    doctor: ChapterDoctor
    clock: Clock

    async def book(
        self,
        abs_id: str,
        title: str,
        marks: Any = (),
        *,
        files: tuple[float, ...] = (10 * HOUR,),
        asin: str | None = None,
    ) -> int:
        """A book in the library that Audiobookshelf knows under ``abs_id``."""
        self.tools.add(abs_id, title, marks, files=files, asin=asin)
        async with self.sessions() as session:
            item = LibraryItem(
                path=f"Anna Autorin/{title}",
                abs_item_id=abs_id,
                file_count=len(files),
                language=Language.DE,
                detected={"title": title, "authors": ["Anna Autorin"], "asin": asin},
            )
            session.add(item)
            await session.commit()
            return item.id

    async def row(self, item_id: int) -> ChapterCheck:
        async with self.sessions() as session:
            found = await session.get(ChapterCheck, item_id)
            assert found is not None
            return found

    async def check(self) -> dict[str, Any]:
        result = await self.doctor.check(_context(CHAPTERS_CHECK))
        assert isinstance(result, dict)
        return result


def _context(kind: str, payload: dict[str, Any] | None = None) -> JobContext:
    return JobContext(job_id=1, kind=kind, payload=payload or {}, attempt=1, max_attempts=2)


@pytest.fixture
async def env(session_factory: Sessions, tmp_path: Path) -> Env:
    store = SettingsStore(session_factory, SecretCipher.load_or_create(tmp_path / "secret.key"))
    await store.load()
    await store.update(
        "audiobookshelf",
        {"url": "http://abs.test", "token": "abs-token", "library_id": "lib-books"},
    )
    tools = FakeChapterTools()
    metadata = FakeMetadata()
    registry = JobRegistry()
    queue = JobQueue(session_factory, registry)
    clock = Clock()
    adapters = cast(Adapters, FakeChapterAdapters(tools))
    doctor = ChapterDoctor(
        session_factory=session_factory,
        settings_store=store,
        adapters=lambda: adapters,
        metadata=lambda: metadata,
        queue=queue,
        clock=clock,
    )
    doctor.register(registry)
    return Env(session_factory, store, tools, metadata, doctor, clock)


def _four(asin: str, **options: Any) -> ChapterSet:
    """Audible's chapters for a book of ten hours."""
    return audible(asin, HOUR, 4 * HOUR, 3 * HOUR, 2 * HOUR, names=NAMES, **options)


# --- chapters.check ----------------------------------------------------------------------------


async def test_check_sorts_the_books_and_asks_audible_only_for_findings(env: Env) -> None:
    fine = await env.book(
        "li-fine", "Gut", chapters(0, HOUR, 5 * HOUR, 10 * HOUR, names=NAMES), asin=GOOD
    )
    bare = await env.book("li-bare", "Ohne Kapitel", asin=BARE)
    broken = await env.book(
        "li-broken", "Kaputt", chapters(0, HOUR, 2 * HOUR, names=NAMES), asin=OTHER
    )
    tracks = await env.book(
        "li-tracks",
        "Nur Dateien",
        chapters(0, 5 * HOUR, 10 * HOUR, names=["Track 01", "Track 02"]),
        files=(5 * HOUR, 5 * HOUR),
    )
    env.metadata.chapter_sets[BARE] = _four(BARE)
    env.metadata.chapter_sets[OTHER] = audible(OTHER, HOUR, HOUR, names=NAMES)

    result = await env.check()

    assert result == {"checked": 4, "unknown": 0, "looked_up": 3}
    assert env.tools.batches == [["li-fine", "li-bare", "li-broken", "li-tracks"]]
    assert env.metadata.calls == [f"chapters:{BARE}", f"chapters:{OTHER}"]
    rows = {item_id: await env.row(item_id) for item_id in (fine, bare, broken, tracks)}
    assert [(rows[i].status, rows[i].fit) for i in (fine, bare, broken, tracks)] == [
        (ChapterStatus.OK, None),
        (ChapterStatus.MISSING, Fit.EXACT),
        (ChapterStatus.BROKEN, Fit.MISMATCH),
        (ChapterStatus.TRACKS, Fit.NO_ASIN),
    ]
    assert rows[bare].asin == BARE
    assert rows[bare].duration == 10 * HOUR
    assert rows[bare].checked_at == env.clock.now
    assert rows[bare].proposal is not None
    assert [c["title"] for c in (rows[bare].proposal or {})["chapters"]] == NAMES
    assert rows[broken].findings == [{"code": "ends_early", "seconds": 8 * HOUR}]
    assert env.tools.written == []


async def test_check_leaves_books_without_audio_and_forgets_vanished_ones(env: Env) -> None:
    ebook = await env.book("li-ebook", "Nur E-Book", files=())
    gone = await env.book("li-gone", "Weg", asin=BARE)
    await env.check()
    async with env.sessions() as session:
        item = await session.get(LibraryItem, gone)
        assert item is not None
        item.is_missing = True
        await session.commit()

    result = await env.check()

    assert result["checked"] == 0
    async with env.sessions() as session:
        assert list(await session.scalars(select(ChapterCheck.library_item_id))) == []
    assert ebook != gone


async def test_check_counts_books_audiobookshelf_does_not_return(env: Env) -> None:
    await env.book("li-bare", "Ohne Kapitel")
    del env.tools.details["li-bare"]

    assert await env.check() == {"checked": 0, "unknown": 1, "looked_up": 0}


async def test_check_does_nothing_without_audiobookshelf(env: Env) -> None:
    await env.store.update("audiobookshelf", {"url": ""})

    assert await env.doctor.check(_context(CHAPTERS_CHECK)) == {"status": "not_configured"}


async def test_stored_answer_of_audible_is_kept_until_the_audio_changes(env: Env) -> None:
    bare = await env.book("li-bare", "Ohne Kapitel", asin=BARE)
    env.metadata.chapter_sets[BARE] = _four(BARE)
    await env.check()
    env.metadata.calls.clear()

    await env.check()

    assert env.metadata.calls == []
    assert (await env.row(bare)).fit == Fit.EXACT

    # The files were replaced (for example merged into an M4B of another length).
    env.tools.add("li-bare", "Ohne Kapitel", files=(9 * HOUR,), asin=BARE)
    await env.check()

    row = await env.row(bare)
    assert env.metadata.calls == [f"chapters:{BARE}"]
    assert (row.duration, row.fit) == (9 * HOUR, Fit.MISMATCH)


async def test_lookup_tries_every_known_asin_until_one_fits(env: Env) -> None:
    bare = await env.book("li-bare", "Ohne Kapitel", asin=OTHER)
    env.metadata.chapter_sets[OTHER] = audible(OTHER, HOUR, HOUR)
    env.metadata.chapter_sets[GOOD] = _four(GOOD)
    await env.check()
    assert (await env.row(bare)).fit == Fit.MISMATCH

    async with env.sessions() as session:
        row = await env.doctor.look_up(session, bare, asin=f" {GOOD.lower()} ")

    assert (row.fit, row.asin, row.asin_by_hand) == (Fit.EXACT, GOOD, GOOD)

    async with env.sessions() as session:
        row = await env.doctor.look_up(session, bare, keep_asin=False)

    assert (row.fit, row.asin, row.asin_by_hand) == (Fit.MISMATCH, OTHER, None)
    async with env.sessions() as session:
        with pytest.raises(ChapterError, match="zehn Zeichen"):
            await env.doctor.look_up(session, bare, asin="kein asin")


async def test_audible_down_stops_the_lookups_and_the_next_check_tries_again(env: Env) -> None:
    first = await env.book("li-1", "Eins", asin=BARE)
    second = await env.book("li-2", "Zwei", asin=GOOD)

    async def down(provider_id: str, **_: Any) -> ChapterSet | None:
        raise IntegrationUnavailableError("Audnexus: server error (HTTP 503)", status_code=503)

    working = env.metadata.get_chapter_set
    env.metadata.get_chapter_set = down  # type: ignore[method-assign]

    result = await env.check()

    assert result["looked_up"] == 0
    assert (await env.row(first)).fit == Fit.UNAVAILABLE
    assert (await env.row(second)).fit is None
    async with env.sessions() as session:
        assert list(await session.scalars(select(Job).where(Job.kind == CHAPTERS_LOOKUP))) == []

    env.metadata.get_chapter_set = working  # type: ignore[method-assign]
    env.metadata.chapter_sets[BARE] = _four(BARE)
    env.metadata.chapter_sets[GOOD] = _four(GOOD)
    result = await env.check()

    assert result["looked_up"] == 2
    assert [(await env.row(item_id)).fit for item_id in (first, second)] == [Fit.EXACT, Fit.EXACT]


async def test_many_lookups_continue_in_their_own_job(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(chapter_jobs, "LOOKUPS_PER_RUN", 2)
    ids = [await env.book(f"li-{n}", f"Buch {n}") for n in range(5)]

    result = await env.check()

    assert (result["looked_up"], result.get("lookup_queued")) == (2, True)
    async with env.sessions() as session:
        queued = list(await session.scalars(select(Job).where(Job.kind == CHAPTERS_LOOKUP)))
    assert len(queued) == 1

    assert await env.doctor.look_up_pending(_context(CHAPTERS_LOOKUP)) == {
        "looked_up": 2,
        "lookup_queued": True,
    }
    assert await env.doctor.look_up_pending(_context(CHAPTERS_LOOKUP)) == {"looked_up": 1}
    assert [(await env.row(item_id)).fit for item_id in ids] == [Fit.NO_ASIN] * 5


# --- repair ------------------------------------------------------------------------------------


async def test_repair_writes_audibles_chapters_and_can_be_taken_back(env: Env) -> None:
    old = chapters(0, HOUR, 2 * HOUR, names=["Anfang", "Mitte"])
    broken = await env.book("li-broken", "Kaputt", old, asin=GOOD)
    env.metadata.chapter_sets[GOOD] = _four(GOOD)
    await env.check()

    async with env.sessions() as session:
        row = await env.doctor.repair(session, broken, requested_by="alex")

    (written,) = env.tools.written
    assert written[0] == "li-broken"
    assert [(c.start, c.end, c.title) for c in written[1]] == [
        (0.0, HOUR, "Prolog"),
        (HOUR, 5 * HOUR, "Der Auftrag"),
        (5 * HOUR, 8 * HOUR, "Die Reise"),
        (8 * HOUR, 10 * HOUR, "Heimkehr"),
    ]
    assert (row.status, row.chapter_count, row.repaired_by) == (ChapterStatus.OK, 4, "alex")
    assert row.repaired_at == env.clock.now
    assert row.previous == [chapter.model_dump() for chapter in old]
    async with env.sessions() as session:
        (event,) = list(await session.scalars(select(HistoryEvent)))
    assert event.event_type == "chapters.repaired"
    assert event.actor == "user:alex"
    assert event.data == {
        "library_item_id": broken,
        "asin": GOOD,
        "fit": "exact",
        "chapters": 4,
        "before": 2,
    }

    async with env.sessions() as session:
        row = await env.doctor.undo(session, broken, requested_by="alex")

    assert env.tools.details["li-broken"].chapters == old
    assert (row.status, row.repaired_at, row.previous) == (ChapterStatus.BROKEN, None, None)
    # What Audible offers is still there: the repair can be done again.
    assert row.fit == Fit.EXACT
    async with env.sessions() as session:
        with pytest.raises(ChapterError, match="nichts zurückzunehmen"):
            await env.doctor.undo(session, broken, requested_by="alex")


async def test_roughly_fitting_chapters_need_a_persons_yes(env: Env) -> None:
    bare = await env.book("li-bare", "Ohne Kapitel", asin=GOOD)
    env.metadata.chapter_sets[GOOD] = audible(GOOD, HOUR, 4 * HOUR, 3 * HOUR, 2 * HOUR - 20)
    await env.check()
    assert (await env.row(bare)).fit == Fit.CLOSE

    async with env.sessions() as session:
        with pytest.raises(ChapterError, match="nur ungefähr"):
            await env.doctor.repair(session, bare, requested_by="alex")
    assert env.tools.written == []

    async with env.sessions() as session:
        row = await env.doctor.repair(session, bare, requested_by="alex", allow_close=True)

    assert row.status == ChapterStatus.OK
    assert len(env.tools.written) == 1


async def test_nothing_is_written_without_fitting_chapters(env: Env) -> None:
    no_asin = await env.book("li-1", "Ohne ASIN")
    other = await env.book("li-2", "Andere Aufnahme", asin=OTHER)
    env.metadata.chapter_sets[OTHER] = audible(OTHER, HOUR, HOUR)
    await env.check()

    for item_id in (no_asin, other):
        async with env.sessions() as session:
            with pytest.raises(ChapterError, match="keine passenden Kapitel"):
                await env.doctor.repair(session, item_id, requested_by="alex", allow_close=True)
    async with env.sessions() as session:
        with pytest.raises(ChapterError, match="nicht geprüft"):
            await env.doctor.repair(session, 9999, requested_by="alex")

    assert env.tools.written == []


async def test_repair_refuses_when_the_files_changed_since_the_check(env: Env) -> None:
    bare = await env.book("li-bare", "Ohne Kapitel", asin=GOOD)
    env.metadata.chapter_sets[GOOD] = _four(GOOD)
    await env.check()
    env.tools.add("li-bare", "Ohne Kapitel", files=(9 * HOUR,), asin=GOOD)

    async with env.sessions() as session:
        with pytest.raises(ChapterError, match="seit der Prüfung geändert"):
            await env.doctor.repair(session, bare, requested_by="alex")

    row = await env.row(bare)
    assert env.tools.written == []
    assert (row.duration, row.fit, row.proposal) == (9 * HOUR, None, None)


async def test_repair_waits_for_a_running_m4b_conversion(env: Env) -> None:
    bare = await env.book("li-bare", "Ohne Kapitel", asin=GOOD)
    env.metadata.chapter_sets[GOOD] = _four(GOOD)
    await env.check()
    async with env.sessions() as session:
        session.add(M4bConversion(abs_item_id="li-bare", status=M4bStatus.ENCODING))
        await session.commit()

    async with env.sessions() as session:
        with pytest.raises(ChapterError, match="M4B-Umwandlung"):
            await env.doctor.repair(session, bare, requested_by="alex")

    assert env.tools.written == []


async def test_repair_job_takes_only_exact_fits_of_the_wanted_states(env: Env) -> None:
    exact = await env.book("li-1", "Passt", asin=GOOD)
    close = await env.book("li-2", "Ungefähr", asin=BARE)
    ignored = await env.book("li-3", "So lassen", asin=GOOD)
    tracks = await env.book(
        "li-4",
        "Nur Dateien",
        chapters(0, 5 * HOUR, 10 * HOUR, names=["Track 01", "Track 02"]),
        files=(5 * HOUR, 5 * HOUR),
        asin=GOOD,
    )
    env.metadata.chapter_sets[GOOD] = _four(GOOD)
    env.metadata.chapter_sets[BARE] = audible(BARE, HOUR, 4 * HOUR, 3 * HOUR, 2 * HOUR - 20)
    await env.check()
    async with env.sessions() as session:
        await env.doctor.ignore(session, ignored, ignored=True, requested_by="alex")

    job = await env.doctor.enqueue_repair(["missing", "broken"], requested_by="alex")
    result = await env.doctor.repair_sure(_context(CHAPTERS_REPAIR, dict(job.payload)))

    assert result == {"repaired": 1, "failed": [], "failed_count": 0}
    assert [item_id for item_id, _ in env.tools.written] == ["li-1"]
    assert (await env.row(exact)).repaired_by == "alex"
    assert (await env.row(close)).status == ChapterStatus.MISSING
    assert (await env.row(ignored)).ignored_by == "alex"

    result = await env.doctor.repair_sure(_context(CHAPTERS_REPAIR, {"statuses": ["tracks"]}))

    assert result == {"repaired": 1, "failed": [], "failed_count": 0}
    assert (await env.row(tracks)).repaired_by == "system"


async def test_one_failing_book_does_not_stop_the_repair_job(env: Env) -> None:
    first = await env.book("li-1", "Eins", asin=GOOD)
    second = await env.book("li-2", "Zwei", asin=GOOD)
    env.metadata.chapter_sets[GOOD] = _four(GOOD)
    await env.check()
    del env.tools.details["li-1"]

    result = await env.doctor.repair_sure(_context(CHAPTERS_REPAIR))

    assert isinstance(result, dict)
    assert (result["repaired"], result["failed_count"]) == (1, 1)
    assert result["failed"][0]["library_item_id"] == first
    assert (await env.row(second)).status == ChapterStatus.OK


async def test_setting_repairs_exact_fits_right_after_the_check(env: Env) -> None:
    bare = await env.book("li-bare", "Ohne Kapitel", asin=GOOD)
    tracks = await env.book(
        "li-tracks",
        "Nur Dateien",
        chapters(0, 5 * HOUR, 10 * HOUR, names=["Track 01", "Track 02"]),
        files=(5 * HOUR, 5 * HOUR),
        asin=GOOD,
    )
    env.metadata.chapter_sets[GOOD] = _four(GOOD)
    await env.store.update("library", {"chapters_auto_repair": True})

    result = await env.check()

    assert result["repaired"] == 1
    row = await env.row(bare)
    assert (row.status, row.repaired_by) == (ChapterStatus.OK, "system")
    # A book whose chapters are its files has usable marks: only a person replaces them.
    assert (await env.row(tracks)).status == ChapterStatus.TRACKS


async def test_ignored_book_comes_back_once_it_is_fine_and_breaks_again(env: Env) -> None:
    bare = await env.book("li-bare", "Ohne Kapitel")
    await env.check()
    async with env.sessions() as session:
        row = await env.doctor.ignore(session, bare, ignored=True, requested_by="alex")
    assert (row.ignored, row.ignored_by, row.ignored_at) == (True, "alex", env.clock.now)

    env.clock.now += timedelta(hours=12)
    await env.check()
    assert (await env.row(bare)).ignored

    env.tools.add("li-bare", "Ohne Kapitel", chapters(0, HOUR, 10 * HOUR, names=NAMES))
    await env.check()

    row = await env.row(bare)
    assert (row.status, row.ignored, row.ignored_by) == (ChapterStatus.OK, False, None)


async def test_recurring_check_is_registered(env: Env) -> None:
    registry = JobRegistry()
    env.doctor.register(registry)

    assert set(registry.kinds) == {CHAPTERS_CHECK, CHAPTERS_LOOKUP, CHAPTERS_REPAIR}
    (recurring,) = registry.recurring
    assert (recurring.kind, recurring.interval, recurring.run_at_start) == (
        CHAPTERS_CHECK,
        timedelta(hours=12),
        True,
    )
