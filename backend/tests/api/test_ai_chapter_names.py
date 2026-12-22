"""Names for chapters that say nothing (AP-102): research, checks of the answer, job and API."""

from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from audioarr.core.ai import AiService, WebResearch
from audioarr.core.ai.chapter_names import ChapterNamesError, suggest_chapter_names
from audioarr.core.m4b.chapters import ChapterPlan, ChapterSource, PreparedChapter
from audioarr.core.settings import AiSettings, SearxngSettings
from audioarr.core.types import Language
from audioarr.db.models import Job, M4bConversion, M4bStatus
from audioarr.integrations.ai.base import AiClient
from audioarr.integrations.websearch.base import PageFetcher, WebSearch
from audioarr.jobs import ai as ai_jobs
from audioarr.jobs.registry import JobContext

from ..fakes import FakeAiClient, FakeMetadata, FakePageFetcher, FakeWebSearch, web_result

TOC = "https://buecher.test/die-jagd-beginnt/inhalt"


def plan(*titles: str, generic: tuple[bool, ...] | None = None) -> dict[str, Any]:
    flags = generic or tuple(True for _ in titles)
    chapters = [
        PreparedChapter(start=index * 600.0, end=(index + 1) * 600.0, title=title, generic=flag)
        for index, (title, flag) in enumerate(zip(titles, flags, strict=True))
    ]
    return ChapterPlan(
        source=ChapterSource.NUMBERED,
        chapters=chapters,
        duration=600.0 * len(titles),
        language=Language.DE,
    ).model_dump(mode="json")


async def _conversion(
    app: FastAPI, client: httpx.AsyncClient, chapters: dict[str, Any] | None
) -> int:
    """A conversion of "Die Jagd beginnt" waiting for the review of its chapters."""
    hits = (await client.get("/api/v1/catalog/search", params={"q": "Jagd"})).json()
    book_id = next(hit["book_id"] for hit in hits if hit["asin"] == "B0RAD00002")
    if book_id is None:
        wish = (await client.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})).json()
        book_id = wish["book"]["id"]
    async with app.state.session_factory() as session:
        conversion = M4bConversion(
            abs_item_id="li_test",
            book_id=book_id,
            status=M4bStatus.REVIEW,
            chapters=chapters,
        )
        session.add(conversion)
        await session.commit()
        return conversion.id


@pytest.fixture
async def ai(app: FastAPI) -> AiService:
    await app.state.settings_store.update(
        "ai", {"provider": "anthropic", "anthropic_api_key": "sk-ant-test-key-123456"}
    )
    service: AiService = app.state.ai
    return service


@pytest.fixture
def web(app: FastAPI) -> tuple[WebResearch, FakeWebSearch, FakePageFetcher]:
    search = FakeWebSearch(default=[web_result(TOC, "Die Jagd beginnt - Inhalt")])
    fetcher = FakePageFetcher({TOC: "Prolog: Im Schatten\n1. Leere Flecken\n2. Der Wolf"})
    service: WebResearch = app.state.research

    def build_search(_settings: SearxngSettings) -> WebSearch:
        return search

    def build_fetcher() -> PageFetcher:
        return fetcher

    service.search_factory = build_search
    service.fetcher_factory = build_fetcher
    return service, search, fetcher


def use(ai: AiService, payload: dict[str, Any]) -> FakeAiClient:
    fake = FakeAiClient.json(payload)

    def build(_settings: AiSettings) -> AiClient:
        return fake

    ai.client_factory = build
    return fake


