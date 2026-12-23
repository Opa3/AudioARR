"""Settings and log of notifications over the API. Channels are simulated."""

import json
import smtplib
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from audioarr import connections
from audioarr.connections import Adapters
from audioarr.core.settings import (
    AppSettings,
    MatrixSettings,
    NtfySettings,
    SettingsStore,
    WebhookSettings,
)
from audioarr.db.models import NotificationDelivery, PushSubscription, User
from audioarr.integrations.notify.matrix import MatrixNotifier
from audioarr.integrations.notify.ntfy import NtfyNotifier
from audioarr.integrations.notify.webhook import WebhookNotifier

from .test_channels import FakeSmtp
from .test_personal import AUTH, P256DH, FakePush


class Recorder:
    def __init__(self, status: int = 200) -> None:
        self.requests: list[httpx.Request] = []
        self.status = status

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(self.status, json={})


def _simulate(app: FastAPI, recorder: Recorder) -> None:
    transport = httpx.MockTransport(recorder)

    class Simulated(Adapters):
        def ntfy(self, settings: NtfySettings) -> NtfyNotifier:
            return connections.build_ntfy(settings, transport=transport)

        def matrix(self, settings: MatrixSettings) -> MatrixNotifier:
            return connections.build_matrix(settings, transport=transport)

        def webhook(self, settings: WebhookSettings) -> WebhookNotifier:
            return connections.build_webhook(settings, transport=transport)

    app.state.adapters = Simulated()


