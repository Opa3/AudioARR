"""The row "Für dich von der KI" on the discover page (UP-27, ``docs/entdecken.md``)."""

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import func, select, update

from audioarr.core.ai import AiService
from audioarr.core.settings import AiSettings, SearxngSettings
from audioarr.core.types import Language
from audioarr.db.models import AiCall, AiRecommendation, Edition, Job, JobStatus, LibraryItem, User
from audioarr.integrations.ai.base import AiClient
from audioarr.integrations.base import IntegrationUnavailableError
from audioarr.integrations.library.base import ListeningProgress
from audioarr.integrations.metadata.base import SeriesMetadata
from audioarr.integrations.websearch.base import WebSearch
from audioarr.jobs import ai as ai_jobs
from audioarr.jobs.registry import JobContext
from tests.fakes import (
    EYE,
    RAD_1,
    RAD_2,
    RAD_3,
    RAD_BOX,
    FakeAdapters,
    FakeAiClient,
    FakeLibraryTarget,
    FakeMetadata,
    FakeWebSearch,
    answer,
    edition,
    rad_der_zeit_series,
    web_result,
)

from ..integrations.fake_filmarr import FILMARR_KEY, FILMARR_URL, FakeFilmarr
from .conftest import Login

KKC = "B0SERKKC01"
WIND = edition(
    "B0WIND0001",
    "Der Name des Windes",
    authors=("Patrick Rothfuss",),
    series=(("Die Königsmörder-Chronik", "1", KKC),),
    narrators=("Stefan Kaminski",),
)
FURCHT = edition(
    "B0WIND0002",
    "Die Furcht des Weisen",
    authors=("Patrick Rothfuss",),
    series=(("Die Königsmörder-Chronik", "2", KKC),),
    narrators=("Stefan Kaminski",),
)
NEBEL = edition("B0NEBEL001", "Kinder des Nebels", authors=("Brandon Sanderson",))
MISTBORN = edition("B0MISTEN01", "Mistborn", authors=("Brandon Sanderson",), language=Language.EN)
HOBBIT = edition("B0HOBBIT01", "Der Hobbit", authors=("J.R.R. Tolkien",), narrators=())

IDEAS: list[dict[str, Any]] = [
    {
        "title": "Die Furcht des Weisen",
        "author": "Patrick Rothfuss",
        "series": "Die Königsmörder-Chronik",
        "reason": "Weil dir „Drohende Schatten“ gefallen hat: große Fantasy mit Magiesystem.",
    },
    {"title": "Drohende Schatten", "author": "Robert Jordan", "reason": "Schon bekannt."},
    {"title": "Gibt es nicht", "author": "Niemand", "reason": "Erfunden."},
    {
        "title": "Kinder des Nebels",
        "author": "Brandon Sanderson",
        "original_title": "Mistborn",
        "reason": "Epische Fantasy wie „Das Rad der Zeit“.",
    },
    {"title": "Die Jagd beginnt", "author": "Robert Jordan", "reason": "Band 2 deiner Serie."},
    {"title": "Der Hobbit", "author": "Tolkien", "reason": "Der Klassiker der Fantasy."},
]


@pytest.fixture
def metadata(app: FastAPI) -> FakeMetadata:
    fake = FakeMetadata(
        editions=[RAD_1, RAD_2, RAD_3, RAD_BOX, WIND, FURCHT, NEBEL, MISTBORN, HOBBIT],
        series=[
            rad_der_zeit_series(),
            SeriesMetadata(
                provider="audible",
                provider_id=KKC,
                name="Die Königsmörder-Chronik",
                language=Language.DE,
                editions=[FURCHT, WIND],
            ),
        ],
    )
    # The API and the job both read ``app.state.metadata``.
    app.state.metadata = fake
    return fake


@pytest.fixture
async def ai(app: FastAPI) -> AiService:
    await app.state.settings_store.update(
        "ai", {"provider": "anthropic", "anthropic_api_key": "sk-ant-test-key-123456"}
    )
    service: AiService = app.state.ai
    return service


def use(ai: AiService, *answers: Any) -> FakeAiClient:
    fake = FakeAiClient(*answers)

    def build(_settings: AiSettings) -> AiClient:
        return fake

    ai.client_factory = build
    return fake


def ideas(*entries: dict[str, Any]) -> Any:
    return answer({"ideas": list(entries)})


