"""E-books through the chat agent (core/hermes/ebooks.py) and what it hears about them."""

from collections.abc import Sequence
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.core.catalog import add_edition
from audioarr.core.crypto import SecretCipher
from audioarr.core.hermes import HermesTools, ToolError, record_ebooks_not_found, report_for
from audioarr.core.history import record
from audioarr.core.settings import SettingsStore
from audioarr.db.base import utcnow
from audioarr.db.models import (
    Book,
    EbookRequest,
    EbookStatus,
    HermesAccess,
    HistoryEvent,
    LibraryItem,
    User,
)

from ..fakes import RAD_1, RAD_2, FakeMetadata, default_fake
from .test_hermes_tools import Searches

type Sessions = async_sessionmaker[AsyncSession]

ALEX, SAM = "@alex:example.org", "@sam:example.org"


class Queue:
    """Stands for the e-book search and the tag run."""

    def __init__(self) -> None:
        self.searched: list[int] = []
        self.tagged = 0

    async def search(
        self, request_ids: Sequence[int], *, session: AsyncSession | None = None
    ) -> None:
        self.searched.extend(request_ids)

    async def tag(
        self, book_ids: Sequence[int] | None, *, session: AsyncSession | None = None
    ) -> None:
        self.tagged += 1


@pytest.fixture
async def store(session_factory: Sessions, tmp_path: Path) -> SettingsStore:
    settings_store = SettingsStore(
        session_factory, SecretCipher.load_or_create(tmp_path / "secret.key")
    )
    await settings_store.load()
    await settings_store.update(
        "hermes",
        {
            "enabled": True,
            "admin_tools": True,
            "webhook_enabled": True,
            "webhook_url": "http://hermes.test/hook",
            "webhook_secret": "not-a-real-secret",
        },
    )
    await settings_store.update("ebooks", {"enabled": True})
    await settings_store.update(
        "audiobookshelf", {"url": "http://abs.test:13378", "public_url": "https://abs.example.org"}
    )
    return settings_store


@pytest.fixture
def metadata() -> FakeMetadata:
    return default_fake()


@pytest.fixture
def queue() -> Queue:
    return Queue()


@pytest.fixture
def tools(
    session_factory: Sessions, store: SettingsStore, metadata: FakeMetadata, queue: Queue
) -> HermesTools:
    return HermesTools(
        session_factory=session_factory,
        settings_store=store,
        metadata=lambda: metadata,
        enqueue_search=Searches(),
        queue_ebooks=queue.search,
        queue_tags=queue.tag,
    )


async def _people(session_factory: Sessions, store: SettingsStore) -> None:
    async with session_factory() as session:
        session.add_all(
            [
                User(
                    login="alex",
                    display_name="Alex",
                    role="admin",
                    chat_name=ALEX,
                    hermes_access=HermesAccess.ADMIN,
                ),
                User(
                    login="sam",
                    display_name="Sam",
                    role="user",
                    chat_name=SAM,
                    hermes_access=HermesAccess.REQUEST,
                ),
            ]
        )
        await session.commit()
    await store.update("hermes", {"people": True})


async def _set(session_factory: Sessions, request_id: int, **values: object) -> None:
    async with session_factory() as session:
        request = await session.get(EbookRequest, request_id)
        assert request is not None
        for name, value in values.items():
            setattr(request, name, value)
        await session.commit()


async def _report(
    session_factory: Sessions,
    store: SettingsStore,
    request_id: int,
    event_type: str,
    **data: object,
) -> str | None:
    async with session_factory() as session:
        event = record(
            session,
            event_type,
            "Keine Datei",
            actor=str(data.pop("actor", "system")),
            data={"ebook_request_id": request_id, **data},
        )
        await session.flush()
        report = await report_for(
            session, event, None, store.current, base_url="https://audioarr.example.org"
        )
        await session.commit()
        return None if report is None else report.text


