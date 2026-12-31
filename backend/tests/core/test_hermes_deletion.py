"""Deleting through the chat agent (core/hermes/deletion.py, core/library/deletion.py)."""

import asyncio
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.core.catalog import add_edition
from audioarr.core.crypto import SecretCipher
from audioarr.core.hermes import HermesTools, ToolError
from audioarr.core.library.deletion import CONFIRM_FOR, Deletions, deleted_books
from audioarr.core.settings import SettingsStore
from audioarr.db.base import utcnow
from audioarr.db.models import HistoryEvent, LibraryItem

from ..fakes import RAD_1, RAD_2, default_fake
from .test_hermes_tools import Searches

type Sessions = async_sessionmaker[AsyncSession]


class Clock:
    def __init__(self) -> None:
        self.now = utcnow()

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def root(tmp_path: Path) -> Path:
    library = tmp_path / "library"
    library.mkdir()
    return library


@pytest.fixture
async def store(session_factory: Sessions, tmp_path: Path, root: Path) -> SettingsStore:
    settings_store = SettingsStore(
        session_factory, SecretCipher.load_or_create(tmp_path / "secret.key")
    )
    await settings_store.load()
    await settings_store.update("hermes", {"enabled": True, "deletions": True})
    await settings_store.update("library", {"root": str(root)})
    return settings_store


@pytest.fixture
def lock() -> asyncio.Lock:
    return asyncio.Lock()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def deletions(
    session_factory: Sessions, store: SettingsStore, lock: asyncio.Lock, clock: Clock
) -> Deletions:
    return Deletions(session_factory, store, lambda: lock, clock=clock)


@pytest.fixture
def tools(session_factory: Sessions, store: SettingsStore, deletions: Deletions) -> HermesTools:
    fake = default_fake()
    return HermesTools(
        session_factory=session_factory,
        settings_store=store,
        metadata=lambda: fake,
        enqueue_search=Searches(),
        deletions=lambda: deletions,
    )


async def _own(session_factory: Sessions, root: Path, path: str, meta: object = RAD_1) -> int:
    folder = root / path
    folder.mkdir(parents=True)
    (folder / "01.m4b").write_bytes(b"x" * 2048)
    async with session_factory() as session:
        found = await add_edition(session, meta)  # type: ignore[arg-type]
        session.add(LibraryItem(book_id=found.book_id, path=path, file_count=1, size_bytes=2048))
        await session.commit()
        return found.book_id


async def test_the_tool_is_there_only_while_deleting_is_on(
    tools: HermesTools, store: SettingsStore
) -> None:
    assert "delete_audiobook" in {spec.name for spec in tools.available()}

    await store.update("hermes", {"deletions": False})

    assert "delete_audiobook" not in {spec.name for spec in tools.available()}
    with pytest.raises(ToolError, match="Löschen über den Agenten ist in AudioARR ausgeschaltet"):
        await tools.call("delete_audiobook", {"book_id": 1})


@pytest.mark.parametrize(
    ("days", "said"),
    [(30, "Nach 30 Tagen wird es endgültig gelöscht"), (0, "wenn jemand den Papierkorb leert")],
)
async def test_the_question_says_how_long_the_folder_stays(
    tools: HermesTools,
    store: SettingsStore,
    session_factory: Sessions,
    root: Path,
    days: int,
    said: str,
) -> None:
    await store.update("library", {"trash_days": days})
    book_id = await _own(session_factory, root, "Robert Jordan/01 Schatten")

    plan = await tools.call("delete_audiobook", {"book_id": book_id})

    assert said in plan["text"]


