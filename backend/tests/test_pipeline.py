from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from audioarr.connections import Adapters, search_settings, usenet_active
from audioarr.core.catalog import add_edition
from audioarr.core.crypto import SecretCipher
from audioarr.core.downloads import ACTIVE_STAGES, MISSING_GRACE
from audioarr.core.mam import MamGuard
from audioarr.core.questions import (
    IN_LIBRARY_MESSAGE,
    answer_question,
    ask_question,
    withdraw_question,
)
from audioarr.core.search import SearchBudget
from audioarr.core.seeding import OFFLINE_WARNING_AFTER
from audioarr.core.settings import SettingsStore
from audioarr.core.wishes import approve_wish, cancel_wish, wish_book
from audioarr.db.base import utcnow
from audioarr.db.models import (
    Book,
    Download,
    DownloadStage,
    HistoryEvent,
    ImportJob,
    Job,
    LibraryItem,
    QuestionAnswer,
    QuestionReason,
    Release,
    ReleaseBlock,
    User,
    Wish,
    WishQuestion,
    WishStatus,
)
from audioarr.integrations.base import IntegrationError, IntegrationRateLimitError
from audioarr.integrations.download_clients.base import (
    AddDownload,
    ConnectionStatus,
    DownloadState,
)
from audioarr.integrations.indexers.base import DownloadProtocol, ReleaseCandidate
from audioarr.integrations.trackers.myanonamouse import MamAccount
from audioarr.jobs import JobQueue, JobRegistry
from audioarr.jobs.pipeline import POLL_DOWNLOADS, SEARCH_WISH, WishPipeline
from audioarr.jobs.registry import JobContext, RetryLater

from .fakes import (
    RAD_1,
    RAD_2,
    RAD_3,
    FakeAdapters,
    FakeDownloadClient,
    FakeIndexer,
    FakeMamClient,
    edition,
    mam_hit,
    rad_der_zeit,
)

GOOD = mam_hit("Die Jagd beginnt by Robert Jordan [GER / M4B]", freeleech=True)
WRONG = mam_hit("Der Drache wiedergeboren by Robert Jordan [GER / M4B]")
QUERY = "Die Jagd beginnt Robert Jordan"

type Sessions = async_sessionmaker[AsyncSession]


@pytest.fixture
def cipher(tmp_path: Path) -> SecretCipher:
    return SecretCipher.load_or_create(tmp_path / "secret.key")


@pytest.fixture
async def store(session_factory: Sessions, cipher: SecretCipher) -> SettingsStore:
    settings_store = SettingsStore(session_factory, cipher)
    await settings_store.load()
    await settings_store.update("prowlarr", {"url": "http://prowlarr.test", "api_key": "k"})
    await settings_store.update("qbittorrent", {"url": "http://qbittorrent.test:8080"})
    return settings_store


@pytest.fixture
def adapters() -> FakeAdapters:
    return FakeAdapters(FakeIndexer({QUERY: [GOOD]}))


@pytest.fixture
def budget() -> SearchBudget:
    # No pause between automatic searches: tests search several times in a row.
    return SearchBudget(automatic_gap=0)


class Clock:
    """Time as the pipeline sees it; tests move it forward."""

    def __init__(self) -> None:
        self.now = utcnow()

    def __call__(self) -> datetime:
        return self.now

    def advance(self, span: timedelta) -> None:
        self.now += span


@pytest.fixture
def clock() -> Clock:
    return Clock()


def _pipeline(
    session_factory: Sessions,
    store: SettingsStore,
    adapters: FakeAdapters,
    cipher: SecretCipher,
    budget: SearchBudget,
    clock: Clock,
    mam: MamGuard | None = None,
) -> WishPipeline:
    registry = JobRegistry()
    wish_pipeline = WishPipeline(
        session_factory=session_factory,
        settings_store=store,
        adapters=cast(Adapters, adapters),
        cipher=cipher,
        budget=budget,
        queue=JobQueue(session_factory, registry),
        mam=mam,
        clock=clock,
    )
    wish_pipeline.register(registry)
    return wish_pipeline


@pytest.fixture
def pipeline(
    session_factory: Sessions,
    store: SettingsStore,
    adapters: FakeAdapters,
    cipher: SecretCipher,
    budget: SearchBudget,
    clock: Clock,
) -> WishPipeline:
    return _pipeline(session_factory, store, adapters, cipher, budget, clock)


async def _wish(session_factory: Sessions, *volumes: Any) -> list[int]:
    ids = []
    async with session_factory() as session:
        for volume in volumes or (RAD_2,):
            edition = await add_edition(session, volume)
            book = await session.get(Book, edition.book_id)
            assert book is not None
            ids.append((await wish_book(session, book)).id)
        await session.commit()
    return ids


async def _get(session_factory: Sessions, wish_id: int) -> Wish:
    async with session_factory() as session:
        wish = await session.get(Wish, wish_id)
        assert wish is not None
        return wish


async def _queued(session_factory: Sessions, kind: str) -> list[dict[str, Any]]:
    async with session_factory() as session:
        return [
            dict(job.payload) for job in await session.scalars(select(Job).where(Job.kind == kind))
        ]


async def _search(pipeline: WishPipeline, wish_id: int) -> Any:
    context = JobContext(
        job_id=1, kind=SEARCH_WISH, payload={"wish_id": wish_id}, attempt=1, max_attempts=4
    )
    return await pipeline.search_wish(context)


async def _poll(pipeline: WishPipeline) -> Any:
    context = JobContext(job_id=2, kind=POLL_DOWNLOADS, payload={}, attempt=1, max_attempts=1)
    return await pipeline.poll_downloads(context)


async def _vanish(pipeline: WishPipeline, adapters: FakeAdapters, clock: Clock) -> Any:
    """The download disappears from qBittorrent and stays away past the grace period."""
    adapters.fake_client.downloads.clear()
    first = await _poll(pipeline)
    assert (first["unseen"], first["failed"]) == (1, 0)
    clock.advance(MISSING_GRACE)
    return await _poll(pipeline)


async def _events(session_factory: Sessions, prefix: str) -> list[str]:
    async with session_factory() as session:
        events = await session.scalars(
            select(HistoryEvent)
            .where(HistoryEvent.event_type.startswith(prefix))
            .order_by(HistoryEvent.id)
        )
        return [event.event_type for event in events]


async def test_a_sure_hit_is_downloaded_on_its_own(
    pipeline: WishPipeline, session_factory: Sessions, adapters: FakeAdapters
) -> None:
    [wish_id] = await _wish(session_factory)

    result = await _search(pipeline, wish_id)

    assert result["grabbed"] is not None
    assert len(adapters.fake_client.added) == 1
    assert adapters.fake_indexer.closed and adapters.fake_client.closed
    wish = await _get(session_factory, wish_id)
    assert wish.status is WishStatus.DOWNLOADING


@pytest.mark.parametrize("hits", [[GOOD], []], ids=["sure-hit", "nothing"])
async def test_a_wish_withdrawn_during_the_search_stays_withdrawn(
    pipeline: WishPipeline,
    session_factory: Sessions,
    adapters: FakeAdapters,
    hits: list[ReleaseCandidate],
) -> None:
    """The search reads the status again before it writes: what a person did meanwhile is
    not overwritten (lost update), and nothing is downloaded for a withdrawn wish."""
    [wish_id] = await _wish(session_factory)

    class WithdrawnMeanwhile(FakeIndexer):
        async def search(
            self, query: str, *, indexer_ids: list[str] | None = None, limit: int = 100
        ) -> list[ReleaseCandidate]:
            async with session_factory() as other:
                wish = await other.get(Wish, wish_id)
                assert wish is not None
                await cancel_wish(other, wish, by="anna")
                await other.commit()
            return await super().search(query, indexer_ids=indexer_ids, limit=limit)

    adapters.fake_indexer = WithdrawnMeanwhile({QUERY: hits})

    assert await _search(pipeline, wish_id) == {"skipped": "cancelled"}

    assert adapters.fake_client.added == []
    wish = await _get(session_factory, wish_id)
    assert (wish.status, wish.status_message) == (WishStatus.CANCELLED, "Abgebrochen")


