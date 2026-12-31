"""The statistics page (UP-22): numbers from the database and listening from Audiobookshelf."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from audioarr.core.stats import last_months
from audioarr.db.base import utcnow
from audioarr.db.models import (
    AudioFormat,
    Author,
    Book,
    DiskDay,
    Download,
    DownloadStage,
    HistoryEvent,
    ImportJob,
    ImportStatus,
    LibraryItem,
    Release,
    ReleaseBlock,
    Series,
    TransferDay,
    User,
    Wish,
    WishFollower,
    WishStatus,
)
from audioarr.integrations.library.base import AbsUser, ListenedBook, ListeningStats
from audioarr.jobs.registry import JobContext

from ..fakes import FakeAdapters

GB = 1024**3


def test_last_months_end_with_the_current_one() -> None:
    assert last_months(datetime(2026, 2, 15, tzinfo=UTC), 4) == [
        "2025-11",
        "2025-12",
        "2026-01",
        "2026-02",
    ]


async def _catalog(app: FastAPI) -> tuple[list[int], int]:
    """Three German books and a series."""
    async with app.state.session_factory() as session:
        author = Author(name="Robert Jordan")
        session.add(author)
        await session.flush()
        series = Series(name="Das Rad der Zeit", language="de", author_id=author.id)
        books = [Book(title=f"Band {number}", language="de") for number in (1, 2, 3)]
        session.add_all([series, *books])
        await session.commit()
        return [book.id for book in books], series.id


async def test_library_in_numbers(app: FastAPI, client: httpx.AsyncClient) -> None:
    (first, second, _), _ = await _catalog(app)
    scanned = utcnow() - timedelta(hours=2)
    async with app.state.session_factory() as session:
        session.add_all(
            [
                LibraryItem(
                    book_id=first,
                    path="Robert Jordan/Das Rad der Zeit (DE)/01 - Band 1",
                    managed=True,
                    size_bytes=3 * GB,
                    duration_seconds=36_000,
                    audio_format=AudioFormat.M4B,
                    language="de",
                    last_scanned_at=scanned,
                ),
                LibraryItem(
                    book_id=second,
                    path="Robert Jordan/Das Rad der Zeit (DE)/02 - Band 2",
                    size_bytes=1 * GB,
                    duration_seconds=7_200,
                    audio_format=AudioFormat.MP3,
                    language="de",
                ),
                LibraryItem(
                    path="Unbekannt/Irgendwas",
                    size_bytes=2 * GB,
                    duration_seconds=3_600,
                    audio_format=AudioFormat.M4B,
                    detected={"title": "Irgendwas"},
                ),
                # Missing folders do not count.
                LibraryItem(path="Weg/Fort", size_bytes=50 * GB, is_missing=True),
                LibraryItem(path="Noch nicht gelesen"),
            ]
        )
        await session.commit()

    response = await client.get("/api/v1/stats")

    assert response.status_code == 200, response.text
    library = response.json()["library"]
    assert library["items"] == 4
    assert library["managed_items"] == 1
    assert library["unmatched_items"] == 2
    assert library["size_bytes"] == 6 * GB
    assert library["managed_size_bytes"] == 3 * GB
    assert library["duration_seconds"] == 46_800
    assert datetime.fromisoformat(library["scanned_at"]) == scanned
    assert [
        (share["key"], share["items"], share["size_bytes"]) for share in library["formats"]
    ] == [
        ("m4b", 2, 5 * GB),
        ("mp3", 1, 1 * GB),
        (None, 1, 0),
    ]
    assert [(share["key"], share["items"]) for share in library["languages"]] == [
        ("de", 2),
        (None, 2),
    ]
    assert [(item["title"], item["size_bytes"]) for item in library["largest"]] == [
        ("Band 1", 3 * GB),
        ("Irgendwas", 2 * GB),
        ("Band 2", 1 * GB),
    ]
    assert library["largest"][0]["managed"] is True


async def test_disks_of_library_and_downloads(
    app: FastAPI, client: httpx.AsyncClient, tmp_path: Path
) -> None:
    library = tmp_path / "books"
    downloads = tmp_path / "torrents"
    library.mkdir()
    downloads.mkdir()
    await app.state.settings_store.update("library", {"root": str(library)})
    await app.state.settings_store.update(
        "qbittorrent",
        {
            "save_path": "/data/torrents/audioarr",
            "path_mappings": [
                {"remote": "/data/torrents", "local": str(downloads)},
                {"remote": "/gone", "local": str(tmp_path / "gone")},
            ],
        },
    )

    disks = (await client.get("/api/v1/stats")).json()["disks"]

    # Library and downloads on one file system (hardlinks) are one entry.
    shared, gone = disks
    assert shared["uses"] == ["library", "downloads"]
    assert shared["paths"] == [str(library), str(downloads)]
    assert shared["total_bytes"] > 0
    assert 0 <= shared["free_bytes"] <= shared["total_bytes"]
    assert shared["used_bytes"] <= shared["total_bytes"]
    assert shared["error"] is None
    assert gone["uses"] == ["downloads"]
    assert gone["total_bytes"] is None
    assert gone["error"] == f"Ordner {tmp_path / 'gone'} fehlt"


async def test_requests_per_person_count_a_series_once(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    (first, second, third), series_id = await _catalog(app)
    now = utcnow()
    async with app.state.session_factory() as session:
        session.add(User(login="anna", display_name="Anna A."))
        series = Wish(
            series_id=series_id, language="de", requested_by="anna", status=WishStatus.SEARCHING
        )
        session.add(series)
        await session.flush()
        session.add_all(
            [
                # The volumes of a series wish count with the series, not on their own.
                Wish(book_id=first, parent_id=series.id, language="de", requested_by="anna"),
                Wish(book_id=second, parent_id=series.id, language="de", requested_by="anna"),
                Wish(
                    book_id=first,
                    language="de",
                    requested_by="anna",
                    status=WishStatus.FULFILLED,
                    created_at=now - timedelta(days=400),
                ),
                Wish(
                    book_id=second,
                    language="de",
                    requested_by="ben",
                    status=WishStatus.AWAITING_APPROVAL,
                ),
                Wish(book_id=third, language="de", requested_by="ben", status=WishStatus.REJECTED),
                Wish(book_id=third, language="de", status=WishStatus.FAILED),
            ]
        )
        await session.commit()

    requests = (await client.get("/api/v1/stats")).json()["requests"]

    assert requests["totals"] == {
        "total": 5,
        "open": 2,
        "awaiting_approval": 1,
        "fulfilled": 1,
        "failed": 1,
        "cancelled": 1,
    }
    people = {person["login"]: person for person in requests["people"]}
    assert [person["login"] for person in requests["people"]] == ["anna", "ben", None]
    assert people["anna"]["name"] == "Anna A."
    assert (people["anna"]["total"], people["anna"]["open"], people["anna"]["fulfilled"]) == (
        2,
        1,
        1,
    )
    assert people["ben"]["name"] is None
    assert (people["ben"]["awaiting_approval"], people["ben"]["cancelled"]) == (1, 1)
    # Wishes AudioARR made itself (monitoring) have no login.
    assert people[None]["failed"] == 1
    months = requests["months"]
    assert len(months) == 12
    assert months[-1] == {"month": f"{now.year:04d}-{now.month:02d}", "count": 4}
    # Older than a year: counted in the totals, not in the months.
    assert sum(month["count"] for month in months) == 4


async def test_downloads_and_imports_in_numbers(app: FastAPI, client: httpx.AsyncClient) -> None:
    now = utcnow()
    async with app.state.session_factory() as session:
        mam = Release(indexer_id="12", indexer_name="MyAnonamouse", guid="g1", title="Band 1")
        session.add(mam)
        await session.flush()
        session.add_all(
            [
                Download(
                    release_id=mam.id,
                    name="Band 1",
                    stage=DownloadStage.SEEDING,
                    size_bytes=2 * GB,
                    ratio=1.5,
                    seeding_seconds=86_400,
                    completed_at=now,
                    automatic=True,
                ),
                Download(
                    release_id=mam.id,
                    name="Band 2",
                    stage=DownloadStage.REMOVED,
                    size_bytes=1 * GB,
                    ratio=0.5,
                    seeding_seconds=3_600,
                    completed_at=now - timedelta(days=500),
                ),
                Download(name="Band 3", stage=DownloadStage.DOWNLOADING, size_bytes=GB),
                Download(name="Band 4", stage=DownloadStage.ERROR),
            ]
        )
        session.add_all(
            [
                ImportJob(source_path="/a", status=ImportStatus.COMPLETED, finished_at=now),
                ImportJob(source_path="/b", status=ImportStatus.COMPLETED, finished_at=now),
                ImportJob(source_path="/c", status=ImportStatus.NEEDS_ATTENTION),
                ImportJob(source_path="/d", status=ImportStatus.FAILED, finished_at=now),
                ImportJob(source_path="/e", status=ImportStatus.ANALYZING),
            ]
        )
        await session.commit()

    body = (await client.get("/api/v1/stats")).json()

    downloads = body["downloads"]
    assert {key: downloads[key] for key in ("total", "completed", "active", "seeding")} == {
        "total": 4,
        "completed": 2,
        "active": 1,
        "seeding": 1,
    }
    assert (downloads["failed"], downloads["automatic"]) == (1, 1)
    assert downloads["downloaded_bytes"] == 3 * GB
    assert downloads["uploaded_bytes"] == round(1.5 * 2 * GB + 0.5 * GB)
    assert downloads["seeding_seconds"] == 90_000
    assert downloads["average_ratio"] == pytest.approx(1.0)
    assert [
        (share["name"], share["downloads"], share["size_bytes"]) for share in downloads["indexers"]
    ] == [("MyAnonamouse", 2, 3 * GB), (None, 2, GB)]
    # Band 4 broke off, Band 3 is still running: it counts neither way.
    assert [(share["succeeded"], share["failed"]) for share in downloads["indexers"]] == [
        (2, 0),
        (0, 1),
    ]
    assert [share["success_rate"] for share in downloads["indexers"]] == [1.0, 0.0]
    assert downloads["months"][-1]["downloads"] == 1
    assert downloads["months"][-1]["size_bytes"] == 2 * GB

    imports = body["imports"]
    assert (imports["completed"], imports["needs_attention"], imports["failed"]) == (2, 1, 1)
    assert imports["running"] == 1
    assert imports["months"][-1]["count"] == 2


async def test_an_empty_installation_has_numbers_too(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/v1/stats")

    assert response.status_code == 200
    body = response.json()
    assert body["library"]["items"] == 0
    assert body["library"]["scanned_at"] is None
    assert body["requests"]["people"] == []
    assert body["downloads"]["average_ratio"] is None
    assert len(body["downloads"]["months"]) == 12


# --- listening in Audiobookshelf (AP-222) ----------------------------------------------------


def _heard(
    item: str, seconds: float, title: str, *authors: str, narrator: str = ""
) -> ListenedBook:
    return ListenedBook(
        library_item_id=item,
        seconds=seconds,
        title=title,
        authors=list(authors),
        narrators=[narrator] if narrator else [],
    )


@pytest.fixture
async def abs_server(app: FastAPI) -> FakeAdapters:
    adapters = FakeAdapters()
    app.state.adapters = adapters
    await app.state.settings_store.update(
        "audiobookshelf", {"url": "http://abs:13378", "token": "abs-secret-token"}
    )
    return adapters


async def test_listening_is_ranked_over_all_accounts(
    app: FastAPI, client: httpx.AsyncClient, abs_server: FakeAdapters
) -> None:
    (first, _, _), _ = await _catalog(app)
    today = utcnow().date()
    long_ago = (today - timedelta(days=90)).isoformat()
    fake = abs_server.fake_library
    fake.accounts = [
        AbsUser(id="abs-anna", username="Anna"),
        AbsUser(id="abs-ben", username="ben"),
        AbsUser(id="abs-gast", username="gast"),
        AbsUser(id="abs-kaputt", username="kaputt"),
    ]
    fake.listening = {
        "abs-anna": ListeningStats(
            total_seconds=10_000,
            days={today.isoformat(): 1_000, long_ago: 9_000},
            books=[
                _heard("li-1", 6_000, "Band 1", "Robert Jordan", narrator="Helmut Krauss"),
                _heard("li-2", 4_000, "Mistborn", "Brandon Sanderson", "Robert Jordan"),
            ],
        ),
        "abs-ben": ListeningStats(
            total_seconds=3_000,
            days={today.isoformat(): 3_000},
            books=[_heard("li-2", 3_000, "Mistborn", "Brandon Sanderson", "Robert Jordan")],
        ),
        # Never listened: not listed.
        "abs-gast": ListeningStats(),
        # "abs-kaputt" is missing: the fake answers 404.
    }
    async with app.state.session_factory() as session:
        session.add(User(login="anna", display_name="Anna A.", abs_user_id="abs-anna"))
        session.add(LibraryItem(book_id=first, path="RJ/1", abs_item_id="li-1"))
        await session.commit()

    response = await client.get("/api/v1/stats/listening")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "ok"
    assert body["failed_accounts"] == 1
    assert body["total_seconds"] == 13_000
    assert [
        (entry["username"], entry["login"], entry["name"], entry["seconds"], entry["books"])
        for entry in body["listeners"]
    ] == [("Anna", "anna", "Anna A.", 10_000, 2), ("ben", None, None, 3_000, 1)]
    assert body["listeners"][0]["recent_seconds"] == 1_000
    assert [
        (entry["name"], entry["seconds"], entry["books"], entry["listeners"])
        for entry in body["authors"]
    ] == [("Robert Jordan", 13_000, 2, 2), ("Brandon Sanderson", 7_000, 1, 2)]
    assert body["narrators"] == [
        {"name": "Helmut Krauss", "seconds": 6_000, "books": 1, "listeners": 1}
    ]
    assert [(entry["title"], entry["seconds"], entry["listeners"]) for entry in body["books"]] == [
        ("Mistborn", 7_000, 2),
        ("Band 1", 6_000, 1),
    ]
    # Linked to the catalog through the library item.
    assert body["books"][1]["book_id"] == first
    assert body["books"][0]["book_id"] is None
    assert body["months"][-1]["seconds"] == 4_000
    assert sum(month["seconds"] for month in body["months"]) == 13_000


async def test_listening_is_kept_for_some_minutes(
    client: httpx.AsyncClient, abs_server: FakeAdapters
) -> None:
    fake = abs_server.fake_library
    fake.accounts = [AbsUser(id="abs-anna", username="Anna")]
    fake.listening = {"abs-anna": ListeningStats(total_seconds=60)}

    await client.get("/api/v1/stats/listening")
    fake.listening["abs-anna"] = ListeningStats(total_seconds=120)
    kept = (await client.get("/api/v1/stats/listening")).json()
    fresh = (await client.get("/api/v1/stats/listening", params={"refresh": True})).json()

    assert fake.listening_calls == ["abs-anna", "abs-anna"]
    assert kept["total_seconds"] == 60
    assert fresh["total_seconds"] == 120


async def test_listening_without_audiobookshelf(client: httpx.AsyncClient) -> None:
    body: dict[str, Any] = (await client.get("/api/v1/stats/listening")).json()

    assert body["status"] == "not_configured"
    assert "nicht eingerichtet" in body["message"]
    assert body["listeners"] == []


async def test_listening_when_audiobookshelf_does_not_answer(
    client: httpx.AsyncClient, abs_server: FakeAdapters
) -> None:
    abs_server.fake_library.unreachable = True

    body = (await client.get("/api/v1/stats/listening")).json()

    assert body["status"] == "unavailable"
    assert body["message"] == "Audiobookshelf antwortet nicht: connection refused"
    # Kept for a minute, so the page does not hammer a server that is down.
    abs_server.fake_library.unreachable = False
    abs_server.fake_library.accounts = [AbsUser(id="abs-anna", username="Anna")]
    again = (await client.get("/api/v1/stats/listening")).json()
    assert again["status"] == "unavailable"
    fresh = (await client.get("/api/v1/stats/listening", params={"refresh": True})).json()
    assert fresh["status"] == "ok"


async def test_failed_downloads_stay_counted_after_they_are_gone(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    async with app.state.session_factory() as session:
        healed = Download(name="Band 1", stage=DownloadStage.REMOVED)
        dropped = Download(name="Band 2", stage=DownloadStage.REMOVED, error="kaputt")
        fine = Download(name="Band 3", stage=DownloadStage.REMOVED)
        session.add_all([healed, dropped, fine])
        await session.flush()
        session.add(HistoryEvent(event_type="download.healed", message="x", download_id=healed.id))
        await session.commit()

    downloads = (await client.get("/api/v1/stats")).json()["downloads"]

    assert (downloads["total"], downloads["failed"]) == (3, 2)


# --- space per person, indexer quality, disks over time --------------------------------------


async def _requested_books(app: FastAPI) -> None:
    """Anna asked for two books, Ben for one of them as well; a third book nobody asked for."""
    (first, second, third), _ = await _catalog(app)
    async with app.state.session_factory() as session:
        ben = User(login="ben")
        session.add_all([User(login="anna", display_name="Anna A."), ben])
        await session.flush()
        wishes = [
            Wish(book_id=book, language="de", requested_by="anna", status=WishStatus.FULFILLED)
            for book in (first, second)
        ]
        session.add_all(wishes)
        await session.flush()
        session.add(WishFollower(wish_id=wishes[1].id, user_id=ben.id))
        session.add_all(
            [
                LibraryItem(book_id=first, path="RJ/1", abs_item_id="li-1", size_bytes=3 * GB),
                LibraryItem(book_id=second, path="RJ/2", abs_item_id="li-2", size_bytes=2 * GB),
                LibraryItem(book_id=third, path="RJ/3", abs_item_id="li-3", size_bytes=9 * GB),
            ]
        )
        await session.commit()


def _space(body: dict[str, Any]) -> list[tuple[Any, ...]]:
    return [
        (
            person["login"],
            person["name"],
            person["books"],
            person["size_bytes"],
            person["unheard_books"],
            person["unheard_bytes"],
        )
        for person in body["people"]
    ]


async def test_space_per_person_with_what_nobody_heard(
    app: FastAPI, client: httpx.AsyncClient, abs_server: FakeAdapters
) -> None:
    await _requested_books(app)
    fake = abs_server.fake_library
    fake.accounts = [AbsUser(id="abs-gast", username="gast")]
    # Heard by somebody who asked for neither: it is not "never heard".
    fake.listening = {
        "abs-gast": ListeningStats(total_seconds=60, books=[_heard("li-1", 60, "Band 1")])
    }

    body = (await client.get("/api/v1/stats/space")).json()

    assert body["status"] == "ok"
    assert _space(body) == [
        ("anna", "Anna A.", 2, 5 * GB, 1, 2 * GB),
        ("ben", None, 1, 2 * GB, 1, 2 * GB),
    ]


async def test_space_per_person_without_audiobookshelf(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    await _requested_books(app)

    body = (await client.get("/api/v1/stats/space")).json()

    assert body["status"] == "not_configured"
    assert _space(body) == [
        ("anna", "Anna A.", 2, 5 * GB, None, None),
        ("ben", None, 1, 2 * GB, None, None),
    ]


async def test_indexer_quality(app: FastAPI, client: httpx.AsyncClient) -> None:
    now = utcnow()
    async with app.state.session_factory() as session:
        release = Release(indexer_id="1", indexer_name="Indexer A", guid="g1", title="Band 1")
        session.add(release)
        await session.flush()
        downloads = [
            Download(
                release_id=release.id,
                name=f"Download {number}",
                stage=DownloadStage.REMOVED,
                created_at=now - timedelta(minutes=minutes),
                completed_at=now,
            )
            for number, minutes in enumerate((4, 10, 600))
        ]
        # Arrived, but blocked afterwards: the import could not use it.
        unusable = Download(
            release_id=release.id, name="Kaputt", stage=DownloadStage.SEEDING, completed_at=now
        )
        gone = Download(release_id=release.id, name="Weg", stage=DownloadStage.MISSING)
        cancelled = Download(release_id=release.id, name="Abbruch", stage=DownloadStage.REMOVED)
        session.add_all([*downloads, unusable, gone, cancelled])
        await session.flush()
        session.add(
            ReleaseBlock(
                indexer_id="1",
                indexer_name="Indexer A",
                guid="g1",
                title="Band 1",
                reason="Download unbrauchbar",
                download_id=unusable.id,
            )
        )
        await session.commit()

    (share,) = (await client.get("/api/v1/stats")).json()["downloads"]["indexers"]

    assert (share["downloads"], share["succeeded"], share["failed"]) == (6, 3, 2)
    assert share["success_rate"] == pytest.approx(0.6)
    assert share["median_seconds"] == pytest.approx(600)


async def test_traffic_and_disks_over_time(app: FastAPI, client: httpx.AsyncClient) -> None:
    today = utcnow().date()
    async with app.state.session_factory() as session:
        session.add(
            TransferDay(
                day=today,
                client="qbittorrent",
                category="audioarr",
                indexer="Indexer A",
                downloaded_bytes=GB,
                uploaded_bytes=2 * GB,
            )
        )
        await session.commit()

    body = (await client.get("/api/v1/stats")).json()

    assert body["transfers"]["since"] == today.isoformat()
    assert body["transfers"]["months"]["uploaded_bytes"] == 2 * GB
    assert [trend["path"] for trend in body["storage"]] == [
        disk["paths"][0] for disk in body["disks"] if disk["error"] is None
    ]


async def test_the_disks_are_measured_by_a_job(app: FastAPI, tmp_path: Path) -> None:
    await app.state.settings_store.update("library", {"root": str(tmp_path)})
    registry = app.state.job_registry
    assert "stats.disks" in [job.kind for job in registry.recurring]

    context = JobContext(job_id=1, kind="stats.disks", payload={}, attempt=1, max_attempts=1)
    result = await registry.require("stats.disks").handler(context)

    assert result is not None and result["disks"] >= 1
    async with app.state.session_factory() as session:
        rows = (await session.scalars(select(DiskDay).where(DiskDay.path == str(tmp_path)))).all()
    assert len(rows) == 1
    assert rows[0].used_bytes + rows[0].free_bytes <= rows[0].total_bytes
