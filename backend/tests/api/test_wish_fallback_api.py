"""The fallback language at wishes, releases and in the settings (core/language_fallback.py)."""

from typing import Any

import httpx
from fastapi import FastAPI
from sqlalchemy import delete, select

from audioarr.core.language_fallback import Counterpart, remember_counterpart
from audioarr.core.search import load_wish
from audioarr.core.types import Language
from audioarr.db.base import utcnow
from audioarr.db.models import Job
from audioarr.integrations.metadata.base import EditionMetadata
from audioarr.jobs.kinds import SEARCH_WISH

from ..fakes import FakeDownloadClient, FakeIndexer, FakeMetadata, edition, mam_hit

HERBERT = ("Frank Herbert",)
DUNE_DE = edition("B0DUNEDE01", "Dune", authors=HERBERT)
DUNE_EN = edition("B0DUNEEN01", "Dune", authors=HERBERT, language=Language.EN)
MARSIANER = edition("B0MARSDE01", "Der Marsianer", authors=("Andy Weir",))
MARTIAN = edition("B0MARSEN01", "The Martian", authors=("Andy Weir",), language=Language.EN)
ENGLISH = mam_hit("Dune by Frank Herbert [ENG / M4B]", authors=HERBERT, language="en")


async def _wish(
    app: FastAPI,
    client: httpx.AsyncClient,
    metadata: FakeMetadata,
    wished: EditionMetadata,
    other: EditionMetadata,
    *,
    sure: bool,
) -> dict[str, Any]:
    """A wish for ``wished`` that knows ``other`` as the same work in the fallback language."""
    metadata.editions[wished.provider_id] = wished
    created = (await client.post("/api/v1/wishes", json={"edition_asin": wished.asin})).json()
    async with app.state.session_factory() as session:
        wish = await load_wish(session, created["id"])
        assert wish is not None
        await remember_counterpart(
            session, wish, Counterpart(other, sure=sure, reason="Test"), now=utcnow()
        )
        await session.commit()
    body: dict[str, Any] = (await client.get(f"/api/v1/wishes/{created['id']}")).json()
    return body


async def _queued_searches(app: FastAPI) -> list[int]:
    async with app.state.session_factory() as session:
        jobs = await session.scalars(select(Job).where(Job.kind == SEARCH_WISH).order_by(Job.id))
        return [job.payload["wish_id"] for job in jobs]


async def test_the_fallback_language_is_a_setting(client: httpx.AsyncClient) -> None:
    response = await client.patch("/api/v1/settings/general", json={"fallback_language": "en"})

    assert response.status_code == 200, response.text
    assert response.json() == {"default_language": "de", "fallback_language": "en"}
    unknown = await client.patch("/api/v1/settings/general", json={"fallback_language": "fr"})
    assert unknown.status_code == 422


async def test_a_suggested_edition_is_accepted_at_the_wish(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    wish = await _wish(app, client, metadata, MARSIANER, MARTIAN, sure=False)
    # The search queued with the wish has run and found nothing.
    async with app.state.session_factory() as session:
        await session.execute(delete(Job).where(Job.kind == SEARCH_WISH))
        await session.commit()

    assert wish["fallback"]["state"] == "suggested"
    assert wish["fallback"]["book"]["title"] == "The Martian"
    assert wish["fallback"]["book"]["language"] == "en"
    assert wish["preferred_book"] is None
    assert wish["actions"] == ["search", "cancel", "accept_fallback", "decline_fallback"]

    response = await client.post(f"/api/v1/wishes/{wish['id']}/fallback", json={"accept": True})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["fallback"]["state"] == "ready"
    assert body["actions"] == ["search", "cancel"]
    # Still the German book: the wish turns English only with a download.
    assert body["book"]["title"] == "Der Marsianer"
    assert await _queued_searches(app) == [wish["id"]]
    accepted = await client.get("/api/v1/history", params={"event_type": "wish.fallback_accepted"})
    [event] = accepted.json()
    assert event["message"] == "Ausweichen auf die englische Ausgabe „The Martian“ angenommen"

    again = await client.post(f"/api/v1/wishes/{wish['id']}/fallback", json={"accept": True})
    assert again.status_code == 409
    assert "kein Vorschlag" in again.json()["detail"]["message"]


async def test_a_declined_edition_is_gone_from_the_wish(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    wish = await _wish(app, client, metadata, MARSIANER, MARTIAN, sure=False)
    queued_before = await _queued_searches(app)

    response = await client.post(f"/api/v1/wishes/{wish['id']}/fallback", json={"accept": False})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["fallback"] is None
    assert body["actions"] == ["search", "cancel"]
    assert await _queued_searches(app) == queued_before
    assert (
        await client.post("/api/v1/wishes/999/fallback", json={"accept": False})
    ).status_code == 404


async def test_search_now_also_shows_the_edition_in_the_fallback_language(
    app: FastAPI,
    client: httpx.AsyncClient,
    metadata: FakeMetadata,
    prowlarr: FakeIndexer,
    qbittorrent: FakeDownloadClient,
) -> None:
    await client.patch("/api/v1/settings/general", json={"fallback_language": "en"})
    wish = await _wish(app, client, metadata, DUNE_DE, DUNE_EN, sure=True)
    prowlarr.hits["Dune Frank Herbert"] = [ENGLISH]

    response = await client.post(f"/api/v1/wishes/{wish['id']}/search")

    assert response.status_code == 200, response.text
    [release] = response.json()
    assert (release["accepted"], release["language"]) == (True, "en")
    assert release["fallback_language"] == "en"
    assert prowlarr.queries == ["Dune Frank Herbert"]

    grabbed = await client.post(f"/api/v1/releases/{release['id']}/grab")

    assert grabbed.status_code in (200, 201), grabbed.text
    assert len(qbittorrent.added) == 1
    turned = (await client.get(f"/api/v1/wishes/{wish['id']}")).json()
    assert (turned["book"]["title"], turned["language"]) == ("Dune", "en")
    assert turned["book"]["id"] == wish["fallback"]["book"]["id"]
    assert turned["preferred_book"] == {"id": wish["book"]["id"], "title": "Dune", "language": "de"}
    assert turned["fallback"] is None


async def test_search_now_without_a_fallback_language_shows_the_hit_as_rejected(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata, prowlarr: FakeIndexer
) -> None:
    wish = await _wish(app, client, metadata, DUNE_DE, DUNE_EN, sure=True)
    prowlarr.hits["Dune Frank Herbert"] = [ENGLISH]

    [release] = (await client.post(f"/api/v1/wishes/{wish['id']}/search")).json()

    assert release["accepted"] is False
    assert release["fallback_language"] is None
