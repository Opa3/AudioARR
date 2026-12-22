"""Books that lie in the library more than once, through the API."""

import json
import os
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete, select

from audioarr.connections import Adapters
from audioarr.core.types import Language
from audioarr.db.models import Book, HistoryEvent, Job, LibraryCheck, LibraryItem, Wish
from audioarr.integrations.library.base import AbsUser, ListenedBook, ListeningStats
from audioarr.jobs.kinds import LIBRARY_SYNC
from audioarr.jobs.library import LibrarySync
from audioarr.jobs.registry import JobContext

from ..fakes import FakeAdapters, default_fake
from ..importer.conftest import make_files

AUDIO = b"ID3" + b"\x01" * 100
SORTED = "Robert Jordan/Das Rad der Zeit (DE)/01 - Drohende Schatten"
INBOX = "Eingang/Drohende Schatten"
OTHER = "Robert Jordan/Das Rad der Zeit (DE)/02 - Die Jagd beginnt"
ENGLISH = "Robert Jordan/The Wheel of Time (EN)/01 - The Eye of the World"
URL = "/api/v1/library/duplicates"


@pytest.fixture(autouse=True)
async def _no_scheduled_runs(app: FastAPI) -> None:
    async with app.state.session_factory() as session:
        await session.execute(delete(Job).where(Job.kind == LIBRARY_SYNC))
        await session.commit()


def _metadata(title: str, asin: str) -> str:
    return json.dumps({"title": title, "authors": ["Robert Jordan"], "asin": asin})


async def _sync(app: FastAPI, *, job_id: int = 1) -> None:
    sync = LibrarySync(
        session_factory=app.state.session_factory,
        settings_store=app.state.settings_store,
        adapters=cast(Adapters, FakeAdapters()),
        metadata=default_fake(),
        queue=app.state.jobs,
    )
    await sync.run(
        JobContext(job_id=job_id, kind=LIBRARY_SYNC, payload={}, attempt=1, max_attempts=2)
    )


async def _read_library(app: FastAPI, tmp_path: Path) -> tuple[Path, dict[str, int]]:
    """A library with volume 1 in two folders and volume 2 in one. Returns ids by path."""
    library = tmp_path / "books"
    for path, title, asin in (
        (SORTED, "Drohende Schatten", "B0RAD00001"),
        (INBOX, "Drohende Schatten", "B0RAD00001"),
        (OTHER, "Die Jagd beginnt", "B0RAD00002"),
    ):
        make_files(library / path, {"a.mp3": AUDIO, "metadata.json": _metadata(title, asin)})
    await app.state.settings_store.update("library", {"root": str(library)})
    await _sync(app)
    async with app.state.session_factory() as session:
        ids = {item.path: item.id for item in await session.scalars(select(LibraryItem))}
    return library, ids


async def _add_english(app: FastAPI, library: Path) -> dict[str, int]:
    """The English reading of volume 1 next to the two German folders. Returns ids by path."""
    make_files(
        library / ENGLISH,
        {"a.mp3": AUDIO, "metadata.json": _metadata("The Eye of the World", "B0EYE00001")},
    )
    await _sync(app, job_id=2)
    async with app.state.session_factory() as session:
        items = list(await session.scalars(select(LibraryItem)))
        for item in items:
            if item.path in (SORTED, ENGLISH):
                book = await session.get(Book, item.book_id)
                book.hardcover_id = "hc-eye"  # one work in two languages
        await session.commit()
        return {item.path: item.id for item in items}


async def _codes(app: FastAPI, item_id: int) -> list[str]:
    async with app.state.session_factory() as session:
        check = await session.get(LibraryCheck, item_id)
        return [finding["code"] for finding in check.findings] if check is not None else []