async def test_notification_sections_are_editable(client: httpx.AsyncClient) -> None:
    response = await client.patch(
        "/api/v1/settings/email",
        json={
            "enabled": True,
            "host": "mail.example.org",
            "sender": "audioarr@example.org",
            "to": "a@example.org; b@example.org,a@example.org",
            "password": "smtp-pass",
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["to"] == "a@example.org, b@example.org"
    assert body["password_set"] is True
    assert "password" not in body
    everything = (await client.get("/api/v1/settings")).json()
    for section in ("notifications", "ntfy", "matrix", "webhook", "email"):
        assert section in everything
    assert "url" not in everything["webhook"], "a webhook address holds its token"
    assert everything["webhook"]["url_set"] is False


@pytest.mark.parametrize(
    ("field", "value"),
    [("sender", "not-an-address"), ("to", "a@example.org, nope"), ("port", 0)],
)
async def test_bad_mail_settings_are_refused(
    client: httpx.AsyncClient, field: str, value: Any
) -> None:
    response = await client.patch("/api/v1/settings/email", json={field: value})

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", field]


async def test_ntfy_test_sends_the_form_values(client: httpx.AsyncClient, app: FastAPI) -> None:
    recorder = Recorder()
    _simulate(app, recorder)

    response = await client.post(
        "/api/v1/settings/ntfy/test",
        json={"url": "https://ntfy.example.org", "topic": "audioarr", "token": "tk_abc"},
    )

    assert response.json() == {
        "ok": True,
        "message": "ntfy: Testnachricht gesendet",
        "version": None,
        "missing": [],
    }
    [request] = recorder.requests
    assert json.loads(request.content)["title"] == "Testnachricht"
    assert request.headers["Authorization"] == "Bearer tk_abc"
    store: SettingsStore = app.state.settings_store
    assert store.current.ntfy.topic == "", "a test saves nothing"


async def test_a_test_names_missing_fields(client: httpx.AsyncClient, app: FastAPI) -> None:
    _simulate(app, Recorder())

    matrix = (await client.post("/api/v1/settings/matrix/test", json={})).json()
    webhook = (await client.post("/api/v1/settings/webhook/test", json={})).json()
    email = (await client.post("/api/v1/settings/email/test", json={"host": "m.lan"})).json()

    assert matrix["ok"] is False
    assert matrix["missing"] == ["homeserver_url", "room", "access_token"]
    assert webhook["missing"] == ["url"]
    assert email["missing"] == ["sender"]


async def test_a_failing_channel_reports_why(client: httpx.AsyncClient, app: FastAPI) -> None:
    _simulate(app, Recorder(status=401))

    response = await client.post(
        "/api/v1/settings/webhook/test", json={"url": "https://discord.com/api/webhooks/1/tok"}
    )

    assert response.json()["ok"] is False
    assert response.json()["message"] == "Webhook: Zugriff verweigert (HTTP 401)"


async def test_email_test_mails_the_admins(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    FakeSmtp.instances = []
    FakeSmtp.refuse_login = False
    monkeypatch.setattr(smtplib, "SMTP", FakeSmtp)

    without_to = (
        await client.post(
            "/api/v1/settings/email/test", json={"host": "m.lan", "sender": "a@example.org"}
        )
    ).json()
    response = await client.post(
        "/api/v1/settings/email/test",
        json={"host": "m.lan", "sender": "a@example.org", "to": "admin@example.org"},
    )

    assert without_to["missing"] == ["to"]
    assert response.json()["ok"] is True
    [smtp] = FakeSmtp.instances
    assert smtp.messages[0]["To"] == "admin@example.org"


async def test_deliveries_newest_first(client: httpx.AsyncClient, app: FastAPI) -> None:
    async with app.state.session_factory() as session:
        session.add_all(
            [
                NotificationDelivery(
                    history_id=1,
                    event_type="import.completed",
                    channel="ntfy",
                    recipient="admins",
                    title="Hörbuch verfügbar",
                    status="sent",
                    attempts=1,
                ),
                NotificationDelivery(
                    history_id=2,
                    event_type="import.failed",
                    channel="email",
                    recipient="oma",
                    title="Import fehlgeschlagen",
                    status="failed",
                    error="E-mail: m.lan not reachable",
                    attempts=2,
                ),
                NotificationDelivery(
                    history_id=3,
                    event_type="service.down",
                    channel="push",
                    recipient="admins:alex:1",
                    title="Dienst ausgefallen",
                    status="gone",
                    attempts=1,
                ),
            ]
        )
        await session.commit()

    everything = (await client.get("/api/v1/notifications/deliveries")).json()
    failed = (await client.get("/api/v1/notifications/deliveries?status=failed")).json()

    assert [(row["history_id"], row["status"]) for row in everything] == [
        (3, "gone"),
        (2, "failed"),
        (1, "sent"),
    ]
    assert [row["error"] for row in failed] == ["E-mail: m.lan not reachable"]


async def test_the_weekly_summary_of_the_admins_is_set_up_and_sent_by_hand(
    client: httpx.AsyncClient, app: FastAPI
) -> None:
    saved = await client.patch(
        "/api/v1/settings/notifications",
        json={
            "weekly_summary": True,
            "weekly_summary_day": "sunday",
            "weekly_summary_time": "9:05",
        },
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["weekly_summary_day"] == "sunday"
    assert saved.json()["weekly_summary_time"] == "09:05"
    refused = await client.patch(
        "/api/v1/settings/notifications", json={"weekly_summary_time": "24:00"}
    )
    assert refused.status_code == 422

    without = await client.post("/api/v1/notifications/summary")
    assert without.json() == {"sent": 0, "failed": [], "skipped": "no_channel"}

    recorder = Recorder()
    _simulate(app, recorder)
    await client.patch("/api/v1/settings/ntfy", json={"enabled": True, "topic": "audioarr"})
    sent = await client.post("/api/v1/notifications/summary")

    assert sent.json() == {"sent": 1, "failed": [], "skipped": None}
    [request] = recorder.requests
    message = json.loads(request.content)
    assert message["title"] == "Wochenübersicht"
    # Asked for by hand it is sent although nothing happened.
    assert message["message"].startswith("In den letzten sieben Tagen kam nichts Neues")
    [row] = (await client.get("/api/v1/notifications/deliveries")).json()
    assert (row["event_type"], row["channel"], row["recipient"], row["status"]) == (
        "summary.weekly",
        "ntfy",
        "admins",
        "sent",
    )


async def test_each_channel_has_its_own_choice_of_messages(client: httpx.AsyncClient) -> None:
    everything = (await client.get("/api/v1/settings")).json()
    usual = ["available", "approval", "attention", "report", "service", "error", "summary"]
    for section in ("admin_push", "email", "matrix", "ntfy", "webhook"):
        assert everything[section]["enabled"] is False
        assert everything[section]["groups"] == usual
    assert "on_error" not in everything["notifications"]

    saved = await client.patch(
        "/api/v1/settings/admin_push",
        json={"enabled": True, "groups": ["error", "service", "error"]},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["groups"] == ["service", "error"]
    for wrong in (["test"], ["everything"]):
        refused = await client.patch("/api/v1/settings/ntfy", json={"groups": wrong})
        assert refused.status_code == 422, wrong


async def test_the_devices_of_the_admins(client: httpx.AsyncClient, app: FastAPI) -> None:
    push = FakePush(gone={"https://updates.push.services.mozilla.com/wpush/v2/old"})

    class Simulated(Adapters):
        def web_push(self, settings: AppSettings) -> Any:
            return push

    app.state.adapters = Simulated()
    async with app.state.session_factory() as session:
        for login, role, name, endpoint in (
            ("alex", "admin", "Chrome auf Android", "https://fcm.googleapis.com/fcm/send/new"),
            ("alex", "admin", None, "https://updates.push.services.mozilla.com/wpush/v2/old"),
            ("sam", "user", "Firefox", "https://fcm.googleapis.com/fcm/send/sam"),
        ):
            user = await session.scalar(select(User).where(User.login == login))
            if user is None:
                user = User(login=login, role=role)
                session.add(user)
                await session.flush()
            session.add(
                PushSubscription(
                    user_id=user.id, endpoint=endpoint, p256dh=P256DH, auth=AUTH, device=name
                )
            )
        await session.commit()

    devices = (await client.get("/api/v1/notifications/push-devices")).json()
    assert [(row["login"], row["device"], row["service"]) for row in devices] == [
        ("alex", "Chrome auf Android", "fcm.googleapis.com"),
        ("alex", None, "updates.push.services.mozilla.com"),
    ]
    assert "endpoint" not in devices[0], "the address is as good as a password"

    tested = (await client.post("/api/v1/notifications/push-devices/test")).json()
    assert tested == {"sent": 1, "failed": ["Gerät 2: Web Push: gone (HTTP 410)"]}
    [sent] = push.sent
    assert sent.message.url == "/settings/notifications"
    devices = (await client.get("/api/v1/notifications/push-devices")).json()
    assert [row["id"] for row in devices] == [1]
    assert devices[0]["last_success_at"] is not None
