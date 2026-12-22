"""Sorting the library through the API: dry run, move, verify, undo (UP-25, AP-250 to AP-254)."""

import json
from datetime import timedelta
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete, select

from audioarr.connections import Adapters
from audioarr.core.library.moves import MoveCode, MoveError
from audioarr.db.models import (
    Author,
    Book,
    HistoryEvent,
    Job,
    LibraryItem,
    LibraryMove,
    M4bConversion,
    Series,
)
from audioarr.db.models.m4b import M4bStatus
from audioarr.jobs.kinds import (
    LIBRARY_MOVE,
    LIBRARY_SYNC,
    LIBRARY_TAG_REQUESTERS,
    LIBRARY_VERIFY_MOVES,
)
from audioarr.jobs.library import LibrarySync
from audioarr.jobs.library_moves import LibraryMover
from audioarr.jobs.registry import JobContext, RetryLater

from ..fakes import FakeAdapters, default_fake
from ..importer.conftest import make_files

AUDIO = b"ID3" + b"\x01" * 100
WRONG_SUFFIX = "Robert Jordan/Das Rad der Zeit/01 - Drohende Schatten"
WRONG_SUFFIX_TARGET = "Robert Jordan/Das Rad der Zeit (DE)/01 - Drohende Schatten"
RIGHT = "Robert Jordan/Das Rad der Zeit (DE)/02 - Die Jagd beginnt"
LOOSE = "Ein Einzelband"
LOOSE_TARGET = "Anna Autorin/Ein Einzelband"
UNKNOWN = "Niemand/Ein unbekanntes Buch"


@pytest.fixture(autouse=True)
async def _no_worker(app: FastAPI) -> None:
    """The tests run the jobs themselves, one step at a time."""
    await app.state.job_worker.stop()
    async with app.state.session_factory() as session:
        await session.execute(delete(Job))
        await session.commit()


@pytest.fixture
def adapters() -> FakeAdapters:
    return FakeAdapters()


@pytest.fixture
def mover(app: FastAPI, adapters: FakeAdapters) -> LibraryMover:
    return LibraryMover(
        session_factory=app.state.session_factory,
        settings_store=app.state.settings_store,
        adapters=cast(Adapters, adapters),
        queue=app.state.jobs,
    )


def _metadata(title: str, asin: str, authors: tuple[str, ...] = ("Robert Jordan",)) -> str:
    return json.dumps({"title": title, "authors": list(authors), "asin": asin})


async def _read_library(
    app: FastAPI, library: Path, adapters: FakeAdapters, *, first: bool = True
) -> dict[str, Any]:
    if first:
        make_files(
            library / WRONG_SUFFIX,
            {"a.mp3": AUDIO, "metadata.json": _metadata("Drohende Schatten", "B0RAD00001")},
        )
        make_files(
            library / RIGHT,
            {"a.mp3": AUDIO, "metadata.json": _metadata("Die Jagd beginnt", "B0RAD00002")},
        )
        make_files(
            library / LOOSE,
            {
                "a.mp3": AUDIO,
                "metadata.json": _metadata("Ein Einzelband", "B0STAND001", ("Anna Autorin",)),
            },
        )
        make_files(library / UNKNOWN, {"a.mp3": AUDIO})
        await app.state.settings_store.update("library", {"root": str(library)})
    sync = LibrarySync(
        session_factory=app.state.session_factory,
        settings_store=app.state.settings_store,
        adapters=cast(Adapters, adapters),
        metadata=default_fake(),
        queue=app.state.jobs,
    )
    context = JobContext(job_id=1, kind=LIBRARY_SYNC, payload={}, attempt=1, max_attempts=2)
    result = await sync.run(context)
    assert isinstance(result, dict)
    return result


async def _item_ids(client: httpx.AsyncClient) -> dict[str, int]:
    response = await client.get("/api/v1/library/review", params={"status": "all"})
    assert response.status_code == 200, response.text
    return {item["path"]: item["library_item_id"] for item in response.json()["items"]}


async def _queued(app: FastAPI, kind: str) -> list[dict[str, Any]]:
    async with app.state.session_factory() as session:
        jobs = await session.scalars(select(Job).where(Job.kind == kind).order_by(Job.id))
        return [dict(job.payload) for job in jobs]


