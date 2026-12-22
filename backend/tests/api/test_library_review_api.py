"""Checking the library against the name templates through the API (UP-24, AP-242/243)."""

import json
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete, select

from audioarr.connections import Adapters
from audioarr.core.catalog import add_edition
from audioarr.core.library.inventory import link_by_hand
from audioarr.db.models import Job, LibraryItem
from audioarr.jobs.kinds import LIBRARY_SYNC
from audioarr.jobs.library import LibrarySync
from audioarr.jobs.registry import JobContext

from ..fakes import STANDALONE, FakeAdapters, FakeMetadata, default_fake, edition
from ..importer.conftest import make_files

AUDIO = b"ID3" + b"\x01" * 100
WRONG_SUFFIX = "Robert Jordan/Das Rad der Zeit/01 - Drohende Schatten"
RIGHT = "Robert Jordan/Das Rad der Zeit (DE)/02 - Die Jagd beginnt"
LOOSE = "Ein Einzelband"
UNKNOWN = "Niemand/Ein unbekanntes Buch"
OHNE_ALLES = edition("B0OHNE0001", "Ohne alles", authors=("Anna Autorin",), narrators=())


@pytest.fixture(autouse=True)
async def _no_scheduled_runs(app: FastAPI) -> None:
    async with app.state.session_factory() as session:
        await session.execute(delete(Job).where(Job.kind == LIBRARY_SYNC))
        await session.commit()


def _metadata(title: str, asin: str, authors: tuple[str, ...] = ("Robert Jordan",)) -> str:
    return json.dumps({"title": title, "authors": list(authors), "asin": asin})


async def _read_library(app: FastAPI, tmp_path: Path) -> dict[str, Any]:
    library = tmp_path / "books"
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
        adapters=cast(Adapters, FakeAdapters()),
        metadata=default_fake(),
        queue=app.state.jobs,
    )
    context = JobContext(job_id=1, kind=LIBRARY_SYNC, payload={}, attempt=1, max_attempts=2)
    result = await sync.run(context)
    assert isinstance(result, dict)
    return result


async def test_reading_the_library_checks_where_each_book_belongs(
    app: FastAPI, client: httpx.AsyncClient, tmp_path: Path
) -> None:
    result = await _read_library(app, tmp_path)

    assert result["review"]["checked"] == 4
    assert (result["review"]["ok"], result["review"]["misplaced"]) == (1, 2)
    assert result["review"]["unidentified"] == 1

    response = await client.get("/api/v1/library/review")

    assert response.status_code == 200, response.text
    page = response.json()
    summary = page["summary"]
    assert (summary["ok"], summary["misplaced"], summary["sure"]) == (1, 2, 2)
    assert (summary["unidentified"], summary["new"]) == (1, 4)
    assert summary["by_code"] == {
        "language_suffix": 1,
        "no_author_folder": 1,
        "unidentified": 1,
    }
    assert summary["checked_at"] is not None
    items = {item["path"]: item for item in page["items"]}
    assert set(items) == {WRONG_SUFFIX, LOOSE, UNKNOWN}
    suffix = items[WRONG_SUFFIX]
    assert suffix["status"] == "misplaced" and suffix["sure"] is True
    assert suffix["expected_path"] == "Robert Jordan/Das Rad der Zeit (DE)/01 - Drohende Schatten"
    assert suffix["findings"] == [{"code": "language_suffix", "detail": "Das Rad der Zeit"}]
    assert suffix["identity"]["source"] == "catalog"
    assert suffix["identity"]["series"] == "Das Rad der Zeit"
    assert suffix["new"] is True and suffix["managed"] is False
    assert items[LOOSE]["expected_path"] == "Anna Autorin/Ein Einzelband"
    assert items[UNKNOWN]["status"] == "unidentified"
    assert items[UNKNOWN]["expected_path"] is None and items[UNKNOWN]["identity"] is None


async def test_the_list_can_be_filtered(
    app: FastAPI, client: httpx.AsyncClient, tmp_path: Path
) -> None:
    await _read_library(app, tmp_path)

    async def paths(**params: str) -> list[str]:
        response = await client.get("/api/v1/library/review", params=params)
        assert response.status_code == 200, response.text
        return [item["path"] for item in response.json()["items"]]

    assert await paths(status="ok") == [RIGHT]
    assert await paths(status="all") == sorted([WRONG_SUFFIX, RIGHT, LOOSE, UNKNOWN], key=str.lower)
    assert await paths(code="no_author_folder") == [LOOSE]
    assert await paths(status="misplaced", q="rad der zeit") == [WRONG_SUFFIX]
    assert await paths(status="unidentified") == [UNKNOWN]
    assert await paths(sure="false") == [UNKNOWN]
    assert await paths(new="true", status="ok") == [RIGHT]


