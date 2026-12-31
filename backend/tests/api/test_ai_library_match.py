"""Folders without a book that the rules leave open are judged by the language model; only a
sure answer that passes the checks is linked (``ai.library_match``)."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete, select

from audioarr.connections import Adapters
from audioarr.core.ai import AiService
from audioarr.core.ai.research import WebResearch
from audioarr.core.importer.ffprobe import ProbeResult
from audioarr.core.library import automatch
from audioarr.core.settings import AiSettings
from audioarr.db.models import HistoryEvent, Job, LibraryItem
from audioarr.integrations.ai.base import AiClient
from audioarr.integrations.metadata.base import EditionMetadata
from audioarr.jobs import JobQueue, JobRegistry, JobWorker
from audioarr.jobs import ai as ai_jobs
from audioarr.jobs.kinds import (
    LIBRARY_LOOKUP,
    LIBRARY_MATCH_AI,
    LIBRARY_SYNC,
    LIBRARY_TAG_REQUESTERS,
    queue_library_match,
)
from audioarr.jobs.library import LibrarySync
from audioarr.jobs.registry import JobContext

from ..fakes import FakeAdapters, FakeAiClient, FakeMetadata, answer, edition
from ..importer.conftest import make_files

AUDIO = b"ID3" + b"\x01" * 100
FOLDER = "J.R.R. Tolkien/Der kleine Hobbit Hörspiel"
HOBBIT = edition("B0HOBBIT01", "Der Hobbit", authors=("J.R.R. Tolkien",), runtime_minutes=300)
GUIDE = edition("B0GUIDE001", "Guide to Earth and Space", authors=("J.R.R. Tolkien",))
SALT_DIR = "Mara Vendel/The Tide Cycle/01 - Salzkrone"


def _part(number: int, numbered: str, minutes: int) -> EditionMetadata:
    return edition(
        f"B0TIDE000{number}",
        f"The Tide Cycle {number}",
        authors=("Mara Vendel",),
        series=(("Die Gezeiten-Saga", numbered, None),),
        runtime_minutes=minutes,
    )


PARTS = [_part(1, "1.1", 624), _part(2, "1.2", 874)]


@pytest.fixture
async def ai(app: FastAPI) -> AiService:
    await app.state.settings_store.update(
        "ai", {"provider": "anthropic", "anthropic_api_key": "sk-ant-test-key-123456"}
    )
    service: AiService = app.state.ai
    return service


@dataclass
class Library:
    app: FastAPI
    metadata: FakeMetadata
    queue: JobQueue
    worker: JobWorker
    item_id: int = 0
    minutes: int = 0
    """Length of every audio file; 0: not readable."""

    async def match(self) -> None:
        # A run that waits for its checks would be returned instead of starting anew.
        async with self.app.state.session_factory() as session:
            await session.execute(delete(Job).where(Job.kind == LIBRARY_MATCH_AI))
            await session.commit()
        await queue_library_match(self.queue)
        # The first run queues the check, the check links.
        await self.worker.run_until_idle()

    async def item(self) -> LibraryItem:
        async with self.app.state.session_factory() as session:
            item = await session.get(LibraryItem, self.item_id)
        assert item is not None
        return cast(LibraryItem, item)

    async def checks(self) -> list[Job]:
        async with self.app.state.session_factory() as session:
            rows = await session.scalars(select(Job).where(Job.kind == ai_jobs.LIBRARY_CHECK))
            return list(rows)


@pytest.fixture
def folder() -> str:
    return FOLDER


@pytest.fixture
async def library(app: FastAPI, tmp_path: Path, folder: str) -> Library:
    books = tmp_path / "books"
    make_files(books / folder, {"Teil 1.mp3": AUDIO})
    await app.state.settings_store.update("library", {"root": str(books)})
    metadata = FakeMetadata(editions=[HOBBIT, GUIDE, *PARTS])
    sync = LibrarySync(
        session_factory=app.state.session_factory,
        settings_store=app.state.settings_store,
        adapters=cast(Adapters, FakeAdapters()),
        metadata=metadata,
        queue=app.state.jobs,
    )
    await sync.run(JobContext(job_id=1, kind=LIBRARY_SYNC, payload={}, attempt=1, max_attempts=2))
    async with app.state.session_factory() as session:
        await session.execute(delete(Job))
        await session.commit()
        item_id = await session.scalar(select(LibraryItem.id))

    registry = JobRegistry()
    queue = JobQueue(app.state.session_factory, registry)
    result = Library(app, metadata, queue, JobWorker(queue), item_id=item_id)

    def probe(_path: Path) -> ProbeResult:
        return ProbeResult(duration=result.minutes * 60 or None, has_audio=True)

    ai_jobs.register(
        registry,
        app.state.ai,
        session_factory=app.state.session_factory,
        metadata=metadata,
        research=cast(WebResearch, None),
        library_settings=lambda: app.state.settings_store.current.library,
        queue=queue,
        probe=probe,
    )

    async def tags(_context: JobContext) -> None:
        return None

    registry.register(LIBRARY_TAG_REQUESTERS, tags)
    registry.register(LIBRARY_LOOKUP, tags)
    # Recurring jobs of the AI features are not what these tests are about.
    registry._recurring.clear()
    return result


def use(ai: AiService, *payloads: dict[str, Any]) -> FakeAiClient:
    fake = FakeAiClient(*(answer(payload) for payload in payloads))

    def build(_settings: AiSettings) -> AiClient:
        return fake

    ai.client_factory = build
    return fake


def answers(chosen: EditionMetadata = HOBBIT, confidence: str = "high") -> list[dict[str, Any]]:
    return [
        {
            "title": chosen.title,
            "authors": ["J.R.R. Tolkien"],
            "language": "de",
            "linked": "none",
            "queries": [f"{chosen.title} Tolkien"],
            "reason": "Dateinamen.",
        },
        {"asin": chosen.asin, "confidence": confidence, "reason": "Titel und Autor passen."},
    ]


async def test_a_sure_answer_links_the_folder(library: Library, ai: AiService) -> None:
    fake = use(ai, *answers())

    await library.match()

    item = await library.item()
    assert item.edition_id is not None
    assert item.detected["auto_linked"] == {"by": "ai", "asin": "B0HOBBIT01"}
    assert len(fake.asked) == 2
    [check] = await library.checks()
    assert check.result is not None and check.result["value"]["linked_automatically"] is True
    async with library.app.state.session_factory() as session:
        [message] = await session.scalars(
            select(HistoryEvent.message).where(HistoryEvent.event_type == "library.linked")
        )
    assert message == (
        f"Automatisch zugeordnet: {FOLDER} → „Der Hobbit“ (B0HOBBIT01), von der KI erkannt"
    )


@pytest.mark.parametrize(
    ("payloads", "minutes"),
    [
        (answers(confidence="medium"), 0),
        # Another book of the same author, however sure the model is.
        (answers(GUIDE), 0),
        # The folder is far longer than the edition.
        (answers(), 900),
    ],
    ids=["not sure", "other title", "other length"],
)
async def test_a_doubtful_answer_links_nothing(
    library: Library, ai: AiService, payloads: list[dict[str, Any]], minutes: int
) -> None:
    library.minutes = minutes
    use(ai, *payloads)

    await library.match()

    assert (await library.item()).book_id is None
    [check] = await library.checks()
    assert check.result is not None and check.result["value"]["linked_automatically"] is False


def part_answers(asin: str) -> list[dict[str, Any]]:
    return [
        {
            "title": "Salzkrone",
            "authors": ["Mara Vendel"],
            "language": "de",
            "linked": "none",
            "queries": ["Salzkrone Mara Vendel"],
            "reason": "Ordnername.",
        },
        {"asin": asin, "confidence": "high", "reason": "Teil mit passender Länge."},
    ]


@pytest.mark.parametrize("folder", [SALT_DIR])
@pytest.mark.parametrize(
    ("minutes", "linked"),
    [(610, True), (1498, False), (0, False)],
    ids=["one part", "whole book", "unknown length"],
)
async def test_a_part_of_a_book_is_linked_only_by_its_length(
    library: Library, ai: AiService, minutes: int, linked: bool
) -> None:
    """The model's search terms miss the parts; they are searched by the folder's series."""
    library.minutes = minutes
    fake = use(ai, *part_answers("B0TIDE0001"))

    await library.match()

    assert "B0TIDE0002" in str(fake.asked[1])
    item = await library.item()
    assert (item.edition_id is not None) is linked


async def test_the_model_is_asked_once_per_folder(library: Library, ai: AiService) -> None:
    fake = use(ai, *answers(confidence="low"))
    await library.match()
    await library.match()
    # Finished jobs, and their answers with them, are deleted after a while.
    async with library.app.state.session_factory() as session:
        await session.execute(delete(Job))
        await session.commit()

    await library.match()

    assert len(fake.asked) == 2


async def test_a_book_the_model_does_not_know_either_is_created_next(
    library: Library, ai: AiService
) -> None:
    async with library.app.state.session_factory() as session:
        item = await session.get(LibraryItem, library.item_id)
        automatch.note_search(item, "waits", waits=True)
        await session.commit()
    use(ai, answers()[0], {"asin": None, "confidence": "high", "reason": "Nichts passt."})

    await library.match()
    # The job comes back when the check is done.
    await library.match()

    assert (await library.item()).detected["ai_language"] == "de"
    async with library.app.state.session_factory() as session:
        lookups = await session.scalars(select(Job).where(Job.kind == LIBRARY_LOOKUP))
        assert len(list(lookups)) == 1


async def _wait_for_the_model(library: Library) -> None:
    async with library.app.state.session_factory() as session:
        item = await session.get(LibraryItem, library.item_id)
        automatch.note_search(item, "waits", waits=True)
        await session.commit()


async def test_an_answer_with_a_number_instead_of_text_counts(
    library: Library, ai: AiService
) -> None:
    # Many providers do not hold the model to the schema.
    reading, choice = answers()
    use(ai, {**reading, "position": 4, "narrators": None}, {**choice, "position": 4.5})

    await library.match()

    assert (await library.item()).edition_id is not None


async def test_checks_that_keep_failing_do_not_block_the_folder(
    library: Library, ai: AiService
) -> None:
    await _wait_for_the_model(library)
    use(ai, *[{"unusable": True}] * automatch.MAX_FAILURES)
    for failures in range(1, automatch.MAX_FAILURES + 1):
        await library.match()
        # The job comes back and sees the failure; it repeats the check only hours later.
        await library.match()
        await library.match()
        item = await library.item()
        assert len(await library.checks()) == failures
        assert automatch.judged(item) is (failures == automatch.MAX_FAILURES)
        async with library.app.state.session_factory() as session:
            for job in await session.scalars(select(Job).where(Job.kind == ai_jobs.LIBRARY_CHECK)):
                job.finished_at = job.finished_at - ai_jobs.RETRY_FAILED_AFTER
            await session.commit()

    async with library.app.state.session_factory() as session:
        assert await automatch.waiting(session)


async def test_asking_again_repeats_a_failed_check_at_once(library: Library, ai: AiService) -> None:
    fake = use(ai, {"unusable": True}, *answers())
    await library.match()
    await library.match()
    assert len(fake.asked) == 1
    async with library.app.state.session_factory() as session:
        await automatch.forget_searches(session)
        await session.commit()

    await library.match()

    assert len(fake.asked) == 3
    assert (await library.item()).edition_id is not None


async def test_new_rules_repeat_a_failed_check_at_once(library: Library, ai: AiService) -> None:
    await _wait_for_the_model(library)
    fake = use(ai, {"unusable": True}, *answers())
    await library.match()
    await library.match()
    async with library.app.state.session_factory() as session:
        item = await session.get(LibraryItem, library.item_id)
        old = {**item.detected["auto_match"], "revision": automatch.REVISION - 1}
        item.detected = {**item.detected, "auto_match": old}
        automatch.note_search(item, "waits", waits=True)
        await session.commit()

    await library.match()

    assert len(fake.asked) == 3
    assert (await library.item()).edition_id is not None


@pytest.mark.parametrize(("minutes", "waits"), [(20, True), (300, False)])
async def test_a_guess_with_another_title_and_length_does_not_count(
    library: Library, ai: AiService, minutes: int, waits: bool
) -> None:
    await _wait_for_the_model(library)
    library.minutes = minutes
    guide = GUIDE.model_copy(update={"runtime_minutes": 300})
    library.metadata.editions[GUIDE.provider_id] = guide
    use(ai, *answers(guide, confidence="medium"))

    await library.match()

    assert bool((await library.item()).detected["auto_match"].get("waits")) is waits


async def test_asking_for_another_try_asks_the_model_again(library: Library, ai: AiService) -> None:
    fake = use(ai, *answers(confidence="low"), *answers())
    await library.match()
    async with library.app.state.session_factory() as session:
        await session.execute(delete(Job))
        await automatch.forget_searches(session)
        await session.commit()

    await library.match()

    assert len(fake.asked) == 4
    assert (await library.item()).edition_id is not None


async def test_switched_off_nothing_is_asked_or_linked(library: Library, ai: AiService) -> None:
    await library.app.state.settings_store.update("library", {"auto_match": False})
    fake = use(ai, *answers())

    await library.match()

    assert fake.asked == [] and (await library.item()).book_id is None

    # A check by hand only suggests then.
    await ai_jobs.queue_library_check(library.queue, library.item_id, actor="admin")
    await library.worker.run_until_idle()
    assert (await library.item()).book_id is None


async def test_an_answer_from_before_is_applied_without_asking_again(
    library: Library, ai: AiService
) -> None:
    await library.app.state.settings_store.update("library", {"auto_match": False})
    fake = use(ai, *answers())
    await ai_jobs.queue_library_check(library.queue, library.item_id, actor="admin")
    await library.worker.run_until_idle()
    await library.app.state.settings_store.update("library", {"auto_match": True})

    await library.match()

    assert (await library.item()).edition_id is not None
    assert len(fake.asked) == 2


async def test_without_a_provider_the_job_does_nothing(library: Library) -> None:
    await library.match()

    assert await library.checks() == []
    async with library.app.state.session_factory() as session:
        [job] = await session.scalars(select(Job).where(Job.kind == LIBRARY_MATCH_AI))
    assert job.result == {"skipped": "no AI provider"}


async def test_the_page_says_how_many_folders_are_open(
    client: httpx.AsyncClient, library: Library
) -> None:
    response = await client.get("/api/v1/inventory/unmatched/lookup")

    assert response.status_code == 200, response.text
    state = response.json()
    assert (state["auto_match"], state["open"], state["ai_running"]) == (True, 1, False)

    await queue_library_match(library.app.state.jobs)
    state = (await client.get("/api/v1/inventory/unmatched/lookup")).json()
    assert state["ai_running"] is True