async def _row(browser: httpx.AsyncClient, **params: str) -> dict[str, Any]:
    response = await browser.get("/api/v1/discover/rows/ai_recommendations", params=params)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def _asins(body: dict[str, Any]) -> list[str]:
    return [item["asin"] for item in body["items"]]


async def _queued(app: FastAPI) -> list[Job]:
    async with app.state.session_factory() as session:
        found = await session.scalars(
            select(Job).where(
                Job.kind == ai_jobs.RECOMMENDATIONS,
                Job.status.in_((JobStatus.QUEUED, JobStatus.RUNNING)),
            )
        )
        return list(found)


async def _run_queued(app: FastAPI) -> dict[str, Any]:
    """Run the queued job like the worker would, and mark it done."""
    [job] = await _queued(app)
    definition = app.state.job_registry.require(ai_jobs.RECOMMENDATIONS)
    result = await definition.handler(
        JobContext(
            job_id=job.id,
            kind=job.kind,
            payload=dict(job.payload),
            attempt=1,
            max_attempts=1,
        )
    )
    async with app.state.session_factory() as session:
        await session.execute(
            update(Job)
            .where(Job.id == job.id)
            .values(status=JobStatus.SUCCEEDED, result=result, finished_at=datetime.now(UTC))
        )
        await session.commit()
    assert result is not None
    return dict(result)


async def test_suggestions_are_real_audible_entries_and_skip_what_is_known(
    app: FastAPI, login: Login, metadata: FakeMetadata, ai: AiService
) -> None:
    fake = use(ai, ideas(*IDEAS))
    async with login("anna") as anna:
        keys = [row["key"] for row in (await anna.get("/api/v1/discover/rows")).json()]
        assert "ai_recommendations" not in keys  # nothing heard or requested yet

        await anna.post("/api/v1/wishes", json={"edition_asin": RAD_1.provider_id})
        keys = [row["key"] for row in (await anna.get("/api/v1/discover/rows")).json()]
        assert "ai_recommendations" in keys

        first = await _row(anna, language="de")
        assert first["items"] == []
        assert first["ai"]["pending"] is True
        assert first["ai"]["made_at"] is None
        # Asking again while the run waits starts no second one.
        assert (await _row(anna, language="de"))["ai"]["pending"] is True
        assert len(await _queued(app)) == 1

        result = await _run_queued(app)
        assert result["ok"] is True, result
        assert result["value"]["ideas"] == 6
        assert result["value"]["suggestions"] == 3

        row = await _row(anna, language="de")

    # Volume 2 of a series Anna has not started becomes its first volume; what she requested,
    # a series she is in and what Audible does not know are left out.
    assert _asins(row) == [WIND.provider_id, NEBEL.provider_id, HOBBIT.provider_id]
    assert row["items"][0]["reason"].startswith("Weil dir „Drohende Schatten“")
    assert row["items"][0]["wish"] is None
    assert row["ai"]["pending"] is False
    assert row["ai"]["made_at"] is not None
    assert row["ai"]["error"] is None
    assert row["ai"]["runs_left"] == 2
    assert row["ai"]["model"] == "claude-opus-5-5"

    messages, _schema = fake.asked[0]
    assert "German" in messages[0].content
    prompt = messages[-1].content
    assert '<data kind="listening_history">' in prompt
    assert '"Drohende Schatten" by Robert Jordan' in prompt
    assert "series: Das Rad der Zeit, volume 1" in prompt
    assert "requested (" in prompt
    async with app.state.session_factory() as session:
        call = await session.scalar(select(AiCall).where(AiCall.feature == "recommendations"))
        assert call is not None and call.actor == "anna"


async def test_suggestions_follow_the_language_of_the_page(
    app: FastAPI, login: Login, metadata: FakeMetadata, ai: AiService
) -> None:
    use(ai, ideas({"title": "Mistborn", "author": "Brandon Sanderson", "reason": "Epic."}))
    metadata.editions[EYE.provider_id] = EYE
    async with login("anna") as anna:
        await anna.post("/api/v1/wishes", json={"edition_asin": EYE.provider_id})
        # Anna requested nothing in German: nothing is asked for that row.
        german = await _row(anna, language="de")
        assert german["items"] == []
        assert german["ai"]["pending"] is False
        assert await _queued(app) == []
        refused = await anna.post("/api/v1/discover/ai-recommendations", params={"language": "de"})
        assert refused.status_code == 409

        assert (await _row(anna, language="en"))["ai"]["pending"] is True
        result = await _run_queued(app)
        assert result["ok"] is True, result
        row = await _row(anna, language="en")

    assert _asins(row) == [MISTBORN.provider_id]
    assert row["items"][0]["language"] == "en"


