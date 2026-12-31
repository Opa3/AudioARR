import json
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete, select

from audioarr.connections import Adapters
from audioarr.core.library import unsold
from audioarr.db.base import utcnow
from audioarr.db.models import Job, JobStatus, LibraryItem
from audioarr.jobs.kinds import LIBRARY_LOOKUP, LIBRARY_SYNC
from audioarr.jobs.library import LibrarySync
from audioarr.jobs.registry import JobContext

from ..fakes import FakeAdapters, FakeMetadata, default_fake
from ..importer.conftest import make_files

AUDIO = b"ID3" + b"\x01" * 100


@pytest.fixture(autouse=True)
async def _no_scheduled_runs(app: FastAPI) -> None:
    """The run at start may or may not be queued yet. These tests start from none."""
    async with app.state.session_factory() as session:
        await session.execute(delete(Job).where(Job.kind == LIBRARY_SYNC))
        await session.commit()


async def _read_library(app: FastAPI, tmp_path: Path) -> dict[str, Any]:
    """Read a small library with an in-memory Audible and keep the result as a finished run."""
    library = tmp_path / "books"
    make_files(
        library / "Robert Jordan/Das Rad der Zeit/01 - Drohende Schatten",
        {
            "a.mp3": AUDIO,
            "metadata.json": json.dumps({"title": "Drohende Schatten", "asin": "B0RAD00001"}),
        },
    )
    make_files(
        library / "Robert Jordan/Das Rad der Zeit/03 - Die Hoffnung des Drachen", {"a.mp3": AUDIO}
    )
    make_files(library / "Niemand/Ein unbekanntes Buch", {"a.mp3": AUDIO})
    make_files(library, {"lose.mp3": AUDIO})
    await app.state.settings_store.update("library", {"root": str(library)})
    sync = LibrarySync(
        session_factory=app.state.session_factory,
        settings_store=app.state.settings_store,
        adapters=cast(Adapters, FakeAdapters()),
        metadata=default_fake(),
        queue=app.state.jobs,
    )
    context = JobContext(job_id=1, kind=LIBRARY_SYNC, payload={}, attempt=1, max_attempts=2)
    result = await sync.run(context)
    assert isinstance(result, dict)
    now = utcnow()
    async with app.state.session_factory() as session:
        session.add(
            Job(
                kind=LIBRARY_SYNC,
                payload={},
                status=JobStatus.SUCCEEDED,
                result=result,
                started_at=now,
                finished_at=now,
            )
        )
        await session.commit()
    return result


async def test_reading_is_queued_once(client: httpx.AsyncClient) -> None:
    response = await client.post("/api/v1/inventory/scan")

    assert response.status_code == 202, response.text
    run = response.json()
    assert (run["status"], run["manual"], run["summary"]) == ("queued", True, None)
    again = (await client.post("/api/v1/inventory/scan")).json()
    assert again["job_id"] == run["job_id"]

    state = (await client.get("/api/v1/inventory")).json()
    assert state["running"] is True
    assert state["last_run"] is None
    assert state["present"] == 0


async def test_state_after_a_run(client: httpx.AsyncClient, app: FastAPI, tmp_path: Path) -> None:
    await _read_library(app, tmp_path)

    state = (await client.get("/api/v1/inventory")).json()

    assert (state["present"], state["linked"], state["managed"], state["missing"]) == (3, 2, 0, 0)
    assert state["running"] is False
    summary = state["last_run"]["summary"]
    assert (summary["books"], summary["added"], summary["unmatched"]) == (3, 3, 1)
    assert summary["audiobookshelf"] == "nicht eingerichtet"
    assert summary["issues"] == [
        {
            "code": "loose_audio_file",
            "text": "Audiodatei direkt im Bibliotheksordner",
            "rel_path": "lose.mp3",
            "detail": "",
        }
    ]


