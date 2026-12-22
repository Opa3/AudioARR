"""Going through the proposals of the library check card by card (swipe mode)."""

import json
from datetime import timedelta
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete, select

from audioarr.connections import Adapters
from audioarr.core.ai import AiService
from audioarr.core.settings import AiSettings
from audioarr.db.base import utcnow
from audioarr.db.models import Job, JobStatus, LibraryItem
from audioarr.integrations.ai.base import AiClient
from audioarr.integrations.base import IntegrationError
from audioarr.jobs import ai as ai_jobs
from audioarr.jobs.kinds import LIBRARY_MOVE, LIBRARY_SYNC
from audioarr.jobs.library import LibrarySync
from audioarr.jobs.library_moves import LibraryMover
from audioarr.jobs.registry import JobContext, RetryLater

from ..fakes import FakeAdapters, FakeAiClient, answer, default_fake
from ..importer.conftest import make_files

AUDIO = b"ID3" + b"\x01" * 100
LOOSE = "Ein Einzelband"
LOOSE_TARGET = "Anna Autorin/Ein Einzelband"
WRONG_SUFFIX = "Robert Jordan/Das Rad der Zeit/01 - Drohende Schatten"
WRONG_SUFFIX_TARGET = "Robert Jordan/Das Rad der Zeit (DE)/01 - Drohende Schatten"
RIGHT = "Robert Jordan/Das Rad der Zeit (DE)/02 - Die Jagd beginnt"
CONFIRMED = {"title": "Ein Buch", "linked": "yes", "reason": "Titel und Autor passen."}


@pytest.fixture(autouse=True)
async def _no_worker(app: FastAPI) -> None:
    """The tests run the jobs themselves, one step at a time."""
    await app.state.job_worker.stop()
    async with app.state.session_factory() as session:
        await session.execute(delete(Job))
        await session.commit()


@pytest.fixture
def adapters() -> FakeAdapters:
    return FakeAdapters()


@pytest.fixture
def mover(app: FastAPI, adapters: FakeAdapters) -> LibraryMover:
    return LibraryMover(
        session_factory=app.state.session_factory,
        settings_store=app.state.settings_store,
        adapters=cast(Adapters, adapters),
        queue=app.state.jobs,
    )


@pytest.fixture
async def ai(app: FastAPI) -> AiService:
    await app.state.settings_store.update(
        "ai", {"provider": "anthropic", "anthropic_api_key": "sk-ant-test-key-123456"}
    )
    service: AiService = app.state.ai
    return service


def use(ai: AiService, *answers: dict[str, Any] | IntegrationError) -> FakeAiClient:
    fake = FakeAiClient(
        *(reply if isinstance(reply, IntegrationError) else answer(reply) for reply in answers)
    )

    def build(_settings: AiSettings) -> AiClient:
        return fake

    ai.client_factory = build
    return fake


def _metadata(title: str, asin: str, authors: tuple[str, ...] = ("Robert Jordan",)) -> str:
    return json.dumps({"title": title, "authors": list(authors), "asin": asin})


async def _read_library(app: FastAPI, library: Path, adapters: FakeAdapters) -> dict[str, int]:
    """Two books that belong elsewhere and one that lies right. Returns their ids by path."""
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
    await app.state.settings_store.update("library", {"root": str(library)})
    sync = LibrarySync(
        session_factory=app.state.session_factory,
        settings_store=app.state.settings_store,
        adapters=cast(Adapters, adapters),
        metadata=default_fake(),
        queue=app.state.jobs,
    )
    await sync.run(JobContext(job_id=1, kind=LIBRARY_SYNC, payload={}, attempt=1, max_attempts=2))
    async with app.state.session_factory() as session:
        rows = await session.execute(select(LibraryItem.path, LibraryItem.id))
        return {row.path: row.id for row in rows}