async def test_new_suggestions_on_request_within_the_runs_per_day(
    app: FastAPI, client: httpx.AsyncClient, login: Login, metadata: FakeMetadata, ai: AiService
) -> None:
    response = await client.patch("/api/v1/settings/discover", json={"ai_runs_per_day": 2})
    assert response.status_code == 200, response.text
    fake = use(
        ai,
        ideas(IDEAS[3]),
        ideas(IDEAS[5], IDEAS[0]),
    )
    async with login("anna") as anna:
        await anna.post("/api/v1/wishes", json={"edition_asin": RAD_1.provider_id})
        await _row(anna, language="de")
        await _run_queued(app)
        assert _asins(await _row(anna, language="de")) == [NEBEL.provider_id]

        renewed = await anna.post("/api/v1/discover/ai-recommendations", params={"language": "de"})
        assert renewed.status_code == 202, renewed.text
        assert renewed.json()["pending"] is True
        again = await anna.post("/api/v1/discover/ai-recommendations", params={"language": "de"})
        assert again.status_code == 202
        assert len(await _queued(app)) == 1
        await _run_queued(app)
        row = await _row(anna, language="de")
        assert _asins(row) == [HOBBIT.provider_id, WIND.provider_id]
        assert row["ai"]["runs_left"] == 0

        too_many = await anna.post("/api/v1/discover/ai-recommendations", params={"language": "de"})
        assert too_many.status_code == 429
        assert "morgen" in too_many.json()["detail"]

    assert len(fake.asked) == 2


async def test_not_interested_hides_a_suggestion_and_tells_the_model(
    app: FastAPI, login: Login, metadata: FakeMetadata, ai: AiService
) -> None:
    fake = use(ai, ideas(IDEAS[5], IDEAS[3]), ideas(IDEAS[5], IDEAS[0]))
    async with login("anna") as anna:
        await anna.post("/api/v1/wishes", json={"edition_asin": RAD_1.provider_id})
        await _row(anna, language="de")
        await _run_queued(app)

        hidden = await anna.post(
            "/api/v1/discover/ai-recommendations/dismissed",
            json={"asin": HOBBIT.provider_id},
        )
        assert hidden.status_code == 204, hidden.text
        assert _asins(await _row(anna, language="de")) == [NEBEL.provider_id]
        unknown = await anna.post(
            "/api/v1/discover/ai-recommendations/dismissed", json={"asin": "B0NOTMINE1"}
        )
        assert unknown.status_code == 404

        undone = await anna.delete(
            f"/api/v1/discover/ai-recommendations/dismissed/{HOBBIT.provider_id}"
        )
        assert undone.status_code == 204
        assert _asins(await _row(anna, language="de")) == [HOBBIT.provider_id, NEBEL.provider_id]

        await anna.post(
            "/api/v1/discover/ai-recommendations/dismissed", json={"asin": HOBBIT.provider_id}
        )
        await anna.post("/api/v1/discover/ai-recommendations", params={"language": "de"})
        await _run_queued(app)
        row = await _row(anna, language="de")

    # The model suggested it again; it stays out.
    assert _asins(row) == [WIND.provider_id]
    prompt = fake.asked[1][0][-1].content
    assert '<data kind="not_interested">' in prompt
    assert '"Der Hobbit" by J.R.R. Tolkien' in prompt


async def test_a_failed_run_is_shown_and_not_repeated_at_once(
    app: FastAPI, login: Login, metadata: FakeMetadata, ai: AiService
) -> None:
    use(ai, IntegrationUnavailableError("Claude API: no answer"), ideas(IDEAS[3]))
    async with login("anna") as anna:
        await anna.post("/api/v1/wishes", json={"edition_asin": RAD_1.provider_id})
        await _row(anna, language="de")
        result = await _run_queued(app)
        assert result["ok"] is False
        assert "no answer" in result["error"]

        row = await _row(anna, language="de")
        assert row["items"] == []
        assert row["ai"]["pending"] is False
        assert "no answer" in row["ai"]["error"]
        assert await _queued(app) == []

        # An hour later the next look tries again.
        async with app.state.session_factory() as session:
            await session.execute(
                update(AiRecommendation).values(
                    updated_at=datetime.now(UTC) - timedelta(minutes=61)
                )
            )
            await session.commit()
        assert (await _row(anna, language="de"))["ai"]["pending"] is True
        await _run_queued(app)
        row = await _row(anna, language="de")

    assert _asins(row) == [NEBEL.provider_id]
    assert row["ai"]["error"] is None


