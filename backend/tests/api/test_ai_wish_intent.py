"""Wishes in one's own words (AP-104): the model reads the text, AudioARR finds the series."""

from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from audioarr.core.ai import AiService
from audioarr.core.ai.wish_intent import WishIntentError, understand_wish
from audioarr.core.settings import AiSettings
from audioarr.core.types import Language
from audioarr.db.models import Job
from audioarr.integrations.ai.base import AiClient
from audioarr.jobs import ai as ai_jobs
from audioarr.jobs.registry import JobContext

from ..fakes import WOT_DE, FakeAiClient, default_fake


@pytest.fixture
async def ai(app: FastAPI) -> AiService:
    await app.state.settings_store.update(
        "ai", {"provider": "anthropic", "anthropic_api_key": "sk-ant-test-key-123456"}
    )
    service: AiService = app.state.ai
    return service


def use(ai: AiService, payload: dict[str, Any]) -> FakeAiClient:
    fake = FakeAiClient.json(payload)

    def build(_settings: AiSettings) -> AiClient:
        return fake

    ai.client_factory = build
    return fake


async def test_the_next_volumes_of_a_series_point_to_the_series_at_audible(
    ai: AiService,
) -> None:
    fake = use(
        ai,
        {
            "kind": "series",
            "series": "Das Rad der Zeit",
            "author": "Robert Jordan",
            "language": "de",
            "volumes": "next",
            "count": 2,
            "understood": "Die nächsten zwei Bände von Das Rad der Zeit auf Deutsch.",
        },
    )
    text = "Hol mir die nächsten  zwei Bände von Das Rad der Zeit auf Deutsch"

    suggestion = await understand_wish(ai, default_fake(), text, language=Language.EN)

    assert suggestion.kind == "series"
    assert suggestion.language is Language.DE
    assert [choice.asin for choice in suggestion.series] == [WOT_DE]
    assert suggestion.series[0].name == "Das Rad der Zeit"
    assert suggestion.series[0].authors == ["Robert Jordan"]
    assert suggestion.volumes == "next"
    assert suggestion.count == 2
    assert suggestion.query is None
    assert suggestion.text == "Hol mir die nächsten zwei Bände von Das Rad der Zeit auf Deutsch"
    prompt = fake.asked[0][0][-1].content
    assert '<data kind="user_request">' in prompt
    assert "nächsten zwei Bände" in prompt


async def test_a_series_audible_does_not_know_is_searched_like_a_book(ai: AiService) -> None:
    use(
        ai,
        {
            "kind": "series",
            "series": "Gibt es nicht",
            "volumes": "positions",
            "positions": [],
            "understood": "Eine Serie.",
        },
    )

    suggestion = await understand_wish(ai, default_fake(), "Gibt es nicht, alle Bände")

    assert suggestion.kind == "book"
    assert suggestion.query == "Gibt es nicht"
    assert suggestion.series == []
    assert suggestion.volumes == "missing"
    assert suggestion.language is None


@pytest.mark.parametrize(
    ("answer", "kind", "query"),
    [
        (
            {"kind": "book", "title": "Ein Einzelband", "author": "Anna Autorin"},
            "book",
            "Ein Einzelband Anna Autorin",
        ),
        ({"kind": "author", "author": "Anna Autorin"}, "author", "Anna Autorin"),
        ({"kind": "series", "author": "Anna Autorin"}, "author", "Anna Autorin"),
        ({"kind": "book"}, "unclear", None),
        ({"kind": "unclear"}, "unclear", None),
    ],
)
async def test_books_and_authors_become_a_catalog_search(
    ai: AiService, answer: dict[str, Any], kind: str, query: str | None
) -> None:
    use(ai, {**answer, "count": 999, "understood": "Verstanden."})

    suggestion = await understand_wish(ai, default_fake(), "irgendwas von Anna")

    assert suggestion.kind == kind
    assert suggestion.query == query
    assert suggestion.count is None


async def test_too_short_texts_are_not_sent(ai: AiService) -> None:
    fake = use(ai, {"kind": "unclear", "understood": "-"})

    with pytest.raises(WishIntentError):
        await understand_wish(ai, default_fake(), "  a ")

    assert fake.asked == []


async def test_job_and_api(app: FastAPI, client: httpx.AsyncClient, ai: AiService) -> None:
    use(
        ai,
        {"kind": "author", "author": "Anna Autorin", "understood": "Bücher von Anna Autorin."},
    )
    response = await client.post(
        "/api/v1/ai/wish-intent", json={"text": "Alles von Anna Autorin", "language": "de"}
    )

    assert response.status_code == 202
    task = response.json()
    assert task["kind"] == "ai.wish_intent"
    async with app.state.session_factory() as session:
        job = await session.get_one(Job, task["id"])
        payload = dict(job.payload)
    assert payload == {"text": "Alles von Anna Autorin", "language": "de", "actor": "api"}

    handler = app.state.job_registry.require(ai_jobs.WISH_INTENT).handler
    result = await handler(
        JobContext(
            job_id=task["id"], kind=ai_jobs.WISH_INTENT, payload=payload, attempt=1, max_attempts=1
        )
    )

    assert result is not None and result["ok"] is True
    assert result["value"]["query"] == "Anna Autorin"
    assert result["value"]["language"] == "de"
    too_short = await client.post("/api/v1/ai/wish-intent", json={"text": "a"})
    assert too_short.status_code == 422


async def test_api_without_ai(client: httpx.AsyncClient) -> None:
    response = await client.post("/api/v1/ai/wish-intent", json={"text": "Alles von Anna"})

    assert response.status_code == 409