async def test_nothing_goes_without_the_code_and_with_it_into_the_trash(
    tools: HermesTools, session_factory: Sessions, root: Path
) -> None:
    book_id = await _own(session_factory, root, "Robert Jordan/01 Schatten")

    status = await tools.call("get_status", {"query": "Drohende Schatten"})
    assert status["book_id"] == book_id, status

    plan = await tools.call("delete_audiobook", {"book_id": book_id})

    assert plan["result"] == "confirm_needed"
    assert "„Robert Jordan/01 Schatten“" in plan["text"]
    assert "mit einer Datei" in plan["text"]
    assert (root / "Robert Jordan/01 Schatten").is_dir()

    done = await tools.call("delete_audiobook", {"book_id": book_id, "confirm": plan["confirm"]})

    assert done["result"] == "deleted"
    assert not (root / "Robert Jordan/01 Schatten").exists()
    assert (root / ".audioarr-papierkorb/Robert Jordan/01 Schatten/01.m4b").is_file()
    async with session_factory() as session:
        item = await session.scalar(select(LibraryItem))
        assert item is not None and item.is_missing
        assert item.detected["trashed"]["reason"] == "deleted"
        assert item.detected["trashed"]["by"] == "hermes"
        assert await deleted_books(session, [book_id]) == {book_id}
        events = await session.scalars(
            select(HistoryEvent.event_type).where(HistoryEvent.book_id == book_id)
        )
        assert "library.deleted" in set(events)
    # Its code worked once.
    with pytest.raises(ToolError, match=r"Nachfrage|Bestätigung"):
        await tools.call("delete_audiobook", {"book_id": book_id, "confirm": plan["confirm"]})


async def test_a_wrong_or_old_code_deletes_nothing(
    tools: HermesTools, session_factory: Sessions, root: Path, clock: Clock
) -> None:
    first = await _own(session_factory, root, "Robert Jordan/01")
    second = await _own(session_factory, root, "Robert Jordan/02", RAD_2)
    plan = await tools.call("delete_audiobook", {"book_id": first})

    with pytest.raises(ToolError):
        await tools.call("delete_audiobook", {"book_id": second, "confirm": plan["confirm"]})
    with pytest.raises(ToolError):
        await tools.call("delete_audiobook", {"book_id": first, "confirm": "0000000000000000"})
    clock.now += CONFIRM_FOR + timedelta(seconds=1)
    with pytest.raises(ToolError):
        await tools.call("delete_audiobook", {"book_id": first, "confirm": plan["confirm"]})

    assert (root / "Robert Jordan/01").is_dir()
    assert (root / "Robert Jordan/02").is_dir()


async def test_it_waits_while_the_library_is_read(
    tools: HermesTools, session_factory: Sessions, root: Path, lock: asyncio.Lock
) -> None:
    book_id = await _own(session_factory, root, "Robert Jordan/01")
    plan = await tools.call("delete_audiobook", {"book_id": book_id})

    async with lock:
        with pytest.raises(ToolError, match="gerade"):
            await tools.call("delete_audiobook", {"book_id": book_id, "confirm": plan["confirm"]})

    done = await tools.call("delete_audiobook", {"book_id": book_id, "confirm": plan["confirm"]})
    assert done["result"] == "deleted"


async def test_no_more_than_a_handful_in_an_hour(
    tools: HermesTools, session_factory: Sessions, root: Path
) -> None:
    books = [
        await _own(
            session_factory,
            root,
            f"Robert Jordan/{number}",
            RAD_1.model_copy(
                update={
                    "provider_id": f"B0LIMIT00{number}",
                    "asin": f"B0LIMIT00{number}",
                    "title": f"Band {number}",
                    "series": [],
                }
            ),
        )
        for number in range(6)
    ]
    for book_id in books[:5]:
        plan = await tools.call("delete_audiobook", {"book_id": book_id})
        await tools.call("delete_audiobook", {"book_id": book_id, "confirm": plan["confirm"]})
    plan = await tools.call("delete_audiobook", {"book_id": books[5]})

    with pytest.raises(ToolError, match="5"):
        await tools.call("delete_audiobook", {"book_id": books[5], "confirm": plan["confirm"]})

    assert (root / "Robert Jordan/5").is_dir()


async def test_a_book_that_is_not_there(tools: HermesTools, session_factory: Sessions) -> None:
    with pytest.raises(ToolError, match="999"):
        await tools.call("delete_audiobook", {"book_id": 999})
    async with session_factory() as session:
        found = await add_edition(session, RAD_1)
        await session.commit()
    with pytest.raises(ToolError, match="nicht in der Bibliothek"):
        await tools.call("delete_audiobook", {"book_id": found.book_id})
