"""The full check of the library: every folder looked at by the model, three at a time, and
one overview of what stands out."""

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete, select

from audioarr.config import Settings
from audioarr.core.ai import AiService
from audioarr.core.library.full_check import Code, findings
from audioarr.core.settings import AiSettings
from audioarr.db.models import Job, JobStatus, LibraryCheck, LibraryItem
from audioarr.integrations.ai.base import AiClient, ChatAnswer, ChatMessage
from audioarr.integrations.base import IntegrationUnavailableError
from audioarr.jobs import full_check as full_check_jobs
from audioarr.jobs.registry import JobContext, RetryLater
from audioarr.jobs.worker import JobWorker
from audioarr.main import create_app

from ..fakes import answer, default_fake
from ..importer.conftest import make_files

AUDIO = b"ID3" + b"\x01" * 100
GOOD = "Robert Jordan/Das Rad der Zeit (DE)/01 - Drohende Schatten"
WRONG = "Robert Jordan/Das Rad der Zeit (DE)/02 - Die Jagd beginnt"
THIRD = "Robert Jordan/Das Rad der Zeit (DE)/03 - Die Hoffnung des Drachen"
BOOKS = {GOOD: "B0RAD00001", WRONG: "B0RAD00002", THIRD: "B0RAD00003"}
URL = "/api/v1/library/full-check"


class Model:
    """A language model that answers by the folder it is asked about, a moment later."""

    name = "Fake AI"

    def __init__(self, *, wrong: str = "", broken: str = "") -> None:
        self.wrong = wrong
        self.broken = broken
        self.asked: list[str] = []
        self.busy = 0
        self.most = 0

    async def chat(
        self,
        messages: list[ChatMessage],
        *,
        schema: dict[str, Any] | None = None,
        max_output_tokens: int | None = None,
    ) -> ChatAnswer:
        prompt = "\n".join(message.content for message in messages)
        if "Which edition" in prompt:
            return answer({"asin": None, "confidence": "low", "reason": "Keiner passt."})
        self.busy += 1
        self.most = max(self.most, self.busy)
        try:
            await asyncio.sleep(0.05)
        finally:
            self.busy -= 1
        folder = next(path for path in BOOKS if path.rsplit("/", 1)[1] in prompt)
        self.asked.append(folder)
        if folder == self.broken:
            raise IntegrationUnavailableError("Fake AI: nicht erreichbar")
        if folder == self.wrong:
            return answer({"linked": "no", "reason": "Die Dateien nennen ein anderes Buch."})
        return answer({"linked": "yes", "reason": "Alles passt."})

    async def aclose(self) -> None:
        return None


