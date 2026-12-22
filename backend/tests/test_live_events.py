"""Live events: the feed that reads the history and the SSE stream built on it."""

import asyncio
import contextlib
import json
from collections.abc import AsyncGenerator, AsyncIterator

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.api.v1.events import BACKLOG, own_wishes, stream_events
from audioarr.core.history import record
from audioarr.core.live import RESET, LiveEvent, LiveFeed
from audioarr.core.types import Language
from audioarr.db.models import Book, Wish

type Sessions = async_sessionmaker[AsyncSession]


async def _record(
    session_factory: Sessions,
    event_type: str,
    wish_id: int | None = None,
    data: dict[str, object] | None = None,
) -> int:
    async with session_factory() as session:
        event = record(session, event_type, f"{event_type} message", wish_id=wish_id, data=data)
        await session.commit()
        return event.id


async def _wish(
    session_factory: Sessions, requested_by: str | None, parent: int | None = None
) -> int:
    async with session_factory() as session:
        book = Book(title=f"Buch {requested_by}", language=Language.DE)
        session.add(book)
        await session.flush()
        wish = Wish(
            book_id=book.id, language=Language.DE, requested_by=requested_by, parent_id=parent
        )
        session.add(wish)
        await session.commit()
        return wish.id


@pytest.fixture
async def feed(session_factory: Sessions) -> AsyncIterator[LiveFeed]:
    live = LiveFeed(session_factory)
    await _record(session_factory, "wish.created")  # before the start: never sent
    await live.start()
    await live.stop()  # the tests poll by hand
    yield live


async def _everything(_event: LiveEvent) -> bool:
    return True


async def _next(stream: AsyncGenerator[str]) -> str:
    return await asyncio.wait_for(anext(stream), 2)


def _data(frame: str) -> dict[str, object]:
    line = next(line for line in frame.splitlines() if line.startswith("data: "))
    loaded: dict[str, object] = json.loads(line.removeprefix("data: "))
    return loaded


async def test_feed_starts_at_the_end_of_the_history(
    feed: LiveFeed, session_factory: Sessions
) -> None:
    start = feed.position
    async with feed.subscribe() as subscription:
        assert await feed.poll() == 0
        new_id = await _record(session_factory, "import.completed")
        assert await feed.poll() == 1

        event = subscription.queue.get_nowait()
        assert isinstance(event, LiveEvent)
        assert event.id == new_id > start
        assert event.event_type == "import.completed"
    assert feed.subscribers == 0


async def test_a_slow_subscriber_gets_a_reset(
    feed: LiveFeed, session_factory: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with feed.subscribe() as subscription:
        for _ in range(subscription.queue.maxsize + 1):
            await _record(session_factory, "release.grabbed")
        await feed.poll()

        assert subscription.queue.qsize() == 1
        assert subscription.queue.get_nowait() is RESET


async def test_stream_sends_new_events_with_their_id(
    feed: LiveFeed, session_factory: Sessions
) -> None:
    stream = stream_events(feed, _everything, full=True)
    assert await _next(stream) == "retry: 3000\n\n"
    waiting = asyncio.ensure_future(_next(stream))
    await asyncio.sleep(0)
    event_id = await _record(session_factory, "import.failed")
    await feed.poll()

    frame = await waiting
    assert frame.startswith(f"id: {event_id}\nevent: history\n")
    assert _data(frame)["message"] == "import.failed message"
    await stream.aclose()
    assert feed.subscribers == 0


async def test_stream_pings_while_nothing_happens(feed: LiveFeed) -> None:
    stream = stream_events(feed, _everything, full=True, keepalive=0.01)
    await _next(stream)
    assert await _next(stream) == ": ping\n\n"
    await stream.aclose()


async def test_a_reconnect_gets_what_it_missed(feed: LiveFeed, session_factory: Sessions) -> None:
    seen = feed.position
    first = await _record(session_factory, "import.completed")
    second = await _record(session_factory, "import.failed")
    await feed.poll()

    stream = stream_events(feed, _everything, full=True, last_event_id=seen)
    await _next(stream)
    assert _data(await _next(stream))["id"] == first
    assert _data(await _next(stream))["id"] == second
    await stream.aclose()


async def test_a_reconnect_after_too_much_gets_a_reset(
    feed: LiveFeed, session_factory: Sessions
) -> None:
    seen = feed.position
    for _ in range(BACKLOG + 1):
        await _record(session_factory, "release.grabbed")
    await feed.poll()

    stream = stream_events(feed, _everything, full=True, last_event_id=seen)
    await _next(stream)
    assert await _next(stream) == "event: reset\ndata: {}\n\n"
    await stream.aclose()


async def test_portal_users_only_hear_about_their_own_wishes(
    feed: LiveFeed, session_factory: Sessions
) -> None:
    own = await _wish(session_factory, "anna")
    series = await _wish(session_factory, "anna")
    volume = await _wish(session_factory, None, parent=series)
    foreign = await _wish(session_factory, "bert")
    seen = feed.position
    ids = {
        "own": await _record(session_factory, "import.completed", own),
        "volume": await _record(session_factory, "release.grabbed", volume),
        "named": await _record(
            session_factory, "report.replied", data={"report_id": 1, "logins": ["anna"]}
        ),
    }
    await _record(session_factory, "import.completed", foreign)
    await _record(session_factory, "report.replied", data={"report_id": 2, "logins": ["bert"]})
    await _record(session_factory, "download_client.unreachable")
    await feed.poll()

    stream = stream_events(
        feed, own_wishes(session_factory, "anna"), full=False, last_event_id=seen
    )
    await _next(stream)
    first = _data(await _next(stream))
    second = _data(await _next(stream))
    third = _data(await _next(stream))
    assert [first["id"], second["id"], third["id"]] == [ids["own"], ids["volume"], ids["named"]]
    assert set(first) == {"id", "occurred_at", "event_type", "wish_id"}, "no message, no details"
    waiting = asyncio.ensure_future(_next(stream))
    await asyncio.sleep(0.05)
    assert not waiting.done(), "foreign and system events are left out"
    waiting.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await waiting
    await stream.aclose()
