from pathlib import Path

import httpx
from fastapi import FastAPI
from sqlalchemy import select

from audioarr.db.models import Book, Download, DownloadStage, ImportJob, ImportStatus, Job, Release
from audioarr.jobs.importing import IMPORT_RUN

from ..fakes import FakeMetadata

PLAN = {
    "folders": ["Robert Jordan", "Das Rad der Zeit (DE)", "02 - Die Jagd beginnt"],
    "problems": [
        {"code": "runtime_mismatch", "detail": "10 statt 900 Minuten", "rel_path": ""},
        {"code": "archive", "detail": "", "rel_path": "extras.zip"},
    ],
    "warnings": [{"code": "cover_missing", "detail": "", "rel_path": ""}],
}


async def _waiting_import(app: FastAPI) -> int:
    async with app.state.session_factory() as session:
        job = ImportJob(
            source_path="/data/downloads/Die Jagd beginnt",
            status=ImportStatus.NEEDS_ATTENTION,
            result={"plan": PLAN},
        )
        session.add(job)
        await session.commit()
        return job.id


async def test_waiting_imports_show_their_problems(app: FastAPI, client: httpx.AsyncClient) -> None:
    import_id = await _waiting_import(app)

    listed = (await client.get("/api/v1/imports", params={"status": "needs_attention"})).json()
    other = (await client.get("/api/v1/imports", params={"status": "completed"})).json()

    assert [entry["id"] for entry in listed] == [import_id]
    assert other == []
    shown = listed[0]
    assert shown["target"] == "Robert Jordan/Das Rad der Zeit (DE)/02 - Die Jagd beginnt"
    runtime, archive = shown["problems"]
    assert runtime["text"] == "Die Laufzeit weicht stark vom Katalog ab (10 statt 900 Minuten)"
    assert runtime["overridable"] is True
    assert runtime["choices"] == []
    assert (archive["code"], archive["overridable"]) == ("archive", False)
    assert shown["warnings"][0]["text"] == "Kein Cover"


async def test_accepting_a_problem_runs_the_import_again(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    import_id = await _waiting_import(app)

    refused = await client.post(f"/api/v1/imports/{import_id}/run", json={"accept": ["archive"]})
    response = await client.post(
        f"/api/v1/imports/{import_id}/run", json={"accept": ["runtime_mismatch"]}
    )
    again = await client.post(f"/api/v1/imports/{import_id}/run")

    assert refused.status_code == 409
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "pending"
    assert response.json()["accepted"] == ["runtime_mismatch"]
    assert again.status_code == 409
    async with app.state.session_factory() as session:
        jobs = (await session.scalars(select(Job).where(Job.kind == IMPORT_RUN))).all()
        assert [job.payload for job in jobs] == [{"import_job_id": import_id}]


async def test_unknown_import(client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/v1/imports/99")).status_code == 404


async def _configure_folders(app: FastAPI) -> None:
    store = app.state.settings_store
    await store.update(
        "qbittorrent",
        {
            "save_path": "/downloads/audioarr",
            "path_mappings": [{"remote": "/downloads", "local": "/srv/media/downloads/torrents"}],
        },
    )
    await store.update("library", {"root": "/srv/media/books"})


async def test_import_a_folder_by_hand(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    await _configure_folders(app)
    wish = (await client.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})).json()
    source = "/srv/media/downloads/torrents/audioarr/Die Jagd beginnt"

    response = await client.post(
        "/api/v1/imports",
        json={"source_path": source + "/", "wish_id": wish["id"], "accept": ["order_unclear"]},
    )

    assert response.status_code == 201, response.text
    created = response.json()
    assert (created["status"], created["source_path"]) == ("pending", source)
    assert (created["wish_id"], created["book_id"]) == (wish["id"], wish["book"]["id"])
    assert created["accepted"] == ["order_unclear"]
    async with app.state.session_factory() as session:
        jobs = (await session.scalars(select(Job).where(Job.kind == IMPORT_RUN))).all()
        assert [job.payload for job in jobs] == [{"import_job_id": created["id"]}]


async def test_manual_imports_read_only_from_the_download_folders(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    unknown = await client.post(
        "/api/v1/imports", json={"source_path": "/srv/media/downloads/x", "book_id": 1}
    )
    await _configure_folders(app)
    wish = (await client.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})).json()
    book_id = wish["book"]["id"]

    async def attempt(path: str) -> httpx.Response:
        return await client.post("/api/v1/imports", json={"source_path": path, "book_id": book_id})

    assert unknown.status_code == 409
    assert "Kein Download-Ordner" in unknown.json()["detail"]
    assert (await attempt("/config/secret.key")).status_code == 409
    assert (await attempt("/srv/media/downloads/torrents/../../books/x")).status_code == 409
    assert (await attempt("/srv/media/downloads/torrents")).status_code == 409
    assert (await attempt("relative/path")).status_code == 409
    both = await client.post(
        "/api/v1/imports",
        json={"source_path": "/srv/media/downloads/torrents/x", "book_id": 1, "wish_id": 1},
    )
    assert both.status_code == 422