async def test_suggestions_are_renewed_after_the_set_days(
    app: FastAPI, client: httpx.AsyncClient, login: Login, metadata: FakeMetadata, ai: AiService
) -> None:
    await client.patch("/api/v1/settings/discover", json={"ai_refresh_days": 3})
    use(ai, ideas(IDEAS[3]), ideas(IDEAS[5]))
    async with login("anna") as anna:
        await anna.post("/api/v1/wishes", json={"edition_asin": RAD_1.provider_id})
        await _row(anna, language="de")
        await _run_queued(app)
        assert (await _row(anna, language="de"))["ai"]["pending"] is False

        async with app.state.session_factory() as session:
            await session.execute(
                update(AiRecommendation).values(made_at=datetime.now(UTC) - timedelta(days=3))
            )
            await session.commit()
        row = await _row(anna, language="de")
        # The old suggestions stay until the new ones are there.
        assert row["ai"]["pending"] is True
        assert _asins(row) == [NEBEL.provider_id]
        await _run_queued(app)
        assert _asins(await _row(anna, language="de")) == [HOBBIT.provider_id]


@pytest.fixture
async def audiobookshelf(app: FastAPI) -> FakeLibraryTarget:
    adapters = FakeAdapters()
    app.state.adapters = adapters
    await app.state.settings_store.update(
        "audiobookshelf", {"url": "http://abs:13378", "token": "abs-secret-token"}
    )
    return adapters.fake_library


async def test_what_was_heard_goes_to_the_model_with_web_hints(
    app: FastAPI,
    client: httpx.AsyncClient,
    login: Login,
    metadata: FakeMetadata,
    ai: AiService,
    audiobookshelf: FakeLibraryTarget,
) -> None:
    await client.patch("/api/v1/settings/discover", json={"ai_web_search": True})
    await app.state.settings_store.update(
        "searxng", {"enabled": True, "url": "http://searxng:8080"}
    )
    search = FakeWebSearch(
        default=[web_result("https://example.test/liste", "Hörbücher wie Das Rad der Zeit")]
    )

    def search_factory(_settings: SearxngSettings) -> WebSearch:
        return search

    app.state.research.search_factory = search_factory
    fake = use(ai, ideas(IDEAS[3]))
    # Volume 1 is in the library (requested by the admin, which is no taste of Anna's).
    await client.post("/api/v1/wishes", json={"edition_asin": RAD_1.provider_id})
    async with app.state.session_factory() as session:
        found = await session.scalar(select(Edition).where(Edition.asin == RAD_1.provider_id))
        assert found is not None
        session.add(
            LibraryItem(book_id=found.book_id, edition_id=found.id, path="R1", abs_item_id="li-1")
        )
        await session.commit()
    audiobookshelf.progress["abs-anna"] = [
        ListeningProgress(
            library_item_id="li-1",
            progress=1.0,
            is_finished=True,
            last_update=datetime.now(UTC) - timedelta(days=2),
        )
    ]

    async with login("anna") as anna:
        async with app.state.session_factory() as session:
            await session.execute(
                update(User).where(User.login == "anna").values(abs_user_id="abs-anna")
            )
            await session.commit()
        await _row(anna, language="de")
        result = await _run_queued(app)
        assert result["ok"] is True, result
        assert result["value"]["web_search"] is True
        row = await _row(anna, language="de")

    assert _asins(row) == [NEBEL.provider_id]
    prompt = fake.asked[0][0][-1].content
    assert '"Drohende Schatten" by Robert Jordan' in prompt
    assert "finished (" in prompt
    assert '<data kind="web_search"' in prompt
    assert search.queries[0][0] == "Hörbücher ähnlich wie Drohende Schatten Robert Jordan"