async def test_the_tools_are_there_only_while_ebooks_are_on(
    tools: HermesTools, store: SettingsStore
) -> None:
    assert {"request_ebook", "cancel_ebook"} <= {spec.name for spec in tools.available()}

    await store.update("ebooks", {"enabled": False})

    assert not {"request_ebook", "cancel_ebook"} & {spec.name for spec in tools.available()}
    with pytest.raises(ToolError, match="E-Books sind in AudioARR ausgeschaltet"):
        await tools.call("request_ebook", {"asin": RAD_1.asin})
    found = await tools.call("search_audiobooks", {"query": "Jagd"})
    assert all("ebook" not in hit for hit in found["results"])


async def test_an_ebook_is_requested_followed_and_searched(
    tools: HermesTools, session_factory: Sessions, queue: Queue
) -> None:
    result = await tools.call("request_ebook", {"asin": RAD_2.asin})

    assert result["result"] == "requested"
    request = result["request"]
    assert (request["title"], request["status"]) == ("Die Jagd beginnt", "searching")
    assert request["kind"] == "ebook"
    number = request["ebook_request_id"]
    assert queue.searched == [number]

    again = await tools.call("request_ebook", {"asin": RAD_2.asin})
    assert (again["result"], again["request"]["ebook_request_id"]) == ("already_requested", number)

    found = await tools.call("search_audiobooks", {"query": "Jagd"})
    [hit] = [entry for entry in found["results"] if entry["asin"] == RAD_2.asin]
    assert hit["ebook"] == {"state": "requested", "ebook_request_id": number}

    listed = await tools.call("list_requests", {})
    assert [entry["ebook_request_id"] for entry in listed["ebooks"]] == [number]
    assert listed["ebooks_total"] == 1

    status = await tools.call("get_status", {"query": "Jordan"})
    assert "E-Book" in status["text"]


async def test_a_book_without_an_audiobook_is_named_by_hand(tools: HermesTools) -> None:
    result = await tools.call(
        "request_ebook", {"title": "Das Schloss", "author": "Franz Kafka", "language": "de"}
    )

    assert result["result"] == "requested"
    assert result["request"]["authors"] == ["Franz Kafka"]
    with pytest.raises(ToolError, match="Invalid arguments"):
        await tools.call("request_ebook", {"title": "Das Schloss"})
    with pytest.raises(ToolError, match="Invalid arguments"):
        await tools.call("request_ebook", {"asin": RAD_1.asin, "title": "Das Schloss"})


async def test_an_umlaut_in_the_author_is_found(tools: HermesTools) -> None:
    await tools.call(
        "request_ebook", {"title": "Sommerhaus", "author": "Jürgen Bäcker", "language": "de"}
    )

    status = await tools.call("get_status", {"query": "Bäcker"})

    assert "Sommerhaus" in status["text"]


async def test_a_person_joins_and_leaves_without_ending_it_for_others(
    tools: HermesTools, session_factory: Sessions, store: SettingsStore, queue: Queue
) -> None:
    await _people(session_factory, store)
    first = await tools.call("request_ebook", {"asin": RAD_2.asin, "person": ALEX})
    number = first["request"]["ebook_request_id"]

    joined = await tools.call("request_ebook", {"asin": RAD_2.asin, "person": SAM})

    assert joined["result"] == "already_requested"
    assert "Sam" in joined["text"]
    assert "requested_by" not in joined["request"]

    left = await tools.call("cancel_ebook", {"ebook_request_id": number, "person": SAM})

    assert left["result"] == "left"
    async with session_factory() as session:
        request = await session.get(EbookRequest, number)
        assert request is not None
        assert request.status is EbookStatus.SEARCHING

    done = await tools.call("cancel_ebook", {"ebook_request_id": number, "person": ALEX})
    assert done["result"] == "cancelled"
    assert done["request"]["status"] == "cancelled"


async def test_a_person_does_not_cancel_the_ebook_of_somebody_else(
    tools: HermesTools, session_factory: Sessions, store: SettingsStore
) -> None:
    await _people(session_factory, store)
    first = await tools.call("request_ebook", {"asin": RAD_2.asin, "person": ALEX})

    with pytest.raises(ToolError, match="E-Book"):
        await tools.call(
            "cancel_ebook",
            {"ebook_request_id": first["request"]["ebook_request_id"], "person": SAM},
        )


