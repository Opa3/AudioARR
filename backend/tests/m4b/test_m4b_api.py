"""The M4B routes (``/api/v1/m4b``) with the simulated Audiobookshelf."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from audioarr.connections import Adapters
from audioarr.db.models import AudioFormat, Job, LibraryItem, M4bConversion
from audioarr.jobs.m4b import M4B_CONVERT, M4bRunner
from audioarr.jobs.registry import JobContext, RetryLater

from ..fakes import FakeMetadata
from .fakes import (
    ITEM,
    PARTS,
    REL,
    FakeBook,
    FakeLibraryTools,
    FakeM4bAdapters,
    FakeProbe,
    imported_book,
)


@dataclass
class Setup:
    app: FastAPI
    tools: FakeLibraryTools
    runner: M4bRunner
    downloads: Path
    probe: FakeProbe | None = None


@pytest.fixture
async def setup(app: FastAPI, tmp_path: Path) -> Setup:
    """Jobs stay queued; the tests run them by hand."""
    await app.state.job_worker.stop(grace=0)
    library = tmp_path / "books"
    downloads = tmp_path / "downloads"
    library.mkdir()
    downloads.mkdir()
    store = app.state.settings_store
    await store.update("library", {"root": str(library)})
    await store.update("audiobookshelf", {"url": "http://abs.test", "token": "abs-token"})
    tools = FakeLibraryTools(library)
    holder: dict[str, Setup] = {}

    def prober(path: Path) -> Any:
        probe = holder["setup"].probe
        assert probe is not None
        return probe(path)

    runner = M4bRunner(
        session_factory=app.state.session_factory,
        settings_store=store,
        adapters=cast(Adapters, FakeM4bAdapters(tools)),
        metadata=FakeMetadata(),
        queue=app.state.jobs,
        prober=prober,
    )
    app.state.m4b = runner
    holder["setup"] = Setup(app, tools, runner, downloads)
    return holder["setup"]


async def _book(setup: Setup) -> tuple[int, int]:
    """Import job id and library item id of an imported book with three AAC files."""
    job_id, setup.probe = await imported_book(
        setup.app.state.session_factory, setup.tools, setup.downloads, PARTS
    )
    async with setup.app.state.session_factory() as session:
        item_id = await session.scalar(
            select(LibraryItem.id).where(LibraryItem.abs_item_id == ITEM)
        )
    assert item_id is not None
    return job_id, item_id


async def _run(setup: Setup, conversion_id: int) -> Any:
    context = JobContext(
        job_id=1,
        kind=M4B_CONVERT,
        payload={"conversion_id": conversion_id},
        attempt=1,
        max_attempts=5,
    )
    return await setup.runner.convert(context)


async def _queued(setup: Setup) -> list[dict[str, Any]]:
    async with setup.app.state.session_factory() as session:
        return [
            job.payload for job in await session.scalars(select(Job).where(Job.kind == M4B_CONVERT))
        ]


async def test_start_by_hand_and_follow_it(setup: Setup, client: httpx.AsyncClient) -> None:
    _, item_id = await _book(setup)

    response = await client.post("/api/v1/m4b/conversions", json={"library_item_id": item_id})

    assert response.status_code == 202, response.text
    conversion = response.json()
    assert (conversion["status"], conversion["abs_item_id"]) == ("pending", ITEM)
    assert conversion["requested_by"].startswith("user:")
    assert await _queued(setup) == [{"conversion_id": conversion["id"]}]
    again = await client.post("/api/v1/m4b/conversions", json={"library_item_id": item_id})
    assert again.status_code == 409
    assert "läuft schon eine Umwandlung" in again.json()["detail"]

    with pytest.raises(RetryLater):
        await _run(setup, conversion["id"])
    found = (await client.get("/api/v1/m4b/conversions", params={"status": "encoding"})).json()
    assert [(c["id"], c["mode"], c["chapter_count"]) for c in found] == [
        (conversion["id"], "copy", 3)
    ]
    assert (await client.get("/api/v1/m4b/conversions", params={"status": "failed"})).json() == []

    setup.tools.finish_encode(ITEM)
    await _run(setup, conversion["id"])

    done = (await client.get(f"/api/v1/m4b/conversions/{conversion['id']}")).json()
    assert done["status"] == "completed", done
    assert done["result"]["files"] == ["02 - Die Jagd beginnt.m4b"]
    assert done["result"]["problems"] == []


async def test_unknown_things(setup: Setup, client: httpx.AsyncClient) -> None:
    missing = await client.post("/api/v1/m4b/conversions", json={"library_item_id": 999})
    assert missing.status_code == 404
    assert (await client.get("/api/v1/m4b/conversions/999")).status_code == 404
    assert (await client.get("/api/v1/m4b/conversions/999/chapters")).status_code == 404
    assert (await client.post("/api/v1/m4b/conversions/999/cancel")).status_code == 404


async def test_cancel_and_retry(setup: Setup, client: httpx.AsyncClient) -> None:
    _, item_id = await _book(setup)
    started = (
        await client.post("/api/v1/m4b/conversions", json={"library_item_id": item_id})
    ).json()
    with pytest.raises(RetryLater):
        await _run(setup, started["id"])
    url = f"/api/v1/m4b/conversions/{started['id']}"
    assert (await client.post(f"{url}/retry")).status_code == 409

    cancelled = await client.post(f"{url}/cancel")

    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled"
    assert setup.tools.cancelled == [ITEM]
    assert (await client.post(f"{url}/cancel")).status_code == 409
    retried = await client.post(f"{url}/retry", json={"allow_reencode": True})
    assert retried.status_code == 200, retried.text
    assert (retried.json()["status"], retried.json()["allow_reencode"]) == ("pending", True)


async def test_chapters_wait_for_a_person(setup: Setup, client: httpx.AsyncClient) -> None:
    await setup.app.state.settings_store.update("m4b", {"review_generic_chapters": True})
    setup.tools.books.clear()
    _, item_id = await _book(setup)
    setup.tools.books[ITEM].tag_titles = {name: f"Track {n}" for n, name in enumerate(PARTS, 1)}
    started = (
        await client.post("/api/v1/m4b/conversions", json={"library_item_id": item_id})
    ).json()
    await _run(setup, started["id"])
    url = f"/api/v1/m4b/conversions/{started['id']}/chapters"

    chapters = (await client.get(url)).json()

    assert chapters["status"] == "review"
    assert (chapters["source"], chapters["confirmed"], chapters["editable"]) == (
        "numbered",
        False,
        True,
    )
    assert chapters["all_generic"]
    assert [c["title"] for c in chapters["chapters"]] == ["Kapitel 1", "Kapitel 2", "Kapitel 3"]
    assert chapters["chapters"][1]["start"] == 600
    assert chapters["book"]["title"] == "Die Jagd beginnt"
    assert chapters["book"]["series"] == "Das Rad der Zeit"

    wrong = await client.put(url, json={"titles": ["Prolog"]})
    assert wrong.status_code == 409
    assert "expected 3 chapter names" in wrong.json()["detail"]
    assert (await client.put(url, json={"titles": []})).status_code == 422

    named = await client.put(url, json={"titles": ["Prolog", "Der Wolf", "Kapitel 3"]})

    assert named.status_code == 200, named.text
    body = named.json()
    assert (body["status"], body["source"], body["confirmed"]) == ("pending", "manual", True)
    assert [c["generic"] for c in body["chapters"]] == [False, False, True]
    assert {"conversion_id": started["id"]} in await _queued(setup)


async def test_chapters_cannot_change_while_encoding(
    setup: Setup, client: httpx.AsyncClient
) -> None:
    _, item_id = await _book(setup)
    started = (
        await client.post("/api/v1/m4b/conversions", json={"library_item_id": item_id})
    ).json()
    url = f"/api/v1/m4b/conversions/{started['id']}/chapters"
    assert (await client.get(url)).status_code == 404
    with pytest.raises(RetryLater):
        await _run(setup, started["id"])

    assert (await client.get(url)).json()["editable"] is False
    response = await client.put(url, json={"titles": ["A", "B", "C"]})
    assert response.status_code == 409


async def test_prerequisites(setup: Setup, client: httpx.AsyncClient) -> None:
    response = await client.get("/api/v1/m4b/check")

    assert response.status_code == 200, response.text
    check = response.json()
    assert check["audiobookshelf"] == {
        "ok": True,
        "message": "Audiobookshelf: connected",
        "version": "2.38.0",
    }
    assert (check["library"]["exists"], check["library"]["writable"]) == (True, True)
    assert check["library"]["free_bytes"] > 0
    assert isinstance(check["ffprobe"], bool)
    assert isinstance(check["ffmpeg"], bool)


async def test_prerequisites_without_audiobookshelf(
    setup: Setup, client: httpx.AsyncClient, tmp_path: Path
) -> None:
    store = setup.app.state.settings_store
    await store.update("audiobookshelf", {"url": ""})
    await store.update("library", {"root": str(tmp_path / "nowhere")})

    check = (await client.get("/api/v1/m4b/check")).json()

    assert check["audiobookshelf"]["ok"] is False
    assert check["library"] == {
        "root": str(tmp_path / "nowhere"),
        "exists": False,
        "writable": False,
        "free_bytes": None,
    }


async def test_start_by_book(setup: Setup, client: httpx.AsyncClient) -> None:
    await _book(setup)
    async with setup.app.state.session_factory() as session:
        book_id = await session.scalar(select(LibraryItem.book_id))

    response = await client.post("/api/v1/m4b/conversions", json={"book_id": book_id})

    assert response.status_code == 202, response.text
    assert response.json()["abs_item_id"] == ITEM
    unknown = await client.post("/api/v1/m4b/conversions", json={"book_id": 999})
    assert unknown.status_code == 404
    assert (await client.post("/api/v1/m4b/conversions", json={})).status_code == 404


# --- the existing library (AP-078) -----------------------------------------------------------


async def _existing(setup: Setup, rel_path: str, item_id: str, files: dict[str, bytes]) -> int:
    """A book folder of the existing library, not imported by AudioARR, files not linked."""
    folder = setup.tools.library / rel_path
    folder.mkdir(parents=True)
    for name, content in files.items():
        (folder / name).write_bytes(content)
    setup.tools.add(item_id, FakeBook(rel_path, rel_path.rsplit("/", 1)[-1], parts=len(files)))
    async with setup.app.state.session_factory() as session:
        row = LibraryItem(
            path=rel_path,
            managed=False,
            abs_item_id=item_id,
            file_count=len(files),
            audio_format=AudioFormat.M4A,
            detected={"title": "Der Schatten", "authors": ["Anna Autorin"]},
        )
        session.add(row)
        await session.commit()
        return row.id


async def test_candidates_are_multi_file_books_without_a_conversion(
    setup: Setup, client: httpx.AsyncClient
) -> None:
    _, imported = await _book(setup)
    async with setup.app.state.session_factory() as session:
        item = await session.get(LibraryItem, imported)
        assert item is not None
        item.file_count = 3
        session.add(LibraryItem(path="Single/Book", abs_item_id="li_single", file_count=1))
        session.add(LibraryItem(path="Gone/Book", abs_item_id="li_gone", file_count=4,
                                is_missing=True))  # fmt: skip
        await session.commit()
    other = await _existing(setup, "Anna Autorin/Der Schatten", "li_old", PARTS)

    listed = (await client.get("/api/v1/m4b/library")).json()

    assert listed["max_group"] == 20
    assert [entry["library_item_id"] for entry in listed["items"]] == [other, imported]
    assert listed["total"] == 2
    first = listed["items"][0]
    assert (first["title"], first["authors"], first["managed"]) == (
        "Der Schatten",
        ["Anna Autorin"],
        False,
    )
    searched = (await client.get("/api/v1/m4b/library", params={"q": "schatten"})).json()
    assert [entry["library_item_id"] for entry in searched["items"]] == [other]
    mine = (await client.get("/api/v1/m4b/library", params={"managed": "true"})).json()
    assert [entry["library_item_id"] for entry in mine["items"]] == [imported]

    started = await client.post("/api/v1/m4b/conversions", json={"library_item_id": other})
    assert started.status_code == 202
    after = (await client.get("/api/v1/m4b/library")).json()
    assert [entry["library_item_id"] for entry in after["items"]] == [imported]


async def test_dry_run_tells_what_would_happen_and_changes_nothing(
    setup: Setup, client: httpx.AsyncClient
) -> None:
    _, imported = await _book(setup)
    other = await _existing(setup, "Anna Autorin/Der Schatten", "li_old", PARTS)
    mp3 = await _existing(setup, "Anna Autorin/Das Licht", "li_mp3", PARTS)
    setup.tools.books["li_mp3"].codec = "mp3"
    before = sorted(path.name for path in (setup.tools.library / REL).iterdir())

    response = await client.post(
        "/api/v1/m4b/library/plan", json={"library_item_ids": [imported, other, mp3]}
    )

    assert response.status_code == 200, response.text
    plan = response.json()
    entries = {entry["library_item_id"]: entry for entry in plan["entries"]}
    assert entries[imported]["action"] == "copy"
    assert entries[imported]["copies_first"] is True  # seeded download, Audiobookshelf's encoder
    assert entries[imported]["linked_files"] == 3
    assert entries[imported]["chapters"] == 3
    assert entries[other]["action"] == "copy"
    assert (entries[other]["copies_first"], entries[other]["linked_files"]) == (False, 0)
    assert entries[mp3]["action"] == "skip"
    assert "Profil erlaubt es nicht" in entries[mp3]["reason"]
    assert plan["fits"] is True and plan["needed_bytes"] > 0
    assert await _queued(setup) == []
    assert setup.tools.encodes == []
    assert sorted(path.name for path in (setup.tools.library / REL).iterdir()) == before
    async with setup.app.state.session_factory() as session:
        assert await session.scalar(select(M4bConversion.id)) is None

    allowed = await client.post(
        "/api/v1/m4b/library/plan",
        json={"library_item_ids": [mp3], "allow_reencode": True, "engine": "ffmpeg"},
    )
    entry = allowed.json()["entries"][0]
    assert (entry["action"], entry["engine"]) == ("encode", "ffmpeg")


async def test_a_small_group_starts_one_after_the_other(
    setup: Setup, client: httpx.AsyncClient
) -> None:
    _, imported = await _book(setup)
    other = await _existing(setup, "Anna Autorin/Der Schatten", "li_old", PARTS)
    async with setup.app.state.session_factory() as session:
        session.add(LibraryItem(path="Unknown/Book", file_count=3))
        await session.commit()
        unknown_to_abs = await session.scalar(
            select(LibraryItem.id).where(LibraryItem.path == "Unknown/Book")
        )

    response = await client.post(
        "/api/v1/m4b/library/convert",
        json={"library_item_ids": [other, imported, unknown_to_abs], "engine": "ffmpeg"},
    )

    assert response.status_code == 202, response.text
    group = response.json()
    assert [entry["library_item_id"] for entry in group["started"]] == [other, imported]
    assert {entry["engine"] for entry in group["started"]} == {"ffmpeg"}
    assert group["refused"] == [
        {"library_item_id": unknown_to_abs, "reason": "Audiobookshelf kennt dieses Buch noch nicht"}
    ]
    assert len(await _queued(setup)) == 2
    again = await client.post("/api/v1/m4b/library/convert", json={"library_item_ids": [other]})
    assert "läuft schon eine Umwandlung" in again.json()["refused"][0]["reason"]
    by_hand = await client.get("/api/v1/m4b/conversions", params={"by_hand": "true"})
    assert len(by_hand.json()) == 2

    too_many = await client.post(
        "/api/v1/m4b/library/plan", json={"library_item_ids": list(range(1, 22))}
    )
    assert too_many.status_code == 422
    unknown = await client.post("/api/v1/m4b/library/plan", json={"library_item_ids": [999]})
    assert unknown.status_code == 404