async def test_a_wish_withdrawn_while_the_client_takes_the_release_stays_withdrawn(
    pipeline: WishPipeline, session_factory: Sessions, adapters: FakeAdapters
) -> None:
    """Handing the release over can take a while. A withdrawal meanwhile stays: the download
    is only tracked, so that the next poll removes it again, and nobody hears of it."""
    [wish_id] = await _wish(session_factory)

    class WithdrawnWhileAdding(FakeDownloadClient):
        async def add(self, download: AddDownload) -> str:
            async with session_factory() as other:
                wish = await other.get(Wish, wish_id)
                assert wish is not None
                await cancel_wish(other, wish, by="anna")
                await other.commit()
            return await super().add(download)

    client = WithdrawnWhileAdding()
    adapters.fake_client = client

    assert await _search(pipeline, wish_id) == {"grabbed": None, "reason": "withdrawn"}

    wish = await _get(session_factory, wish_id)
    assert (wish.status, wish.status_message) == (WishStatus.CANCELLED, "Abgebrochen")
    assert await _events(session_factory, "release.") == []
    async with session_factory() as session:
        [download] = await session.scalars(select(Download).where(Download.wish_id == wish_id))
    assert download.client_id in client.downloads

    await _poll(pipeline)

    assert client.removed == [(download.client_id, True)]
    assert (await _get(session_factory, wish_id)).status is WishStatus.CANCELLED


async def test_the_search_of_a_request_taken_back_does_nothing(
    pipeline: WishPipeline, session_factory: Sessions, adapters: FakeAdapters
) -> None:
    [wish_id] = await _wish(session_factory)
    async with session_factory() as session:
        wish = await session.get(Wish, wish_id)
        await session.delete(wish)
        await session.commit()

    assert await _search(pipeline, wish_id) == {"skipped": True}

    assert adapters.fake_indexer.queries == []
    assert adapters.fake_client.added == []


async def test_without_automatic_downloads_the_hit_waits_for_a_pick(
    pipeline: WishPipeline, session_factory: Sessions, adapters: FakeAdapters, store: SettingsStore
) -> None:
    await store.update("search", {"automatic": False})
    [wish_id] = await _wish(session_factory)

    await _search(pipeline, wish_id)

    wish = await _get(session_factory, wish_id)
    assert wish.status is WishStatus.NOT_FOUND
    assert wish.status_message == "Passendes Release gefunden, automatisches Laden ist aus"
    assert adapters.fake_client.added == []


async def test_nothing_suitable_leaves_the_wish_open(
    pipeline: WishPipeline, session_factory: Sessions, adapters: FakeAdapters
) -> None:
    adapters.fake_indexer.hits[QUERY] = [WRONG]
    [wish_id] = await _wish(session_factory)

    result = await _search(pipeline, wish_id)

    assert result == {"releases": 1, "accepted": 0}
    wish = await _get(session_factory, wish_id)
    assert wish.status is WishStatus.NOT_FOUND
    assert wish.last_searched_at is not None


async def test_a_wish_waits_while_prowlarr_is_not_configured(
    pipeline: WishPipeline, session_factory: Sessions, store: SettingsStore
) -> None:
    await store.update("prowlarr", {"url": ""})
    [wish_id] = await _wish(session_factory)

    assert await _search(pipeline, wish_id) == {"skipped": "not configured"}

    wish = await _get(session_factory, wish_id)
    assert wish.status is WishStatus.PENDING
    assert wish.status_message is not None and wish.status_message.startswith("Wartet")


async def test_a_full_search_budget_postpones_the_search(
    pipeline: WishPipeline, session_factory: Sessions, store: SettingsStore, budget: SearchBudget
) -> None:
    await store.update("search", {"max_searches_per_hour": 1})
    budget.take(1)
    [wish_id] = await _wish(session_factory)

    with pytest.raises(RetryLater) as signal:
        await _search(pipeline, wish_id)

    assert signal.value.delay > timedelta(minutes=59)
    wish = await _get(session_factory, wish_id)
    assert wish.status is WishStatus.PENDING


class BrokenIndexer(FakeIndexer):
    async def search(
        self, query: str, *, indexer_ids: list[str] | None = None, limit: int = 100
    ) -> list[ReleaseCandidate]:
        raise IntegrationError("Prowlarr antwortet nicht")


async def test_a_failing_search_is_retried_and_shown(
    pipeline: WishPipeline, session_factory: Sessions, adapters: FakeAdapters
) -> None:
    adapters.fake_indexer = BrokenIndexer()
    [wish_id] = await _wish(session_factory)

    with pytest.raises(IntegrationError):
        await _search(pipeline, wish_id)

    wish = await _get(session_factory, wish_id)
    assert wish.status is WishStatus.NOT_FOUND
    assert wish.status_message == "Suche fehlgeschlagen: Prowlarr antwortet nicht"


class BlockedIndexer(FakeIndexer):
    MESSAGE = (
        "Prowlarr hat MyAnonamouse gesperrt, weil die letzten Suchen dort fehlgeschlagen sind."
    )

    def __init__(self, retry_after: timedelta | None) -> None:
        super().__init__()
        self.retry_after = retry_after

    async def search(
        self, query: str, *, indexer_ids: list[str] | None = None, limit: int = 100
    ) -> list[ReleaseCandidate]:
        self.queries.append(query)
        raise IntegrationRateLimitError(self.MESSAGE, status_code=429, retry_after=self.retry_after)


@pytest.mark.parametrize(
    ("retry_after", "minutes", "shown"),
    [
        (timedelta(minutes=42), 42, "42 Minuten"),
        (None, 15, "15 Minuten"),
        (timedelta(seconds=3), 1, "1 Minute"),
        (timedelta(days=2), 720, "12 Stunden"),
    ],
)
async def test_a_blocked_indexer_makes_the_search_wait(
    pipeline: WishPipeline,
    session_factory: Sessions,
    adapters: FakeAdapters,
    retry_after: timedelta | None,
    minutes: int,
    shown: str,
) -> None:
    adapters.fake_indexer = BlockedIndexer(retry_after)
    [wish_id] = await _wish(session_factory)

    with pytest.raises(RetryLater) as signal:
        await _search(pipeline, wish_id)

    assert signal.value.delay == timedelta(minutes=minutes, seconds=5)
    # The first refusal ends the search: the other search terms are not tried.
    assert len(adapters.fake_indexer.queries) == 1
    wish = await _get(session_factory, wish_id)
    assert wish.status is WishStatus.PENDING
    assert wish.status_message == f"{BlockedIndexer.MESSAGE} Neuer Versuch in {shown}."


async def test_while_blocked_other_searches_wait_without_asking(
    pipeline: WishPipeline, session_factory: Sessions, adapters: FakeAdapters
) -> None:
    adapters.fake_indexer = BlockedIndexer(timedelta(hours=5, minutes=23))
    first, second = await _wish(session_factory, RAD_1, RAD_2)

    with pytest.raises(RetryLater):
        await _search(pipeline, first)
    with pytest.raises(RetryLater) as signal:
        await _search(pipeline, second)

    assert len(adapters.fake_indexer.queries) == 1
    assert timedelta(hours=5, minutes=22) < signal.value.delay <= timedelta(hours=5, minutes=24)
    wish = await _get(session_factory, second)
    assert wish.status is WishStatus.PENDING
    assert wish.status_message == f"{BlockedIndexer.MESSAGE} Neuer Versuch in 5 Stunden."
    context = JobContext(job_id=2, kind="search.missing", payload={}, attempt=1, max_attempts=1)
    assert await pipeline.search_missing(context) == {"queued": 0, "skipped": "indexer blocked"}