async def test_the_agent_hears_what_becomes_of_an_ebook(
    tools: HermesTools, session_factory: Sessions, store: SettingsStore
) -> None:
    result = await tools.call("request_ebook", {"asin": RAD_2.asin})
    number = result["request"]["ebook_request_id"]
    await _set(session_factory, number, status=EbookStatus.NOT_FOUND)

    async with session_factory() as session:
        written = await record_ebooks_not_found(session, now=utcnow(), agent=True)
        assert written == 1
        assert await record_ebooks_not_found(session, now=utcnow(), agent=True) == 0
        await session.commit()
        event = await session.scalar(
            select(HistoryEvent).where(HistoryEvent.event_type == "ebook.not_found")
        )
        assert event is not None
        report = await report_for(session, event, None, store.current, base_url="")
    assert report is not None
    assert report.kind.value == "not_found"
    assert report.payload["ebook_request_id"] == number
    assert "request_id" not in report.payload

    text = await _report(session_factory, store, number, "ebook.grabbed")
    assert text is not None and "wird geladen" in text

    await _set(session_factory, number, status=EbookStatus.DONE, abs_item_id="li_book")
    text = await _report(session_factory, store, number, "ebook.available")
    assert text is not None
    assert "liegt in Audiobookshelf" in text
    assert "https://abs.example.org/audiobookshelf/item/li_book" in text

    text = await _report(session_factory, store, number, "ebook.failed")
    assert text is not None and "Keine Datei" in text
    assert text.endswith("https://audioarr.example.org/ebooks")

    # Cancelled through the agent: it knows that itself.
    assert (
        await _report(session_factory, store, number, "ebook.cancelled", actor="user:hermes")
        is None
    )
    assert await _report(session_factory, store, number, "ebook.cancelled", actor="user:kim")


async def test_ebooks_the_agent_does_not_follow_are_its_business_only_with_all_requests(
    session_factory: Sessions, store: SettingsStore
) -> None:
    async with session_factory() as session:
        old = EbookRequest(
            requested_by="kim",
            title="Alt",
            authors=["A"],
            language="de",
            status=EbookStatus.NOT_FOUND,
            created_at=utcnow() - timedelta(days=30),
        )
        new = EbookRequest(
            requested_by="kim",
            title="Neu",
            authors=["A"],
            language="de",
            status=EbookStatus.NOT_FOUND,
        )
        session.add_all([old, new])
        await session.commit()
        numbers = (old.id, new.id)

    assert await _report(session_factory, store, numbers[1], "ebook.available") is None
    async with session_factory() as session:
        assert await record_ebooks_not_found(session, now=utcnow(), agent=True) == 0
        assert await record_ebooks_not_found(session, now=utcnow(), agent=False, every=True) == 0
        # Only the new one: switching "all requests" on says nothing about the old ones.
        assert await record_ebooks_not_found(session, now=utcnow(), agent=True, every=True) == 1

    await store.update("hermes", {"all_requests": True})
    assert await _report(session_factory, store, numbers[1], "ebook.available")


async def test_an_owned_ebook_shows_in_the_search(
    tools: HermesTools, session_factory: Sessions
) -> None:
    result = await tools.call("request_ebook", {"asin": RAD_1.asin})
    number = result["request"]["ebook_request_id"]
    await _set(session_factory, number, status=EbookStatus.DONE, abs_item_id="li_book")
    async with session_factory() as session:
        found = await add_edition(session, RAD_1)
        assert await session.get(Book, found.book_id) is not None
        session.add(LibraryItem(book_id=found.book_id, path="Robert Jordan/01"))
        await session.commit()

    hits = await tools.call("search_audiobooks", {"query": "Robert Jordan", "limit": 20})

    [hit] = [entry for entry in hits["results"] if entry["asin"] == RAD_1.asin]
    assert hit["ebook"]["state"] == "available"
    assert hit["ebook"]["library_url"] == "https://abs.example.org/audiobookshelf/item/li_book"
    again = await tools.call("request_ebook", {"asin": RAD_1.asin})
    assert again["result"] == "already_available"