async def test_without_provider_or_account_there_is_no_row(
    app: FastAPI, client: httpx.AsyncClient, login: Login, metadata: FakeMetadata
) -> None:
    async with login("anna") as anna:
        await anna.post("/api/v1/wishes", json={"edition_asin": RAD_1.provider_id})
        keys = [row["key"] for row in (await anna.get("/api/v1/discover/rows")).json()]
        assert "ai_recommendations" not in keys
        row = await _row(anna, language="de")
        assert row["items"] == [] and row["ai"] is None
        refused = await anna.post("/api/v1/discover/ai-recommendations")
        assert refused.status_code == 409

    await app.state.settings_store.update(
        "ai", {"provider": "anthropic", "anthropic_api_key": "sk-ant-test-key-123456"}
    )
    # The API key has no account and no taste of its own.
    await client.post("/api/v1/wishes", json={"edition_asin": RAD_1.provider_id})
    keys = [row["key"] for row in (await client.get("/api/v1/discover/rows")).json()]
    assert "ai_recommendations" not in keys
    assert (await _row(client))["ai"] is None
    assert (await client.post("/api/v1/discover/ai-recommendations")).status_code == 409
    async with app.state.session_factory() as session:
        assert (
            await session.scalar(
                select(func.count(Job.id)).where(Job.kind == ai_jobs.RECOMMENDATIONS)
            )
            == 0
        )


# --- made in the background ----------------------------------------------------------------


async def _schedule(app: FastAPI) -> dict[str, Any]:
    """Run the hourly check like the worker would."""
    definition = app.state.job_registry.require(ai_jobs.RECOMMENDATIONS_SCHEDULE)
    result = await definition.handler(
        JobContext(
            job_id=0,
            kind=ai_jobs.RECOMMENDATIONS_SCHEDULE,
            payload={},
            attempt=1,
            max_attempts=1,
        )
    )
    assert result is not None
    return dict(result)


async def _age(
    app: FastAPI,
    *,
    language: Language = Language.DE,
    made: timedelta | None = None,
    seen: timedelta | None = None,
    logged_in: timedelta | None = None,
) -> None:
    """Move the suggestions and the last login of everyone back by the given time."""
    now = datetime.now(UTC)
    values: dict[str, Any] = {}
    if made is not None:
        values["made_at"] = now - made
    if seen is not None:
        values["seen_at"] = now - seen
    async with app.state.session_factory() as session:
        if values:
            await session.execute(
                update(AiRecommendation)
                .where(AiRecommendation.language == language)
                .values(**values)
            )
        if logged_in is not None:
            await session.execute(update(User).values(last_login_at=now - logged_in))
        await session.commit()


async def test_suggestions_are_ready_before_the_person_looks(
    app: FastAPI, login: Login, metadata: FakeMetadata, ai: AiService
) -> None:
    assert any(
        schedule.name == ai_jobs.RECOMMENDATIONS_SCHEDULE and schedule.run_at_start
        for schedule in app.state.job_registry.recurring
    )
    use(ai, ideas(IDEAS[3]))
    async with login("anna") as anna:
        await anna.post("/api/v1/wishes", json={"edition_asin": RAD_1.provider_id})
        # Bert logged in too, but heard and requested nothing: nothing to ask the model.
        async with login("bert"):
            pass

        assert await _schedule(app) == {"queued": ["anna:de"]}
        [job] = await _queued(app)
        assert job.payload["trigger"] == "schedule"
        await _schedule(app)
        assert len(await _queued(app)) == 1  # the waiting run is not queued twice
        result = await _run_queued(app)
        assert result["ok"] is True, result
        assert await _schedule(app) == {"queued": []}

        row = await _row(anna, language="de")

    # Anna sees them at once, no run waits.
    assert _asins(row) == [NEBEL.provider_id]
    assert row["ai"]["pending"] is False
    assert row["ai"]["made_at"] is not None
    assert row["ai"]["runs_left"] == 2
    assert await _queued(app) == []
    async with app.state.session_factory() as session:
        stored = await session.scalar(select(AiRecommendation))
        assert stored is not None and stored.seen_at is not None