async def test_gaps_and_unmatched_folders(
    client: httpx.AsyncClient, app: FastAPI, tmp_path: Path
) -> None:
    await _read_library(app, tmp_path)

    gaps = (await client.get("/api/v1/inventory/gaps")).json()

    [series] = gaps
    assert (series["name"], series["language"], series["author"]) == (
        "Das Rad der Zeit",
        "de",
        "Robert Jordan",
    )
    assert (series["owned"], series["wished"]) == (2, 0)
    assert [(volume["position"], volume["title"]) for volume in series["missing"]] == [
        ("2", "Die Jagd beginnt")
    ]
    assert series["volumes_checked_at"] is not None
    assert (await client.get("/api/v1/inventory/gaps", params={"language": "en"})).json() == []

    # Wishing the gap: the series wish asks for exactly the missing volume.
    wish = await client.post("/api/v1/wishes", json={"series_id": series["series_id"]})
    assert wish.status_code == 201, wish.text
    assert (await client.get("/api/v1/inventory/gaps")).json() == []
    complete = (await client.get("/api/v1/inventory/gaps", params={"complete": True})).json()
    assert complete[0]["wished"] == 1

    unmatched = (await client.get("/api/v1/inventory/unmatched")).json()
    assert [(item["path"], item["title"], item["authors"]) for item in unmatched] == [
        ("Niemand/Ein unbekanntes Buch", "Ein unbekanntes Buch", ["Niemand"])
    ]


async def test_inventory_needs_a_login(anonymous_client: httpx.AsyncClient) -> None:
    assert (await anonymous_client.get("/api/v1/inventory")).status_code == 401
    assert (await anonymous_client.post("/api/v1/inventory/scan")).status_code == 401


async def test_link_a_folder_by_hand(
    client: httpx.AsyncClient, app: FastAPI, tmp_path: Path, metadata: FakeMetadata
) -> None:
    await _read_library(app, tmp_path)
    [folder] = (await client.get("/api/v1/inventory/unmatched")).json()
    wish = await client.post("/api/v1/wishes", json={"edition_asin": "B0STAND001"})
    assert wish.status_code == 201, wish.text

    response = await client.post(
        f"/api/v1/inventory/items/{folder['id']}/link", json={"edition_asin": "B0STAND001"}
    )

    assert response.status_code == 200, response.text
    linked = response.json()
    assert linked["book_id"] == wish.json()["book"]["id"]
    assert linked["wishes_fulfilled"] == [wish.json()["id"]]
    assert (await client.get("/api/v1/inventory/unmatched")).json() == []
    fulfilled = (await client.get(f"/api/v1/wishes/{wish.json()['id']}")).json()
    assert fulfilled["status"] == "fulfilled"
    history = (await client.get("/api/v1/history", params={"event_type": "library."})).json()
    assert [(event["event_type"], event["actor"]) for event in history] == [
        ("library.linked", "user:api")
    ]


async def test_link_refuses_unknown_books(
    client: httpx.AsyncClient, app: FastAPI, tmp_path: Path, metadata: FakeMetadata
) -> None:
    await _read_library(app, tmp_path)
    [folder] = (await client.get("/api/v1/inventory/unmatched")).json()
    url = f"/api/v1/inventory/items/{folder['id']}/link"

    assert (await client.post(url, json={"book_id": 999})).status_code == 404
    assert (await client.post(url, json={"edition_asin": "B0NOTHERE1"})).status_code == 404
    assert (await client.post(url, json={})).status_code == 422
    assert (
        await client.post("/api/v1/inventory/items/999/link", json={"book_id": 1})
    ).status_code == 404


async def test_looking_up_all_asins_now(
    client: httpx.AsyncClient, app: FastAPI, tmp_path: Path
) -> None:
    await app.state.job_worker.stop()
    library = tmp_path / "books"
    make_files(
        library / "Jemand/Ein Buch",
        {"a.mp3": AUDIO, "metadata.json": json.dumps({"title": "x", "asin": "B0NOTHERE1"})},
    )
    await app.state.settings_store.update("library", {"root": str(library)})
    sync = LibrarySync(
        session_factory=app.state.session_factory,
        settings_store=app.state.settings_store,
        adapters=cast(Adapters, FakeAdapters()),
        metadata=default_fake(),
        queue=app.state.jobs,
    )
    await sync.run(JobContext(job_id=1, kind=LIBRARY_SYNC, payload={}, attempt=1, max_attempts=2))

    state = (await client.get("/api/v1/inventory/unmatched/lookup")).json()
    idle = {"auto_match": True, "open": 1, "ai_running": False}
    assert state == {"pending": 0, "failed": 1, "running": False, "last": None, **idle}

    response = await client.post("/api/v1/inventory/unmatched/lookup", json={})

    assert response.status_code == 202, response.text
    assert response.json() == {"pending": 1, "failed": 0, "running": True, "last": None, **idle}
    again = await client.post("/api/v1/inventory/unmatched/lookup", json={"retry_failed": False})
    assert again.json()["running"] is True
    async with app.state.session_factory() as session:
        jobs = list(await session.scalars(select(Job).where(Job.kind == LIBRARY_LOOKUP)))
        assert len(jobs) == 1
        now = utcnow()
        jobs[0].status = JobStatus.SUCCEEDED
        jobs[0].finished_at = now
        jobs[0].result = {"looked_up": 1, "linked": 0, "remaining": 0, "stopped": None}
        await session.commit()

    last = (await client.get("/api/v1/inventory/unmatched/lookup")).json()
    assert last["running"] is False
    assert (last["last"]["looked_up"], last["last"]["linked"], last["last"]["stopped"]) == (
        1,
        0,
        None,
    )


