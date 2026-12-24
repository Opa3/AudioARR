"""The tools for a chat agent at ``/mcp`` (api/mcp.py), spoken to with the official client."""

from collections.abc import AsyncIterator
from typing import Any

import httpx
import httpx2
import pytest
from fastapi import FastAPI
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import select

from audioarr.core.hermes import FOLLOW_EVENT
from audioarr.core.hermes.access import create_token
from audioarr.db.models import HistoryEvent, Job, Wish

from ..fakes import RAD_2, FakeMetadata

URL = "http://audioarr.test/mcp"
INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "1"},
    },
}
ACCEPT = {"Accept": "application/json, text/event-stream"}


@pytest.fixture(autouse=True)
def _catalog(app: FastAPI, metadata: FakeMetadata) -> None:
    app.state.metadata = metadata


@pytest.fixture
async def token(app: FastAPI) -> str:
    await app.state.settings_store.update("hermes", {"enabled": True})
    return await create_token(app.state.settings_store)


@pytest.fixture
async def agent(app: FastAPI, token: str) -> AsyncIterator[httpx2.AsyncClient]:
    """HTTP as the agent speaks it: with its token."""
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app),
        base_url="http://audioarr.test",
        headers={"Authorization": f"Bearer {token}"},
    ) as http:
        yield http


def _client(http: httpx2.AsyncClient, mode: Any) -> Client:
    return Client(
        streamable_http_client(URL, http_client=http, terminate_on_close=False), mode=mode
    )


async def test_the_address_does_not_exist_while_switched_off(
    app: FastAPI, anonymous_client: httpx.AsyncClient
) -> None:
    token = await create_token(app.state.settings_store)

    response = await anonymous_client.post(
        "/mcp", json=INITIALIZE, headers={**ACCEPT, "Authorization": f"Bearer {token}"}
    )

    assert response.status_code == 404


@pytest.mark.parametrize(
    "headers",
    [{}, {"Authorization": "Bearer wrong"}, {"Authorization": "Basic abc"}, {"X-Api-Key": "x"}],
)
async def test_without_the_token_nothing_is_served(
    token: str, anonymous_client: httpx.AsyncClient, headers: dict[str, str]
) -> None:
    response = await anonymous_client.post("/mcp", json=INITIALIZE, headers={**ACCEPT, **headers})

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


async def test_the_api_key_of_the_admins_is_no_token(token: str, client: httpx.AsyncClient) -> None:
    key = client.headers["X-Api-Key"]

    response = await client.post(
        "/mcp", json=INITIALIZE, headers={**ACCEPT, "Authorization": f"Bearer {key}"}
    )

    assert response.status_code == 401


async def test_a_new_token_replaces_the_old_one(
    app: FastAPI, token: str, anonymous_client: httpx.AsyncClient
) -> None:
    fresh = await create_token(app.state.settings_store)

    old = await anonymous_client.post(
        "/mcp", json=INITIALIZE, headers={**ACCEPT, "Authorization": f"Bearer {token}"}
    )
    new = await anonymous_client.post(
        "/mcp", json=INITIALIZE, headers={**ACCEPT, "Authorization": f"Bearer {fresh}"}
    )

    assert (old.status_code, new.status_code) == (401, 200)


@pytest.mark.parametrize("method", ["GET", "DELETE"])
async def test_only_post_is_served(agent: httpx2.AsyncClient, method: str) -> None:
    # No stream that stays open: a GET would otherwise wait for messages that never come.
    response = await agent.request(method, "/mcp", headers=ACCEPT)

    assert response.status_code == 405
    assert response.headers["Allow"] == "POST"


async def test_initialize_answers_as_json_and_names_the_server(agent: httpx2.AsyncClient) -> None:
    response = await agent.post("/mcp", json=INITIALIZE, headers=ACCEPT)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    result = response.json()["result"]
    assert result["serverInfo"]["name"] == "AudioARR"
    assert "search_audiobooks" in result["instructions"]
    assert "tools" in result["capabilities"]