async def test_a_book_left_as_it_is_stays_hidden_until_the_proposal_changes(
    app: FastAPI, client: httpx.AsyncClient, tmp_path: Path
) -> None:
    await _read_library(app, tmp_path)
    items = (await client.get("/api/v1/library/review")).json()["items"]
    item_id = next(item["library_item_id"] for item in items if item["path"] == WRONG_SUFFIX)

    response = await client.post(f"/api/v1/library/review/{item_id}/ignore", json={"ignored": True})

    assert response.status_code == 200, response.text
    assert response.json()["ignored"] is True
    page = (await client.get("/api/v1/library/review")).json()
    assert WRONG_SUFFIX not in [item["path"] for item in page["items"]]
    assert (page["summary"]["ignored"], page["summary"]["misplaced"]) == (1, 1)
    ignored = (await client.get("/api/v1/library/review", params={"status": "ignored"})).json()
    assert [item["path"] for item in ignored["items"]] == [WRONG_SUFFIX]

    # Checking again with the same proposal keeps it hidden.
    checked = await client.post("/api/v1/library/review/check")
    assert checked.status_code == 200, checked.text
    assert checked.json()["ignored"] == 1

    # Another template: the proposal changes and the book shows up again.
    await app.state.settings_store.update(
        "library", {"series_folder_template": "{author}/{series}/{position} - {title}"}
    )
    checked = await client.post("/api/v1/library/review/check")
    assert checked.json()["ignored"] == 0

    response = await client.post(
        f"/api/v1/library/review/{item_id}/ignore", json={"ignored": False}
    )
    assert response.json()["ignored"] is False


async def test_linking_a_folder_by_hand_checks_it_again(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata, tmp_path: Path
) -> None:
    await _read_library(app, tmp_path)
    items = (await client.get("/api/v1/library/review")).json()["items"]
    item_id = next(item["library_item_id"] for item in items if item["path"] == UNKNOWN)

    response = await client.post(
        f"/api/v1/inventory/items/{item_id}/link", json={"edition_asin": "B0EYE00001"}
    )

    assert response.status_code == 200, response.text
    items = (await client.get("/api/v1/library/review")).json()["items"]
    linked = next(item for item in items if item["path"] == UNKNOWN)
    assert linked["status"] == "misplaced" and linked["sure"] is True
    assert (
        linked["expected_path"] == "Robert Jordan/The Wheel of Time (EN)/01 - The Eye of the World"
    )


async def test_ignoring_an_unknown_folder_is_refused(client: httpx.AsyncClient) -> None:
    response = await client.post("/api/v1/library/review/999/ignore", json={"ignored": True})

    assert response.status_code == 404


async def test_the_series_of_metadata_json_counts_when_the_catalog_has_none(
    app: FastAPI, client: httpx.AsyncClient, tmp_path: Path
) -> None:
    """Audible lists some volumes without series; the folder stays in its series folder."""
    library = tmp_path / "books"
    in_series = "Anna Autorin/Eine Reihe (DE)/03 - Ein Einzelband"
    numbered = "Anna Autorin/Andere Reihe (DE)/00 - Ohne alles"
    make_files(
        library / in_series,
        {
            "a.mp3": AUDIO,
            "metadata.json": json.dumps(
                {
                    "title": "Ein Einzelband",
                    "authors": ["Anna Autorin"],
                    "asin": "B0STAND001",
                    "series": ["Eine Reihe #3"],
                    "language": "German",
                }
            ),
        },
    )
    make_files(library / numbered, {"a.mp3": AUDIO})
    await app.state.settings_store.update("library", {"root": str(library)})
    metadata = FakeMetadata(editions=[STANDALONE])
    sync = LibrarySync(
        session_factory=app.state.session_factory,
        settings_store=app.state.settings_store,
        adapters=cast(Adapters, FakeAdapters()),
        metadata=metadata,
        queue=app.state.jobs,
    )
    await sync.run(JobContext(job_id=1, kind=LIBRARY_SYNC, payload={}, attempt=1, max_attempts=2))
    async with app.state.session_factory() as session:
        added = await add_edition(session, OHNE_ALLES)
        item = await session.scalar(select(LibraryItem).where(LibraryItem.path == numbered))
        assert item is not None
        await link_by_hand(session, item, added.book_id, added.id, by="admin")
        await session.commit()
    await client.post("/api/v1/library/review/check")

    page = (await client.get("/api/v1/library/review", params={"status": "all"})).json()
    by_path = {entry["path"]: entry for entry in page["items"]}

    assert by_path[in_series]["status"] == "ok", by_path[in_series]
    assert by_path[in_series]["identity"]["series"] == "Eine Reihe"
    # Kept in its series folder with the folder's volume number, a person may look.
    assert by_path[numbered]["status"] == "ok", by_path[numbered]
    assert by_path[numbered]["expected_path"] == numbered
    assert [f["code"] for f in by_path[numbered]["findings"]] == ["catalog_without_series"]