async def test_a_rerun_can_name_another_book(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    import_id = await _waiting_import(app)
    wish = (await client.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})).json()
    book_id = wish["book"]["id"]

    wrong = await client.post(
        f"/api/v1/imports/{import_id}/run", json={"book_id": book_id, "edition_id": 999}
    )
    response = await client.post(f"/api/v1/imports/{import_id}/run", json={"book_id": book_id})

    assert wrong.status_code == 422
    assert response.status_code == 200
    assert response.json()["book_id"] == book_id


async def test_existing_downloads_are_listed_with_a_suggestion(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata, tmp_path: Path
) -> None:
    torrents = tmp_path / "torrents"
    (torrents / "Robert Jordan - Die Jagd beginnt").mkdir(parents=True)
    (torrents / "Robert Jordan - Die Jagd beginnt" / "01.mp3").write_bytes(b"x" * 1000)
    (torrents / "Serien" / "Band 1").mkdir(parents=True)
    (torrents / "Serien" / "Band 1" / "01.m4b").write_bytes(b"x")
    (torrents / "LTB 500").mkdir()
    (torrents / "LTB 500" / "ltb.cbz").write_bytes(b"x")
    await app.state.settings_store.update(
        "qbittorrent",
        {
            "save_path": "/downloads/audioarr",
            "path_mappings": [{"remote": "/downloads", "local": str(torrents)}],
        },
    )
    await app.state.settings_store.update("library", {"root": str(tmp_path / "books")})
    wish = (await client.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})).json()

    response = await client.get("/api/v1/imports/existing")

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["roots"], body["folder"], body["hidden"]) == ([str(torrents)], str(torrents), 1)
    jagd, serien = body["entries"]
    assert (jagd["name"], jagd["audio_files"], jagd["audio_bytes"]) == (
        "Robert Jordan - Die Jagd beginnt",
        1,
        1000,
    )
    assert jagd["parsed"]["title"] == "Die Jagd beginnt"
    assert jagd["suggestion"] == {
        "wish_id": wish["id"],
        "book_id": wish["book"]["id"],
        "title": "Die Jagd beginnt",
        "authors": ["Robert Jordan"],
    }
    assert (serien["subfolders"], serien["last_import"]) == (1, None)

    inner = await client.get("/api/v1/imports/existing", params={"path": serien["path"]})
    assert [entry["name"] for entry in inner.json()["entries"]] == ["Band 1"]
    everything = await client.get("/api/v1/imports/existing", params={"everything": "true"})
    assert len(everything.json()["entries"]) == 3
    outside = await client.get("/api/v1/imports/existing", params={"path": str(tmp_path)})
    assert outside.status_code == 409
    assert "Nur Ordner in" in outside.json()["detail"]