@pytest.fixture
async def app(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[FastAPI]:
    """The app with an in-memory Audible everywhere, also in its jobs."""
    monkeypatch.setattr("audioarr.main.build_metadata_provider", lambda *a, **k: default_fake())
    monkeypatch.setattr(full_check_jobs, "TICK", timedelta(0))
    application = create_app(settings)
    async with application.router.lifespan_context(application):
        yield application


async def _library(app: FastAPI, tmp_path: Path) -> None:
    library = tmp_path / "books"
    for path, asin in BOOKS.items():
        title = path.rsplit(" - ", 1)[1]
        meta = {"title": title, "authors": ["Robert Jordan"], "asin": asin}
        make_files(library / path, {"01.mp3": AUDIO, "metadata.json": json.dumps(meta)})
    await app.state.settings_store.update("library", {"root": str(library)})
    async with app.state.session_factory() as session:
        await session.execute(delete(Job))
        await session.commit()


async def _model(app: FastAPI, model: Model) -> None:
    await app.state.settings_store.update(
        "ai", {"provider": "anthropic", "anthropic_api_key": "sk-ant-test-key-123456"}
    )
    service: AiService = app.state.ai

    def build(_settings: AiSettings) -> AiClient:
        return model  # type: ignore[return-value]

    service.client_factory = build


async def _jobs(app: FastAPI, kind: str) -> list[Job]:
    async with app.state.session_factory() as session:
        return list(await session.scalars(select(Job).where(Job.kind == kind).order_by(Job.id)))


async def _work(app: FastAPI) -> None:
    """Run everything that is queued, as the worker of the app does (the API tests stop it)."""
    await JobWorker(app.state.jobs, concurrency=7).run_until_idle()


async def test_every_book_is_checked_three_at_a_time_and_summed_up(
    app: FastAPI, client: httpx.AsyncClient, tmp_path: Path
) -> None:
    await _library(app, tmp_path)
    model = Model(wrong=WRONG)
    await _model(app, model)

    before = (await client.get(URL)).json()
    assert before["state"] == "never" and before["configured"] is True

    started = await client.post(URL)
    assert started.status_code == 202, started.text
    assert started.json()["state"] == "running" and started.json()["phase"] == "reading"
    again = await client.post(URL)
    assert again.status_code == 202
    assert len(await _jobs(app, "library.full_check")) == 1

    await _work(app)

    done = (await client.get(URL)).json()
    assert done["state"] == "done", done
    assert (done["total"], done["done"]) == (3, 3)
    assert sorted(set(model.asked)) == sorted(BOOKS)
    assert 2 <= model.most <= 3
    report = done["report"]
    assert (report["checked"], report["failed"], report["fine"], report["flagged"]) == (3, 0, 2, 1)
    assert report["by_code"] == {"wrong_book": 1}
    [book] = report["books"]
    assert book["path"] == WRONG and book["title"] == "Die Jagd beginnt"
    assert book["findings"][0]["code"] == "wrong_book"
    assert book["findings"][0]["detail"] == "Die Dateien nennen ein anderes Buch."


async def test_a_folder_that_cannot_be_checked_is_tried_again_and_named(
    app: FastAPI, client: httpx.AsyncClient, tmp_path: Path
) -> None:
    await _library(app, tmp_path)
    model = Model(broken=THIRD)
    await _model(app, model)

    await client.post(URL)
    await _work(app)

    done = (await client.get(URL)).json()
    assert done["state"] == "done", done
    assert model.asked.count(THIRD) == 3 and model.asked.count(GOOD) == 1
    report = done["report"]
    assert (report["checked"], report["failed"], report["fine"]) == (2, 1, 2)
    [book] = report["books"]
    assert book["path"] == THIRD and "nicht erreichbar" in book["error"]


async def _step(app: FastAPI) -> None:
    """One step of the run by hand, once the library is read."""
    [run] = await _jobs(app, "library.full_check")
    async with app.state.session_factory() as session:
        for key in ("sync_job", "chapters_job"):
            job = await session.get(Job, run.payload[key])
            assert job is not None
            job.status = JobStatus.SUCCEEDED
        await session.commit()
    handler = app.state.job_registry.require("library.full_check").handler
    await handler(
        JobContext(job_id=run.id, kind=run.kind, payload=run.payload, attempt=1, max_attempts=3)
    )


async def _read_library(app: FastAPI) -> None:
    await app.state.library_sync.run(
        JobContext(job_id=1, kind="library.sync", payload={}, attempt=1, max_attempts=2)
    )
    async with app.state.session_factory() as session:
        await session.execute(delete(Job))
        await session.commit()


async def test_a_run_can_be_stopped(
    app: FastAPI, client: httpx.AsyncClient, tmp_path: Path
) -> None:
    await app.state.job_worker.stop(grace=0)
    await _library(app, tmp_path)
    await _read_library(app)
    await _model(app, Model())
    await client.post(URL)
    with pytest.raises(RetryLater):
        await _step(app)
    assert [job.status for job in await _jobs(app, "ai.library_check")] == [JobStatus.QUEUED] * 3

    stopped = await client.post(f"{URL}/cancel")

    assert stopped.status_code == 200, stopped.text
    assert stopped.json()["state"] == "cancelled" and stopped.json()["done"] == 0
    assert [job.status for job in await _jobs(app, "ai.library_check")] == [JobStatus.CANCELLED] * 3


async def test_the_run_waits_at_the_token_limit(
    app: FastAPI, client: httpx.AsyncClient, tmp_path: Path
) -> None:
    await app.state.job_worker.stop(grace=0)
    await _library(app, tmp_path)
    await _read_library(app)
    model = Model()
    await _model(app, model)
    await app.state.settings_store.update(
        "ai",
        {
            "provider": "anthropic",
            "anthropic_api_key": "sk-ant-test-key-123456",
            "max_tokens_per_day": 1000,
        },
    )
    # One answer uses up the day.
    definition = app.state.job_registry.require("ai.library_check")
    await client.post(URL)
    with pytest.raises(RetryLater):
        await _step(app)
    first = (await _jobs(app, "ai.library_check"))[0]
    result = await definition.handler(
        JobContext(
            job_id=first.id, kind=first.kind, payload=first.payload, attempt=1, max_attempts=1
        )
    )
    assert result is not None and result["ok"] is True

    with pytest.raises(RetryLater) as waiting:
        await _step(app)

    assert waiting.value.delay == full_check_jobs.LIMIT_PAUSE
    paused = (await client.get(URL)).json()
    assert paused["state"] == "running" and paused["phase"] == "paused_limit"
    assert paused["note"].startswith("Grenze erreicht")
    assert paused["max_tokens_per_day"] == 1000


async def test_without_a_provider_nothing_starts(
    app: FastAPI, client: httpx.AsyncClient, tmp_path: Path
) -> None:
    await _library(app, tmp_path)

    response = await client.post(URL)

    assert response.status_code == 409
    assert (await client.get(URL)).json()["configured"] is False
    assert await _jobs(app, "library.full_check") == []


def test_a_second_copy_is_named_once_and_no_target_is_the_folder_itself() -> None:
    item = LibraryItem(id=1, path="A/B", book_id=1)
    check = LibraryCheck(
        library_item_id=1,
        status="review",
        expected_path="A/B",
        ignored=False,
        findings=[{"code": "duplicate"}],
    )

    assert [found.code for found in findings(item, None, check, None, duplicate=True)] == [
        Code.DUPLICATE
    ]

    check.findings = [{"code": "duplicate"}, {"code": "author_folder"}]
    [sorting, _] = findings(item, None, check, None, duplicate=True)
    assert (sorting.code, sorting.reasons, sorting.detail) == (
        Code.SORTING,
        ["author_folder"],
        None,
    )