def _context(kind: str, payload: dict[str, Any], attempt: int = 1) -> JobContext:
    return JobContext(job_id=1, kind=kind, payload=payload, attempt=attempt, max_attempts=5)


async def test_the_dry_run_shows_what_would_happen_and_changes_nothing(
    app: FastAPI, client: httpx.AsyncClient, adapters: FakeAdapters, tmp_path: Path
) -> None:
    library = tmp_path / "books"
    await _read_library(app, library, adapters)
    ids = await _item_ids(client)
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    (downloads / "seeded.mp3").write_bytes(AUDIO)
    (library / LOOSE / "seeded.mp3").hardlink_to(downloads / "seeded.mp3")

    response = await client.post(
        "/api/v1/library/moves/plan",
        json={"item_ids": [ids[WRONG_SUFFIX], ids[LOOSE], ids[RIGHT], ids[UNKNOWN], 999]},
    )

    assert response.status_code == 200, response.text
    plan = response.json()
    assert (plan["movable"], plan["refused"]) == (2, 3)
    steps = {step["library_item_id"]: step for step in plan["steps"]}
    suffix = steps[ids[WRONG_SUFFIX]]
    assert suffix["can_move"] is True
    assert (suffix["source"], suffix["target"]) == (WRONG_SUFFIX, WRONG_SUFFIX_TARGET)
    assert suffix["create"] == [] and suffix["warnings"] == []
    loose = steps[ids[LOOSE]]
    assert loose["create"] == ["Anna Autorin"]
    assert loose["linked_files"] == 1
    assert [note["code"] for note in loose["warnings"]] == ["linked_files"]
    assert [note["code"] for note in steps[ids[RIGHT]]["problems"]] == ["not_proposed"]
    assert [note["code"] for note in steps[ids[UNKNOWN]]["problems"]] == ["not_proposed"]
    assert [note["code"] for note in steps[999]["problems"]] == ["not_proposed"]
    assert (library / WRONG_SUFFIX).is_dir() and not (library / "Anna Autorin").exists()
    assert await _queued(app, LIBRARY_MOVE) == []


async def test_a_run_moves_the_books_and_follows_in_the_database(
    app: FastAPI,
    client: httpx.AsyncClient,
    adapters: FakeAdapters,
    mover: LibraryMover,
    tmp_path: Path,
) -> None:
    library = tmp_path / "books"
    await _read_library(app, library, adapters)
    ids = await _item_ids(client)
    inode = (library / WRONG_SUFFIX).stat().st_ino

    response = await client.post(
        "/api/v1/library/moves", json={"item_ids": [ids[WRONG_SUFFIX], ids[LOOSE], ids[RIGHT]]}
    )

    assert response.status_code == 202, response.text
    run = response.json()
    assert run["total"] == 2 and run["counts"] == {"pending": 2}
    assert run["finished_at"] is None
    assert [step["library_item_id"] for step in run["refused"]] == [ids[RIGHT]]
    assert await _queued(app, LIBRARY_MOVE) == [{"run_id": run["run_id"]}]
    # Nothing moved before the job runs.
    assert (library / WRONG_SUFFIX).is_dir()

    result = await mover.run(_context(LIBRARY_MOVE, {"run_id": run["run_id"]}))

    assert result is not None and result["done"] == 2
    assert (library / WRONG_SUFFIX_TARGET).stat().st_ino == inode
    assert not (library / "Robert Jordan/Das Rad der Zeit").exists()
    assert (library / LOOSE_TARGET / "a.mp3").is_file()
    async with app.state.session_factory() as session:
        item = await session.get(LibraryItem, ids[WRONG_SUFFIX])
        assert item is not None and item.path == WRONG_SUFFIX_TARGET
        series = await session.scalar(select(Series).where(Series.name == "Das Rad der Zeit"))
        assert series is not None and series.folder_name == "Das Rad der Zeit (DE)"
        book = await session.get(Book, item.book_id)
        assert book is not None and book.folder_name == "01 - Drohende Schatten"
        author = await session.scalar(select(Author).where(Author.name == "Anna Autorin"))
        assert author is not None and author.folder_name == "Anna Autorin"
        events = list(
            await session.scalars(
                select(HistoryEvent.message).where(HistoryEvent.event_type == "library.moved")
            )
        )
        assert f"Verschoben: {WRONG_SUFFIX} → {WRONG_SUFFIX_TARGET}" in events
    # Checked again: both books are where they belong now.
    review = (await client.get("/api/v1/library/review")).json()
    assert review["summary"]["misplaced"] == 0
    # Audiobookshelf is not set up here.
    detail = (await client.get(f"/api/v1/library/moves/runs/{run['run_id']}")).json()
    assert {move["abs_state"] for move in detail["moves"]} == {"not_checked"}
    assert detail["counts"] == {"done": 2} and detail["finished_at"] is not None
    moved = next(move for move in detail["moves"] if move["from_path"] == WRONG_SUFFIX)
    assert moved["removed_dirs"] == ["Robert Jordan/Das Rad der Zeit"]
    loose = next(move for move in detail["moves"] if move["from_path"] == LOOSE)
    assert loose["created_dirs"] == ["Anna Autorin"]


