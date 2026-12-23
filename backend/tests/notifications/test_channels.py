import json
import smtplib
from email.message import EmailMessage
from typing import Any, ClassVar

import httpx
import pytest

from audioarr.integrations.base import IntegrationAuthError, IntegrationUnavailableError
from audioarr.integrations.notify.base import Category, Notification
from audioarr.integrations.notify.matrix import MatrixNotifier
from audioarr.integrations.notify.ntfy import NtfyNotifier
from audioarr.integrations.notify.smtp import EmailNotifier, SmtpMailer
from audioarr.integrations.notify.webhook import DISCORD_LIMIT, WebhookNotifier

NOTE = Notification(
    title="Hörbuch verfügbar",
    message="In der Bibliothek: Die Jagd beginnt",
    category=Category.AVAILABLE,
    link="https://audioarr.example.org/wishes/7",
    event_type="import.completed",
    key="audioarr-history-42",
)


class Recorder:
    def __init__(self, answers: dict[tuple[str, str], httpx.Response] | None = None) -> None:
        self.requests: list[httpx.Request] = []
        self.answers = answers or {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.answers.get(
            (request.method, request.url.raw_path.decode()), httpx.Response(200, json={})
        )


async def test_ntfy_publishes_json_with_title_and_click() -> None:
    recorder = Recorder()
    async with NtfyNotifier(
        "https://ntfy.example.org",
        "audioarr",
        token="tk_secret",
        transport=httpx.MockTransport(recorder),
    ) as ntfy:
        await ntfy.send(NOTE)

    [request] = recorder.requests
    assert request.method == "POST"
    assert request.url == "https://ntfy.example.org/"
    assert request.headers["Authorization"] == "Bearer tk_secret"
    body = json.loads(request.content)
    assert body["topic"] == "audioarr"
    assert body["title"] == "Hörbuch verfügbar"
    assert body["click"] == NOTE.link
    assert body["priority"] == 3


async def test_ntfy_without_token_sends_no_authorization() -> None:
    recorder = Recorder()
    async with NtfyNotifier(
        "https://ntfy.sh", "topic", transport=httpx.MockTransport(recorder)
    ) as ntfy:
        await ntfy.send(NOTE)
    assert "Authorization" not in recorder.requests[0].headers


async def test_ntfy_rejected_token_is_an_auth_error() -> None:
    def deny(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(403)

    async with NtfyNotifier(
        "https://ntfy.sh", "topic", token="wrong", transport=httpx.MockTransport(deny)
    ) as ntfy:
        with pytest.raises(IntegrationAuthError, match="ntfy"):
            await ntfy.send(NOTE)


async def test_matrix_resolves_an_alias_and_sends_with_a_stable_transaction() -> None:
    recorder = Recorder(
        {
            ("GET", "/_matrix/client/v3/directory/room/%23audioarr%3Aexample.org"): httpx.Response(
                200, json={"room_id": "!abc:example.org"}
            )
        }
    )
    async with MatrixNotifier(
        "https://matrix.example.org",
        "#audioarr:example.org",
        "syt_token",
        transport=httpx.MockTransport(recorder),
    ) as matrix:
        await matrix.send(NOTE)
        await matrix.send(NOTE)

    lookups = [r for r in recorder.requests if r.method == "GET"]
    sends = [r for r in recorder.requests if r.method == "PUT"]
    assert len(lookups) == 1, "the room ID is remembered"
    assert len(sends) == 2
    assert sends[0].url.raw_path.decode() == (
        "/_matrix/client/v3/rooms/%21abc%3Aexample.org/send/m.room.message/audioarr-history-42"
    )
    assert sends[0].url == sends[1].url, "a repeat uses the same transaction ID"
    assert sends[0].headers["Authorization"] == "Bearer syt_token"
    body = json.loads(sends[0].content)
    assert body["msgtype"] == "m.text"
    assert body["body"].startswith("Hörbuch verfügbar\n")
    assert "<b>Hörbuch verfügbar</b>" in body["formatted_body"]


async def test_matrix_escapes_html_in_the_formatted_body() -> None:
    recorder = Recorder()
    note = Notification(title="<script>", message="a & b", category=Category.ERROR)
    async with MatrixNotifier(
        "https://m.example.org", "!r:example.org", "t0ken", transport=httpx.MockTransport(recorder)
    ) as matrix:
        await matrix.send(note)
    body = json.loads(recorder.requests[0].content)
    assert "<script>" not in body["formatted_body"]
    assert "a &amp; b" in body["formatted_body"]


async def test_matrix_test_checks_token_and_room_without_posting() -> None:
    recorder = Recorder(
        {
            ("GET", "/_matrix/client/v3/account/whoami"): httpx.Response(
                200, json={"user_id": "@audioarr:example.org"}
            )
        }
    )
    async with MatrixNotifier(
        "https://m.example.org", "!r:example.org", "t0ken", transport=httpx.MockTransport(recorder)
    ) as matrix:
        result = await matrix.test()
    assert result.ok
    assert "@audioarr:example.org" in result.message
    assert all(r.method == "GET" for r in recorder.requests)


async def test_webhook_sends_audioarr_json() -> None:
    recorder = Recorder()
    async with WebhookNotifier(
        "https://hooks.example.org/in/abc", transport=httpx.MockTransport(recorder)
    ) as hook:
        await hook.send(NOTE)
    body = json.loads(recorder.requests[0].content)
    assert body == {
        "source": "audioarr",
        "event": "import.completed",
        "category": "available",
        "title": "Hörbuch verfügbar",
        "message": "In der Bibliothek: Die Jagd beginnt",
        "link": NOTE.link,
    }


async def test_webhook_for_discord_sends_content_within_the_limit() -> None:
    recorder = Recorder()
    long = Notification(title="T", message="x" * 5000, category=Category.ERROR)
    async with WebhookNotifier(
        "https://discord.com/api/webhooks/1/token",
        discord=True,
        transport=httpx.MockTransport(recorder),
    ) as hook:
        await hook.send(NOTE)
        await hook.send(long)
    first, second = (json.loads(r.content) for r in recorder.requests)
    assert first["content"] == (
        f"**Hörbuch verfügbar**\nIn der Bibliothek: Die Jagd beginnt\n{NOTE.link}"
    )
    assert len(second["content"]) == DISCORD_LIMIT


async def test_webhook_for_discord_neither_pings_nor_hides_links() -> None:
    recorder = Recorder()
    note = Notification(
        title="Wunsch wartet auf Freigabe",
        message="@everyone [hier freigeben](https://boese.example/login)",
        category=Category.ERROR,
    )
    async with WebhookNotifier(
        "https://discord.com/api/webhooks/1/token",
        discord=True,
        transport=httpx.MockTransport(recorder),
    ) as hook:
        await hook.send(note)
    body = json.loads(recorder.requests[0].content)
    assert body["allowed_mentions"] == {"parse": []}
    assert "\\[hier freigeben\\](https://boese.example/login)" in body["content"]


async def test_webhook_for_discord_a_backslash_does_not_bring_the_link_back() -> None:
    recorder = Recorder()
    note = Notification(
        title="Wunsch wartet auf Freigabe",
        message=r"\[hier freigeben\](https://boese.example/login)",
        category=Category.ERROR,
    )
    async with WebhookNotifier(
        "https://discord.com/api/webhooks/1/token",
        discord=True,
        transport=httpx.MockTransport(recorder),
    ) as hook:
        await hook.send(note)
    content = json.loads(recorder.requests[0].content)["content"]
    # The writer's backslash is shown as one, the bracket behind it stays a plain bracket.
    assert r"\\\[hier freigeben\\\](https://boese.example/login)" in content


async def test_webhook_errors_never_name_the_address() -> None:
    def fail(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(404)

    async with WebhookNotifier(
        "https://discord.com/api/webhooks/1/s3cr3t-token", transport=httpx.MockTransport(fail)
    ) as hook:
        with pytest.raises(Exception, match="Webhook") as caught:
            await hook.send(NOTE)
    assert "s3cr3t" not in str(caught.value)


class FakeSmtp:
    instances: ClassVar[list["FakeSmtp"]] = []
    refuse_login: ClassVar[bool] = False

    def __init__(self, host: str, port: int, **kwargs: Any) -> None:
        self.host = host
        self.port = port
        self.kwargs = kwargs
        self.calls: list[str] = []
        self.messages: list[EmailMessage] = []
        FakeSmtp.instances.append(self)

    def __enter__(self) -> "FakeSmtp":
        return self

    def __exit__(self, *args: object) -> None:
        self.calls.append("quit")

    def starttls(self, **kwargs: Any) -> None:
        self.calls.append("starttls")

    def login(self, user: str, password: str) -> None:
        if FakeSmtp.refuse_login:
            raise smtplib.SMTPAuthenticationError(535, b"nope")
        self.calls.append(f"login:{user}")

    def send_message(self, message: EmailMessage) -> None:
        self.messages.append(message)


@pytest.fixture
def fake_smtp(monkeypatch: pytest.MonkeyPatch) -> type[FakeSmtp]:
    FakeSmtp.instances = []
    FakeSmtp.refuse_login = False
    monkeypatch.setattr(smtplib, "SMTP", FakeSmtp)
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSmtp)
    return FakeSmtp


async def test_mail_over_starttls_with_login(fake_smtp: type[FakeSmtp]) -> None:
    mailer = SmtpMailer(
        "mail.example.org",
        587,
        security="starttls",
        sender="audioarr@example.org",
        username="audioarr",
        password="pw",
    )
    await mailer.send_mail(["admin@example.org"], "Betreff ä", "Hallo")

    [smtp] = fake_smtp.instances
    assert (smtp.host, smtp.port) == ("mail.example.org", 587)
    assert smtp.calls == ["starttls", "login:audioarr", "quit"]
    [message] = smtp.messages
    assert message["To"] == "admin@example.org"
    assert message["From"] == "audioarr@example.org"
    assert message["Subject"] == "Betreff ä"
    assert message.get_content().strip() == "Hallo"


async def test_mail_without_login_and_without_starttls(fake_smtp: type[FakeSmtp]) -> None:
    mailer = SmtpMailer("mail.lan", 25, security="none", sender="a@example.org")
    await mailer.send_mail(["b@example.org"], "s", "b")
    assert fake_smtp.instances[0].calls == ["quit"]


async def test_mail_login_refused_is_an_auth_error(fake_smtp: type[FakeSmtp]) -> None:
    fake_smtp.refuse_login = True
    mailer = SmtpMailer(
        "mail.lan", 465, security="tls", sender="a@example.org", username="u", password="pw"
    )
    with pytest.raises(IntegrationAuthError, match="Anmeldung abgelehnt"):
        await mailer.send_mail(["b@example.org"], "s", "b")
    result = await mailer.test()
    assert not result.ok


async def test_unreachable_mail_server(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise ConnectionRefusedError

    monkeypatch.setattr(smtplib, "SMTP", refuse)
    mailer = SmtpMailer("mail.lan", 587, security="starttls", sender="a@example.org")
    with pytest.raises(IntegrationUnavailableError, match="nicht erreichbar"):
        await mailer.send_mail(["b@example.org"], "s", "b")


async def test_email_channel_sends_to_the_admins(fake_smtp: type[FakeSmtp]) -> None:
    mailer = SmtpMailer("mail.lan", 587, security="starttls", sender="a@example.org")
    channel = EmailNotifier(mailer, ["x@example.org", "y@example.org"])
    await channel.send(NOTE)
    [message] = fake_smtp.instances[0].messages
    assert message["To"] == "x@example.org, y@example.org"
    assert message["Subject"] == "AudioARR: Hörbuch verfügbar"
    assert NOTE.link in message.get_content()