async def test_a_download_that_cannot_start_leaves_the_wish_open(
    pipeline: WishPipeline, session_factory: Sessions, store: SettingsStore
) -> None:
    await store.update("qbittorrent", {"url": ""})
    [wish_id] = await _wish(session_factory)

    result = await _search(pipeline, wish_id)

    assert result["grabbed"] is None
    wish = await _get(session_factory, wish_id)
    assert wish.status is WishStatus.NOT_FOUND
    assert wish.status_message is not None
    assert wish.status_message.startswith("Passendes Release gefunden, Download nicht möglich")


async def test_at_the_daily_limit_the_wish_waits_for_the_next_search(
    pipeline: WishPipeline, session_factory: Sessions, store: SettingsStore
) -> None:
    await store.update("downloads", {"max_grabs_per_day": 1})
    async with session_factory() as session:
        session.add(Download(name="earlier", automatic=True, stage=DownloadStage.COMPLETED))
        await session.commit()
    [wish_id] = await _wish(session_factory)

    await _search(pipeline, wish_id)

    wish = await _get(session_factory, wish_id)
    assert wish.status is WishStatus.PENDING
    assert wish.status_message is not None
    assert wish.status_message.startswith("Gefunden, wartet: Tagesgrenze von 1")


async def test_open_wishes_are_searched_again_after_the_interval(
    pipeline: WishPipeline, session_factory: Sessions
) -> None:
    old, recent = await _wish(session_factory, RAD_1, RAD_2)
    async with session_factory() as session:
        for wish_id, hours in ((old, 7), (recent, 1)):
            wish = await session.get(Wish, wish_id)
            assert wish is not None
            wish.status = WishStatus.NOT_FOUND
            wish.last_searched_at = utcnow() - timedelta(hours=hours)
        await session.commit()

    context = JobContext(job_id=3, kind="search.missing", payload={}, attempt=1, max_attempts=1)
    assert await pipeline.search_missing(context) == {"queued": 1}

    assert await _queued(session_factory, SEARCH_WISH) == [{"wish_id": old}]


async def test_upgrade_wishes_are_searched_once_a_week(
    pipeline: WishPipeline, session_factory: Sessions
) -> None:
    week, day = await _wish(session_factory, RAD_1, RAD_2)
    async with session_factory() as session:
        for wish_id, days in ((week, 8), (day, 1)):
            wish = await session.get(Wish, wish_id)
            assert wish is not None and wish.book_id is not None
            item = LibraryItem(path=f"alt/{wish_id}", book_id=wish.book_id)
            session.add(item)
            await session.flush()
            wish.replaces_item_id = item.id
            wish.status = WishStatus.NOT_FOUND
            wish.last_searched_at = utcnow() - timedelta(days=days)
        await session.commit()

    context = JobContext(job_id=3, kind="search.missing", payload={}, attempt=1, max_attempts=1)
    assert await pipeline.search_missing(context) == {"queued": 1}

    assert await _queued(session_factory, SEARCH_WISH) == [{"wish_id": week}]


async def test_a_wish_for_a_book_found_in_the_library_is_not_searched(
    pipeline: WishPipeline, session_factory: Sessions, adapters: FakeAdapters
) -> None:
    [wish_id] = await _wish(session_factory)
    async with session_factory() as session:
        wish = await session.get(Wish, wish_id)
        assert wish is not None
        session.add(LibraryItem(path="Robert Jordan/Die Jagd beginnt", book_id=wish.book_id))
        await session.commit()

    result = await _search(pipeline, wish_id)

    assert result["skipped"] == "done"
    assert adapters.fake_indexer.queries == []
    wish = await _get(session_factory, wish_id)
    assert wish.status is WishStatus.FULFILLED
    assert wish.status_message == "Schon in der Bibliothek: Robert Jordan/Die Jagd beginnt"
    assert wish.fulfilled_at is not None


async def test_announced_books_wait_for_their_release_day(
    pipeline: WishPipeline, session_factory: Sessions
) -> None:
    announced, released = await _wish(session_factory, RAD_1, RAD_2)
    async with session_factory() as session:
        for wish_id, days in ((announced, 30), (released, 0)):
            wish = await session.get(Wish, wish_id)
            assert wish is not None and wish.book_id is not None
            book = await session.get(Book, wish.book_id)
            assert book is not None
            book.release_date = utcnow().date() + timedelta(days=days)
        await session.commit()

    context = JobContext(job_id=3, kind="search.missing", payload={}, attempt=1, max_attempts=1)
    assert await pipeline.search_missing(context) == {"queued": 1}

    assert await _queued(session_factory, SEARCH_WISH) == [{"wish_id": released}]


async def _release_in(session_factory: Sessions, wish_id: int, days: int) -> None:
    async with session_factory() as session:
        wish = await session.get(Wish, wish_id)
        assert wish is not None and wish.book_id is not None
        book = await session.get(Book, wish.book_id)
        assert book is not None
        book.release_date = utcnow().date() + timedelta(days=days)
        await session.commit()


async def test_a_wish_for_an_announced_book_is_not_searched(
    pipeline: WishPipeline, session_factory: Sessions, adapters: FakeAdapters
) -> None:
    [wish_id] = await _wish(session_factory)
    await _release_in(session_factory, wish_id, 12)

    result = await _search(pipeline, wish_id)

    assert result == {"skipped": "announced", "days": 12}
    assert adapters.fake_indexer.queries == []
    wish = await _get(session_factory, wish_id)
    assert wish.status is WishStatus.PENDING
    assert wish.status_message == "Noch nicht erschienen. Die Suche startet am Erscheinungstag."
    assert wish.last_searched_at is None


async def test_on_the_release_day_the_search_starts_by_itself(
    pipeline: WishPipeline, session_factory: Sessions, adapters: FakeAdapters
) -> None:
    [wish_id] = await _wish(session_factory)
    await _release_in(session_factory, wish_id, 12)
    await _search(pipeline, wish_id)
    context = JobContext(job_id=3, kind="search.missing", payload={}, attempt=1, max_attempts=1)
    assert await pipeline.search_missing(context) == {"queued": 0}

    await _release_in(session_factory, wish_id, 0)

    assert await pipeline.search_missing(context) == {"queued": 1}
    assert await _queued(session_factory, SEARCH_WISH) == [{"wish_id": wish_id}]
    result = await _search(pipeline, wish_id)
    assert result["grabbed"] is not None
    assert (await _get(session_factory, wish_id)).status is WishStatus.DOWNLOADING


async def test_a_request_for_an_announced_book_is_not_searched_beforehand(
    pipeline: WishPipeline, session_factory: Sessions, adapters: FakeAdapters, store: SettingsStore
) -> None:
    await _auto_approval(store)
    wish_id = await _request(session_factory)
    await _release_in(session_factory, wish_id, 3)

    result = await _search(pipeline, wish_id)

    assert result == {"skipped": "announced", "days": 3}
    assert adapters.fake_indexer.queries == []
    wish = await _get(session_factory, wish_id)
    assert wish.status is WishStatus.AWAITING_APPROVAL


async def test_a_vanished_download_leads_to_a_new_search(
    pipeline: WishPipeline, session_factory: Sessions, adapters: FakeAdapters, clock: Clock
) -> None:
    [wish_id] = await _wish(session_factory)
    await _search(pipeline, wish_id)

    result = await _vanish(pipeline, adapters, clock)

    assert result["failed"] == 1
    wish = await _get(session_factory, wish_id)
    assert wish.status is WishStatus.NOT_FOUND
    assert await _queued(session_factory, SEARCH_WISH) == [{"wish_id": wish_id}]