async def test_the_page_lists_folders_that_hold_the_same_book(
    client: httpx.AsyncClient, app: FastAPI, tmp_path: Path
) -> None:
    _, ids = await _read_library(app, tmp_path)

    response = await client.get(URL)

    assert response.status_code == 200, response.text
    page: dict[str, Any] = response.json()
    assert (page["open"], page["kept"], page["listening"]) == (1, 0, "not_configured")
    [group] = page["groups"]
    assert group["key"] == f"{ids[INBOX]}-{ids[SORTED]}"
    assert (group["reasons"], group["sure"], group["kept"]) == (["same_book"], True, False)
    assert (group["title"], group["authors"]) == ("Drohende Schatten", ["Robert Jordan"])
    assert group["suggested_item_id"] is None
    assert [member["path"] for member in group["members"]] == [INBOX, SORTED]
    member = group["members"][1]
    assert member["library_item_id"] == ids[SORTED]
    assert (member["language"], member["series"], member["position"]) == (
        "de",
        "Das Rad der Zeit",
        "1",
    )
    assert (member["narrators"], member["abridged"], member["kind"]) == (
        ["Helmut Krauss"],
        False,
        "reading",
    )
    assert (member["asin"], member["audio_format"], member["file_count"]) == (
        "B0RAD00001",
        "mp3",
        1,
    )
    assert (member["listeners"], member["listened_seconds"], member["blocked"]) == (
        None,
        None,
        None,
    )


async def test_the_folder_somebody_listened_to_is_suggested(
    client: httpx.AsyncClient, app: FastAPI, tmp_path: Path
) -> None:
    _, ids = await _read_library(app, tmp_path)
    adapters = FakeAdapters()
    app.state.adapters = adapters
    await app.state.settings_store.update(
        "audiobookshelf", {"url": "http://abs:13378", "token": "abs-secret-token"}
    )
    adapters.fake_library.accounts = [
        AbsUser(id="abs-anna", username="Anna"),
        AbsUser(id="abs-ben", username="ben"),
    ]
    heard = ListenedBook(library_item_id="li-inbox", seconds=1800, title="Drohende Schatten")
    adapters.fake_library.listening = {
        "abs-anna": ListeningStats(total_seconds=1800, books=[heard]),
        "abs-ben": ListeningStats(
            total_seconds=600, books=[heard.model_copy(update={"seconds": 600})]
        ),
    }
    async with app.state.session_factory() as session:
        for path, abs_id in ((INBOX, "li-inbox"), (SORTED, "li-sorted")):
            item = await session.get(LibraryItem, ids[path])
            item.abs_item_id = abs_id
        await session.commit()

    page = (await client.get(URL)).json()

    [group] = page["groups"]
    assert page["listening"] == "ok"
    assert (group["suggested_item_id"], group["suggested_because"]) == (ids[INBOX], "listened")
    assert [(m["listeners"], m["listened_seconds"]) for m in group["members"]] == [
        (2, 2400.0),
        (0, 0.0),
    ]


async def test_one_folder_stays_and_the_other_goes_to_the_trash_and_back(
    client: httpx.AsyncClient, app: FastAPI, tmp_path: Path
) -> None:
    library, ids = await _read_library(app, tmp_path)
    # The file still seeds: a hardlink in the download folder.
    seeding = tmp_path / "downloads" / "a.mp3"
    seeding.parent.mkdir()
    os.link(library / INBOX / "a.mp3", seeding)
    assert "duplicate" in await _codes(app, ids[SORTED])

    response = await client.post(
        f"{URL}/resolve", json={"keep_item_ids": [ids[SORTED]], "trash_item_ids": [ids[INBOX]]}
    )

    assert response.status_code == 200, response.text
    trashed_to = f".audioarr-papierkorb/{INBOX}"
    assert response.json() == {
        "kept": [{"library_item_id": ids[SORTED], "path": SORTED}],
        "trashed": [{"library_item_id": ids[INBOX], "path": INBOX, "trash_path": trashed_to}],
        "failed": [],
    }
    assert not (library / INBOX).exists()
    assert (library / SORTED / "a.mp3").is_file()
    assert (library / ".audioarr-papierkorb/.ignore").is_file()
    # Renamed, not copied: still the same file as the one that seeds.
    moved = library / trashed_to / "a.mp3"
    assert moved.stat().st_ino == seeding.stat().st_ino
    assert seeding.stat().st_nlink == 2
    assert (await client.get(URL)).json()["groups"] == []
    assert "duplicate" not in await _codes(app, ids[SORTED])
    [entry] = (await client.get("/api/v1/inventory/trash")).json()
    assert (entry["id"], entry["reason"], entry["kept_path"]) == (ids[INBOX], "duplicate", SORTED)
    assert entry["trashed_by"] == "api"
    async with app.state.session_factory() as session:
        event = await session.scalar(
            select(HistoryEvent).where(HistoryEvent.event_type == "library.duplicate_trashed")
        )
        assert event is not None
        assert event.message == f"Doppelt, in den Papierkorb: {INBOX} (es bleibt {SORTED})"
        assert event.data["kept_item_ids"] == [ids[SORTED]]

    restored = await client.post(f"/api/v1/inventory/trash/{ids[INBOX]}/restore")

    assert restored.status_code == 200, restored.text
    assert (library / INBOX / "a.mp3").stat().st_ino == seeding.stat().st_ino
    [group] = (await client.get(URL)).json()["groups"]
    assert [member["path"] for member in group["members"]] == [INBOX, SORTED]
    assert "duplicate" in await _codes(app, ids[SORTED])