async def test_audiobookshelf_keeps_the_item_after_the_move(
    app: FastAPI,
    client: httpx.AsyncClient,
    adapters: FakeAdapters,
    mover: LibraryMover,
    tmp_path: Path,
) -> None:
    await app.state.settings_store.update(
        "audiobookshelf",
        {"url": "http://abs.test", "token": "secret-token", "library_id": "lib-books"},
    )
    shown = adapters.fake_library.show(WRONG_SUFFIX, title="Drohende Schatten")
    adapters.fake_library.show(LOOSE, title="Ein Einzelband")
    library = tmp_path / "books"
    await _read_library(app, library, adapters)
    ids = await _item_ids(client)
    run = (
        await client.post(
            "/api/v1/library/moves", json={"item_ids": [ids[WRONG_SUFFIX], ids[LOOSE]]}
        )
    ).json()
    await mover.run(_context(LIBRARY_MOVE, {"run_id": run["run_id"]}))
    [payload] = await _queued(app, LIBRARY_VERIFY_MOVES)

    with pytest.raises(RetryLater):
        await mover.verify(_context(LIBRARY_VERIFY_MOVES, payload))
    assert adapters.fake_library.scans == ["lib-books"]

    # The scan found the first folder again by its inode, the other one not yet.
    del adapters.fake_library.items[WRONG_SUFFIX]
    adapters.fake_library.items[WRONG_SUFFIX_TARGET] = shown.model_copy(
        update={"rel_path": WRONG_SUFFIX_TARGET}
    )
    with pytest.raises(RetryLater):
        await mover.verify(_context(LIBRARY_VERIFY_MOVES, payload))

    # Ten minutes later, the second one is given up.
    since = (await client.get(f"/api/v1/library/moves/runs/{run['run_id']}")).json()["created_at"]
    late = {**payload, "since": _minus(since, timedelta(minutes=11))}
    result = await mover.verify(_context(LIBRARY_VERIFY_MOVES, late))

    assert result is not None and (result["kept"], result["not_found"]) == (1, 1)
    detail = (await client.get(f"/api/v1/library/moves/runs/{run['run_id']}")).json()
    states = {move["from_path"]: move["abs_state"] for move in detail["moves"]}
    assert states == {WRONG_SUFFIX: "kept", LOOSE: "not_found"}


async def test_a_new_item_in_audiobookshelf_gets_its_tags_again(
    app: FastAPI,
    client: httpx.AsyncClient,
    adapters: FakeAdapters,
    mover: LibraryMover,
    tmp_path: Path,
) -> None:
    await app.state.settings_store.update(
        "audiobookshelf",
        {"url": "http://abs.test", "token": "secret-token", "library_id": "lib-books"},
    )
    shown = adapters.fake_library.show(WRONG_SUFFIX, title="Drohende Schatten")
    await _read_library(app, tmp_path / "books", adapters)
    ids = await _item_ids(client)
    run = (
        await client.post("/api/v1/library/moves", json={"item_ids": [ids[WRONG_SUFFIX]]})
    ).json()
    await mover.run(_context(LIBRARY_MOVE, {"run_id": run["run_id"]}))
    [payload] = await _queued(app, LIBRARY_VERIFY_MOVES)
    with pytest.raises(RetryLater):
        await mover.verify(_context(LIBRARY_VERIFY_MOVES, payload))
    before = await _queued(app, LIBRARY_TAG_REQUESTERS)

    # Audiobookshelf made a new item of the moved folder, without the old item's tags.
    del adapters.fake_library.items[WRONG_SUFFIX]
    adapters.fake_library.items[WRONG_SUFFIX_TARGET] = shown.model_copy(
        update={"id": "li_new", "rel_path": WRONG_SUFFIX_TARGET}
    )
    result = await mover.verify(_context(LIBRARY_VERIFY_MOVES, payload))

    assert result is not None and result["new_item"] == 1
    async with app.state.session_factory() as session:
        item = await session.get(LibraryItem, ids[WRONG_SUFFIX])
        assert item is not None and item.abs_item_id == "li_new" and item.book_id is not None
        book_id = item.book_id
    assert await _queued(app, LIBRARY_TAG_REQUESTERS) == [*before, {"book_ids": [book_id]}]