async def test_polling_without_downloads_does_not_ask_qbittorrent(
    pipeline: WishPipeline, session_factory: Sessions
) -> None:
    assert await _poll(pipeline) == {"tracked": 0}
    async with session_factory() as session:
        assert (await session.scalars(select(Download))).all() == []


async def test_a_vanished_release_is_blocked_for_a_new_wish_too(
    pipeline: WishPipeline, session_factory: Sessions, adapters: FakeAdapters, clock: Clock
) -> None:
    [wish_id] = await _wish(session_factory)
    await _search(pipeline, wish_id)
    [client_id] = adapters.fake_client.downloads
    await _vanish(pipeline, adapters, clock)
    async with session_factory() as session:
        block = await session.scalar(select(ReleaseBlock))
        assert block is not None
        assert block.info_hash == client_id
        assert block.reason == "Der Download verschwand aus qBittorrent, bevor er fertig war"
        wish = await session.get(Wish, wish_id)
        assert wish is not None
        await cancel_wish(session, wish)
        book = await session.get(Book, wish.book_id)
        assert book is not None
        new_id = (await wish_book(session, book)).id
        await session.commit()

    result = await _search(pipeline, new_id)

    assert result == {"releases": 1, "accepted": 0}
    assert len(adapters.fake_client.added) == 1
    async with session_factory() as session:
        release = await session.scalar(select(Release).where(Release.wish_id == new_id))
        assert release is not None
        assert "Gesperrt nach einem Fehlversuch" in release.rejections


async def test_after_three_failed_downloads_a_person_picks(
    pipeline: WishPipeline, session_factory: Sessions, adapters: FakeAdapters, clock: Clock
) -> None:
    hits = [
        mam_hit(f"Die Jagd beginnt by Robert Jordan [GER / M4B] v{number}", seeders=10 - number)
        for number in range(4)
    ]
    adapters.fake_indexer.hits[QUERY] = hits
    [wish_id] = await _wish(session_factory)
    for _ in range(3):
        result = await _search(pipeline, wish_id)
        assert result["grabbed"] is not None
        await _vanish(pipeline, adapters, clock)

    result = await _search(pipeline, wish_id)

    assert result == {"status": "needs_attention", "failed_attempts": 3}
    assert len(adapters.fake_client.added) == 3
    wish = await _get(session_factory, wish_id)
    assert wish.status is WishStatus.NEEDS_ATTENTION
    assert wish.status_message is not None
    assert wish.status_message.startswith("3 Releases sind fehlgeschlagen")


async def test_while_qbittorrent_is_down_downloads_wait(
    pipeline: WishPipeline, session_factory: Sessions, adapters: FakeAdapters, clock: Clock
) -> None:
    [wish_id] = await _wish(session_factory)
    await _search(pipeline, wish_id)
    adapters.fake_client.unreachable = True

    first = await _poll(pipeline)

    assert first["unreachable"] == "qBittorrent: connection refused"
    assert not pipeline.client_health.reachable
    assert (await _get(session_factory, wish_id)).status_message == f"Lädt: {GOOD.title}"
    clock.advance(timedelta(minutes=6))
    await _poll(pipeline)
    wish = await _get(session_factory, wish_id)
    assert wish.status is WishStatus.DOWNLOADING
    assert wish.status_message is not None
    assert wish.status_message.startswith("Wartet: qBittorrent ist seit 6 Minuten nicht erreichbar")
    async with session_factory() as session:
        [download] = (await session.scalars(select(Download))).all()
        assert download.stage in ACTIVE_STAGES and download.missing_since is None

    adapters.fake_client.unreachable = False
    back = await _poll(pipeline)

    assert (back["updated"], back["failed"], back["connection"]) == (1, 0, "connected")
    assert pipeline.client_health.reachable
    wish = await _get(session_factory, wish_id)
    assert wish.status_message is not None
    assert wish.status_message.startswith("Wartet in der Warteschlange")
    assert await _events(session_factory, "download_client.") == [
        "download_client.unreachable",
        "download_client.reachable",
    ]


async def test_without_network_qbittorrent_is_not_stalled(
    pipeline: WishPipeline,
    session_factory: Sessions,
    adapters: FakeAdapters,
    clock: Clock,
    store: SettingsStore,
) -> None:
    [wish_id] = await _wish(session_factory)
    await _search(pipeline, wish_id)
    adapters.fake_client.connection = ConnectionStatus.DISCONNECTED
    clock.advance(timedelta(hours=store.current.downloads.stalled_hours + 1))
    result = await _poll(pipeline)

    assert result["connection"] == "disconnected"
    wish = await _get(session_factory, wish_id)
    assert wish.status is WishStatus.DOWNLOADING
    assert wish.status_message is not None
    assert wish.status_message.startswith("Wartet: qBittorrent hat keine Verbindung")
    adapters.fake_client.connection = ConnectionStatus.CONNECTED
    await _poll(pipeline)
    wish = await _get(session_factory, wish_id)
    assert wish.status_message is not None
    assert wish.status_message.startswith("Wartet in der Warteschlange (0 %)")
    assert await _events(session_factory, "download_client.") == [
        "download_client.disconnected",
        "download_client.connected",
    ]


async def test_a_download_stuck_for_long_is_let_go_of_and_searched_again(
    pipeline: WishPipeline,
    session_factory: Sessions,
    adapters: FakeAdapters,
    clock: Clock,
    store: SettingsStore,
) -> None:
    """Off by default; with the switch on the poll blocks it and queues a new search. The
    torrent has data and a seed duty (72 hours by default), so it stays in qBittorrent."""
    [wish_id] = await _wish(session_factory)
    await _search(pipeline, wish_id)
    client = adapters.fake_client
    [client_id] = client.downloads
    client.update(client_id, state=DownloadState.DOWNLOADING, progress=0.4)
    await _poll(pipeline)
    async with session_factory() as session:
        await session.execute(
            update(Download).values(progress_changed_at=clock.now - timedelta(days=30))
        )
        await session.commit()

    assert store.current.downloads.heal_stalled is False
    quiet = await _poll(pipeline)
    assert quiet["healed"] == 0
    assert client.removed == []

    await store.update("downloads", {"heal_stalled": True, "heal_after_hours": 48})
    assert await _queued(session_factory, SEARCH_WISH) == []
    result = await _poll(pipeline)

    assert result["healed"] == 1
    assert client.removed == []
    wish = await _get(session_factory, wish_id)
    assert wish.status is WishStatus.NOT_FOUND
    assert await _events(session_factory, "download.healed") == ["download.healed"]
    assert await _queued(session_factory, SEARCH_WISH) == [{"wish_id": wish_id}]


async def test_days_without_the_client_are_no_standstill(
    pipeline: WishPipeline,
    session_factory: Sessions,
    adapters: FakeAdapters,
    clock: Clock,
    store: SettingsStore,
) -> None:
    """qBittorrent (or the VPN in front of it) is down for three days and comes back: the
    download did not hang, nobody saw it, and no release is blocked for that."""
    [wish_id] = await _wish(session_factory)
    await _search(pipeline, wish_id)
    client = adapters.fake_client
    [client_id] = client.downloads
    client.update(client_id, state=DownloadState.DOWNLOADING, progress=0.4)
    await store.update("downloads", {"heal_stalled": True, "heal_after_hours": 48})
    await _poll(pipeline)

    client.unreachable = True
    for _ in range(3):
        clock.advance(timedelta(days=1))
        await _poll(pipeline)
    client.unreachable = False
    result = await _poll(pipeline)

    assert result["healed"] == 0
    assert client.removed == []
    assert (await _get(session_factory, wish_id)).status is WishStatus.DOWNLOADING
    assert await _events(session_factory, "download.healed") == []
    assert await _queued(session_factory, SEARCH_WISH) == []


