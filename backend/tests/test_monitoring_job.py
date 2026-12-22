"""Job monitor.check: asks the metadata provider about monitored series and authors and wishes
new books."""

from datetime import date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.core.catalog import add_edition, add_series
from audioarr.core.monitoring import set_author_monitoring, set_series_monitoring
from audioarr.core.types import Language
from audioarr.core.wishes import wish_book
from audioarr.db.base import utcnow
from audioarr.db.models import Author, Book, HistoryEvent, Job, Series, Wish
from audioarr.integrations.base import IntegrationUnavailableError
from audioarr.integrations.metadata.base import EditionMetadata
from audioarr.jobs import JobQueue, JobRegistry
from audioarr.jobs.kinds import MONITOR_CHECK, SEARCH_WISH
from audioarr.jobs.monitoring import Monitor
from audioarr.jobs.registry import JobContext

from .fakes import (
    RAD_1,
    RAD_2,
    RAD_3,
    STANDALONE,
    FakeMetadata,
    edition,
    rad_der_zeit_series,
)

type Sessions = async_sessionmaker[AsyncSession]

FITZEK = ("Sebastian Fitzek",)


def released(metadata: EditionMetadata, day: date) -> EditionMetadata:
    return metadata.model_copy(update={"release_date": day})


class Setup:
    def __init__(self, sessions: Sessions, metadata: FakeMetadata) -> None:
        self.sessions = sessions
        self.metadata = metadata
        registry = JobRegistry()
        self.queue = JobQueue(sessions, registry)
        registry.register(SEARCH_WISH, _noop)
        self.monitor = Monitor(session_factory=sessions, metadata=metadata, queue=self.queue)
        self.monitor.register(registry)

    async def run(self) -> dict[str, Any]:
        context = JobContext(job_id=1, kind=MONITOR_CHECK, payload={}, attempt=1, max_attempts=2)
        result = await self.monitor.run(context)
        assert isinstance(result, dict)
        return result

    async def wishes(self) -> list[tuple[str, int | None]]:
        async with self.sessions() as session:
            rows = await session.execute(
                select(Book.title, Wish.parent_id).join(Wish.book).order_by(Wish.id)
            )
            return [(title, parent) for title, parent in rows]

    async def searches(self) -> list[int]:
        async with self.sessions() as session:
            jobs = await session.scalars(select(Job).where(Job.kind == SEARCH_WISH))
            return [int(job.payload["wish_id"]) for job in jobs]


async def _noop(context: JobContext) -> None:
    return None


@pytest.fixture
async def setup(session_factory: Sessions) -> Setup:
    return Setup(session_factory, FakeMetadata())


async def _monitored_series(setup: Setup, since: datetime) -> int:
    async with setup.sessions() as session:
        series = await add_series(session, rad_der_zeit_series(RAD_1))
        await set_series_monitoring(session, series, monitored=True, now=since)
        await session.commit()
        return series.id


async def test_new_volume_of_a_monitored_series_is_wished_and_searched(setup: Setup) -> None:
    since = utcnow() - timedelta(days=10)
    series_id = await _monitored_series(setup, since)
    today = utcnow().date()
    setup.metadata.series[rad_der_zeit_series().provider_id] = rad_der_zeit_series(
        released(RAD_1, date(2010, 1, 1)),
        released(RAD_2, today - timedelta(days=2)),
        released(RAD_3, today + timedelta(days=30)),  # announced
    )

    result = await setup.run()

    assert result["series_checked"] == 1
    assert await setup.wishes() == [("Die Jagd beginnt", None)]
    assert await setup.searches() == result["wished"]
    async with setup.sessions() as session:
        series = await session.get(Series, series_id)
        assert series is not None and series.volumes_checked_at is not None


async def test_a_series_is_asked_at_most_once_a_day(setup: Setup) -> None:
    await _monitored_series(setup, utcnow() - timedelta(days=1))

    await setup.run()
    await setup.run()

    assert setup.metadata.calls.count("series:B0WOTDE000") == 1


async def test_unmonitored_series_are_not_asked(setup: Setup) -> None:
    async with setup.sessions() as session:
        await add_series(session, rad_der_zeit_series(RAD_1))
        await session.commit()

    result = await setup.run()

    assert result == {
        "series_checked": 0,
        "authors_checked": 0,
        "release_days_checked": 0,
        "wished": [],
    }
    assert setup.metadata.calls == []


