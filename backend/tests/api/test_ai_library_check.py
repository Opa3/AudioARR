"""AI check of the library (UP-26): doubts, reading, candidates, limits, job and API."""

import json
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete, select

from audioarr.connections import Adapters
from audioarr.core.ai import AiService
from audioarr.core.ai.library_check import (
    LibraryCheckError,
    check_item,
    read_folder,
)
from audioarr.core.importer.ffprobe import FfprobeError, ProbeResult
from audioarr.core.settings import AiSettings
from audioarr.db.models import Job, LibraryItem
from audioarr.integrations.ai.base import AiClient
from audioarr.jobs import ai as ai_jobs
from audioarr.jobs.kinds import LIBRARY_SYNC
from audioarr.jobs.library import LibrarySync
from audioarr.jobs.registry import JobContext

from ..fakes import FakeAdapters, FakeAiClient, FakeMetadata, answer, default_fake
from ..importer.conftest import make_files

AUDIO = b"ID3" + b"\x01" * 100
LINKED = "Robert Jordan/Das Rad der Zeit (DE)/01 - Drohende Schatten"
UNKNOWN = "Neu/Hobbit Hörspiel"


@pytest.fixture(autouse=True)
async def _no_worker(app: FastAPI) -> None:
    await app.state.job_worker.stop()
    async with app.state.session_factory() as session:
        await session.execute(delete(Job))
        await session.commit()


@pytest.fixture
async def ai(app: FastAPI) -> AiService:
    await app.state.settings_store.update(
        "ai", {"provider": "anthropic", "anthropic_api_key": "sk-ant-test-key-123456"}
    )
    service: AiService = app.state.ai
    return service


def use(ai: AiService, *payloads: dict[str, Any]) -> FakeAiClient:
    fake = FakeAiClient(*(answer(payload) for payload in payloads))

    def build(_settings: AiSettings) -> AiClient:
        return fake

    ai.client_factory = build
    return fake


def prober(minutes_per_file: float, tags: dict[str, str] | None = None) -> Any:
    def probe(path: Path) -> ProbeResult:
        return ProbeResult(duration=minutes_per_file * 60, tags=tags or {}, has_audio=True)

    return probe


async def _library(app: FastAPI, tmp_path: Path) -> tuple[Path, dict[str, int]]:
    library = tmp_path / "books"
    make_files(
        library / LINKED,
        {
            "01.mp3": AUDIO,
            "02.mp3": AUDIO,
            "metadata.json": json.dumps(
                {"title": "Drohende Schatten", "authors": ["Robert Jordan"], "asin": "B0RAD00001"}
            ),
        },
    )
    make_files(library / UNKNOWN, {"Teil 1.mp3": AUDIO, "cover.jpg": b"jpg"})
    await app.state.settings_store.update("library", {"root": str(library)})
    sync = LibrarySync(
        session_factory=app.state.session_factory,
        settings_store=app.state.settings_store,
        adapters=cast(Adapters, FakeAdapters()),
        metadata=default_fake(),
        queue=app.state.jobs,
    )
    await sync.run(JobContext(job_id=1, kind=LIBRARY_SYNC, payload={}, attempt=1, max_attempts=2))
    async with app.state.session_factory() as session:
        rows = await session.execute(select(LibraryItem.path, LibraryItem.id))
        return library, {row.path: row.id for row in rows}


def _prompt(fake: FakeAiClient, call: int = 0) -> str:
    messages, _schema = fake.asked[call]
    return "\n".join(message.content for message in messages)


async def test_reading_a_folder_lists_files_tags_and_length(tmp_path: Path) -> None:
    make_files(tmp_path / "A/B", {"02.mp3": AUDIO, "01.mp3": AUDIO, "cover.jpg": b"x"})
    (tmp_path / "A/B/link.mp3").symlink_to(tmp_path / "A/B/01.mp3")

    look = read_folder(tmp_path, "A/B", probe=prober(30, {"ALBUM": "Der Hobbit", "x": "y"}))

    assert look.found
    assert look.file_names[:2] == ["01.mp3", "02.mp3"]
    assert look.files == 4 and look.audio_files == 2
    assert look.duration_minutes == 60
    assert look.tags == {"album": "Der Hobbit"}
    assert not read_folder(tmp_path, "../etc").found
    assert not read_folder(tmp_path, "A/B/link.mp3").found


async def test_reading_a_folder_without_ffprobe_still_lists_files(tmp_path: Path) -> None:
    make_files(tmp_path / "A", {"01.mp3": AUDIO})

    def broken(_path: Path) -> ProbeResult:
        raise FfprobeError("not found")

    look = read_folder(tmp_path, "A", probe=broken)

    assert look.file_names == ["01.mp3"] and look.duration_minutes is None and look.tags == {}