PACK = mam_hit("Das Rad der Zeit 1-3 by Robert Jordan [GER / M4B]", size_bytes=1_500_000_000)
SERIES_QUERY = "Das Rad der Zeit Robert Jordan"


def _files(root: Path, *names: str) -> None:
    for name in names:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(b"x")


async def _pack_downloaded(
    pipeline: WishPipeline, session_factory: Sessions, adapters: FakeAdapters, root: Path
) -> list[int]:
    adapters.fake_indexer.hits = {SERIES_QUERY: [PACK]}
    first, second, third = await _wish(session_factory, RAD_1, RAD_2, RAD_3)
    assert (await _search(pipeline, second))["grabbed"] is not None
    client = adapters.fake_client
    [client_id] = client.downloads
    client.update(client_id, state=DownloadState.SEEDING, progress=1.0, content_path=str(root))
    await _poll(pipeline)
    return [first, second, third]


async def _imports(session_factory: Sessions) -> dict[int | None, str]:
    async with session_factory() as session:
        jobs = await session.scalars(select(ImportJob).order_by(ImportJob.id))
        return {job.wish_id: job.source_path for job in jobs}


async def test_a_pack_is_downloaded_and_imported_for_all_its_volumes(
    pipeline: WishPipeline, session_factory: Sessions, adapters: FakeAdapters, tmp_path: Path
) -> None:
    adapters.fake_indexer.hits = {SERIES_QUERY: [PACK]}
    first, second, third = await _wish(session_factory, RAD_1, RAD_2, RAD_3)

    result = await _search(pipeline, second)

    # No single release of volume 2: the series is searched for packs.
    assert adapters.fake_indexer.queries == [QUERY, "Die Jagd beginnt", SERIES_QUERY]
    assert result["grabbed"] is not None
    assert (await _get(session_factory, second)).status is WishStatus.DOWNLOADING
    waiting = await _get(session_factory, first)
    assert waiting.status_message == f"Kommt mit dem Sammel-Release: {PACK.title}"
    # The other volumes are not searched while the pack downloads.
    skipped = await _search(pipeline, third)
    assert skipped["skipped"] == "pack"
    assert adapters.fake_indexer.queries.count(SERIES_QUERY) == 1

    root = tmp_path / "Das Rad der Zeit 1-3"
    _files(
        root,
        "01 - Drohende Schatten/01.mp3",
        "02 - Die Jagd beginnt/01.mp3",
        "03 - Die Hoffnung des Drachen.m4b",
    )
    client = adapters.fake_client
    [client_id] = client.downloads
    client.update(client_id, state=DownloadState.SEEDING, progress=1.0, content_path=str(root))
    await _poll(pipeline)

    assert await _imports(session_factory) == {
        first: str(root / "01 - Drohende Schatten"),
        second: str(root / "02 - Die Jagd beginnt"),
        third: str(root / "03 - Die Hoffnung des Drachen.m4b"),
    }
    for wish_id in (first, second, third):
        assert (await _get(session_factory, wish_id)).status is WishStatus.IMPORTING


async def test_a_pack_without_the_wished_volume_needs_a_person(
    pipeline: WishPipeline, session_factory: Sessions, adapters: FakeAdapters, tmp_path: Path
) -> None:
    root = tmp_path / "Das Rad der Zeit 1-3"
    _files(root, "Drohende Schatten/01.mp3", "Bonus/01.mp3", "Die Hoffnung des Drachen/01.mp3")

    first, second, third = await _pack_downloaded(pipeline, session_factory, adapters, root)

    assert set(await _imports(session_factory)) == {first, third}
    own = await _get(session_factory, second)
    assert own.status is WishStatus.NEEDS_ATTENTION
    assert own.status_message is not None
    assert own.status_message.startswith("Der Band ist im Sammel-Release")


async def test_the_volumes_of_a_series_share_one_pack_search(
    pipeline: WishPipeline, session_factory: Sessions, adapters: FakeAdapters, store: SettingsStore
) -> None:
    await store.update("search", {"automatic": False})
    adapters.fake_indexer.hits = {SERIES_QUERY: [PACK]}
    first, _, third = await _wish(session_factory, RAD_1, RAD_2, RAD_3)

    await _search(pipeline, first)
    await _search(pipeline, third)

    assert adapters.fake_indexer.queries.count(SERIES_QUERY) == 1
    async with session_factory() as session:
        packs = await session.scalars(select(Release).where(Release.title == PACK.title))
        assert {release.wish_id for release in packs} == {first, third}


# --- Usenet (AP-048) -----------------------------------------------------------------------

NZB = ReleaseCandidate(
    indexer_id="4",
    indexer_name="Usenet audiobooks",
    guid="https://usenet.example/details/1",
    title="Robert Jordan - Die Jagd beginnt [GER / M4B] Ungekürzt",
    size_bytes=500_000_000,
    download_url="http://prowlarr.test/4/download?apikey=secret-key&file=jagd",
    protocol=DownloadProtocol.USENET,
)


async def _with_usenet(store: SettingsStore) -> None:
    await store.update("prowlarr", {"usenet": True})
    await store.update("sabnzbd", {"url": "http://sabnzbd.test:8080", "api_key": "sab-key"})


async def test_usenet_is_only_searched_once_sabnzbd_is_set_up(store: SettingsStore) -> None:
    await store.update("prowlarr", {"usenet": True})
    assert not usenet_active(store.current)
    assert search_settings(store.current).usenet is False

    await store.update("sabnzbd", {"url": "http://sabnzbd.test:8080", "api_key": "sab-key"})

    assert usenet_active(store.current)
    assert search_settings(store.current) == store.current.prowlarr


async def test_a_usenet_hit_is_downloaded_with_sabnzbd(
    pipeline: WishPipeline, session_factory: Sessions, adapters: FakeAdapters, store: SettingsStore
) -> None:
    await _with_usenet(store)
    adapters.fake_indexer.hits[QUERY] = [NZB]
    [wish_id] = await _wish(session_factory)

    result = await _search(pipeline, wish_id)

    assert result["grabbed"] is not None
    assert adapters.fake_client.added == []
    [added] = adapters.fake_usenet.added
    assert (added.category, added.name) == ("audioarr", NZB.title)
    assert adapters.fake_usenet.categories == {"audioarr": None}
    async with session_factory() as session:
        [download] = (await session.scalars(select(Download))).all()
        assert download.client == "sabnzbd"


async def test_a_failed_usenet_download_leads_to_a_new_search(
    pipeline: WishPipeline, session_factory: Sessions, adapters: FakeAdapters, store: SettingsStore
) -> None:
    await _with_usenet(store)
    adapters.fake_indexer.hits[QUERY] = [NZB]
    [wish_id] = await _wish(session_factory)
    await _search(pipeline, wish_id)
    [client_id] = adapters.fake_usenet.downloads
    adapters.fake_usenet.update(client_id, state=DownloadState.ERROR, error="Out of retention")

    result = await _poll(pipeline)

    assert result["qbittorrent"] == {"tracked": 0}
    assert (result["sabnzbd"]["failed"], result["sabnzbd"]["updated"]) == (1, 1)
    assert adapters.fake_usenet.removed == [(client_id, True)]
    wish = await _get(session_factory, wish_id)
    assert wish.status is WishStatus.NOT_FOUND
    assert await _queued(session_factory, SEARCH_WISH) == [{"wish_id": wish_id}]
    async with session_factory() as session:
        assert len((await session.scalars(select(ReleaseBlock))).all()) == 1


