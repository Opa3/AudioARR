"""Job upgrades.scan: looks up a few books below the cutoff per day and wishes an upgrade only
where a better release exists."""

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.connections import Adapters
from audioarr.core.catalog import add_edition
from audioarr.core.crypto import SecretCipher
from audioarr.core.search import SearchBudget
from audioarr.core.settings import SettingsStore
from audioarr.core.upgrades import upgrade_check
from audioarr.db.base import utcnow
from audioarr.db.models import (
    AudioFormat,
    HistoryEvent,
    Job,
    LibraryItem,
    UpgradeCheck,
    Wish,
    WishStatus,
)
from audioarr.integrations.base import IntegrationRateLimitError
from audioarr.integrations.metadata.base import EditionMetadata
from audioarr.jobs import JobQueue, JobRegistry
from audioarr.jobs.kinds import SEARCH_WISH, UPGRADES_SCAN
from audioarr.jobs.registry import JobContext
from audioarr.jobs.upgrades import UpgradeScanner, portion

from .fakes import RAD_1, RAD_2, RAD_3, FakeAdapters, FakeIndexer, mam_hit

type Sessions = async_sessionmaker[AsyncSession]

BETTER_1 = mam_hit("Drohende Schatten by Robert Jordan [GER / M4B]")
BETTER_2 = mam_hit("Die Jagd beginnt by Robert Jordan [GER / M4B]", freeleech=True)
SAME_3 = mam_hit("Die Hoffnung des Drachen by Robert Jordan [GER / MP3]", filetypes=("mp3",))


class Clock:
    def __init__(self) -> None:
        self.now = utcnow()

    def __call__(self) -> datetime:
        return self.now

    def advance(self, span: timedelta) -> None:
        self.now += span


async def _noop(context: JobContext) -> None:
    return None


class Setup:
    def __init__(self, sessions: Sessions, store: SettingsStore) -> None:
        self.sessions = sessions
        self.store = store
        self.clock = Clock()
        self.indexer = FakeIndexer(
            {
                "Drohende Schatten Robert Jordan": [BETTER_1],
                "Die Jagd beginnt Robert Jordan": [BETTER_2],
                "Die Hoffnung des Drachen Robert Jordan": [SAME_3],
            }
        )
        self.adapters = FakeAdapters(self.indexer)
        # No pause between the looks: tests take several in a row.
        self.budget = SearchBudget(automatic_gap=0)
        registry = JobRegistry()
        registry.register(SEARCH_WISH, _noop)
        self.scanner = UpgradeScanner(
            session_factory=sessions,
            settings_store=store,
            adapters=lambda: cast(Adapters, self.adapters),
            budget=self.budget,
            queue=JobQueue(sessions, registry),
            clock=self.clock,
        )
        self.scanner.register(registry)

    async def run(self, *, manual: bool = False) -> dict[str, Any]:
        payload = {"manual": True} if manual else {}
        context = JobContext(
            job_id=1, kind=UPGRADES_SCAN, payload=payload, attempt=1, max_attempts=1
        )
        result = await self.scanner.run(context)
        assert isinstance(result, dict)
        return result

    async def owned(self, metadata: EditionMetadata, audio_format: AudioFormat) -> int:
        async with self.sessions() as session:
            edition = await add_edition(session, metadata)
            item = LibraryItem(
                path=f"Robert Jordan/{metadata.title}",
                book_id=edition.book_id,
                edition_id=edition.id,
                audio_format=audio_format,
            )
            session.add(item)
            await session.commit()
            return item.id

    async def wishes(self) -> list[tuple[int | None, str | None, WishStatus]]:
        async with self.sessions() as session:
            rows = await session.scalars(select(Wish).order_by(Wish.id))
            return [(wish.replaces_item_id, wish.requested_by, wish.status) for wish in rows]

    async def checks(self) -> dict[int, tuple[str | None, int]]:
        async with self.sessions() as session:
            rows = await session.scalars(select(UpgradeCheck))
            return {row.library_item_id: (row.outcome, row.hits) for row in rows}

    async def searches(self) -> list[int]:
        async with self.sessions() as session:
            jobs = await session.scalars(select(Job).where(Job.kind == SEARCH_WISH))
            return [int(job.payload["wish_id"]) for job in jobs]


@pytest.fixture
def cipher(tmp_path: Path) -> SecretCipher:
    return SecretCipher.load_or_create(tmp_path / "secret.key")


@pytest.fixture
async def setup(session_factory: Sessions, cipher: SecretCipher) -> Setup:
    store = SettingsStore(session_factory, cipher)
    await store.load()
    await store.update("prowlarr", {"url": "http://prowlarr.test", "api_key": "k"})
    await store.update("upgrades", {"automatic": True, "only_free": False})
    return Setup(session_factory, store)


def test_an_hourly_run_takes_its_share_of_the_day() -> None:
    assert portion(5, 5, manual=False) == 1
    assert portion(48, 48, manual=False) == 2
    assert portion(48, 1, manual=False) == 1
    assert portion(5, 0, manual=False) == 0
    # A run a person asked for takes what is left of the day.
    assert portion(5, 3, manual=True) == 3