async def test_background_renews_on_schedule_for_people_who_come(
    app: FastAPI, client: httpx.AsyncClient, login: Login, metadata: FakeMetadata, ai: AiService
) -> None:
    await client.patch("/api/v1/settings/discover", json={"ai_refresh_days": 1})
    use(ai, ideas(IDEAS[3]), ideas(IDEAS[5]))
    async with login("anna") as anna:
        await anna.post("/api/v1/wishes", json={"edition_asin": RAD_1.provider_id})
        await _row(anna, language="de")
        await _run_queued(app)
        await _row(anna, language="de")

    assert await _schedule(app) == {"queued": []}
    # Daily: a run that is due within the next hour starts with this check already, so the
    # suggestions keep their hour of the day.
    await _age(app, made=timedelta(hours=22, minutes=50))
    assert await _schedule(app) == {"queued": []}
    await _age(app, made=timedelta(hours=23, minutes=10))
    assert await _schedule(app) == {"queued": ["anna:de"]}
    await _run_queued(app)
    async with app.state.session_factory() as session:
        stored = await session.scalar(select(AiRecommendation))
        assert stored is not None
        assert [item["edition"]["asin"] for item in stored.items] == [HOBBIT.provider_id]

    # Away for more than 30 days: no more runs until she comes back.
    await _age(app, made=timedelta(days=2), seen=timedelta(days=31), logged_in=timedelta(days=31))
    assert await _schedule(app) == {"queued": []}
    await _age(app, seen=timedelta(days=29))
    assert await _schedule(app) == {"queued": ["anna:de"]}


async def test_background_keeps_to_the_runs_per_day_the_settings_and_the_limits(
    app: FastAPI, client: httpx.AsyncClient, login: Login, metadata: FakeMetadata, ai: AiService
) -> None:
    await client.patch("/api/v1/settings/discover", json={"ai_runs_per_day": 1})
    use(ai, ideas(IDEAS[3]))
    async with login("anna") as anna:
        await anna.post("/api/v1/wishes", json={"edition_asin": RAD_1.provider_id})
        await _row(anna, language="de")
        await _run_queued(app)
    await _age(app, made=timedelta(days=8))
    # Her one run of today is used up.
    assert await _schedule(app) == {"queued": []}

    await client.patch(
        "/api/v1/settings/discover", json={"ai_runs_per_day": 3, "ai_background": False}
    )
    assert await _schedule(app) == {"skipped": "ai_background is off"}
    rows = [
        row for row in app.state.settings_store.current.discover.rows if row != "ai_recommendations"
    ]
    await client.patch("/api/v1/settings/discover", json={"ai_background": True, "rows": rows})
    assert await _schedule(app) == {"skipped": "the row is hidden"}
    await client.patch("/api/v1/settings/discover", json={"rows": [*rows, "ai_recommendations"]})
    await app.state.settings_store.update("ai", {"max_tokens_per_day": 1000})
    skipped = await _schedule(app)
    assert "Grenze erreicht" in skipped["skipped"]
    await app.state.settings_store.update("ai", {"max_tokens_per_day": None})
    assert await _schedule(app) == {"queued": ["anna:de"]}
    await app.state.settings_store.update("ai", {"provider": "none"})
    assert await _schedule(app) == {"skipped": "no AI provider"}


async def test_background_follows_the_languages_someone_looks_at(
    app: FastAPI, login: Login, metadata: FakeMetadata, ai: AiService
) -> None:
    use(
        ai,
        ideas({"title": "Mistborn", "author": "Brandon Sanderson", "reason": "Epic."}),
        ideas(IDEAS[3]),
        ideas({"title": "Mistborn", "author": "Brandon Sanderson", "reason": "Epic."}),
    )
    metadata.editions[EYE.provider_id] = EYE
    async with login("anna") as anna:
        await anna.post("/api/v1/wishes", json={"edition_asin": EYE.provider_id})
        await anna.post("/api/v1/wishes", json={"edition_asin": RAD_1.provider_id})
        await _row(anna, language="en")
        await _run_queued(app)
        await _row(anna, language="en")

        # German is her language (the general one): its first suggestions come by themselves.
        assert await _schedule(app) == {"queued": ["anna:de"]}
        await _run_queued(app)
        assert await _schedule(app) == {"queued": []}

        await _age(app, language=Language.EN, made=timedelta(days=8))
        assert await _schedule(app) == {"queued": ["anna:en"]}
        await _run_queued(app)
        # English only while she looks at it.
        await _age(app, language=Language.EN, made=timedelta(days=8), seen=timedelta(days=31))
        assert await _schedule(app) == {"queued": []}