async def test_while_sabnzbd_is_down_qbittorrent_is_still_polled(
    pipeline: WishPipeline, session_factory: Sessions, adapters: FakeAdapters, store: SettingsStore
) -> None:
    await _with_usenet(store)
    adapters.fake_indexer.hits[QUERY] = [NZB]
    first, second = await _wish(session_factory, RAD_2, RAD_3)
    await _search(pipeline, first)
    adapters.fake_indexer.hits["Die Hoffnung des Drachen Robert Jordan"] = [
        mam_hit("Die Hoffnung des Drachen by Robert Jordan [GER / M4B]", freeleech=True)
    ]
    await _search(pipeline, second)
    assert len(adapters.fake_client.added) == 1
    adapters.fake_usenet.unreachable = True

    result = await _poll(pipeline)

    assert result["qbittorrent"]["updated"] == 1
    assert result["sabnzbd"]["unreachable"] == "SABnzbd: connection refused"
    assert pipeline.client_health.reachable
    assert not pipeline.client_healths["sabnzbd"].reachable
    async with session_factory() as session:
        [event] = await session.scalars(
            select(HistoryEvent).where(HistoryEvent.event_type == "download_client.unreachable")
        )
        assert (event.message or "").startswith("SABnzbd ist nicht erreichbar")
        assert event.data == {"client": "sabnzbd"}


# --- MyAnonamouse account protection (UP-21) ---------------------------------------------------

MAM_ACCOUNT = MamAccount(
    username="lesemaus",
    class_name="User",
    ratio=3.0,
    wedges=2,
    unsatisfied=10,
    unsatisfied_limit=50,
)


async def _mam_pipeline(
    session_factory: Sessions,
    store: SettingsStore,
    adapters: FakeAdapters,
    cipher: SecretCipher,
    budget: SearchBudget,
    clock: Clock,
    account: MamAccount,
) -> WishPipeline:
    await store.update("myanonamouse", {"session_id": "mam-session-0001"})
    client = FakeMamClient(account)

    async def save(_value: str) -> None:
        return None

    guard = MamGuard(
        session_factory=session_factory,
        settings=lambda: store.current.myanonamouse,
        client=lambda _settings: client,
        save_session=save,
        clock=clock,
    )
    await guard.refresh()
    return _pipeline(session_factory, store, adapters, cipher, budget, clock, guard)


async def test_near_the_unsatisfied_limit_the_wish_waits(
    session_factory: Sessions,
    store: SettingsStore,
    adapters: FakeAdapters,
    cipher: SecretCipher,
    budget: SearchBudget,
    clock: Clock,
) -> None:
    account = MAM_ACCOUNT.model_copy(update={"unsatisfied": 45})
    pipeline = await _mam_pipeline(session_factory, store, adapters, cipher, budget, clock, account)
    [wish_id] = await _wish(session_factory)

    await _search(pipeline, wish_id)

    wish = await _get(session_factory, wish_id)
    assert wish.status is WishStatus.PENDING
    assert wish.status_message is not None
    assert wish.status_message.startswith("Gefunden, wartet: 45 von 50 unbefriedigten Torrents")
    assert adapters.fake_client.added == []


async def test_at_a_low_ratio_the_freeleech_release_goes_first(
    session_factory: Sessions,
    store: SettingsStore,
    adapters: FakeAdapters,
    cipher: SecretCipher,
    budget: SearchBudget,
    clock: Clock,
) -> None:
    await store.update("search", {"prefer_freeleech": False})
    await store.update("myanonamouse", {"wedge_when_ratio_low": False})
    popular = mam_hit(
        "Die Jagd beginnt by Robert Jordan [GER / M4B] (neu)", guid="mam:popular", seeders=90
    )
    adapters.fake_indexer.hits[QUERY] = [popular, GOOD]
    account = MAM_ACCOUNT.model_copy(update={"ratio": 0.9})
    pipeline = await _mam_pipeline(session_factory, store, adapters, cipher, budget, clock, account)
    [wish_id] = await _wish(session_factory)

    result = await _search(pipeline, wish_id)

    assert result["grabbed"] is not None
    async with session_factory() as session:
        release = await session.get(Release, result["grabbed"])
        assert release is not None and release.freeleech


async def test_offline_qbittorrent_warns_once_about_unsatisfied_downloads(
    pipeline: WishPipeline, session_factory: Sessions, adapters: FakeAdapters, clock: Clock
) -> None:
    [wish_id] = await _wish(session_factory)
    await _search(pipeline, wish_id)
    adapters.fake_client.connection = ConnectionStatus.DISCONNECTED
    await _poll(pipeline)
    clock.advance(OFFLINE_WARNING_AFTER)
    await _poll(pipeline)
    clock.advance(timedelta(hours=1))
    await _poll(pipeline)

    assert await _events(session_factory, "seeding.") == ["seeding.offline"]
    async with session_factory() as session:
        message = await session.scalar(
            select(HistoryEvent.message).where(HistoryEvent.event_type == "seeding.offline")
        )
    assert message == (
        "qBittorrent ist seit 6 Stunden ohne Netz (VPN getrennt?). Downloads von MyAnonamouse "
        "ohne ihre 72 Stunden: 1. Ihre Seedzeit steht still, die Frist läuft weiter."
    )


@pytest.mark.parametrize(("ratio", "client"), [(0.9, "sabnzbd"), (3.0, "qbittorrent")])
async def test_at_a_low_ratio_usenet_goes_before_a_torrent_without_freeleech(
    session_factory: Sessions,
    store: SettingsStore,
    adapters: FakeAdapters,
    cipher: SecretCipher,
    budget: SearchBudget,
    clock: Clock,
    ratio: float,
    client: str,
) -> None:
    await _with_usenet(store)
    await store.update("search", {"prefer_freeleech": False})
    await store.update("myanonamouse", {"wedge_when_ratio_low": False})
    popular = mam_hit(
        "Die Jagd beginnt by Robert Jordan [GER / M4B] (neu)", guid="mam:popular", seeders=90
    )
    adapters.fake_indexer.hits[QUERY] = [popular, NZB]
    account = MAM_ACCOUNT.model_copy(update={"ratio": ratio})
    pipeline = await _mam_pipeline(session_factory, store, adapters, cipher, budget, clock, account)
    [wish_id] = await _wish(session_factory)

    result = await _search(pipeline, wish_id)

    assert result["grabbed"] is not None
    async with session_factory() as session:
        [download] = (await session.scalars(select(Download))).all()
        assert download.client == client


# --- requests approved by themselves (portal.auto_approve_sure_match) ----------------------

RAD_4 = rad_der_zeit("4", "Der Schatten erhebt sich wieder", "B0RAD00004")
RAD_4_QUERY = "Der Schatten erhebt sich wieder Robert Jordan"
# Three of the four words of the title: the book for 90 % (0.4 + 0.4 * 0.75 + 0.2 author).
RAD_4_HIT = mam_hit("Der Schatten erhebt sich by Robert Jordan [GER / M4B]", freeleech=True)
MISSING = JobContext(job_id=3, kind="search.missing", payload={}, attempt=1, max_attempts=1)


async def _request(session_factory: Sessions, volume: Any = RAD_2) -> int:
    """A wish of a portal user that waits for approval."""
    async with session_factory() as session:
        edition = await add_edition(session, volume)
        book = await session.get(Book, edition.book_id)
        assert book is not None
        wish = await wish_book(session, book, requested_by="anna", needs_approval=True)
        await session.commit()
        return wish.id


async def _auto_approval(store: SettingsStore, min_match: int = 100) -> None:
    await store.update(
        "portal", {"auto_approve_sure_match": True, "auto_approve_min_match": min_match}
    )


async def _approval(session_factory: Sessions) -> HistoryEvent | None:
    async with session_factory() as session:
        return await session.scalar(
            select(HistoryEvent).where(HistoryEvent.event_type == "wish.approved")
        )