async def test_new_books_of_a_monitored_author_without_the_back_list(setup: Setup) -> None:
    today = utcnow().date()
    since = utcnow() - timedelta(days=10)
    new = released(edition("B0FITZ0001", "Der Nachtwandler", authors=FITZEK), today)
    old = released(edition("B0FITZ0002", "Das Joshua-Profil", authors=FITZEK), date(2015, 1, 1))
    later = released(edition("B0FITZ0003", "Der Erbe", authors=FITZEK), today + timedelta(days=60))
    co_author = released(
        edition("B0FITZ0004", "Nicht von ihm", authors=("Sebastian Fitzek Fan",)), today
    )
    setup.metadata.editions.update({e.provider_id: e for e in (new, old, later, co_author)})
    async with setup.sessions() as session:
        author = Author(name="Sebastian Fitzek")
        session.add(author)
        await session.flush()
        await set_author_monitoring(
            session, author, monitored=True, language=Language.DE, now=since
        )
        await session.commit()

    result = await setup.run()

    assert result["authors_checked"] == 1
    assert "author:Sebastian Fitzek" in setup.metadata.calls
    assert await setup.wishes() == [("Der Nachtwandler", None)]
    async with setup.sessions() as session:
        titles = set(await session.scalars(select(Book.title)))
    # The announced book is in the catalog (for the calendar), the back list is not.
    assert titles == {"Der Nachtwandler", "Der Erbe"}


async def test_an_unreachable_provider_leaves_the_rest_for_the_next_run(setup: Setup) -> None:
    await _monitored_series(setup, utcnow() - timedelta(days=1))

    async def unavailable(provider_id: str, *, language: Language | None = None) -> None:
        raise IntegrationUnavailableError("Audible: down")

    setup.metadata.get_series = unavailable  # type: ignore[method-assign]

    result = await setup.run()

    assert result["series_checked"] == 0
    async with setup.sessions() as session:
        series = await session.scalar(select(Series))
        assert series is not None and series.volumes_checked_at is None


async def _awaited(setup: Setup, metadata: EditionMetadata) -> int:
    """A wish for the book of ``metadata``. Returns the id of the book."""
    setup.metadata.editions[metadata.provider_id] = metadata
    async with setup.sessions() as session:
        added = await add_edition(session, metadata)
        book = await session.get(Book, added.book_id)
        assert book is not None
        await wish_book(session, book)
        await session.commit()
        return book.id


async def test_a_moved_release_day_of_an_awaited_book_is_followed(setup: Setup) -> None:
    today = utcnow().date()
    book_id = await _awaited(setup, released(STANDALONE, today + timedelta(days=10)))
    moved = released(STANDALONE, today + timedelta(days=24))
    setup.metadata.editions[moved.provider_id] = moved

    result = await setup.run()

    assert result["release_days_checked"] == 1
    assert setup.metadata.calls == ["edition:B0STAND001"]
    async with setup.sessions() as session:
        book = await session.get(Book, book_id)
        assert book is not None and book.release_date == today + timedelta(days=24)
        events = list(
            await session.scalars(
                select(HistoryEvent).where(HistoryEvent.event_type == "book.release_moved")
            )
        )
    assert [event.book_id for event in events] == [book_id]
    # The wish keeps waiting: nothing is searched before the new day.
    assert await setup.searches() == []


async def test_books_nobody_waits_for_are_not_asked_about(setup: Setup) -> None:
    today = utcnow().date()
    announced = released(STANDALONE, today + timedelta(days=10))
    setup.metadata.editions[announced.provider_id] = announced
    async with setup.sessions() as session:
        await add_edition(session, announced)
        await session.commit()
    await _awaited(setup, released(RAD_1, date(2010, 1, 1)))

    result = await setup.run()

    assert result["release_days_checked"] == 0
    assert setup.metadata.calls == []


async def test_release_days_wait_while_the_provider_is_down(setup: Setup) -> None:
    today = utcnow().date()
    book_id = await _awaited(setup, released(STANDALONE, today + timedelta(days=10)))

    async def unavailable(provider_id: str, *, language: Language | None = None) -> None:
        raise IntegrationUnavailableError("Audible: down")

    setup.metadata.get_edition = unavailable  # type: ignore[method-assign]

    result = await setup.run()

    assert result["release_days_checked"] == 0
    async with setup.sessions() as session:
        book = await session.get(Book, book_id)
        assert book is not None and book.release_date == today + timedelta(days=10)


async def test_check_now_is_queued_once(setup: Setup) -> None:
    first = await setup.monitor.enqueue()
    second = await setup.monitor.enqueue()

    assert first.id == second.id
    assert first.kind == MONITOR_CHECK


async def test_an_awaited_volume_without_a_day_is_found_in_its_series(setup: Setup) -> None:
    today = utcnow().date()
    planned = released(RAD_3, date(2200, 1, 1)).model_copy(
        update={"asin": "B0HOLDER03", "provider_id": "B0HOLDER03"}
    )
    book_id = await _awaited(setup, planned)
    # The volume came out under an ASIN of its own, next to the placeholder.
    there = released(RAD_3, today - timedelta(days=1))
    setup.metadata.series[rad_der_zeit_series().provider_id] = rad_der_zeit_series(there, planned)
    setup.metadata.editions[planned.provider_id] = planned

    result = await setup.run()

    assert result["series_checked"] == 1
    async with setup.sessions() as session:
        book = await session.get(Book, book_id)
        assert book is not None and book.release_date == today - timedelta(days=1)