async def _deck(client: httpx.AsyncClient, **params: Any) -> dict[str, Any]:
    response = await client.get("/api/v1/library/swipe", params=params)
    assert response.status_code == 200, response.text
    deck: dict[str, Any] = response.json()
    return deck


async def _decide(client: httpx.AsyncClient, item_id: int, decision: str) -> dict[str, Any]:
    response = await client.post(f"/api/v1/library/swipe/{item_id}", json={"decision": decision})
    assert response.status_code == 200, response.text
    out: dict[str, Any] = response.json()
    return out


async def _jobs(app: FastAPI, kind: str) -> list[Job]:
    async with app.state.session_factory() as session:
        return list(await session.scalars(select(Job).where(Job.kind == kind).order_by(Job.id)))


async def _run(app: FastAPI, job: Job) -> Any:
    """Run a queued job the way the worker would, and store how it ended."""
    definition = app.state.job_registry.require(job.kind)
    context = JobContext(
        job_id=job.id, kind=job.kind, payload=dict(job.payload), attempt=1, max_attempts=1
    )
    result = await definition.handler(context)
    async with app.state.session_factory() as session:
        stored = await session.get_one(Job, job.id)
        stored.status = JobStatus.SUCCEEDED
        stored.result = dict(result) if result is not None else None
        stored.finished_at = utcnow()
        await session.commit()
    return result


async def test_the_deck_deals_one_card_per_proposal(
    app: FastAPI, client: httpx.AsyncClient, adapters: FakeAdapters, tmp_path: Path
) -> None:
    library = tmp_path / "books"
    ids = await _read_library(app, library, adapters)

    deck = await _deck(client)

    # By path; the book that lies right is no card. Without a provider nothing waits for AI.
    assert [card["item"]["path"] for card in deck["cards"]] == [LOOSE, WRONG_SUFFIX]
    assert deck["status"] == {
        "waiting": 2,
        "ready": 2,
        "checking": 0,
        "approved": 0,
        "ai_configured": False,
        "ai_limit": None,
    }
    loose, suffix = deck["cards"]
    assert loose["item"]["library_item_id"] == ids[LOOSE]
    assert loose["item"]["expected_path"] == LOOSE_TARGET
    assert loose["audible_url"] == "https://www.audible.de/pd/B0STAND001"
    assert loose["cover_url"] == "https://covers.test/B0STAND001.jpg"
    assert loose["step"]["can_move"] is True and loose["step"]["create"] == ["Anna Autorin"]
    assert loose["ai_state"] is None and loose["check"] is None
    assert suffix["item"]["expected_path"] == WRONG_SUFFIX_TARGET
    # Cards put aside for later are not dealt, and the deck can be dealt one by one.
    later = await _deck(client, exclude=[ids[LOOSE]], limit=1)
    assert [card["item"]["path"] for card in later["cards"]] == [WRONG_SUFFIX]
    assert later["status"]["waiting"] == 2
    # Dealing changes nothing.
    assert (library / LOOSE).is_dir() and not (library / "Anna Autorin").exists()