async def test_looking_leaves_the_retry_time_of_a_failed_run(
    app: FastAPI, login: Login, metadata: FakeMetadata, ai: AiService
) -> None:
    use(ai, IntegrationUnavailableError("Claude API: no answer"))
    async with login("anna") as anna:
        await anna.post("/api/v1/wishes", json={"edition_asin": RAD_1.provider_id})
        await _row(anna, language="de")
        await _run_queued(app)
        failed_at = datetime.now(UTC) - timedelta(minutes=50)
        async with app.state.session_factory() as session:
            await session.execute(update(AiRecommendation).values(updated_at=failed_at))
            await session.commit()

        row = await _row(anna, language="de")
        assert row["ai"]["pending"] is False

    async with app.state.session_factory() as session:
        stored = await session.scalar(select(AiRecommendation))
        assert stored is not None
        assert stored.seen_at is not None
        assert stored.updated_at == failed_at
    assert await _schedule(app) == {"queued": []}


# ------------------------------------------ films and series of Filmarr, and AudioARR's own taste

TASTE = "/api/v1/companion/taste"
DARK = {
    "kind": "series",
    "title": "Dark",
    "year": 2017,
    "state": "4 episodes seen, 3 finished",
    "at": "2026-12-14T19:00:00Z",
}
DUNE = {"kind": "movie", "title": "Dune", "year": 2021, "state": "finished", "at": None}


def watched(*items: dict[str, Any], person: str = "found", app: str = "filmarr") -> dict[str, Any]:
    return {"app": app, "version": "0.5.0", "person": person, "items": list(items)}


async def connect_filmarr(app: FastAPI, filmarr: FakeFilmarr, *, on: bool = True) -> None:
    adapters = FakeAdapters()
    adapters.fake_filmarr = filmarr
    app.state.adapters = adapters
    await app.state.settings_store.update(
        "filmarr",
        {"url": FILMARR_URL, "api_key": FILMARR_KEY, "films_in_suggestions": on},
    )


async def _heard_and_requested(app: FastAPI, anna: httpx.AsyncClient) -> None:
    """Anna requested volume 1 in German and "The Eye of the World" in English."""
    app.state.metadata.editions[EYE.provider_id] = EYE
    await anna.post("/api/v1/wishes", json={"edition_asin": RAD_1.provider_id})
    await anna.post("/api/v1/wishes", json={"edition_asin": EYE.provider_id})


async def test_the_switch_for_films_is_off_until_it_is_switched_on(
    client: httpx.AsyncClient,
) -> None:
    shown = (await client.get("/api/v1/settings/filmarr")).json()

    assert shown["films_in_suggestions"] is False


async def test_filmarr_gets_what_a_person_heard_or_requested_by_their_login(
    app: FastAPI,
    client: httpx.AsyncClient,
    login: Login,
    metadata: FakeMetadata,
    audiobookshelf: FakeLibraryTarget,
) -> None:
    async with login("anna") as anna:
        await _heard_and_requested(app, anna)
        async with app.state.session_factory() as session:
            found = await session.scalar(select(Edition).where(Edition.asin == RAD_1.provider_id))
            assert found is not None
            session.add(
                LibraryItem(
                    book_id=found.book_id, edition_id=found.id, path="R1", abs_item_id="li-1"
                )
            )
            await session.execute(
                update(User).where(User.login == "anna").values(abs_user_id="abs-anna")
            )
            await session.commit()
        audiobookshelf.progress["abs-anna"] = [
            ListeningProgress(
                library_item_id="li-1",
                progress=1.0,
                is_finished=True,
                last_update=datetime.now(UTC) + timedelta(days=1),
            )
        ]

        answer_ = await client.get(TASTE, params={"login": "Anna"})

    body = answer_.json()
    assert answer_.status_code == 200
    assert (body["app"], body["person"]) == ("audioarr", "found")
    # Each book once (the heard one wins over the request), the newest first, both languages.
    assert [(item["title"], item["state"]) for item in body["items"]] == [
        (RAD_1.title, "finished"),
        (EYE.title, "requested"),
    ]
    assert {item["kind"] for item in body["items"]} == {"audiobook"}
    assert body["items"][0]["creator"] == "Robert Jordan"
    assert "anna" not in answer_.text.casefold(), "no names go out"


async def test_a_login_nobody_has_is_no_error(client: httpx.AsyncClient) -> None:
    answer_ = await client.get(TASTE, params={"login": "nobody"})

    assert answer_.status_code == 200
    assert answer_.json()["person"] == "unknown" and answer_.json()["items"] == []