async def test_one_folder_per_language_stays_and_only_the_rest_goes(
    client: httpx.AsyncClient, app: FastAPI, tmp_path: Path
) -> None:
    library, _ = await _read_library(app, tmp_path)
    ids = await _add_english(app, library)
    [group] = (await client.get(URL)).json()["groups"]
    assert [member["path"] for member in group["members"]] == [INBOX, SORTED, ENGLISH]

    response = await client.post(
        f"{URL}/resolve",
        json={"keep_item_ids": [ids[ENGLISH], ids[SORTED]], "trash_item_ids": [ids[INBOX]]},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["kept"] == [
        {"library_item_id": ids[ENGLISH], "path": ENGLISH},
        {"library_item_id": ids[SORTED], "path": SORTED},
    ]
    assert [entry["path"] for entry in body["trashed"]] == [INBOX]
    assert (library / ENGLISH / "a.mp3").is_file()
    assert (library / SORTED / "a.mp3").is_file()
    assert not (library / INBOX).exists()
    # The two that stay were chosen: they do not come back as duplicates of each other.
    page = (await client.get(URL)).json()
    assert (page["groups"], page["open"], page["kept"]) == ([], 0, 1)
    [kept] = (await client.get(URL, params={"kept": True})).json()["groups"]
    assert [member["path"] for member in kept["members"]] == [SORTED, ENGLISH]
    # The trash names the German folder that stayed, not the English one.
    [entry] = (await client.get("/api/v1/inventory/trash")).json()
    assert (entry["path"], entry["kept_path"]) == (INBOX, SORTED)
    async with app.state.session_factory() as session:
        event = await session.scalar(
            select(HistoryEvent).where(HistoryEvent.event_type == "library.duplicate_trashed")
        )
        assert event is not None
        assert event.message == (
            f"Doppelt, in den Papierkorb: {INBOX} (es bleiben {ENGLISH}, {SORTED})"
        )

    # Brought back, the folder is a duplicate again and the whole group waits for a decision.
    restored = await client.post(f"/api/v1/inventory/trash/{ids[INBOX]}/restore")

    assert restored.status_code == 200, restored.text
    page = (await client.get(URL)).json()
    assert page["open"] == 1
    assert INBOX in [member["path"] for member in page["groups"][0]["members"]]


async def test_every_folder_that_stays_has_to_be_there(
    client: httpx.AsyncClient, app: FastAPI, tmp_path: Path
) -> None:
    library, _ = await _read_library(app, tmp_path)
    ids = await _add_english(app, library)
    for name in ("a.mp3", "metadata.json"):
        (library / ENGLISH / name).unlink()
    (library / ENGLISH).rmdir()

    response = await client.post(
        f"{URL}/resolve",
        json={"keep_item_ids": [ids[SORTED], ids[ENGLISH]], "trash_item_ids": [ids[INBOX]]},
    )

    assert response.status_code == 409
    assert ENGLISH in response.json()["detail"]
    assert (library / INBOX / "a.mp3").is_file()
    page = (await client.get(URL)).json()
    assert (page["open"], page["kept"]) == (1, 0)  # nothing was decided


async def test_nothing_goes_to_the_trash_without_a_folder_that_stays(
    client: httpx.AsyncClient, app: FastAPI, tmp_path: Path
) -> None:
    library, ids = await _read_library(app, tmp_path)

    def resolve(keep: int, *trash: int) -> Any:
        return client.post(
            f"{URL}/resolve", json={"keep_item_ids": [keep], "trash_item_ids": list(trash)}
        )

    # Another book is no duplicate, whatever the request says.
    other = await resolve(ids[SORTED], ids[OTHER])
    assert other.status_code == 409
    assert "nicht (mehr) als dasselbe Buch" in other.json()["detail"]
    assert (await resolve(ids[SORTED], ids[SORTED])).status_code == 422
    assert (await resolve(ids[SORTED], 999)).status_code == 404
    assert (await resolve(ids[SORTED])).status_code == 422
    nothing_stays = {"keep_item_ids": [], "trash_item_ids": [ids[INBOX]]}
    assert (await client.post(f"{URL}/resolve", json=nothing_stays)).status_code == 422

    # The folder that should stay vanished since the library was read.
    (library / SORTED / "a.mp3").unlink()
    (library / SORTED / "metadata.json").unlink()
    (library / SORTED).rmdir()
    gone = await resolve(ids[SORTED], ids[INBOX])
    assert gone.status_code == 409
    assert gone.json()["detail"].startswith("Der Ordner, der bleiben soll, ist nicht mehr da")

    assert (library / INBOX / "a.mp3").is_file()
    assert (library / OTHER / "a.mp3").is_file()
    assert not (library / ".audioarr-papierkorb").exists()


async def test_a_folder_that_cannot_be_moved_stays_and_is_named(
    client: httpx.AsyncClient, app: FastAPI, tmp_path: Path
) -> None:
    library, ids = await _read_library(app, tmp_path)
    make_files(library / ".audioarr-papierkorb" / INBOX, {"alt.mp3": AUDIO})

    response = await client.post(
        f"{URL}/resolve", json={"keep_item_ids": [ids[SORTED]], "trash_item_ids": [ids[INBOX]]}
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["trashed"] == []
    [failed] = body["failed"]
    assert (failed["library_item_id"], failed["path"]) == (ids[INBOX], INBOX)
    assert failed["error"].startswith("Am Ziel liegt schon ein Ordner")
    assert (library / INBOX / "a.mp3").is_file()
    assert len((await client.get(URL)).json()["groups"]) == 1


async def test_a_folder_an_upgrade_looks_at_cannot_go(
    client: httpx.AsyncClient, app: FastAPI, tmp_path: Path
) -> None:
    library, ids = await _read_library(app, tmp_path)
    async with app.state.session_factory() as session:
        item = await session.get(LibraryItem, ids[INBOX])
        wish = Wish(book_id=item.book_id, language=Language.DE, replaces_item_id=item.id)
        session.add(wish)
        await session.commit()
        text = f"Wunsch {wish.id} sucht ein besseres Release für diesen Ordner"

    [group] = (await client.get(URL)).json()["groups"]
    response = await client.post(
        f"{URL}/resolve", json={"keep_item_ids": [ids[SORTED]], "trash_item_ids": [ids[INBOX]]}
    )

    assert [member["blocked"] for member in group["members"]] == [text, None]
    assert response.status_code == 409
    assert response.json()["detail"] == f"{INBOX}: {text}"
    assert (library / INBOX / "a.mp3").is_file()


async def test_keeping_all_folders_and_showing_them_again(
    client: httpx.AsyncClient, app: FastAPI, tmp_path: Path
) -> None:
    library, ids = await _read_library(app, tmp_path)
    pair = [ids[SORTED], ids[INBOX]]

    assert (await client.post(f"{URL}/keep", json={"item_ids": pair})).status_code == 204

    page = (await client.get(URL)).json()
    assert (page["groups"], page["open"], page["kept"]) == ([], 0, 1)
    [kept] = (await client.get(URL, params={"kept": True})).json()["groups"]
    assert kept["kept"] is True
    assert kept["suggested_item_id"] is None
    assert (library / INBOX / "a.mp3").is_file()  # nothing moved
    # Reading the library again does not forget the decision.
    await _sync(app, job_id=2)
    assert (await client.get(URL)).json()["open"] == 0

    again = await client.post(f"{URL}/keep", json={"item_ids": pair, "kept": False})

    assert again.status_code == 204
    page = (await client.get(URL)).json()
    assert (page["open"], page["kept"]) == (1, 0)
    # Only folders that count as the same book can be kept as a group.
    unrelated = await client.post(f"{URL}/keep", json={"item_ids": [ids[SORTED], ids[OTHER]]})
    assert unrelated.status_code == 409
    assert (await client.post(f"{URL}/keep", json={"item_ids": [ids[SORTED]]})).status_code == 422
