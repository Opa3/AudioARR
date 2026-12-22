"""The start page of the admin area: what waits, what runs, space and new books."""

from datetime import timedelta
from pathlib import Path

import httpx
from fastapi import FastAPI

from audioarr.db.base import utcnow
from audioarr.db.models import (
    Book,
    Edition,
    LibraryItem,
    ProblemReport,
    ReportReason,
    ReportStatus,
    Wish,
    WishStatus,
)


async def _books(app: FastAPI, *titles: str) -> list[int]:
    async with app.state.session_factory() as session:
        books = [Book(title=title, language="de") for title in titles]
        session.add_all(books)
        await session.commit()
        return [book.id for book in books]


async def test_an_empty_installation_has_nothing_to_show(
    app: FastAPI, client: httpx.AsyncClient, tmp_path: Path
) -> None:
    await app.state.settings_store.update("library", {"root": str(tmp_path / "missing")})

    response = await client.get("/api/v1/overview")

    assert response.status_code == 200, response.text
    assert response.json() == {
        "waiting": {
            "approvals": {"count": 0, "oldest_at": None, "people": []},
            "attention": 0,
            "reports": {"count": 0, "latest": None},
            "proposals": 0,
        },
        "running": {"total": 0, "wishes": []},
        "storage": None,
        "added": [],
    }


async def test_what_waits_for_a_person(app: FastAPI, client: httpx.AsyncClient) -> None:
    first, second, third, fourth, fifth = await _books(app, "Eins", "Zwei", "Drei", "Vier", "Fünf")
    now = utcnow()
    async with app.state.session_factory() as session:
        stuck = Wish(book_id=fourth, language="de", status=WishStatus.NEEDS_ATTENTION)
        session.add(stuck)
        await session.flush()
        session.add_all(
            [
                Wish(
                    book_id=first,
                    language="de",
                    status=WishStatus.AWAITING_APPROVAL,
                    requested_by="lena",
                    created_at=now - timedelta(hours=1),
                ),
                Wish(
                    book_id=second,
                    language="de",
                    status=WishStatus.AWAITING_APPROVAL,
                    requested_by="jonas",
                    created_at=now - timedelta(hours=3),
                ),
                Wish(
                    book_id=third,
                    language="de",
                    status=WishStatus.AWAITING_APPROVAL,
                    requested_by="lena",
                    created_at=now - timedelta(minutes=5),
                ),
                # A volume counts with its series wish, not on its own; a failed wish counts.
                Wish(
                    book_id=fifth,
                    language="de",
                    status=WishStatus.NEEDS_ATTENTION,
                    parent_id=stuck.id,
                ),
                Wish(book_id=fifth, language="de", status=WishStatus.FAILED),
                ProblemReport(
                    book_id=first,
                    title="Eins",
                    reason=ReportReason.BROKEN_FILE,
                    text="Kapitel 12 bricht ab",
                    reported_by="jonas",
                    updated_at=now - timedelta(hours=2),
                ),
                ProblemReport(
                    book_id=second,
                    title="Zwei",
                    reason=ReportReason.CHAPTERS,
                    reported_by="mira",
                    updated_at=now - timedelta(minutes=1),
                ),
                ProblemReport(
                    book_id=third,
                    title="Drei",
                    reason=ReportReason.OTHER,
                    reported_by="lena",
                    status=ReportStatus.RESOLVED,
                ),
            ]
        )
        await session.commit()

    waiting = (await client.get("/api/v1/overview")).json()["waiting"]

    assert waiting["approvals"]["count"] == 3
    assert waiting["approvals"]["people"] == ["jonas", "lena"]
    assert waiting["approvals"]["oldest_at"] is not None
    assert waiting["attention"] == 2
    assert waiting["reports"]["count"] == 2
    assert waiting["reports"]["latest"]["title"] == "Zwei"
    assert waiting["reports"]["latest"]["reason"] == "chapters"
    assert waiting["reports"]["latest"]["reported_by"] == "mira"


async def test_what_runs_shows_the_furthest_first(app: FastAPI, client: httpx.AsyncClient) -> None:
    ids = await _books(app, *(f"Buch {number}" for number in range(1, 8)))
    statuses = [
        WishStatus.SEARCHING,
        WishStatus.DOWNLOADING,
        WishStatus.PENDING,
        WishStatus.IMPORTING,
        WishStatus.SEARCHING,
        WishStatus.CONVERTING,
        # Neither of these runs.
        WishStatus.FULFILLED,
    ]
    async with app.state.session_factory() as session:
        session.add_all(
            [
                Wish(book_id=book_id, language="de", status=status, requested_by="alex")
                for book_id, status in zip(ids, statuses, strict=True)
            ]
        )
        session.add(Wish(book_id=ids[0], language="de", status=WishStatus.NOT_FOUND))
        await session.commit()

    running = (await client.get("/api/v1/overview")).json()["running"]

    assert running["total"] == 6
    assert [wish["status"] for wish in running["wishes"]] == [
        "converting",
        "importing",
        "downloading",
        "searching",
        "searching",
    ]
    assert [wish["book"]["title"] for wish in running["wishes"][3:]] == ["Buch 5", "Buch 1"]
    assert running["wishes"][0]["progress"]["stage"] is not None
    assert running["wishes"][0]["requested_by"] == "alex"


async def test_space_and_the_books_that_came_last(
    app: FastAPI, client: httpx.AsyncClient, tmp_path: Path
) -> None:
    library = tmp_path / "books"
    library.mkdir()
    await app.state.settings_store.update("library", {"root": str(library)})
    ids = await _books(app, "Alt", "Mitte", "Neu", "Neuer", "Fehlt")
    now = utcnow()
    async with app.state.session_factory() as session:
        session.add(Edition(book_id=ids[3], title="Neuer", language="de", cover_url="https://c/n"))
        ages = [40, 30, 20, 10, 1]
        session.add_all(
            [
                LibraryItem(
                    book_id=book_id,
                    path=f"Ordner {book_id}",
                    created_at=now - timedelta(hours=age),
                    is_missing=book_id == ids[4],
                    size_bytes=age * 1000,
                )
                for book_id, age in zip(ids, ages, strict=True)
            ]
        )
        # A second folder of the same book, and one without a book.
        session.add(
            LibraryItem(book_id=ids[3], path="Doppelt", created_at=now - timedelta(hours=5))
        )
        session.add(LibraryItem(path="Unbekannt", created_at=now))
        await session.commit()

    body = (await client.get("/api/v1/overview")).json()

    assert body["storage"]["path"] == str(library)
    assert body["storage"]["total_bytes"] > 0
    assert (
        body["storage"]["used_bytes"] + body["storage"]["free_bytes"]
        <= body["storage"]["total_bytes"]
    )
    # The missing folder does not count, nor one that was never measured.
    assert body["storage"]["audiobook_bytes"] == 100_000
    assert [(book["title"], book["cover_url"]) for book in body["added"]] == [
        ("Neuer", "https://c/n"),
        ("Neu", None),
        ("Mitte", None),
    ]
