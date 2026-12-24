"""Own notifications in the API (AP-192): choice, devices, "notify me"."""

from datetime import datetime, timedelta

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from audioarr.core.settings import AppSettings
from audioarr.db.base import utcnow
from audioarr.db.models import PushSubscription, User, Wish
from audioarr.integrations.notify.webpush import PushMessage, SubscriptionGoneError, b64url_decode

from .conftest import Login

pytestmark = pytest.mark.usefixtures("metadata")

P256DH = "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"
AUTH = "BTBZMqHH6r4Tts7J_aSIgg"
ENDPOINT = "https://updates.push.services.mozilla.com/wpush/v2/anna"


def _subscription(endpoint: str = ENDPOINT, **extra: object) -> dict[str, object]:
    return {"endpoint": endpoint, "keys": {"p256dh": P256DH, "auth": AUTH}, **extra}


class FakePush:
    def __init__(self) -> None:
        self.sent: list[tuple[str, PushMessage]] = []
        self.gone: set[str] = set()

    async def send(
        self,
        endpoint: str,
        p256dh: str,
        auth: str,
        message: PushMessage,
        *,
        now: datetime,
        ttl: object = None,
        urgency: str = "normal",
        topic: str | None = None,
    ) -> None:
        if endpoint in self.gone:
            raise SubscriptionGoneError("Web Push: gone", status_code=410)
        self.sent.append((endpoint, message))

    async def aclose(self) -> None:
        return None


@pytest.fixture
def push(app: FastAPI) -> FakePush:
    fake = FakePush()
    adapters = app.state.adapters

    def web_push(settings: AppSettings) -> FakePush:
        return fake

    adapters.web_push = web_push
    return fake


async def test_defaults_and_the_key_for_the_browser(login: Login) -> None:
    async with login("anna") as browser:
        response = await browser.get("/api/v1/me/notifications")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["stored"] is False
    assert body["events"] == [
        "approved",
        "available",
        "problem_reply",
        "question",
        "rejected",
        "watchlist",
    ]
    assert body["way"] == "both"
    assert body["can_approve"] is False
    assert body["email"] == "anna@example.test"
    assert body["email_enabled"] is False
    assert len(b64url_decode(body["push_public_key"])) == 65
    assert body["devices"] == []


async def test_saving_the_own_choice(login: Login) -> None:
    async with login("anna") as browser:
        response = await browser.put(
            "/api/v1/me/notifications",
            json={"events": ["downloading", "available"], "way": "push", "language": "en"},
        )
        assert response.status_code == 200, response.text
        again = (await browser.get("/api/v1/me/notifications")).json()
        refused = await browser.put(
            "/api/v1/me/notifications", json={"events": ["everything"], "way": "push"}
        )
    assert again["stored"] is True
    assert again["events"] == ["available", "downloading"]
    assert again["way"] == "push"
    assert again["language"] == "en"
    assert refused.status_code == 422


async def test_the_weekly_summary_is_part_of_the_own_choice(login: Login) -> None:
    async with login("anna") as browser:
        before = (await browser.get("/api/v1/me/notifications")).json()
        assert before["summary"] == {"enabled": False, "day": "monday", "time": "08:00"}
        assert before["summary_next_at"] is None
        assert before["timezone"]

        saved = await browser.put(
            "/api/v1/me/notifications",
            json={
                "events": ["available"],
                "way": "push",
                "summary": {"enabled": True, "day": "friday", "time": "7:30"},
            },
        )
        assert saved.status_code == 200, saved.text
        body = saved.json()
        assert body["summary"] == {"enabled": True, "day": "friday", "time": "07:30"}
        due = datetime.fromisoformat(body["summary_next_at"])
        assert timedelta(0) < due - utcnow() <= timedelta(days=7)

        # An older page that knows nothing about it leaves it alone.
        kept = await browser.put("/api/v1/me/notifications", json={"events": [], "way": "push"})
        assert kept.json()["summary"] == body["summary"]
        assert kept.json()["summary_next_at"] == body["summary_next_at"]

        for summary in ({"enabled": True, "day": "someday"}, {"enabled": True, "time": "25:00"}):
            refused = await browser.put(
                "/api/v1/me/notifications",
                json={"events": [], "way": "push", "summary": summary},
            )
            assert refused.status_code == 422

        off = await browser.put(
            "/api/v1/me/notifications",
            json={"events": [], "way": "push", "summary": {"enabled": False}},
        )
        assert off.json()["summary_next_at"] is None