def _minus(iso: str, delta: timedelta) -> str:
    from datetime import datetime

    return (datetime.fromisoformat(iso.replace("Z", "+00:00")) - delta).isoformat()


async def test_a_run_can_be_undone(
    app: FastAPI,
    client: httpx.AsyncClient,
    adapters: FakeAdapters,
    mover: LibraryMover,
    tmp_path: Path,
) -> None:
    library = tmp_path / "books"
    await _read_library(app, library, adapters)
    ids = await _item_ids(client)
    run = (
        await client.post(
            "/api/v1/library/moves", json={"item_ids": [ids[WRONG_SUFFIX], ids[LOOSE]]}
        )
    ).json()
    await mover.run(_context(LIBRARY_MOVE, {"run_id": run["run_id"]}))

    response = await client.post(f"/api/v1/library/moves/runs/{run['run_id']}/undo", json={})

    assert response.status_code == 202, response.text
    back = response.json()
    assert back["undo"] is True and back["total"] == 2
    assert {(m["from_path"], m["to_path"]) for m in back["moves"]} == {
        (WRONG_SUFFIX_TARGET, WRONG_SUFFIX),
        (LOOSE_TARGET, LOOSE),
    }
    await mover.run(_context(LIBRARY_MOVE, {"run_id": back["run_id"]}))

    assert (library / WRONG_SUFFIX / "a.mp3").is_file()
    assert (library / LOOSE / "a.mp3").is_file()
    assert not (library / "Anna Autorin").exists()
    original = (await client.get(f"/api/v1/library/moves/runs/{run['run_id']}")).json()
    assert original["counts"] == {"undone": 2} and original["can_undo"] == 0
    runs = (await client.get("/api/v1/library/moves/runs")).json()
    assert runs["total"] == 2
    assert [r["run_id"] for r in runs["runs"]] == [back["run_id"], run["run_id"]]
    # Nothing left to take back.
    again = await client.post(f"/api/v1/library/moves/runs/{run['run_id']}/undo", json={})
    assert again.status_code == 409


async def test_busy_books_are_not_moved(
    app: FastAPI,
    client: httpx.AsyncClient,
    adapters: FakeAdapters,
    mover: LibraryMover,
    tmp_path: Path,
) -> None:
    library = tmp_path / "books"
    await _read_library(app, library, adapters)
    ids = await _item_ids(client)
    async with app.state.session_factory() as session:
        session.add(
            M4bConversion(library_item_id=ids[LOOSE], abs_item_id="li_9", status=M4bStatus.ENCODING)
        )
        await session.commit()

    plan = (await client.post("/api/v1/library/moves/plan", json={"item_ids": [ids[LOOSE]]})).json()
    assert [note["code"] for note in plan["steps"][0]["problems"]] == ["busy"]
    refused = await client.post("/api/v1/library/moves", json={"item_ids": [ids[LOOSE]]})
    assert refused.status_code == 409

    # Started before the conversion: the run checks again right before the rename.
    run = (
        await client.post("/api/v1/library/moves", json={"item_ids": [ids[WRONG_SUFFIX]]})
    ).json()
    async with app.state.session_factory() as session:
        session.add(
            M4bConversion(
                library_item_id=ids[WRONG_SUFFIX], abs_item_id="li_8", status=M4bStatus.PENDING
            )
        )
        await session.commit()
    await mover.run(_context(LIBRARY_MOVE, {"run_id": run["run_id"]}))

    detail = (await client.get(f"/api/v1/library/moves/runs/{run['run_id']}")).json()
    assert detail["moves"][0]["status"] == "failed"
    assert detail["moves"][0]["error_code"] == "busy"
    assert (library / WRONG_SUFFIX).is_dir()