async def test_approved_books_move_together_in_one_run(
    app: FastAPI,
    client: httpx.AsyncClient,
    adapters: FakeAdapters,
    mover: LibraryMover,
    tmp_path: Path,
) -> None:
    library = tmp_path / "books"
    ids = await _read_library(app, library, adapters)

    first = await _decide(client, ids[LOOSE], "approve")
    second = await _decide(client, ids[WRONG_SUFFIX], "approve")

    assert first["accepted"] is True and first["step"] is None
    assert (first["status"]["waiting"], first["status"]["approved"]) == (1, 1)
    assert (second["status"]["waiting"], second["status"]["approved"]) == (0, 2)
    assert (await _deck(client))["cards"] == []
    pile = (await client.get("/api/v1/library/swipe/approved")).json()
    assert [item["path"] for item in pile] == [LOOSE, WRONG_SUFFIX]
    assert all(item["approved"] for item in pile)
    # An approval alone moves nothing.
    assert (library / LOOSE).is_dir() and await _jobs(app, LIBRARY_MOVE) == []

    response = await client.post("/api/v1/library/swipe/move")

    assert response.status_code == 202, response.text
    started = response.json()
    assert started["run"]["total"] == 2 and started["refused"] == []
    assert started["status"]["approved"] == 0
    [job] = await _jobs(app, LIBRARY_MOVE)
    assert job.payload == {"run_id": started["run"]["run_id"]}
    await mover.run(
        JobContext(job_id=job.id, kind=LIBRARY_MOVE, payload=job.payload, attempt=1, max_attempts=3)
    )
    assert (library / LOOSE_TARGET / "a.mp3").is_file()
    assert (library / WRONG_SUFFIX_TARGET / "a.mp3").is_file()
    after = await _deck(client)
    assert after["cards"] == [] and after["status"]["waiting"] == 0
    # The run is one of the normal runs and can be undone there.
    runs = (await client.get("/api/v1/library/moves/runs")).json()
    assert runs["total"] == 1 and runs["runs"][0]["can_undo"] == 2
    # Nothing is approved any more.
    again = await client.post("/api/v1/library/swipe/move")
    assert again.status_code == 409


async def test_keeping_a_book_and_taking_a_decision_back(
    app: FastAPI, client: httpx.AsyncClient, adapters: FakeAdapters, tmp_path: Path
) -> None:
    ids = await _read_library(app, tmp_path / "books", adapters)

    kept = await _decide(client, ids[LOOSE], "keep")

    assert kept["accepted"] is True and kept["status"]["waiting"] == 1
    review = (await client.get("/api/v1/library/review", params={"status": "ignored"})).json()
    assert [item["path"] for item in review["items"]] == [LOOSE]
    assert review["items"][0]["ignored_by"] == "api"

    # Undo: the card is back. The same after an approval.
    back = await _decide(client, ids[LOOSE], "reset")
    assert back["status"]["waiting"] == 2
    await _decide(client, ids[LOOSE], "approve")
    undone = await _decide(client, ids[LOOSE], "reset")
    assert (undone["status"]["waiting"], undone["status"]["approved"]) == (2, 0)
    # "So lassen" on the review page takes an approval back as well.
    await _decide(client, ids[LOOSE], "approve")
    ignored = await client.post(
        f"/api/v1/library/review/{ids[LOOSE]}/ignore", json={"ignored": True}
    )
    assert ignored.status_code == 200 and ignored.json()["approved"] is False


async def test_a_book_that_cannot_be_moved_is_not_approved(
    app: FastAPI, client: httpx.AsyncClient, adapters: FakeAdapters, tmp_path: Path
) -> None:
    library = tmp_path / "books"
    ids = await _read_library(app, library, adapters)
    # Something lies at the target that the library has not read yet.
    make_files(library / LOOSE_TARGET, {"other.mp3": AUDIO})

    [card] = (await _deck(client, exclude=[ids[WRONG_SUFFIX]]))["cards"]
    refused = await _decide(client, ids[LOOSE], "approve")

    assert card["step"]["can_move"] is False
    assert [note["code"] for note in card["step"]["problems"]] == ["target_exists"]
    assert refused["accepted"] is False
    assert [note["code"] for note in refused["step"]["problems"]] == ["target_exists"]
    assert refused["status"]["approved"] == 0 and refused["status"]["waiting"] == 2
    # A book without a proposal is no card, an unknown folder is not found.
    assert (
        await client.post(f"/api/v1/library/swipe/{ids[RIGHT]}", json={"decision": "approve"})
    ).status_code == 409
    assert (
        await client.post("/api/v1/library/swipe/999", json={"decision": "approve"})
    ).status_code == 404
    assert (
        await client.post(f"/api/v1/library/swipe/{ids[LOOSE]}", json={"decision": "burn"})
    ).status_code == 422


