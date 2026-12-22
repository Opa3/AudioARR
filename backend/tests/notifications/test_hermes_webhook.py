"""The signed webhook of the chat agent (integrations/notify/hermes.py)."""

import hashlib
import hmac
import json

import httpx
import pytest

from audioarr.integrations.base import IntegrationAuthError
from audioarr.integrations.notify.base import Category, Notification
from audioarr.integrations.notify.hermes import HermesWebhook, sign

URL = "http://hermes.test:8644/webhooks/audioarr"
SECRET = "route-secret-0123456789"


class Recorder:
    def __init__(self, answer: httpx.Response | None = None) -> None:
        self.requests: list[httpx.Request] = []
        self.answer = answer or httpx.Response(200, json={"status": "accepted"})

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.answer


def test_the_signature_covers_timestamp_and_body() -> None:
    # What the agent computes: HMAC-SHA256 of "<timestamp>.<body>", as hex.
    expected = hmac.new(b"secret", b'1795000000.{"a":1}', hashlib.sha256).hexdigest()

    assert sign("secret", "1795000000", b'{"a":1}') == expected
    assert sign("secret", "1795000001", b'{"a":1}') != expected
    assert sign("other", "1795000000", b'{"a":1}') != expected


async def test_a_report_is_posted_signed_and_with_its_id() -> None:
    recorder = Recorder()
    async with HermesWebhook(
        URL, SECRET, transport=httpx.MockTransport(recorder), clock=lambda: 1795000000.9
    ) as webhook:
        await webhook.post(
            {"kind": "available", "text": "„Die Jagd beginnt“ ist fertig."},
            delivery_id="audioarr-42-available",
        )

    [request] = recorder.requests
    assert request.method == "POST"
    assert str(request.url) == URL
    assert request.headers["Content-Type"] == "application/json"
    assert request.headers["X-Webhook-Timestamp"] == "1795000000"
    assert request.headers["X-Request-ID"] == "audioarr-42-available"
    # Signed is exactly what is sent, umlauts and all.
    assert "„Die Jagd beginnt“".encode() in request.content
    assert request.headers["X-Webhook-Signature-V2"] == sign(SECRET, "1795000000", request.content)
    assert json.loads(request.content) == {
        "kind": "available",
        "text": "„Die Jagd beginnt“ ist fertig.",
    }


async def test_the_test_message_is_a_plain_text() -> None:
    recorder = Recorder()
    async with HermesWebhook(URL, SECRET, transport=httpx.MockTransport(recorder)) as webhook:
        await webhook.send(
            Notification(title="Testnachricht", message="Hallo", category=Category.TEST)
        )

    [request] = recorder.requests
    body = json.loads(request.content)
    assert body["source"] == "audioarr"
    assert body["kind"] == "test"
    assert "Hallo" in body["text"]
    assert "X-Request-ID" not in request.headers


async def test_a_wrong_secret_is_an_error_without_the_secret() -> None:
    recorder = Recorder(httpx.Response(401, json={"error": "Invalid signature"}))
    async with HermesWebhook(URL, SECRET, transport=httpx.MockTransport(recorder)) as webhook:
        with pytest.raises(IntegrationAuthError) as caught:
            await webhook.post({"text": "x"})

    assert "Hermes" in str(caught.value)
    assert SECRET not in str(caught.value)