async def test_a_better_release_gets_an_upgrade_wish_and_its_search(setup: Setup) -> None:
    item_id = await setup.owned(RAD_1, AudioFormat.MP3)
    await setup.owned(RAD_2, AudioFormat.M4B)  # good enough: never looked up

    result = await setup.run()

    assert result["checked"] == 1 and len(result["wished"]) == 1
    assert setup.indexer.queries == ["Drohende Schatten Robert Jordan"]
    assert await setup.wishes() == [(item_id, None, WishStatus.PENDING)]
    assert await setup.searches() == result["wished"]
    assert await setup.checks() == {item_id: ("wished", 1)}
    async with setup.sessions() as session:
        event = await session.scalar(select(HistoryEvent).where(HistoryEvent.wish_id.is_not(None)))
        assert event is not None and event.actor == "system"
        assert event.message == (
            "Besseres Release gewünscht: Drohende Schatten (vorhanden: MP3), Qualität nachrüsten"
        )


async def test_nothing_better_leaves_no_wish_and_waits_for_the_recheck(setup: Setup) -> None:
    item_id = await setup.owned(RAD_3, AudioFormat.MP3)

    assert (await setup.run())["checked"] == 1
    assert await setup.wishes() == []
    assert await setup.checks() == {item_id: ("nothing", 1)}

    # Looked at: not again before the recheck time is over.
    setup.clock.advance(timedelta(days=29))
    assert (await setup.run())["checked"] == 0
    setup.clock.advance(timedelta(days=2))
    assert (await setup.run())["checked"] == 1
    assert len(setup.indexer.queries) == 2


async def test_the_day_has_a_limit_and_an_hourly_run_only_takes_its_share(setup: Setup) -> None:
    await setup.store.update("upgrades", {"books_per_day": 2})
    for metadata in (RAD_1, RAD_2, RAD_3):
        await setup.owned(metadata, AudioFormat.MP3)

    first = await setup.run()
    assert (first["checked"], first["left_today"]) == (1, 1)
    setup.clock.advance(timedelta(hours=1))
    assert (await setup.run())["checked"] == 1
    setup.clock.advance(timedelta(hours=1))
    third = await setup.run()
    assert (third["checked"], third["due"], third["left_today"]) == (0, 1, 0)

    # A day after the first look there is room again.
    setup.clock.advance(timedelta(hours=23))
    assert (await setup.run())["checked"] == 1
    assert len(setup.indexer.queries) == 3


async def test_a_run_by_hand_takes_what_is_left_of_the_day_also_while_switched_off(
    setup: Setup,
) -> None:
    await setup.store.update("upgrades", {"automatic": False, "books_per_day": 2})
    for metadata in (RAD_1, RAD_2, RAD_3):
        await setup.owned(metadata, AudioFormat.MP3)

    assert await setup.run() == {"skipped": "off"}
    result = await setup.run(manual=True)

    assert (result["checked"], result["due"], result["left_today"]) == (2, 1, 0)
    assert len(result["wished"]) == 2


async def test_only_what_costs_no_ratio_counts_while_only_free_is_on(setup: Setup) -> None:
    await setup.store.update("upgrades", {"only_free": True, "books_per_day": 10})
    costs = await setup.owned(RAD_1, AudioFormat.MP3)
    free = await setup.owned(RAD_2, AudioFormat.MP3)

    result = await setup.run(manual=True)

    assert result["checked"] == 2
    assert await setup.wishes() == [(free, None, WishStatus.PENDING)]
    assert await setup.checks() == {costs: ("nothing", 1), free: ("wished", 1)}


async def test_skipped_wished_and_unjudgeable_folders_are_left_alone(setup: Setup) -> None:
    await setup.store.update("upgrades", {"books_per_day": 10})
    skipped = await setup.owned(RAD_1, AudioFormat.MP3)
    await setup.owned(RAD_2, AudioFormat.FLAC)  # not in the profile: a person decides
    async with setup.sessions() as session:
        (await upgrade_check(session, skipped)).skip = True
        await session.commit()

    result = await setup.run(manual=True)

    assert (result["checked"], result["due"]) == (0, 0)
    assert setup.indexer.queries == []


async def test_nothing_runs_while_the_automatic_search_is_off_or_prowlarr_refuses(
    setup: Setup,
) -> None:
    await setup.owned(RAD_1, AudioFormat.MP3)

    await setup.store.update("search", {"automatic": False})
    assert await setup.run(manual=True) == {"skipped": "automatic search is off"}
    await setup.store.update("search", {"automatic": True})

    setup.budget.note_blocked(IntegrationRateLimitError("gesperrt", status_code=429))
    assert await setup.run() == {"skipped": "indexer blocked"}
    assert setup.indexer.queries == []


async def test_the_wishes_keep_half_of_the_hourly_searches(setup: Setup) -> None:
    await setup.store.update("search", {"max_searches_per_hour": 4})
    await setup.store.update("upgrades", {"books_per_day": 10})
    for metadata in (RAD_1, RAD_2, RAD_3):
        await setup.owned(metadata, AudioFormat.MP3)

    result = await setup.run(manual=True)

    assert (result["checked"], result["stopped"]) == (2, "search limit")
    assert setup.budget.remaining(4) == 2


async def test_a_refusal_of_prowlarr_stops_the_run_and_counts_nothing(setup: Setup) -> None:
    item_id = await setup.owned(RAD_1, AudioFormat.MP3)
    setup.indexer.error = IntegrationRateLimitError("Indexer gesperrt", status_code=429)

    result = await setup.run()

    assert (result["checked"], result["stopped"]) == (0, "Indexer gesperrt")
    assert item_id not in await setup.checks()
    # The block is remembered: the next run does not even ask.
    assert await setup.run() == {"skipped": "indexer blocked"}
