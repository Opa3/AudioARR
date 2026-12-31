"""The job that empties the trash, and what the page shows afterwards."""

from datetime import datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from audioarr.core.library.deletion import was_deleted
from audioarr.core.types import Language
from audioarr.db.base import utcnow
from audioarr.db.models import Book, HistoryEvent, LibraryItem
from audioarr.jobs.registry import JobContext
from audioarr.jobs.trash import EMPTY_TRASH, TrashEmptier

from ..importer.conftest import make_files

AUDIO = b"ID3" + b"\x01" * 100
FOLDER = "Autore/Un libro"


@pytest.fixture
async def library(app: FastAPI, tmp_path: Path) -> Path:
    await app.state.job_worker.stop()
    root = tmp_path / "books"
    make_files(root / FOLDER, {"a.mp3": AUDIO})
    await app.state.settings_store.update("library", {"root": str(root)})
    return root


async def _add(app: FastAPI, *, book: bool = False) -> int:
    async with app.state.session_factory() as session:
        item = LibraryItem(path=FOLDER, file_count=1, size_bytes=104)
        if book:
            row = Book(title="Un libro", language=Language.DE)
            session.add(row)
            await session.flush()
            item.book_id = row.id
        session.add(item)
        await session.commit()
        return item.id


async def _empty(app: FastAPI, *, after: timedelta) -> dict[str, object]:
    def later() -> datetime:
        return utcnow() + after

    emptier = TrashEmptier(
        session_factory=app.state.session_factory,
        settings_store=app.state.settings_store,
        lock=app.state.library_mover.lock,
        clock=later,
    )
    context = JobContext(job_id=1, kind=EMPTY_TRASH, payload={}, attempt=1, max_attempts=1)
    result = await emptier.run(context)
    assert isinstance(result, dict)
    return result


async def _listed(client: httpx.AsyncClient) -> list[int]:
    return [entry["id"] for entry in (await client.get("/api/v1/inventory/trash")).json()]


async def test_after_thirty_days_the_folder_is_gone_and_cannot_be_brought_back(
    client: httpx.AsyncClient, app: FastAPI, library: Path
) -> None:
    item_id = await _add(app)
    assert (await client.post(f"/api/v1/inventory/items/{item_id}/trash")).status_code == 200

    assert (await _empty(app, after=timedelta(days=29)))["removed"] == 0
    assert await _listed(client) == [item_id]

    assert (await _empty(app, after=timedelta(days=31)))["removed"] == 1

    assert not (library / ".audioarr-papierkorb" / FOLDER).exists()
    assert await _listed(client) == []
    response = await client.post(f"/api/v1/inventory/trash/{item_id}/restore")
    assert response.status_code == 404
    assert "endgültig gelöscht" in response.json()["detail"]
    async with app.state.session_factory() as session:
        events = list(
            await session.scalars(
                select(HistoryEvent).where(HistoryEvent.event_type == "library.trash_emptied")
            )
        )
    assert [event.data["folders"] for event in events] == [[f".audioarr-papierkorb/{FOLDER}"]]


async def test_a_deleted_book_stays_deleted_after_the_trash_is_emptied(
    client: httpx.AsyncClient, app: FastAPI, library: Path
) -> None:
    item_id = await _add(app, book=True)
    deletions = app.state.deletions
    async with app.state.session_factory() as session:
        item = await session.get(LibraryItem, item_id)
        assert item is not None
        book_id = item.book_id
    assert book_id is not None
    plan = await deletions.plan(book_id, by="admin")
    await deletions.delete(book_id, confirm=plan.confirm, by="admin")

    await _empty(app, after=timedelta(days=31))

    assert await _listed(client) == []
    async with app.state.session_factory() as session:
        assert await was_deleted(session, book_id)


async def test_a_folder_emptied_by_hand_leaves_the_list(
    client: httpx.AsyncClient, app: FastAPI, library: Path
) -> None:
    item_id = await _add(app)
    await client.post(f"/api/v1/inventory/items/{item_id}/trash")
    (library / ".audioarr-papierkorb" / FOLDER / "a.mp3").unlink()
    (library / ".audioarr-papierkorb" / FOLDER).rmdir()

    assert (await _empty(app, after=timedelta()))["removed"] == 0

    assert await _listed(client) == []


async def test_with_zero_days_the_trash_is_never_emptied(
    client: httpx.AsyncClient, app: FastAPI, library: Path
) -> None:
    await app.state.settings_store.update("library", {"trash_days": 0})
    item_id = await _add(app)
    await client.post(f"/api/v1/inventory/items/{item_id}/trash")

    assert (await _empty(app, after=timedelta(days=400)))["removed"] == 0

    assert (library / ".audioarr-papierkorb" / FOLDER / "a.mp3").is_file()
    assert await _listed(client) == [item_id]


async def test_the_job_runs_on_its_own_every_day(app: FastAPI) -> None:
    recurring = {entry.name: entry for entry in app.state.job_registry.recurring}

    assert recurring[EMPTY_TRASH].interval == timedelta(days=1)
    assert recurring[EMPTY_TRASH].run_at_start