async def test_the_list_can_be_cut_short_and_needs_a_login(
    app: FastAPI, client: httpx.AsyncClient, login: Login, metadata: FakeMetadata
) -> None:
    async with login("anna") as anna:
        await _heard_and_requested(app, anna)

    body = (await client.get(TASTE, params={"login": "anna", "limit": 1})).json()

    assert len(body["items"]) == 1
    assert (await client.get(TASTE, params={"login": "anna", "limit": 0})).status_code == 422
    assert (await client.get(TASTE)).status_code == 422


async def test_only_the_api_key_may_read_it_not_a_browser(
    app: FastAPI,
    anonymous_client: httpx.AsyncClient,
    login: Login,
    metadata: FakeMetadata,
) -> None:
    assert (await anonymous_client.get(TASTE, params={"login": "anna"})).status_code == 401
    async with login("anna") as anna:
        await _heard_and_requested(app, anna)

        answer_ = await anna.get(TASTE, params={"login": "anna"})

    assert answer_.status_code == 403
    assert RAD_1.title not in answer_.text


async def test_the_films_of_filmarr_go_to_the_model_as_their_own_kind_of_data(
    app: FastAPI, login: Login, metadata: FakeMetadata, ai: AiService
) -> None:
    filmarr = FakeFilmarr(
        routes={"/api/v1/companion/taste": watched(DARK, DUNE, {**DARK, "kind": "audiobook"})}
    )
    await connect_filmarr(app, filmarr)
    fake = use(ai, ideas(IDEAS[3]))
    async with login("anna") as anna:
        await anna.post("/api/v1/wishes", json={"edition_asin": RAD_1.provider_id})
        await _row(anna, language="de")
        result = await _run_queued(app)
        assert result["ok"] is True, result
        assert result["value"]["films"] == 2, "what is no film or series is not passed on"
        row = await _row(anna, language="de")

    assert _asins(row) == [NEBEL.provider_id]
    prompt = fake.asked[0][0][-1].content
    assert '<data kind="films_watched">' in prompt
    assert '"Dark" (2017), series: 4 episodes seen, 3 finished, last on 2026-12-14' in prompt
    assert '"Dune" (2021), film: finished' in prompt
    assert '<data kind="listening_history">' in prompt
    assert "anna" not in prompt.casefold(), "the model never learns who it is"
    asked = [r for r in filmarr.requests if r.url.path == "/api/v1/companion/taste"]
    assert [r.url.params["login"] for r in asked] == ["anna"]
    assert asked[0].headers["x-api-key"] == FILMARR_KEY


async def test_with_the_switch_off_filmarr_is_not_asked(
    app: FastAPI, login: Login, metadata: FakeMetadata, ai: AiService
) -> None:
    filmarr = FakeFilmarr(routes={"/api/v1/companion/taste": watched(DARK)})
    await connect_filmarr(app, filmarr, on=False)
    fake = use(ai, ideas(IDEAS[3]))
    async with login("anna") as anna:
        await anna.post("/api/v1/wishes", json={"edition_asin": RAD_1.provider_id})
        await _row(anna, language="de")
        result = await _run_queued(app)

    assert result["ok"] is True and result["value"]["films"] == 0
    assert filmarr.requests == []
    assert "Dark" not in fake.asked[0][0][-1].content


@pytest.mark.parametrize(
    "filmarr",
    [
        FakeFilmarr(down=True),
        FakeFilmarr(routes={}),  # an older Filmarr: 404
        FakeFilmarr(routes={"/api/v1/companion/taste": {"unexpected": True}}),
        FakeFilmarr(routes={"/api/v1/companion/taste": watched(DARK, app="audioarr")}),
        FakeFilmarr(routes={"/api/v1/companion/taste": watched(DARK, person="unknown")}),
    ],
    ids=["down", "outdated", "not the contract", "another app", "unknown person"],
)
async def test_a_filmarr_that_cannot_help_is_no_failure(
    app: FastAPI, login: Login, metadata: FakeMetadata, ai: AiService, filmarr: FakeFilmarr
) -> None:
    await connect_filmarr(app, filmarr)
    fake = use(ai, ideas(IDEAS[3]))
    async with login("anna") as anna:
        await anna.post("/api/v1/wishes", json={"edition_asin": RAD_1.provider_id})
        await _row(anna, language="de")
        result = await _run_queued(app)

    assert result["ok"] is True and result["value"]["films"] == 0
    assert "films_watched" not in fake.asked[0][0][-1].content