async def test_a_folder_in_another_language_goes_to_the_trash_and_back(
    client: httpx.AsyncClient, app: FastAPI, tmp_path: Path
) -> None:
    await app.state.job_worker.stop()
    library = tmp_path / "books"
    foreign = "Autore/Un libro"
    make_files(
        library / foreign,
        {"a.mp3": AUDIO, "metadata.json": json.dumps({"title": "Un libro", "asin": "B0FOREIGN1"})},
    )
    make_files(library / "Niemand/Ein unbekanntes Buch", {"a.mp3": AUDIO})
    await app.state.settings_store.update("library", {"root": str(library)})
    sync = LibrarySync(
        session_factory=app.state.session_factory,
        settings_store=app.state.settings_store,
        adapters=cast(Adapters, FakeAdapters()),
        metadata=default_fake(),
        queue=app.state.jobs,
    )
    await sync.run(JobContext(job_id=1, kind=LIBRARY_SYNC, payload={}, attempt=1, max_attempts=2))

    every = (await client.get("/api/v1/inventory/unmatched")).json()
    only = (await client.get("/api/v1/inventory/unmatched", params={"other_language": True})).json()
    assert {entry["path"] for entry in every} == {foreign, "Niemand/Ein unbekanntes Buch"}
    assert [(entry["path"], entry["other_language"], entry["asin"]) for entry in only] == [
        (foreign, True, None)  # the wrong ASIN is not offered for linking
    ]
    reasons = {entry["path"]: entry["open_reason"] for entry in every}
    assert reasons == {foreign: None, "Niemand/Ein unbekanntes Buch": unsold.LANGUAGE_UNKNOWN}
    item_id = only[0]["id"]

    response = await client.post(f"/api/v1/inventory/items/{item_id}/trash")

    assert response.status_code == 200, response.text
    trashed = response.json()
    assert trashed["trash_path"] == f".audioarr-papierkorb/{foreign}"
    assert trashed["trashed_by"] == "api"  # the test client logs in with the API key
    assert not (library / foreign).exists()
    assert not (library / "Autore").exists()  # empty author folder removed
    assert (library / ".audioarr-papierkorb/.ignore").is_file()
    assert (library / ".audioarr-papierkorb" / foreign / "a.mp3").is_file()
    assert [
        entry["path"] for entry in (await client.get("/api/v1/inventory/unmatched")).json()
    ] == ["Niemand/Ein unbekanntes Buch"]
    assert [entry["id"] for entry in (await client.get("/api/v1/inventory/trash")).json()] == [
        item_id
    ]
    # The next reading of the library does not find it in the trash.
    await sync.run(JobContext(job_id=2, kind=LIBRARY_SYNC, payload={}, attempt=1, max_attempts=2))
    assert len((await client.get("/api/v1/inventory/trash")).json()) == 1

    restored = await client.post(f"/api/v1/inventory/trash/{item_id}/restore")

    assert restored.status_code == 200, restored.text
    assert restored.json()["path"] == foreign
    assert (library / foreign / "a.mp3").is_file()
    assert (await client.get("/api/v1/inventory/trash")).json() == []
    assert (await client.post(f"/api/v1/inventory/trash/{item_id}/restore")).status_code == 404


async def test_only_folders_without_a_book_go_to_the_trash(
    client: httpx.AsyncClient, app: FastAPI, tmp_path: Path
) -> None:
    await app.state.job_worker.stop()
    await _read_library(app, tmp_path)
    async with app.state.session_factory() as session:
        linked = await session.scalar(select(LibraryItem).where(LibraryItem.book_id.is_not(None)))
        assert linked is not None

    response = await client.post(f"/api/v1/inventory/items/{linked.id}/trash")

    assert response.status_code == 409
    assert response.json()["detail"] == "Nur Ordner ohne Buch können in den Papierkorb"
    assert (await client.post("/api/v1/inventory/items/999/trash")).status_code == 404