async def test_a_request_with_a_sure_hit_is_approved_and_downloaded(
    pipeline: WishPipeline, session_factory: Sessions, adapters: FakeAdapters, store: SettingsStore
) -> None:
    await _auto_approval(store)
    wish_id = await _request(session_factory)

    result = await _search(pipeline, wish_id)

    assert result["approved"] is True
    assert result["grabbed"] is not None
    assert len(adapters.fake_client.added) == 1
    wish = await _get(session_factory, wish_id)
    assert wish.status is WishStatus.DOWNLOADING
    approval = await _approval(session_factory)
    assert approval is not None
    assert approval.actor == "system"
    assert approval.message == "Automatisch freigegeben: Treffer zu 100 % sicher (ab 100 %)"
    assert approval.data["automatic"] is True
    assert approval.data["requested_by"] == "anna"


async def test_a_request_below_the_threshold_keeps_waiting(
    pipeline: WishPipeline, session_factory: Sessions, adapters: FakeAdapters, store: SettingsStore
) -> None:
    await _auto_approval(store)
    adapters.fake_indexer.hits[RAD_4_QUERY] = [RAD_4_HIT]
    wish_id = await _request(session_factory, RAD_4)

    result = await _search(pipeline, wish_id)

    assert result == {"approved": False, "releases": 1}
    # No extra search for a pack of the series: a pack is never approved by itself.
    assert adapters.fake_indexer.queries == [RAD_4_QUERY]
    assert adapters.fake_client.added == []
    wish = await _get(session_factory, wish_id)
    assert wish.status is WishStatus.AWAITING_APPROVAL
    assert wish.status_message == (
        "Wartet auf Freigabe durch einen Admin. Kein Treffer zu mindestens 100 % sicher "
        "(bester: 90 %)."
    )
    assert wish.last_searched_at is not None
    assert await _approval(session_factory) is None
    # It waits for an admin now and is not searched again before.
    assert await pipeline.search_missing(MISSING) == {"queued": 0}


async def test_the_threshold_can_be_lowered_to_90_percent(
    pipeline: WishPipeline, session_factory: Sessions, adapters: FakeAdapters, store: SettingsStore
) -> None:
    await _auto_approval(store, min_match=90)
    adapters.fake_indexer.hits[RAD_4_QUERY] = [RAD_4_HIT]
    wish_id = await _request(session_factory, RAD_4)

    result = await _search(pipeline, wish_id)

    assert result["approved"] is True
    wish = await _get(session_factory, wish_id)
    assert wish.status is WishStatus.DOWNLOADING
    approval = await _approval(session_factory)
    assert approval is not None
    assert approval.message == "Automatisch freigegeben: Treffer zu 90 % sicher (ab 90 %)"


async def test_without_a_hit_the_request_keeps_waiting(
    pipeline: WishPipeline, session_factory: Sessions, adapters: FakeAdapters, store: SettingsStore
) -> None:
    await _auto_approval(store)
    adapters.fake_indexer.hits[QUERY] = [WRONG]
    wish_id = await _request(session_factory)

    assert (await _search(pipeline, wish_id))["approved"] is False

    wish = await _get(session_factory, wish_id)
    assert wish.status is WishStatus.AWAITING_APPROVAL
    assert wish.status_message == (
        "Wartet auf Freigabe durch einen Admin. Kein passendes Release gefunden."
    )


async def test_a_request_with_an_open_question_is_not_approved_by_itself(
    pipeline: WishPipeline, session_factory: Sessions, adapters: FakeAdapters, store: SettingsStore
) -> None:
    """An admin asked the person meanwhile (core/questions.py): their answer decides."""
    await _auto_approval(store)
    wish_id = await _request(session_factory)
    async with session_factory() as session:
        wish = await session.get(Wish, wish_id)
        assert wish is not None
        question = await ask_question(
            session, wish, QuestionReason.OWN_QUESTION, by="admin", text="Hörspiel okay?"
        )
        await session.commit()

    result = await _search(pipeline, wish_id)

    assert result == {"approved": False, "asked": question.id}
    assert adapters.fake_client.added == []
    assert (await _get(session_factory, wish_id)).status is WishStatus.AWAITING_APPROVAL
    assert await _approval(session_factory) is None


async def test_requests_are_not_searched_while_the_switch_is_off(
    pipeline: WishPipeline, session_factory: Sessions, adapters: FakeAdapters
) -> None:
    wish_id = await _request(session_factory)

    assert await _search(pipeline, wish_id) == {"skipped": True}
    assert await pipeline.search_missing(MISSING) == {"queued": 0}

    assert adapters.fake_indexer.queries == []
    wish = await _get(session_factory, wish_id)
    assert wish.status is WishStatus.AWAITING_APPROVAL


async def test_nothing_is_approved_while_automatic_downloads_are_off(
    pipeline: WishPipeline, session_factory: Sessions, adapters: FakeAdapters, store: SettingsStore
) -> None:
    await _auto_approval(store)
    await store.update("search", {"automatic": False})
    wish_id = await _request(session_factory)

    assert await _search(pipeline, wish_id) == {"skipped": True}

    assert adapters.fake_indexer.queries == []


async def test_waiting_requests_are_searched_once_by_the_recurring_search(
    pipeline: WishPipeline, session_factory: Sessions, store: SettingsStore
) -> None:
    """Also requests from the watchlist, from import lists and from before the switch."""
    wish_id = await _request(session_factory)
    await _auto_approval(store)

    assert await pipeline.search_missing(MISSING) == {"queued": 1}

    assert await _queued(session_factory, SEARCH_WISH) == [{"wish_id": wish_id}]


async def test_a_request_approved_during_the_search_is_downloaded_as_usual(
    pipeline: WishPipeline, session_factory: Sessions, adapters: FakeAdapters, store: SettingsStore
) -> None:
    """The admin's search is folded into the running one (same dedupe key)."""
    await _auto_approval(store, min_match=100)
    adapters.fake_indexer.hits[RAD_4_QUERY] = [RAD_4_HIT]
    wish_id = await _request(session_factory, RAD_4)

    class ApprovedMeanwhile(FakeIndexer):
        async def search(
            self, query: str, *, indexer_ids: list[str] | None = None, limit: int = 100
        ) -> list[ReleaseCandidate]:
            async with session_factory() as other:
                wish = await other.get(Wish, wish_id)
                assert wish is not None
                await approve_wish(other, wish, by="admin")
                await other.commit()
            return await super().search(query, indexer_ids=indexer_ids, limit=limit)

    adapters.fake_indexer = ApprovedMeanwhile(adapters.fake_indexer.hits)

    result = await _search(pipeline, wish_id)

    # 90 % is below the threshold, but the admin approved: the usual rules apply.
    assert result["grabbed"] is not None
    wish = await _get(session_factory, wish_id)
    assert wish.status is WishStatus.DOWNLOADING
    approval = await _approval(session_factory)
    assert approval is not None and approval.actor == "user:admin"


async def test_a_request_rejected_during_the_search_stays_rejected(
    pipeline: WishPipeline, session_factory: Sessions, adapters: FakeAdapters, store: SettingsStore
) -> None:
    await _auto_approval(store)
    wish_id = await _request(session_factory)

    class RejectedMeanwhile(FakeIndexer):
        async def search(
            self, query: str, *, indexer_ids: list[str] | None = None, limit: int = 100
        ) -> list[ReleaseCandidate]:
            async with session_factory() as other:
                wish = await other.get(Wish, wish_id)
                assert wish is not None
                await cancel_wish(other, wish, by="anna")
                await other.commit()
            return await super().search(query, indexer_ids=indexer_ids, limit=limit)

    adapters.fake_indexer = RejectedMeanwhile(adapters.fake_indexer.hits)

    assert await _search(pipeline, wish_id) == {"skipped": "cancelled"}

    assert adapters.fake_client.added == []
    wish = await _get(session_factory, wish_id)
    assert wish.status is WishStatus.CANCELLED