@pytest.mark.parametrize("mode", ["auto", "legacy"])
async def test_an_agent_lists_the_tools_and_requests_a_book(
    app: FastAPI, agent: httpx2.AsyncClient, mode: str
) -> None:
    async with _client(agent, mode) as client:
        listed = await client.list_tools()
        tools = {tool.name: tool for tool in listed.tools}
        assert list(tools) == [
            "search_audiobooks",
            "request_audiobook",
            "list_requests",
            "get_request",
            "get_status",
            "queue",
            "whats_new",
            "whats_coming",
            "service_status",
            "answer_language_question",
            "answer_question",
            "cancel_request",
        ]
        assert tools["request_audiobook"].input_schema["properties"]["asin"]
        search = tools["search_audiobooks"].annotations
        assert search is not None and search.read_only_hint is True

        found = await client.call_tool("search_audiobooks", {"query": "Jagd beginnt"})
        assert found.is_error is not True
        assert found.structured_content is not None
        hit = found.structured_content["results"][0]
        assert (hit["asin"], hit["state"]) == (RAD_2.asin, "not_requested")

        asked = await client.call_tool("request_audiobook", {"asin": hit["asin"]})
        assert asked.is_error is not True
        assert asked.structured_content is not None
        assert asked.structured_content["result"] == "requested"
        request_id = asked.structured_content["request"]["request_id"]

        shown = await client.call_tool("get_request", {"request_id": request_id})
        assert shown.structured_content is not None
        assert shown.structured_content["title"] == "Die Jagd beginnt"

    async with app.state.session_factory() as session:
        wish = await session.get(Wish, request_id)
        assert wish is not None
        assert wish.requested_by == "hermes"
        followed = await session.scalar(
            select(HistoryEvent.wish_id).where(HistoryEvent.event_type == FOLLOW_EVENT)
        )
        assert followed == request_id
        searches = list(
            await session.scalars(select(Job).where(Job.kind == "search.wish").order_by(Job.id))
        )
        assert [job.payload["wish_id"] for job in searches] == [request_id]


async def test_what_a_tool_cannot_do_comes_back_as_an_error_to_pass_on(
    agent: httpx2.AsyncClient,
) -> None:
    async with _client(agent, "auto") as client:
        unknown = await client.call_tool("get_request", {"request_id": 4711})
        wrong = await client.call_tool("request_audiobook", {})

    assert unknown.is_error is True
    assert "There is no request 4711" in unknown.content[0].text  # type: ignore[union-attr]
    assert wrong.is_error is True
    assert "Invalid arguments" in wrong.content[0].text  # type: ignore[union-attr]


async def test_the_tools_for_decisions_are_there_only_while_the_agent_may_decide(
    app: FastAPI, agent: httpx2.AsyncClient
) -> None:
    async with _client(agent, "auto") as client:
        refused = await client.call_tool("list_decisions", {})
        await app.state.settings_store.update("hermes", {"admin_tools": True})
        listed = await client.list_tools()
        found = await client.call_tool("list_decisions", {})

    assert refused.is_error is True
    assert "ausgeschaltet" in refused.content[0].text  # type: ignore[union-attr]
    assert [tool.name for tool in listed.tools][12:] == [
        "list_decisions",
        "get_decision",
        "find_releases",
        "grab_release",
        "decide_import",
        "browse_downloads",
        "import_folder",
        "decide_request",
        "search_again",
        "put_off_decision",
        "pause_downloads",
        "resume_downloads",
    ]
    assert found.is_error is not True
    assert found.structured_content is not None
    assert found.structured_content == {"message": "Nothing waits for a decision."}


async def test_the_tools_ask_for_the_person_while_people_are_told_apart(
    app: FastAPI, agent: httpx2.AsyncClient
) -> None:
    await app.state.settings_store.update("hermes", {"people": True})
    async with _client(agent, "auto") as client:
        listed = await client.list_tools()
        nobody = await client.call_tool("list_requests", {})
        stranger = await client.call_tool("list_requests", {"person": "@sam:example.org"})

    assert all(tool.input_schema["required"][0] == "person" for tool in listed.tools)
    assert nobody.is_error is True
    assert "wer schreibt" in nobody.content[0].text  # type: ignore[union-attr]
    assert stranger.is_error is True
    assert "keiner Person zugeordnet" in stranger.content[0].text  # type: ignore[union-attr]


async def test_the_state_of_the_services_comes_from_the_health_checks(
    agent: httpx2.AsyncClient,
) -> None:
    async with _client(agent, "auto") as client:
        found = await client.call_tool("service_status", {})

    assert found.is_error is not True
    assert found.structured_content is not None
    assert found.structured_content["text"] == "In AudioARR ist noch kein Dienst verbunden."
