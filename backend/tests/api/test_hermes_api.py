"""Settings of the connection to a chat agent: switches, token, connection test."""

import json

import httpx
from fastapi import FastAPI

from audioarr import connections
from audioarr.connections import Adapters
from audioarr.core.hermes.access import check_token
from audioarr.core.settings import HermesSettings
from audioarr.integrations.notify.hermes import HermesWebhook, sign

SECRET = "route-secret-0123456789"
URL = "http://hermes.test:8644/webhooks/audioarr"


class Agent:
    """Stands for the webhook platform of the agent."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.answer = httpx.Response(200, json={"status": "accepted"})

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.answer


def _simulate(app: FastAPI) -> Agent:
    agent = Agent()

    class Simulated(Adapters):
        def hermes_webhook(self, settings: HermesSettings) -> HermesWebhook:
            return connections.build_hermes_webhook(settings, transport=httpx.MockTransport(agent))

    app.state.adapters = Simulated()
    return agent


async def test_the_section_starts_switched_off(client: httpx.AsyncClient) -> None:
    everything = (await client.get("/api/v1/settings")).json()

    assert everything["hermes"] == {
        "enabled": False,
        "user": "",
        "language": "de",
        "webhook_enabled": False,
        "webhook_url": "",
        "webhook_secret_set": False,
        "admin_tools": False,
        "deletions": False,
        "people": False,
        "all_requests": False,
    }
    assert "hermes_access" not in everything


async def test_the_secret_of_the_webhook_is_stored_but_never_shown(
    signed_in: httpx.AsyncClient, app: FastAPI
) -> None:
    response = await signed_in.patch(
        "/api/v1/settings/hermes",
        json={
            "enabled": True,
            "user": "alex",
            "language": "en",
            "webhook_enabled": True,
            "webhook_url": f"{URL}/",
            "webhook_secret": SECRET,
        },
    )

    assert response.status_code == 200
    assert SECRET not in response.text
    body = response.json()
    assert body["webhook_secret_set"] is True
    assert body["webhook_url"] == URL
    stored = app.state.settings_store.current.hermes
    assert stored.webhook_secret.get_secret_value() == SECRET
    assert (stored.user, stored.language.value) == ("alex", "en")


async def test_the_token_section_is_not_part_of_the_settings_api(
    client: httpx.AsyncClient,
) -> None:
    assert (await client.get("/api/v1/settings/hermes_access")).status_code == 404
    patched = await client.patch("/api/v1/settings/hermes_access", json={"token_hash": "x"})
    assert patched.status_code == 404


async def test_status_lists_the_tools_and_whether_a_token_exists(
    client: httpx.AsyncClient,
) -> None:
    status = (await client.get("/api/v1/hermes")).json()

    assert status["mcp_path"] == "/mcp"
    assert status["token_set"] is False
    assert status["login"] == "hermes"
    assert [tool["name"] for tool in status["tools"]] == [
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
        "request_ebook",
        "cancel_ebook",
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
        "delete_audiobook",
    ]
    assert status["tools"][0]["read_only"] is True
    assert status["tools"][1]["read_only"] is False
    # Listed on the settings page all the same, marked: the agent gets them only when switched on.
    switches = [tool["switch"] for tool in status["tools"]]
    assert switches == [None] * 12 + ["ebooks"] * 2 + ["decisions"] * 12 + ["deletions"]
    assert [tool["name"] for tool in status["tools"] if tool["destructive"]] == ["delete_audiobook"]


async def test_a_token_is_shown_once_and_can_be_deleted(
    signed_in: httpx.AsyncClient, app: FastAPI
) -> None:
    created = await signed_in.post("/api/v1/hermes/token")

    assert created.status_code == 201
    token = created.json()["token"]
    assert len(token) >= 40
    store = app.state.settings_store
    assert check_token(store, token)
    assert not check_token(store, "")
    assert store.current.hermes_access.token_hash.get_secret_value() != token
    status = (await signed_in.get("/api/v1/hermes")).json()
    assert status["token_set"] is True
    assert token not in json.dumps(status)

    assert (await signed_in.delete("/api/v1/hermes/token")).status_code == 204
    assert not check_token(store, token)
    assert (await signed_in.get("/api/v1/hermes")).json()["token_set"] is False


async def test_the_token_api_needs_a_login(anonymous_client: httpx.AsyncClient) -> None:
    assert (await anonymous_client.get("/api/v1/hermes")).status_code == 401
    assert (await anonymous_client.post("/api/v1/hermes/token")).status_code in (401, 403)


async def test_the_connection_test_names_what_is_missing(client: httpx.AsyncClient) -> None:
    result = (await client.post("/api/v1/settings/hermes/test", json={})).json()

    assert result["ok"] is False
    assert result["missing"] == ["webhook_url", "webhook_secret"]


async def test_the_connection_test_posts_a_signed_message_with_the_form_values(
    client: httpx.AsyncClient, app: FastAPI
) -> None:
    agent = _simulate(app)

    result = (
        await client.post(
            "/api/v1/settings/hermes/test",
            json={"webhook_url": URL, "webhook_secret": SECRET, "language": "en"},
        )
    ).json()

    assert result == {
        "ok": True,
        "message": "Hermes: Testnachricht gesendet",
        "version": None,
        "missing": [],
    }
    [request] = agent.requests
    assert str(request.url) == URL
    timestamp = request.headers["X-Webhook-Timestamp"]
    assert request.headers["X-Webhook-Signature-V2"] == sign(SECRET, timestamp, request.content)
    assert request.headers["X-Request-ID"].startswith("audioarr-test-")
    body = json.loads(request.content)
    assert (body["kind"], body["event_type"], body["language"]) == ("test", "test", "en")
    assert body["text"].startswith("AudioARR is connected")
    assert app.state.settings_store.current.hermes.webhook_url == "", "a test saves nothing"


async def test_a_refused_test_reports_without_the_secret(
    signed_in: httpx.AsyncClient, app: FastAPI
) -> None:
    agent = _simulate(app)
    agent.answer = httpx.Response(401, json={"error": "Invalid signature"})
    await signed_in.patch(
        "/api/v1/settings/hermes", json={"webhook_url": URL, "webhook_secret": SECRET}
    )

    response = await signed_in.post("/api/v1/settings/hermes/test", json={})

    result = response.json()
    assert result["ok"] is False
    assert "Hermes" in result["message"]
    assert SECRET not in response.text
