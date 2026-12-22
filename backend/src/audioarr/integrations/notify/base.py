"""Interface for notification channels.

A channel gets a finished ``Notification`` and delivers it. What is reported, and to whom, is
decided in ``core/notifications``. Messages are plain text; channels that know formatting add
it themselves. They never contain credentials or download links.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol, runtime_checkable


class Channel(StrEnum):
    EMAIL = "email"
    MATRIX = "matrix"
    NTFY = "ntfy"
    WEBHOOK = "webhook"
    PUSH = "push"
    """Web Push to a person's devices (AP-192), never an admin channel."""
    HERMES = "hermes"
    """Webhook of a chat agent, for the requests made through it (``core/hermes``)."""


class Category(StrEnum):
    """Kind of a message, for filters and for how urgently a channel shows it."""

    AVAILABLE = "available"
    ATTENTION = "attention"
    ERROR = "error"
    ACTIVITY = "activity"
    TEST = "test"


@dataclass(frozen=True, slots=True)
class Notification:
    title: str
    message: str
    category: Category
    link: str | None = None
    """Page in AudioARR that belongs to the message."""
    event_type: str | None = None
    """History event the message reports, ``None`` for a test message."""
    key: str | None = None
    """Stays the same when the same message is sent again, so a channel that can (Matrix)
    drops the repeat."""

    def plain_text(self) -> str:
        """Title, message and link as plain text, for channels without own fields."""
        parts = [self.title, self.message]
        if self.link:
            parts.append(self.link)
        return "\n".join(part for part in parts if part)


@runtime_checkable
class Notifier(Protocol):
    """One configured channel. The caller closes it."""

    name: str

    async def send(self, notification: Notification) -> None:
        """Deliver the message. Raises ``IntegrationError`` when it does not arrive."""
        ...

    async def aclose(self) -> None: ...


@runtime_checkable
class Mailer(Protocol):
    """A mail server. Used for the admin channel and for mails to people who wished."""

    async def send_mail(self, to: list[str], subject: str, body: str) -> None:
        """Raises ``IntegrationError`` when the server does not accept the mail."""
        ...