async def test_import_an_existing_download_as_an_audible_edition(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    await _configure_folders(app)
    source = "/srv/media/downloads/torrents/Robert Jordan - Die Jagd beginnt"

    response = await client.post(
        "/api/v1/imports", json={"source_path": source, "edition_asin": "B0RAD00002"}
    )

    assert response.status_code == 201, response.text
    created = response.json()
    async with app.state.session_factory() as session:
        book = await session.get(Book, created["book_id"])
        assert book is not None and book.title == "Die Jagd beginnt"
        job = await session.get(ImportJob, created["id"])
        assert job is not None and job.edition_id is not None and job.wish_id is None
    unknown = await client.post(
        "/api/v1/imports", json={"source_path": source, "edition_asin": "B0UNKNOWN0"}
    )
    assert unknown.status_code == 404
    both = await client.post(
        "/api/v1/imports",
        json={"source_path": source, "edition_asin": "B0RAD00002", "edition_id": 1},
    )
    assert both.status_code == 422


async def test_problem_details_read_in_german(app: FastAPI, client: httpx.AsyncClient) -> None:
    async with app.state.session_factory() as session:
        job = ImportJob(
            source_path="/data/downloads/Die Rache der Zwerge",
            status=ImportStatus.NEEDS_ATTENTION,
            result={
                "plan": {
                    "folders": [],
                    "problems": [
                        {
                            "code": "runtime_mismatch",
                            "detail": "expected 1496 min, found 804 min",
                            "rel_path": "",
                        },
                        {
                            "code": "language_mismatch",
                            "detail": "tags say en, catalog says de",
                            "rel_path": "",
                        },
                    ],
                }
            },
        )
        session.add(job)
        await session.commit()
        import_id = job.id

    shown = (await client.get(f"/api/v1/imports/{import_id}")).json()

    assert [problem["text"] for problem in shown["problems"]] == [
        "Die Laufzeit weicht stark vom Katalog ab (Katalog 24 h 56 min, Download 13 h 24 min)",
        "Die Sprache der Dateien passt nicht zum Katalog (Tags: en, Katalog: de)",
    ]


async def test_review_puts_catalog_and_download_side_by_side(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    wish = (await client.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})).json()
    async with app.state.session_factory() as session:
        release = Release(
            wish_id=wish["id"],
            indexer_id="mam",
            indexer_name="MyAnonamouse",
            guid="1",
            title="Die Jagd beginnt [GER / MP3]",
            size_bytes=1_000_000,
            seeders=9,
            attributes={},
        )
        session.add(release)
        await session.flush()
        download = Download(
            release_id=release.id,
            wish_id=wish["id"],
            name=release.title,
            stage=DownloadStage.SEEDING,
            seeding_seconds=3600,
            min_seed_seconds=72 * 3600,
        )
        session.add(download)
        await session.flush()
        job = ImportJob(
            source_path="/data/downloads/Die Jagd beginnt",
            status=ImportStatus.NEEDS_ATTENTION,
            wish_id=wish["id"],
            book_id=wish["book"]["id"],
            download_id=download.id,
            result={
                "plan": {
                    "folders": [],
                    "problems": [
                        {
                            "code": "runtime_mismatch",
                            "detail": "expected 100 min, found 50 min",
                            "rel_path": "",
                        }
                    ],
                    "found": {
                        "files": 2,
                        "bytes": 2_000_000,
                        "duration_seconds": 3000.0,
                        "formats": ["mp3"],
                        "bitrate_kbps": 64,
                        "tag_title": "Die Jagd beginnt",
                        "tag_language": "de",
                    },
                }
            },
        )
        session.add(job)
        await session.commit()
        import_id = job.id

    shown = (await client.get(f"/api/v1/imports/{import_id}/review")).json()

    assert shown["catalog"]["title"] == wish["book"]["title"]
    assert shown["found"] == {
        "files": 2,
        "bytes": 2_000_000,
        "duration_seconds": 3000.0,
        "formats": ["mp3"],
        "bitrate_kbps": 64,
        "tag_title": "Die Jagd beginnt",
        "tag_language": "de",
    }
    runtime = shown["catalog"]["runtime_minutes"]
    assert shown["runtime_deviation"] == round((3000 - runtime * 60) / (runtime * 60), 3)
    assert shown["download"]["stage"] == "seeding"
    assert shown["download"]["seed_satisfied"] is False
    assert shown["download"]["release"]["indexer_name"] == "MyAnonamouse"
    assert shown["replaceable"] is True


async def test_review_of_an_old_plan_reads_what_it_can(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    async with app.state.session_factory() as session:
        job = ImportJob(
            source_path="/data/downloads/Die Jagd beginnt",
            status=ImportStatus.NEEDS_ATTENTION,
            result={
                "plan": {
                    "folders": [],
                    "files": [
                        {"name": "01.m4b", "size": 500, "source": "/x/01.m4b"},
                        {"name": "02.m4b", "size": 700, "source": "/x/02.m4b"},
                    ],
                    "problems": [
                        {
                            "code": "runtime_mismatch",
                            "detail": "expected 100 min, found 50 min",
                            "rel_path": "",
                        }
                    ],
                }
            },
        )
        session.add(job)
        await session.commit()
        import_id = job.id

    shown = (await client.get(f"/api/v1/imports/{import_id}/review")).json()

    assert shown["catalog"] is None
    assert shown["download"] is None
    assert shown["replaceable"] is False
    assert (shown["found"]["files"], shown["found"]["bytes"]) == (2, 1200)
    assert (shown["found"]["duration_seconds"], shown["found"]["formats"]) == (3000.0, ["m4b"])


async def test_review_of_an_unknown_import(client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/v1/imports/99/review")).status_code == 404