async def test_a_refused_book_of_the_run_is_a_card_again(
    app: FastAPI, client: httpx.AsyncClient, adapters: FakeAdapters, tmp_path: Path
) -> None:
    library = tmp_path / "books"
    ids = await _read_library(app, library, adapters)
    await _decide(client, ids[LOOSE], "approve")
    await _decide(client, ids[WRONG_SUFFIX], "approve")
    # Between the swipe and the run something appeared at one target.
    make_files(library / LOOSE_TARGET, {"other.mp3": AUDIO})

    started = (await client.post("/api/v1/library/swipe/move")).json()

    assert started["run"]["total"] == 1
    assert [step["source"] for step in started["refused"]] == [LOOSE]
    assert (started["status"]["waiting"], started["status"]["approved"]) == (1, 0)
    [card] = (await _deck(client))["cards"]
    assert card["item"]["path"] == LOOSE and card["step"]["can_move"] is False


async def test_an_approval_holds_only_for_the_proposal_it_was_given_for(
    app: FastAPI, client: httpx.AsyncClient, adapters: FakeAdapters, tmp_path: Path
) -> None:
    ids = await _read_library(app, tmp_path / "books", adapters)
    await _decide(client, ids[LOOSE], "approve")

    # The same proposal after another check: still approved.
    await client.post("/api/v1/library/review/check")
    assert (await _deck(client))["status"]["approved"] == 1

    # Another name template gives another target: the approval is gone, the card is back.
    await app.state.settings_store.update(
        "library", {"standalone_folder_template": "{author}/{title} ({language})"}
    )
    await client.post("/api/v1/library/review/check")
    deck = await _deck(client)
    assert deck["status"]["approved"] == 0
    assert LOOSE in [card["item"]["path"] for card in deck["cards"]]


async def test_cards_are_dealt_once_the_language_model_has_checked_them(
    app: FastAPI,
    client: httpx.AsyncClient,
    adapters: FakeAdapters,
    ai: AiService,
    tmp_path: Path,
) -> None:
    ids = await _read_library(app, tmp_path / "books", adapters)

    waiting = await _deck(client)

    # With a provider nothing is shown unchecked, unless asked for.
    assert waiting["cards"] == []
    assert (waiting["status"]["waiting"], waiting["status"]["ready"]) == (2, 0)
    assert waiting["status"]["ai_configured"] is True
    unchecked = await _deck(client, unchecked=True)
    assert [card["ai_state"] for card in unchecked["cards"]] == ["none", "none"]

    # Opening the page starts the checks in the background, in the order of the deck.
    prepared = await client.post("/api/v1/library/swipe/prepare")
    assert prepared.status_code == 200, prepared.text
    assert (await client.post("/api/v1/library/swipe/prepare")).status_code == 200
    [ahead] = await _jobs(app, ai_jobs.LIBRARY_CHECK_AHEAD)
    assert await _run(app, ahead) == {"cards": 2, "others": 0, "queued": 2}
    checks = await _jobs(app, ai_jobs.LIBRARY_CHECK)
    assert [job.payload["library_item_id"] for job in checks] == [ids[LOOSE], ids[WRONG_SUFFIX]]
    assert (await _deck(client))["status"]["checking"] == 2

    # The first check is through: its card is dealt, with the verdict.
    use(ai, CONFIRMED)
    await _run(app, checks[0])
    deck = await _deck(client)
    [card] = deck["cards"]
    assert card["item"]["path"] == LOOSE and card["ai_state"] == "ready"
    assert card["check"]["value"]["verdict"] == "confirmed"
    assert (deck["status"]["ready"], deck["status"]["checking"]) == (1, 1)
    # Checked cards come first, the others only when asked for.
    both = await _deck(client, unchecked=True)
    assert [card["ai_state"] for card in both["cards"]] == ["ready", "running"]

    # A check that fails is dealt as well, so the deck never hangs on the provider.
    use(ai, IntegrationError("Fake AI ist kaputt"))
    await _run(app, checks[1])
    deck = await _deck(client)
    assert [card["ai_state"] for card in deck["cards"]] == ["ready", "failed"]
    assert deck["cards"][1]["check"]["ok"] is False
    assert deck["status"]["ready"] == 2