async def test_the_model_sees_book_chapters_and_research_and_its_answer_is_checked(
    app: FastAPI,
    client: httpx.AsyncClient,
    metadata: FakeMetadata,
    ai: AiService,
    web: tuple[WebResearch, FakeWebSearch, FakePageFetcher],
) -> None:
    service, search, fetcher = web
    await app.state.settings_store.update(
        "searxng", {"enabled": True, "url": "http://searxng:8080", "max_pages": 1}
    )
    conversion_id = await _conversion(
        app,
        client,
        plan(
            "Kapitel 1",
            "Kapitel 2",
            "Kapitel 3",
            "Epilog",
            generic=(True, True, True, False),
        ),
    )
    fake = use(
        ai,
        {
            "summary": " Das Inhaltsverzeichnis passt zu den drei ersten Kapiteln. ",
            "confidence": "high",
            "titles": [
                {"index": 1, "title": "  Prolog:   Im Schatten "},
                {"index": 2, "title": "1. Leere Flecken"},
                {"index": 2, "title": "Doppelt"},
                # Not generic now, unknown, says nothing, unchanged.
                {"index": 4, "title": "Nachwort"},
                {"index": 9, "title": "Gibt es nicht"},
                {"index": 3, "title": "Die Jagd beginnt 3"},
                {"index": 3, "title": "Kapitel 3"},
            ],
            "sources": [TOC, "https://evil.test/"],
        },
    )

    async with app.state.session_factory() as session:
        advice = await suggest_chapter_names(session, ai, service, conversion_id, actor="alex")

    assert advice.summary == "Das Inhaltsverzeichnis passt zu den drei ersten Kapiteln."
    assert advice.confidence == "high"
    assert [(s.index, s.current, s.suggested) for s in advice.suggestions] == [
        (1, "Kapitel 1", "Prolog: Im Schatten"),
        (2, "Kapitel 2", "1. Leere Flecken"),
    ]
    assert advice.sources == [TOC]
    assert advice.chapter_count == 4
    assert advice.web_search is True
    assert advice.queries == [
        "Die Jagd beginnt Robert Jordan Inhaltsverzeichnis",
        "Die Jagd beginnt Robert Jordan Kapitel",
    ]
    assert advice.pages == [TOC]
    assert fetcher.fetched == [TOC]
    assert [query[1] for query in search.queries] == ["de", "de"]

    prompt = fake.asked[0][0][-1].content
    assert "Titel: Die Jagd beginnt" in prompt
    assert "Serie: Das Rad der Zeit, Band 2" in prompt
    assert "2. Start 0:10:00, Länge 0:10:00: Kapitel 2 (nichtssagend)" in prompt
    assert "4. Start 0:30:00, Länge 0:10:00: Epilog\n" in prompt
    assert f'<data kind="web_page" source="{TOC}">' in prompt


async def test_without_a_usable_suggestion_the_confidence_is_low(
    app: FastAPI,
    client: httpx.AsyncClient,
    metadata: FakeMetadata,
    ai: AiService,
    web: tuple[WebResearch, FakeWebSearch, FakePageFetcher],
) -> None:
    conversion_id = await _conversion(app, client, plan("Kapitel 1", "Kapitel 2"))
    fake = use(ai, {"summary": "Nichts gefunden.", "confidence": "high", "titles": []})

    async with app.state.session_factory() as session:
        advice = await suggest_chapter_names(session, ai, web[0], conversion_id)

    assert advice.suggestions == []
    assert advice.confidence == "low"
    assert advice.web_search is False
    assert 'kind="web_' not in fake.asked[0][0][-1].content


async def test_nothing_to_ask(
    app: FastAPI,
    client: httpx.AsyncClient,
    metadata: FakeMetadata,
    ai: AiService,
    web: tuple[WebResearch, FakeWebSearch, FakePageFetcher],
) -> None:
    fake = use(ai, {"summary": "-", "confidence": "low"})
    without = await _conversion(app, client, None)
    named = await _conversion(app, client, plan("Prolog", "Der Wolf", generic=(False, False)))

    async with app.state.session_factory() as session:
        for conversion_id, message in (
            (999, "gibt es nicht"),
            (without, "noch keine Kapitel"),
            (named, "schon Namen"),
        ):
            with pytest.raises(ChapterNamesError, match=message):
                await suggest_chapter_names(session, ai, web[0], conversion_id)

    assert fake.asked == []


async def test_job_and_api(
    app: FastAPI,
    client: httpx.AsyncClient,
    metadata: FakeMetadata,
    web: tuple[WebResearch, FakeWebSearch, FakePageFetcher],
) -> None:
    conversion_id = await _conversion(app, client, plan("Kapitel 1", "Kapitel 2"))
    url = f"/api/v1/ai/m4b/{conversion_id}/chapter-names"

    assert (await client.post(url)).status_code == 409
    assert (await client.get(url)).json() is None
    await app.state.settings_store.update(
        "ai", {"provider": "anthropic", "anthropic_api_key": "sk-ant-test-key-123456"}
    )
    use(
        app.state.ai,
        {
            "summary": "Gefunden.",
            "confidence": "medium",
            "titles": [{"index": 2, "title": "Der Wolf"}],
        },
    )
    assert (await client.post("/api/v1/ai/m4b/999/chapter-names")).status_code == 404

    response = await client.post(url)
    again = await client.post(url)

    assert response.status_code == 202
    task = response.json()
    assert task["kind"] == "ai.chapter_names"
    assert again.json()["id"] == task["id"]
    async with app.state.session_factory() as session:
        job = await session.get_one(Job, task["id"])
        payload = dict(job.payload)
    assert payload == {"conversion_id": conversion_id, "actor": "api"}

    handler = app.state.job_registry.require(ai_jobs.CHAPTER_NAMES).handler
    result = await handler(
        JobContext(
            job_id=task["id"],
            kind=ai_jobs.CHAPTER_NAMES,
            payload=payload,
            attempt=1,
            max_attempts=1,
        )
    )

    assert result is not None and result["ok"] is True
    assert result["value"]["suggestions"] == [
        {"index": 2, "current": "Kapitel 2", "suggested": "Der Wolf"}
    ]
    assert (await client.get(url)).json()["id"] == task["id"]