async def test_below_90_percent_a_request_is_approved_only_when_set_so(
    pipeline: WishPipeline, session_factory: Sessions, adapters: FakeAdapters, store: SettingsStore
) -> None:
    """Half of the title words: the book for 80 %, never downloaded by the usual search."""
    await _auto_approval(store, min_match=80)
    adapters.fake_indexer.hits[RAD_4_QUERY] = [
        mam_hit("Schatten erhebt by Robert Jordan [GER / M4B]", freeleech=True)
    ]
    wish_id = await _request(session_factory, RAD_4)

    result = await _search(pipeline, wish_id)

    assert result["approved"] is True
    assert result["grabbed"] is not None
    approval = await _approval(session_factory)
    assert approval is not None
    assert approval.message == "Automatisch freigegeben: Treffer zu 80 % sicher (ab 80 %)"


# --- Already in the library in another form (core/questions.py, in_library_pause) ---------

OLD_RAD_2 = edition("B0OLDRAD02", "Die Jagd beginnt (Ungekürzt)")
"""An older release of "Die Jagd beginnt" with its own ASIN: a book of its own in the
catalog."""


async def _owned_elsewhere(
    session_factory: Sessions, login: str = "anna", *, needs_approval: bool = False
) -> tuple[int, int]:
    """A request of ``login`` whose book the library holds as the older release."""
    async with session_factory() as session:
        if login == "anna":
            session.add(User(login="anna", role="user"))
        book = await session.get_one(Book, (await add_edition(session, RAD_2)).book_id)
        old = await add_edition(session, OLD_RAD_2)
        session.add(LibraryItem(book_id=old.book_id, path="Robert Jordan/Die Jagd beginnt"))
        wish = await wish_book(session, book, requested_by=login, needs_approval=needs_approval)
        await session.commit()
        return wish.id, old.book_id


async def test_a_book_in_the_library_in_another_form_is_asked_about_before_the_search(
    pipeline: WishPipeline, session_factory: Sessions, adapters: FakeAdapters
) -> None:
    wish_id, old_id = await _owned_elsewhere(session_factory)

    result = await _search(pipeline, wish_id)

    assert result["skipped"] == "asked"
    assert adapters.fake_indexer.queries == []
    wish = await _get(session_factory, wish_id)
    assert (wish.status, wish.status_message) == (WishStatus.PENDING, IN_LIBRARY_MESSAGE)
    assert await _search(pipeline, wish_id) == result  # it waits for the answer
    # The recurring search leaves it out meanwhile and takes the others.
    assert wish.last_searched_at is None
    assert await pipeline.search_missing(MISSING) == {"queued": 0}
    async with session_factory() as session:
        question = await session.get_one(WishQuestion, result["question_id"])
        assert (question.reason, question.offer_book_id) == (QuestionReason.IN_LIBRARY, old_id)
        assert question.params["same_language"] is True
        assert question.params["library_item_id"] is not None
        anna = await session.scalar(select(User).where(User.login == "anna"))
        assert anna is not None
        question.wish = await session.get_one(Wish, wish_id)
        done = await answer_question(
            session, question, QuestionAnswer.NO, user=anna, today=utcnow().date()
        )
        await session.commit()
    assert done.to_search == [wish_id]

    # "Nein, das Original": the search runs, the older release is not offered again.
    searched = await _search(pipeline, wish_id)

    assert searched["grabbed"] is not None
    assert len(adapters.fake_client.added) == 1


@pytest.mark.parametrize("case", ["api key", "switched off"])
async def test_the_search_does_not_wait_for_an_answer_nobody_gives(
    pipeline: WishPipeline,
    session_factory: Sessions,
    adapters: FakeAdapters,
    store: SettingsStore,
    case: str,
) -> None:
    # Made with the API key nobody sees a question; switched off AudioARR asks nothing.
    wish_id, _ = await _owned_elsewhere(session_factory, "api" if case == "api key" else "anna")
    if case == "switched off":
        await store.update("portal", {"ask_automatically": False})

    result = await _search(pipeline, wish_id)

    assert result["grabbed"] is not None
    async with session_factory() as session:
        assert await session.scalar(select(WishQuestion.id)) is None


async def test_a_request_approved_during_its_presearch_waits_for_the_person(
    pipeline: WishPipeline, session_factory: Sessions, adapters: FakeAdapters, store: SettingsStore
) -> None:
    await _auto_approval(store)
    wish_id, _ = await _owned_elsewhere(session_factory, needs_approval=True)

    class ApprovedMeanwhile(FakeIndexer):
        async def search(
            self, query: str, *, indexer_ids: list[str] | None = None, limit: int = 100
        ) -> list[ReleaseCandidate]:
            async with session_factory() as other:
                await approve_wish(other, await other.get_one(Wish, wish_id), by="admin")
                await other.commit()
            return await super().search(query, indexer_ids=indexer_ids, limit=limit)

    adapters.fake_indexer = ApprovedMeanwhile({QUERY: [GOOD]})

    result = await _search(pipeline, wish_id)

    assert result["skipped"] == "asked"
    assert adapters.fake_client.added == []
    wish = await _get(session_factory, wish_id)
    assert (wish.status, wish.status_message) == (WishStatus.PENDING, IN_LIBRARY_MESSAGE)


async def test_a_question_the_agent_can_no_longer_answer_does_not_hold_the_search(
    pipeline: WishPipeline, session_factory: Sessions, adapters: FakeAdapters, store: SettingsStore
) -> None:
    await store.update(
        "hermes",
        {
            "enabled": True,
            "webhook_enabled": True,
            "webhook_url": "http://hermes.test:8644/webhooks/audioarr",
        },
    )
    # Made by the chat agent, whose login has no row: it answers while its tools and reports
    # are on.
    wish_id, _ = await _owned_elsewhere(session_factory, "hermes")
    assert (await _search(pipeline, wish_id))["skipped"] == "asked"

    await store.update("hermes", {"enabled": False})
    assert await pipeline.search_missing(MISSING) == {"queued": 1}
    result = await _search(pipeline, wish_id)

    assert result["grabbed"] is not None


async def test_a_request_is_due_again_once_its_question_ends_without_an_answer(
    pipeline: WishPipeline, session_factory: Sessions
) -> None:
    wish_id, _ = await _owned_elsewhere(session_factory)
    assert (await _search(pipeline, wish_id))["skipped"] == "asked"
    assert await pipeline.search_missing(MISSING) == {"queued": 0}

    async with session_factory() as session:
        question = await session.scalar(
            select(WishQuestion).options(selectinload(WishQuestion.wish))
        )
        assert question is not None
        await withdraw_question(session, question, by="admin")
        await session.commit()

    assert await pipeline.search_missing(MISSING) == {"queued": 1}
    assert await _queued(session_factory, SEARCH_WISH) == [{"wish_id": wish_id}]


async def test_a_request_approved_by_itself_waits_for_the_person_before_the_download(
    pipeline: WishPipeline, session_factory: Sessions, adapters: FakeAdapters, store: SettingsStore
) -> None:
    await _auto_approval(store)
    wish_id, old_id = await _owned_elsewhere(session_factory, needs_approval=True)

    result = await _search(pipeline, wish_id)

    assert result["approved"] is True and result["asked"] is not None
    assert adapters.fake_client.added == []
    wish = await _get(session_factory, wish_id)
    assert (wish.status, wish.status_message) == (WishStatus.PENDING, IN_LIBRARY_MESSAGE)
    async with session_factory() as session:
        question = await session.get_one(WishQuestion, result["asked"])
        assert question.offer_book_id == old_id