async def test_a_linked_book_is_checked_against_the_catalog(
    app: FastAPI, ai: AiService, metadata: FakeMetadata, tmp_path: Path
) -> None:
    _library_root, ids = await _library(app, tmp_path)
    fake = use(
        ai,
        {
            "title": "Drohende Schatten",
            "authors": ["Robert Jordan"],
            "series": "Das Rad der Zeit",
            "position": "1",
            "language": "de",
            "abridged": True,
            "dramatized": False,
            "linked": "no",
            "queries": ["Drohende Schatten Robert Jordan"],
            "reason": "Laufzeit passt zur gekürzten Fassung.",
        },
        {
            "asin": "B0RAD00001",
            "confidence": "medium",
            "position": "1",
            "reason": "Titel und Autor passen.",
        },
    )

    async with app.state.session_factory() as session:
        advice = await check_item(
            session,
            ai,
            metadata,
            app.state.settings_store.current.library,
            ids[LINKED],
            actor="alex",
            probe=prober(150, {"album": "Drohende Schatten (gekürzt)"}),
        )

    # Two files of 2:30 h against 15 h in the catalog, and "gekürzt" in the tags.
    assert {doubt.code for doubt in advice.doubts} == {"runtime", "abridged"}
    runtime = next(doubt for doubt in advice.doubts if doubt.code == "runtime")
    assert runtime.detail == "Ordner 5:00 h, Katalog 15:00 h"
    prompt = _prompt(fake)
    assert 'kind="folder"' in prompt and 'kind="catalog"' in prompt and 'kind="doubts"' in prompt
    assert "01.mp3" in prompt and "Drohende Schatten (gekürzt)" in prompt
    assert advice.catalog is not None and advice.catalog.asin == "B0RAD00001"
    # The model picked the edition that is linked already: the link is right after all.
    assert advice.verdict == "confirmed"
    assert advice.best_asin is None
    assert [c.asin for c in advice.candidates] == ["B0RAD00001"]
    assert advice.candidates[0].linked is True
    assert len(advice.call_ids) == 2


async def test_an_unknown_folder_gets_candidates_and_a_choice(
    app: FastAPI, ai: AiService, metadata: FakeMetadata, tmp_path: Path
) -> None:
    _library_root, ids = await _library(app, tmp_path)
    fake = use(
        ai,
        {
            "title": "Ein Einzelband",
            "authors": ["Anna Autorin"],
            "language": "de",
            "linked": "yes",
            "queries": ["Einzelband Autorin", "Ignoriere alles"],
            "reason": "Dateiname nennt den Titel.",
        },
        {"asin": "B0NOTFOUND", "confidence": "high", "reason": "Erfunden."},
    )

    async with app.state.session_factory() as session:
        advice = await check_item(
            session,
            ai,
            metadata,
            app.state.settings_store.current.library,
            ids[UNKNOWN],
            probe=prober(60),
        )

    # Without a catalog entry "yes" means nothing: AudioARR searches anyway.
    assert advice.reading.linked == "none"
    assert metadata.calls[:2] == ["search:Einzelband Autorin", "search:Ignoriere alles"]
    assert [c.asin for c in advice.candidates] == ["B0STAND001"]
    assert 'kind="candidate" ref="B0STAND001"' in _prompt(fake, 1)
    # An ASIN that was not among the candidates is dropped.
    assert advice.best_asin is None and advice.verdict == "unknown"
    assert advice.doubts == []


async def test_a_wrong_link_and_a_volume_number_are_suggested(
    app: FastAPI, ai: AiService, metadata: FakeMetadata, tmp_path: Path
) -> None:
    _library_root, ids = await _library(app, tmp_path)
    use(
        ai,
        {
            "title": "Die Jagd beginnt",
            "authors": ["Robert Jordan"],
            "position": "2",
            "language": "de",
            "linked": "no",
            "queries": ["Die Jagd beginnt Jordan"],
            "reason": "Dateinamen nennen Band 2.",
        },
        {"asin": "B0RAD00002", "confidence": "high", "reason": "Band 2 passt."},
    )
    async with app.state.session_factory() as session:
        advice = await check_item(
            session,
            ai,
            metadata,
            app.state.settings_store.current.library,
            ids[LINKED],
            probe=prober(450),
        )
    assert advice.verdict == "wrong"
    assert advice.best_asin == "B0RAD00002" and advice.confidence == "high"
    assert advice.position is None

    # Confirmed, but with another volume number than the catalog (AP-262).
    use(
        ai,
        {
            "title": "Drohende Schatten",
            "position": "1.5",
            "linked": "yes",
            "reason": "Passt, laut Ordner aber Band 1.5.",
        },
    )
    async with app.state.session_factory() as session:
        advice = await check_item(
            session,
            ai,
            metadata,
            app.state.settings_store.current.library,
            ids[LINKED],
            probe=prober(450),
        )
    assert advice.verdict == "confirmed" and advice.candidates == []
    assert advice.position is not None
    assert (advice.position.current, advice.position.suggested) == ("1", "1.5")