async def test_the_own_summary_can_be_sent_right_away(login: Login, push: FakePush) -> None:
    async with login("anna") as browser:
        # No device for push, and mails to people are switched off.
        nothing = await browser.post("/api/v1/me/notifications/summary")
        assert nothing.json() == {"sent": 0, "failed": [], "skipped": "no_way"}

        await browser.post("/api/v1/me/push-subscriptions", json=_subscription())
        sent = await browser.post("/api/v1/me/notifications/summary")

    assert sent.json() == {"sent": 1, "failed": [], "skipped": None}
    [(endpoint, message)] = push.sent
    assert endpoint == ENDPOINT
    assert message.title == "Deine Wochenübersicht"


async def test_devices_sign_up_and_off(app: FastAPI, login: Login, push: FakePush) -> None:
    async with login("anna") as browser:
        added = await browser.post(
            "/api/v1/me/push-subscriptions",
            json=_subscription(device="Firefox auf Android", language="en"),
        )
        assert added.status_code == 201, added.text
        device = added.json()
        assert device["device"] == "Firefox auf Android"
        assert device["service"] == "updates.push.services.mozilla.com"
        assert "endpoint" not in device
        # The same browser again: one row, not two.
        await browser.post("/api/v1/me/push-subscriptions", json=_subscription())
        own = (await browser.get("/api/v1/me/notifications")).json()
        assert [entry["id"] for entry in own["devices"]] == [device["id"]]
        # Signing up keeps the defaults as an own choice, in the browser's language.
        assert own["stored"] is True and own["language"] == "en"

        tested = await browser.post("/api/v1/me/push-subscriptions/test")
        assert tested.json() == {"sent": 1, "failed": []}
        assert push.sent[0][1].body == "Push messages arrive on this device."

        removed = await browser.post(
            "/api/v1/me/push-subscriptions/remove", json={"endpoint": ENDPOINT}
        )
        assert removed.status_code == 204
        assert (await browser.get("/api/v1/me/notifications")).json()["devices"] == []


async def test_only_push_services_and_own_devices(app: FastAPI, login: Login) -> None:
    async with login("anna") as browser:
        refused = await browser.post(
            "/api/v1/me/push-subscriptions",
            json=_subscription("https://audiobookshelf.lan/api/items"),
        )
        assert refused.status_code == 422
        added = await browser.post("/api/v1/me/push-subscriptions", json=_subscription())
        anna_device = added.json()["id"]
    async with login("bernd") as browser:
        other = await browser.delete(f"/api/v1/me/push-subscriptions/{anna_device}")
        assert other.status_code == 404
    async with app.state.session_factory() as session:
        assert await session.get(PushSubscription, anna_device) is not None


async def test_a_gone_device_disappears_on_test(login: Login, push: FakePush) -> None:
    push.gone.add(ENDPOINT)
    async with login("anna") as browser:
        await browser.post("/api/v1/me/push-subscriptions", json=_subscription())
        tested = (await browser.post("/api/v1/me/push-subscriptions/test")).json()
        own = (await browser.get("/api/v1/me/notifications")).json()
    assert tested["sent"] == 0 and len(tested["failed"]) == 1
    assert own["devices"] == []


async def test_the_api_key_has_no_notifications(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/v1/me/notifications")
    assert response.status_code == 400


async def test_notify_me_on_a_request(app: FastAPI, login: Login) -> None:
    async with login("anna") as browser:
        created = await browser.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})
        assert created.status_code == 201, created.text
        wish = created.json()
        assert wish["notify_me"] is True
        switched = await browser.put(f"/api/v1/wishes/{wish['id']}/notify", json={"notify": False})
        assert switched.status_code == 200, switched.text
        assert switched.json()["notify_me"] is False
        listed = (await browser.get("/api/v1/wishes")).json()
        assert [entry["notify_me"] for entry in listed] == [False]
    async with login("bernd") as browser:
        foreign = await browser.put(f"/api/v1/wishes/{wish['id']}/notify", json={"notify": True})
        assert foreign.status_code == 404
    async with app.state.session_factory() as session:
        anna = await session.scalar(select(User).where(User.login == "anna"))
        assert anna is not None
        assert await session.get(Wish, wish["id"]) is not None
