"""Second opinion on the search hits of a wish (AP-101): job, checks of the answer, API."""

from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from audioarr.core.ai import AiService
from audioarr.core.ai.release_match import ReleaseAdviceError, advise_release
from audioarr.core.settings import AiSettings
from audioarr.db.models import Job, JobStatus
from audioarr.integrations.ai.base import AiClient
from audioarr.integrations.base import IntegrationUnavailableError
from audioarr.jobs import ai as ai_jobs
from audioarr.jobs.registry import JobContext

from ..fakes import FakeAiClient, FakeIndexer, FakeMetadata, mam_hit

HITS = [
    mam_hit("Das Rad der Zeit 2 by Robert Jordan [GER / M4B]", book_title="Das Rad der Zeit 2"),
    mam_hit("Die Jagd beginnt (gekürzt) by Robert Jordan [GER / MP3]", filetypes=("mp3",)),
    mam_hit("Das Rad der Zeit 1-3 Box by Robert Jordan [GER / M4B]", size_bytes=3_000_000_000),
]


async def _wish_with_hits(
    client: httpx.AsyncClient, prowlarr: FakeIndexer
) -> tuple[int, list[Any]]:
    prowlarr.hits["Die Jagd beginnt Robert Jordan"] = HITS
    wish_id: int = (
        await client.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})
    ).json()["id"]
    releases = (await client.post(f"/api/v1/wishes/{wish_id}/search")).json()
    return wish_id, releases


@pytest.fixture
async def ai(app: FastAPI) -> AiService:
    await app.state.settings_store.update(
        "ai", {"provider": "anthropic", "anthropic_api_key": "sk-ant-test-key-123456"}
    )
    service: AiService = app.state.ai
    return service


def use(ai: AiService, fake: FakeAiClient) -> FakeAiClient:
    def build(_settings: AiSettings) -> AiClient:
        return fake

    ai.client_factory = build
    return fake


async def test_the_model_sees_wish_and_hits_and_its_answer_is_checked(
    app: FastAPI,
    client: httpx.AsyncClient,
    metadata: FakeMetadata,
    prowlarr: FakeIndexer,
    ai: AiService,
) -> None:
    wish_id, releases = await _wish_with_hits(client, prowlarr)
    by_title = {release["title"]: release["id"] for release in releases}
    volume = by_title["Das Rad der Zeit 2 by Robert Jordan [GER / M4B]"]
    box = by_title["Das Rad der Zeit 1-3 Box by Robert Jordan [GER / M4B]"]
    fake = use(
        ai,
        FakeAiClient.json(
            {
                "recommended_release_id": volume,
                "confidence": "high",
                "summary": " Band 2 als M4B passt. ",
                "judgements": [
                    {
                        "release_id": volume,
                        "match": "same_book",
                        "fits_wish": True,
                        "reason": "Band 2 der Reihe, deutsch, ungekürzt.",
                    },
                    {
                        "release_id": box,
                        "match": "other_book",
                        "fits_wish": False,
                        "reason": "Sammelbox mit drei Bänden.",
                    },
                    {"release_id": 9999, "match": "same_book", "fits_wish": True, "reason": "?"},
                    {"release_id": box, "match": "same_book", "fits_wish": True, "reason": "x"},
                ],
            }
        ),
    )

    async with app.state.session_factory() as session:
        advice = await advise_release(session, ai, wish_id, actor="alex")

    assert advice.recommended_release_id == volume
    assert advice.confidence == "high"
    assert advice.summary == "Band 2 als M4B passt."
    assert [j.release_id for j in advice.judgements] == [
        i for i in advice.release_ids if i in (volume, box)
    ]
    assert next(j for j in advice.judgements if j.release_id == box).match == "other_book"
    assert sorted(advice.release_ids) == sorted(by_title.values())

    messages, schema = fake.asked[0]
    prompt = messages[-1].content
    assert schema is not None and "judgements" in schema["properties"]
    assert '<data kind="wanted_book" ref="wish-' in prompt
    assert "Title: Die Jagd beginnt" in prompt
    assert "Series: Das Rad der Zeit, volume 2" in prompt
    assert f'<data kind="release" ref="{box}">' in prompt
    assert "size 3.0 GB" in prompt
    assert "secret-key" not in prompt


@pytest.mark.parametrize(
    ("recommend", "match"),
    [(9999, "same_book"), ("box", "other_book")],
)
async def test_a_recommendation_outside_the_hits_or_of_another_book_is_dropped(
    app: FastAPI,
    client: httpx.AsyncClient,
    metadata: FakeMetadata,
    prowlarr: FakeIndexer,
    ai: AiService,
    recommend: object,
    match: str,
) -> None:
    wish_id, releases = await _wish_with_hits(client, prowlarr)
    box = next(r["id"] for r in releases if "Box" in r["title"])
    recommended = box if recommend == "box" else recommend
    use(
        ai,
        FakeAiClient.json(
            {
                "recommended_release_id": recommended,
                "confidence": "high",
                "summary": "Nimm diesen.",
                "judgements": [
                    {"release_id": box, "match": match, "fits_wish": False, "reason": "Box"}
                ],
            }
        ),
    )

    async with app.state.session_factory() as session:
        advice = await advise_release(session, ai, wish_id)

    assert advice.recommended_release_id is None
    assert advice.confidence == "low"


