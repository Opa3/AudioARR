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
    """Web Push: to a person's devices (AP-192), and as admin channel to the devices of the
    admins."""
    HERMES = "hermes"
    """Webhook of a chat agent, for the requests made through it (``core/hermes``)."""


class Category(StrEnum):
    """What a message is about. The admins choose per channel which of them it reports; a
    channel that knows priorities shows the ``URGENT`` ones as urgent."""

    AVAILABLE = "available"
    """A book arrived in the library."""
    APPROVAL = "approval"
    """A request waits for approval."""
    ATTENTION = "attention"
    """Something needs a person: an import or a download stopped."""
    REPORT = "report"
    """Somebody reported a problem with a book."""
    SERVICE = "service"
    """A service went down or is back."""
    ERROR = "error"
    """Something failed: an import, a download, a task of AudioARR itself."""
    ACTIVITY = "activity"
    """Everyday steps: a request was made, a download started."""
    SUMMARY = "summary"
    """The weekly summary, once it is switched on (``core/notifications/summary.py``)."""
    TEST = "test"
    """A test message from the settings. Never chosen, always sent."""


SELECTABLE: tuple[Category, ...] = tuple(kind for kind in Category if kind is not Category.TEST)
"""What can be chosen per channel, in the order the settings show it."""

DEFAULT_CATEGORIES: tuple[Category, ...] = tuple(
    kind for kind in SELECTABLE if kind is not Category.ACTIVITY
)
"""Chosen until someone changes it: everything but the everyday steps. The weekly summary is
chosen too: it has a switch of its own, which is off."""

URGENT = frozenset(
    {
        Category.APPROVAL,
        Category.ATTENTION,
        Category.REPORT,
        Category.SERVICE,
        Category.ERROR,
    }
)


@dataclass(frozen=True, slots=True)
class Notification:
    title: str
    message: str
    category: Category
    link: str | None = None
    """Page in AudioARR that belongs to the message, as a full address. ``None`` while AudioARR
    does not know its own address."""
    path: str | None = None
    """The same page as a path (``/system``), for Web Push: the browser knows the address."""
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