async def test_a_failed_rename_leaves_the_book_where_it_was(
    app: FastAPI, client: httpx.AsyncClient, adapters: FakeAdapters, tmp_path: Path
) -> None:
    library = tmp_path / "books"
    await _read_library(app, library, adapters)
    ids = await _item_ids(client)

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise MoveError(MoveCode.OTHER_FILESYSTEM, WRONG_SUFFIX_TARGET)

    mover = LibraryMover(
        session_factory=app.state.session_factory,
        settings_store=app.state.settings_store,
        adapters=cast(Adapters, adapters),
        queue=app.state.jobs,
        mover=refuse,  # type: ignore[arg-type]
    )
    run = (
        await client.post("/api/v1/library/moves", json={"item_ids": [ids[WRONG_SUFFIX]]})
    ).json()
    await mover.run(_context(LIBRARY_MOVE, {"run_id": run["run_id"]}))

    detail = (await client.get(f"/api/v1/library/moves/runs/{run['run_id']}")).json()
    assert detail["moves"][0]["status"] == "failed"
    assert detail["moves"][0]["error_code"] == "other_filesystem"
    async with app.state.session_factory() as session:
        item = await session.get(LibraryItem, ids[WRONG_SUFFIX])
        assert item is not None and item.path == WRONG_SUFFIX
    assert await _queued(app, LIBRARY_VERIFY_MOVES) == []


async def test_a_move_interrupted_by_a_restart_is_finished_from_the_disk(
    app: FastAPI,
    client: httpx.AsyncClient,
    adapters: FakeAdapters,
    mover: LibraryMover,
    tmp_path: Path,
) -> None:
    library = tmp_path / "books"
    await _read_library(app, library, adapters)
    ids = await _item_ids(client)
    run = (
        await client.post(
            "/api/v1/library/moves", json={"item_ids": [ids[WRONG_SUFFIX], ids[LOOSE]]}
        )
    ).json()
    # The rename of the first book happened, then the process stopped.
    (library / WRONG_SUFFIX).rename(library / WRONG_SUFFIX_TARGET)
    async with app.state.session_factory() as session:
        for move in await session.scalars(select(LibraryMove)):
            move.status = "moving"
        await session.commit()

    await mover.run(_context(LIBRARY_MOVE, {"run_id": run["run_id"]}))

    detail = (await client.get(f"/api/v1/library/moves/runs/{run['run_id']}")).json()
    assert detail["counts"] == {"done": 2}
    assert (library / LOOSE_TARGET).is_dir()
    async with app.state.session_factory() as session:
        item = await session.get(LibraryItem, ids[WRONG_SUFFIX])
        assert item is not None and item.path == WRONG_SUFFIX_TARGET


async def test_new_folders_are_sorted_by_themselves_when_switched_on(
    app: FastAPI,
    client: httpx.AsyncClient,
    adapters: FakeAdapters,
    mover: LibraryMover,
    tmp_path: Path,
) -> None:
    library = tmp_path / "books"
    await app.state.settings_store.update("library", {"auto_sort_new": True})

    result = await _read_library(app, library, adapters)

    assert result["auto_sort"]["queued"] == 2
    [payload] = await _queued(app, LIBRARY_MOVE)
    await mover.run(_context(LIBRARY_MOVE, payload))
    assert (library / WRONG_SUFFIX_TARGET).is_dir()
    assert (library / LOOSE_TARGET).is_dir()
    runs = (await client.get("/api/v1/library/moves/runs")).json()["runs"]
    assert runs[0]["auto"] is True and runs[0]["requested_by"] == "automatisch"

    # The next reading finds nothing more to do.
    again = await _read_library(app, library, adapters, first=False)
    assert again["auto_sort"] == {"queued": 0}


async def test_unknown_runs_are_not_found(client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/v1/library/moves/runs/nope")).status_code == 404
    undo = await client.post("/api/v1/library/moves/runs/nope/undo", json={})
    assert undo.status_code == 404
    assert (
        await client.post("/api/v1/library/moves/plan", json={"item_ids": []})
    ).status_code == 422