async def test_the_checks_ahead_keep_a_few_queued_and_stop_when_the_deck_is_checked(
    app: FastAPI,
    client: httpx.AsyncClient,
    adapters: FakeAdapters,
    ai: AiService,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ids = await _read_library(app, tmp_path / "books", adapters)
    monkeypatch.setattr(ai_jobs, "AHEAD_CHUNK", 1)
    monkeypatch.setattr(ai_jobs, "AHEAD_LOW", 1)
    await client.post("/api/v1/library/swipe/prepare")
    [ahead] = await _jobs(app, ai_jobs.LIBRARY_CHECK_AHEAD)

    # One check at a time here: the job comes back until every card is checked.
    with pytest.raises(RetryLater):
        await _run(app, ahead)
    [first] = await _jobs(app, ai_jobs.LIBRARY_CHECK)
    with pytest.raises(RetryLater):
        await _run(app, ahead)
    assert len(await _jobs(app, ai_jobs.LIBRARY_CHECK)) == 1

    use(ai, CONFIRMED)
    await _run(app, first)
    assert await _run(app, ahead) == {"cards": 2, "others": 0, "queued": 1}
    _first, second = await _jobs(app, ai_jobs.LIBRARY_CHECK)
    assert second.payload["library_item_id"] == ids[WRONG_SUFFIX]

    # Linking the folder to another book makes its check stale: it is checked again.
    use(ai, CONFIRMED)
    await _run(app, second)
    assert (await _deck(client))["status"]["ready"] == 2
    async with app.state.session_factory() as session:
        stored = await session.get_one(Job, first.id)
        stored.result = {
            "ok": True,
            "value": {**stored.result["value"], "catalog": {"book_id": 999}},
        }
        await session.commit()
    stale = await _deck(client, unchecked=True)
    assert {card["item"]["path"]: card["ai_state"] for card in stale["cards"]} == {
        WRONG_SUFFIX: "ready",
        LOOSE: "none",
    }


async def test_the_model_decides_the_series_of_a_book_without_volume_number(
    app: FastAPI,
    client: httpx.AsyncClient,
    adapters: FakeAdapters,
    ai: AiService,
    tmp_path: Path,
) -> None:
    """No source knows a number for the single book: the series the model names goes into
    the proposal, by the template of every book. A numbered volume stays with the rules."""
    ids = await _read_library(app, tmp_path / "books", adapters)
    await client.post("/api/v1/library/swipe/prepare")
    [ahead] = await _jobs(app, ai_jobs.LIBRARY_CHECK_AHEAD)
    await _run(app, ahead)
    loose, numbered = await _jobs(app, ai_jobs.LIBRARY_CHECK)

    use(ai, {**CONFIRMED, "series": "Autorins Welt", "position": "2"})
    result = await _run(app, loose)
    use(ai, CONFIRMED)
    await _run(app, numbered)

    assert result["value"]["series_decision"] == {"series": "Autorins Welt", "position": "2"}
    deck = await _deck(client)
    cards = {card["item"]["path"]: card for card in deck["cards"]}
    card = cards[LOOSE]
    assert card["ai_state"] == "ready"
    assert card["item"]["expected_path"] == "Anna Autorin/Autorins Welt (DE)/02 - Ein Einzelband"
    assert {"code": "ai_series", "detail": "Autorins Welt #2"} in card["item"]["findings"]
    assert card["item"]["sure"] is False
    assert card["step"]["can_move"] is True
    # The model named no series for the volume of "Das Rad der Zeit": its number is known.
    assert cards[WRONG_SUFFIX]["item"]["expected_path"] == WRONG_SUFFIX_TARGET
    assert "ai_series" not in [f["code"] for f in cards[WRONG_SUFFIX]["item"]["findings"]]

    # Asked again, the model no longer takes the link for right: the rules are back. It names
    # neither title nor search terms, so nothing is searched at Audible.
    use(ai, {"linked": "unclear", "queries": [], "reason": "Nicht zu entscheiden."})
    again = await ai_jobs.queue_library_check(app.state.jobs, ids[LOOSE], actor="test")
    doubted = await _run(app, again)
    assert doubted["value"]["verdict"] == "doubtful"
    assert (doubted["value"]["candidates"], doubted["value"]["problems"]) == ([], [])
    [back] = [c for c in (await _deck(client))["cards"] if c["item"]["path"] == LOOSE]
    assert back["item"]["expected_path"] == LOOSE_TARGET
    assert "ai_series" not in [f["code"] for f in back["item"]["findings"]]


async def test_books_grouped_in_a_folder_are_decided_by_the_model_too(
    app: FastAPI,
    client: httpx.AsyncClient,
    adapters: FakeAdapters,
    ai: AiService,
    tmp_path: Path,
) -> None:
    """A single book in a folder that only groups books, named as its series by metadata.json:
    it lies in order by the rules and is no card. The model looks at it after the deck."""
    grouped = "Anna Autorin/Sammlung (DE)/Ein Einzelband"
    library = tmp_path / "books"
    make_files(
        library / grouped,
        {
            "a.mp3": AUDIO,
            "metadata.json": json.dumps(
                {
                    "title": "Ein Einzelband",
                    "authors": ["Anna Autorin"],
                    "asin": "B0STAND001",
                    "series": ["Sammlung"],
                }
            ),
        },
    )
    make_files(
        library / RIGHT,
        {"a.mp3": AUDIO, "metadata.json": _metadata("Die Jagd beginnt", "B0RAD00002")},
    )
    await app.state.settings_store.update("library", {"root": str(library)})
    sync = LibrarySync(
        session_factory=app.state.session_factory,
        settings_store=app.state.settings_store,
        adapters=cast(Adapters, adapters),
        metadata=default_fake(),
        queue=app.state.jobs,
    )
    await sync.run(JobContext(job_id=1, kind=LIBRARY_SYNC, payload={}, attempt=1, max_attempts=2))
    assert (await _deck(client, unchecked=True))["cards"] == []

    # No card waits, but the series of the grouped book is the model's to decide. The
    # numbered volume next door is not asked about.
    await client.post("/api/v1/library/swipe/prepare")
    [ahead] = await _jobs(app, ai_jobs.LIBRARY_CHECK_AHEAD)
    assert await _run(app, ahead) == {"cards": 0, "others": 1, "queued": 1}
    [check] = await _jobs(app, ai_jobs.LIBRARY_CHECK)
    use(ai, {**CONFIRMED, "series": "Autorins Welt"})
    await _run(app, check)

    # The model names its series: the book gets a card for that series folder.
    [card] = (await _deck(client))["cards"]
    assert (card["item"]["path"], card["item"]["expected_path"]) == (
        grouped,
        "Anna Autorin/Autorins Welt (DE)/Ein Einzelband",
    )
    assert {"code": "ai_series", "detail": "Autorins Welt"} in card["item"]["findings"]
    assert card["item"]["sure"] is False and card["ai_state"] == "ready"
    # Decided once: nothing is left to check.
    await client.post("/api/v1/library/swipe/prepare")
    assert len(await _jobs(app, ai_jobs.LIBRARY_CHECK_AHEAD)) == 1
    assert len(await _jobs(app, ai_jobs.LIBRARY_CHECK)) == 1

    # Had the model named no series, the book would stay in the folder metadata.json names.
    use(ai, CONFIRMED)
    again = await ai_jobs.queue_library_check(
        app.state.jobs, card["item"]["library_item_id"], actor="test"
    )
    await _run(app, again)
    assert (await _deck(client, unchecked=True))["cards"] == []
    listed = await client.get("/api/v1/library/review", params={"status": "all"})
    [row] = [r for r in listed.json()["items"] if r["path"] == grouped]
    assert row["status"] == "ok"
    assert {"code": "ai_series", "detail": "keine Serie, bleibt im Sammelordner"} in row["findings"]


async def test_a_check_from_before_the_series_decision_is_repeated_for_such_books(
    app: FastAPI,
    client: httpx.AsyncClient,
    adapters: FakeAdapters,
    ai: AiService,
    tmp_path: Path,
) -> None:
    ids = await _read_library(app, tmp_path / "books", adapters)
    await client.post("/api/v1/library/swipe/prepare")
    [ahead] = await _jobs(app, ai_jobs.LIBRARY_CHECK_AHEAD)
    await _run(app, ahead)
    for job in await _jobs(app, ai_jobs.LIBRARY_CHECK):
        use(ai, CONFIRMED)
        await _run(app, job)
    assert (await _deck(client))["status"]["ready"] == 2

    # Results of an older version: the model was not asked to decide the series.
    async with app.state.session_factory() as session:
        for job in await session.scalars(select(Job).where(Job.kind == ai_jobs.LIBRARY_CHECK)):
            value = {k: v for k, v in job.result["value"].items() if k != "revision"}
            job.result = {"ok": True, "value": value}
        await session.commit()

    # Only the book without a volume number waits for the model again.
    deck = await _deck(client, unchecked=True)
    assert {card["item"]["path"]: card["ai_state"] for card in deck["cards"]} == {
        WRONG_SUFFIX: "ready",
        LOOSE: "none",
    }
    assert await _run(app, ahead) == {"cards": 2, "others": 0, "queued": 1}
    assert (await _jobs(app, ai_jobs.LIBRARY_CHECK))[-1].payload["library_item_id"] == ids[LOOSE]


async def test_the_checks_ahead_stop_at_a_limit_and_when_they_only_fail(
    app: FastAPI,
    client: httpx.AsyncClient,
    adapters: FakeAdapters,
    ai: AiService,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _read_library(app, tmp_path / "books", adapters)
    await client.post("/api/v1/library/swipe/prepare")
    [ahead] = await _jobs(app, ai_jobs.LIBRARY_CHECK_AHEAD)
    await _run(app, ahead)
    checks = await _jobs(app, ai_jobs.LIBRARY_CHECK)

    # Both checks fail: the cards are dealt, and nothing is queued again for now.
    monkeypatch.setattr(ai_jobs, "FAILING", 2)
    for job in checks:
        use(ai, IntegrationError("Fake AI ist kaputt"))
        await _run(app, job)
    assert await _run(app, ahead) == {"skipped": "the last checks all failed"}

    # Hours later a failed check is tried again by itself.
    async with app.state.session_factory() as session:
        for job in await session.scalars(select(Job).where(Job.kind == ai_jobs.LIBRARY_CHECK)):
            job.finished_at = utcnow() - timedelta(hours=7)
        await session.commit()
    assert await _run(app, ahead) == {"cards": 2, "others": 0, "queued": 2}

    # At a limit of the AI settings nothing is queued, and the page is told why.
    await app.state.settings_store.update("ai", {"max_tokens_per_day": 1000})
    use(ai, CONFIRMED)
    await _run(app, (await _jobs(app, ai_jobs.LIBRARY_CHECK))[-1])
    status = (await client.get("/api/v1/library/swipe/status")).json()
    assert status["ai_limit"] is not None and "Grenze erreicht" in status["ai_limit"]
    result = await _run(app, ahead)
    assert isinstance(result, dict) and "Grenze erreicht" in result["skipped"]