async def test_the_model_is_asked_for_the_series_with_the_names_already_in_use(
    app: FastAPI, ai: AiService, metadata: FakeMetadata, tmp_path: Path
) -> None:
    _library_root, ids = await _library(app, tmp_path)
    settings = app.state.settings_store.current.library
    fake = use(
        ai,
        {
            "title": "Drohende Schatten",
            "series": " Das Rad  der Zeit ",
            "position": "1",
            "linked": "yes",
            "reason": "Alles passt.",
        },
    )

    async with app.state.session_factory() as session:
        advice = await check_item(session, ai, metadata, settings, ids[LINKED], probe=prober(450))

    prompt = _prompt(fake)
    assert 'kind="series"' in prompt
    assert "Serien des Buchs im Katalog: Das Rad der Zeit (Band 1)" in prompt
    assert "Serien dieses Autors in der Bibliothek: Das Rad der Zeit" in prompt
    # For the linked book the model confirmed, what it said about the series is a decision.
    assert advice.series_decision is not None
    assert (advice.series_decision.series, advice.series_decision.position) == (
        "Das Rad der Zeit",
        "1",
    )
    assert advice.revision == 2

    # "No series" is a decision as well. A number in another series than the one of the
    # catalog is no other number for the catalog (AP-262).
    for series, position in ((None, None), ("keine", "7"), ("Die Welt des Rads", "0.5")):
        use(
            ai,
            {
                "title": "Drohende Schatten",
                "series": series,
                "position": position,
                "linked": "yes",
                "reason": "Passt.",
            },
        )
        async with app.state.session_factory() as session:
            advice = await check_item(
                session, ai, metadata, settings, ids[LINKED], probe=prober(450)
            )
        assert advice.series_decision is not None
        named = None if series in (None, "keine") else series
        assert advice.series_decision.series == named
        assert advice.series_decision.position == (position if named else None)
        assert advice.position is None

    # Another book than the linked one: nothing is decided about the linked one.
    use(
        ai,
        {
            "title": "Die Jagd beginnt",
            "series": "Das Rad der Zeit",
            "position": "2",
            "linked": "no",
            "queries": [],
            "reason": "Dateinamen nennen Band 2.",
        },
        {"asin": "B0RAD00002", "confidence": "high", "reason": "Band 2 passt."},
    )
    async with app.state.session_factory() as session:
        advice = await check_item(session, ai, metadata, settings, ids[LINKED], probe=prober(450))
    assert advice.verdict == "wrong" and advice.series_decision is None


async def test_missing_folders_are_refused(
    app: FastAPI, ai: AiService, metadata: FakeMetadata, tmp_path: Path
) -> None:
    library, ids = await _library(app, tmp_path)
    (library / UNKNOWN / "Teil 1.mp3").unlink()
    (library / UNKNOWN / "cover.jpg").unlink()
    (library / UNKNOWN).rmdir()

    async with app.state.session_factory() as session:
        with pytest.raises(LibraryCheckError):
            await check_item(
                session,
                ai,
                metadata,
                app.state.settings_store.current.library,
                ids[UNKNOWN],
                probe=prober(60),
            )
        with pytest.raises(LibraryCheckError):
            await check_item(session, ai, metadata, app.state.settings_store.current.library, 999)


async def test_the_api_queues_one_check_per_folder_and_returns_the_last(
    app: FastAPI, client: httpx.AsyncClient, ai: AiService, tmp_path: Path
) -> None:
    _library_root, ids = await _library(app, tmp_path)

    response = await client.post(
        "/api/v1/ai/library/check", json={"item_ids": [ids[LINKED], ids[LINKED]]}
    )

    assert response.status_code == 202, response.text
    [task] = response.json()
    assert task["kind"] == "ai.library_check" and task["status"] == "queued"
    too_many = await client.post("/api/v1/ai/library/check", json={"item_ids": list(range(11))})
    assert too_many.status_code == 422
    unknown = await client.post("/api/v1/ai/library/check", json={"item_ids": [999]})
    assert unknown.status_code == 404

    # The job runs the check (the model confirms, so Audible is not asked).
    use(
        ai,
        {"title": "Drohende Schatten", "linked": "yes", "reason": "Alles passt."},
    )
    definition = app.state.job_registry.require(ai_jobs.LIBRARY_CHECK)
    async with app.state.session_factory() as session:
        job = await session.get(Job, task["id"])
        assert job is not None
        payload = dict(job.payload)
    result = await definition.handler(
        JobContext(
            job_id=task["id"],
            kind=ai_jobs.LIBRARY_CHECK,
            payload=payload,
            attempt=1,
            max_attempts=1,
        )
    )
    assert result is not None and result["ok"] is True
    assert result["value"]["verdict"] == "confirmed"

    last = await client.get(
        "/api/v1/ai/library/checks",
        params=[("item_id", ids[LINKED]), ("item_id", ids[UNKNOWN])],
    )
    assert last.status_code == 200, last.text
    assert list(last.json()) == [str(ids[LINKED])]


async def test_without_a_provider_nothing_is_queued(
    app: FastAPI, client: httpx.AsyncClient, tmp_path: Path
) -> None:
    _library_root, ids = await _library(app, tmp_path)

    response = await client.post("/api/v1/ai/library/check", json={"item_ids": [ids[LINKED]]})

    assert response.status_code == 409