async def test_nothing_to_ask_without_hits_or_for_a_series(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata, ai: AiService
) -> None:
    fake = use(ai, FakeAiClient())
    book = (await client.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})).json()
    series = (await client.post("/api/v1/wishes", json={"series_asin": "B0WOTDE000"})).json()

    async with app.state.session_factory() as session:
        with pytest.raises(ReleaseAdviceError, match="erst suchen"):
            await advise_release(session, ai, book["id"])
        with pytest.raises(ReleaseAdviceError, match="einzelne Bücher"):
            await advise_release(session, ai, series["id"])
        with pytest.raises(ReleaseAdviceError, match="gibt es nicht"):
            await advise_release(session, ai, 999)

    assert fake.asked == []


async def test_the_job_returns_the_advice_or_a_message(
    app: FastAPI,
    client: httpx.AsyncClient,
    metadata: FakeMetadata,
    prowlarr: FakeIndexer,
    ai: AiService,
) -> None:
    wish_id, releases = await _wish_with_hits(client, prowlarr)
    use(
        ai,
        FakeAiClient(
            *FakeAiClient.json(
                {"recommended_release_id": None, "confidence": "low", "summary": "Unklar."}
            ).answers,
            IntegrationUnavailableError("Claude API: overloaded"),
        ),
    )
    handler = app.state.job_registry.require(ai_jobs.RELEASE_MATCH).handler
    context = JobContext(
        job_id=1,
        kind=ai_jobs.RELEASE_MATCH,
        payload={"wish_id": wish_id, "actor": "alex"},
        attempt=1,
        max_attempts=1,
    )

    done = await handler(context)
    failed = await handler(context)

    assert done is not None and done["ok"] is True
    assert done["value"]["summary"] == "Unklar."
    assert done["value"]["release_ids"] == [release["id"] for release in releases]
    assert failed == {"ok": False, "error": "Claude API: overloaded"}


async def test_api_queues_the_job_and_shows_its_result(
    app: FastAPI,
    client: httpx.AsyncClient,
    metadata: FakeMetadata,
    prowlarr: FakeIndexer,
) -> None:
    wish_id, _releases = await _wish_with_hits(client, prowlarr)
    url = f"/api/v1/ai/wishes/{wish_id}/release-advice"

    not_configured = await client.post(url)
    assert not_configured.status_code == 409
    assert (await client.get(url)).json() is None
    assert (await client.post("/api/v1/ai/wishes/999/release-advice")).status_code == 404

    await app.state.settings_store.update("ai", {"provider": "ollama", "ollama_url": "http://o:1"})
    first = await client.post(url)
    again = await client.post(url)

    assert first.status_code == 202
    task = first.json()
    assert task["kind"] == "ai.release_match"
    assert task["status"] == "queued"
    assert task["ok"] is None
    assert again.json()["id"] == task["id"]

    async with app.state.session_factory() as session:
        job = await session.get_one(Job, task["id"])
        assert job.payload == {"wish_id": wish_id, "actor": "api"}
        job.status = JobStatus.SUCCEEDED
        job.result = {"ok": False, "error": "Grenze erreicht"}
        await session.commit()

    shown = (await client.get(f"/api/v1/ai/tasks/{task['id']}")).json()
    last = (await client.get(url)).json()

    assert shown["ok"] is False
    assert shown["error"] == "Grenze erreicht"
    assert shown["value"] is None
    assert last["id"] == task["id"]
    assert (await client.get("/api/v1/ai/tasks/999")).status_code == 404


async def test_the_model_reads_what_was_chosen_with_the_request(
    app: FastAPI,
    client: httpx.AsyncClient,
    metadata: FakeMetadata,
    prowlarr: FakeIndexer,
    ai: AiService,
) -> None:
    prowlarr.hits["Die Jagd beginnt Robert Jordan"] = HITS
    wish_id: int = (
        await client.post(
            "/api/v1/wishes",
            json={
                "edition_asin": "B0RAD00002",
                "note": "Die Lesung von 2019,\nnicht die alte.",
                "wanted_version": "unabridged",
                "wanted_narrator": "Helmut Krauss",
            },
        )
    ).json()["id"]
    await client.post(f"/api/v1/wishes/{wish_id}/search")
    fake = use(
        ai, FakeAiClient.json({"confidence": "low", "summary": "Nichts sicher.", "judgements": []})
    )

    async with app.state.session_factory() as session:
        await advise_release(session, ai, wish_id, actor="alex")

    prompt = fake.asked[0][0][-1].content
    assert "Wanted version: only the unabridged one" in prompt
    assert "Abridged editions:" not in prompt
    assert "Wanted narrator: Helmut Krauss" in prompt
    assert "Note of the person asking: Die Lesung von 2019, nicht die alte." in prompt
