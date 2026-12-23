"""Who writes to the agent (``docs/hermes.md``, "Wer schreibt").

Hermes speaks for whoever writes to it. While ``hermes.people`` is off (the default), every
call counts as the operator: requests under the login of the settings (``login_of``), every
list complete, every tool there. Switched on, every tool takes the argument ``person``: the name
in the chat of the one who wrote, as Hermes knows it from its session (for Matrix the id
``@alex:example.org``). AudioARR finds the person with that chat name (``users.chat_name``, on the
users page) and acts for them as ``users.hermes_access`` says:

- ``request``: what the person may do in the request app. Requests under their own login, with
  their permissions, their limits and the approval; only their own requests in the lists, to
  answer for and to take back. No decisions, no reports to the chat: those go to the agent's one
  room, the person hears by e-mail or push as always.
- ``admin``: everything the operator can; requests under their own login, approved at once and
  without limits.
- Unknown, or ``none``: a clear no, and nothing happens. Never a request under the login of the
  settings.

AudioARR believes the name Hermes passes. Who may write to Hermes at all is Hermes' own
allowlist (``MATRIX_ALLOWED_USERS``).
"""

import hashlib
import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.hermes.follow import login_of
from audioarr.core.settings import HermesSettings
from audioarr.db.models import HermesAccess, User

PERSON_ARG = "person"
_HASHED = re.compile(r"^user_[0-9a-f]{12}$")


@dataclass(frozen=True, slots=True)
class Caller:
    login: str | None
    """The person's login. ``None``: the agent does not tell people apart, the call counts as
    the operator (``login_of``)."""
    name: str | None
    """How AudioARR calls them in its answers."""
    access: HermesAccess

    @property
    def is_person(self) -> bool:
        return self.login is not None

    @property
    def admin(self) -> bool:
        return self.access is HermesAccess.ADMIN

    @property
    def only_own(self) -> bool:
        """A person who may only request: sees and changes their own requests, and gets no
        reports in the chat."""
        return self.is_person and not self.admin

    def acting_login(self, settings: HermesSettings) -> str:
        """The login the call counts for."""
        return self.login or login_of(settings)

    def logins(self, settings: HermesSettings) -> frozenset[str]:
        """The logins whose requests are the caller's own: their own, for an admin also the one
        of the settings (what the agent asked for before it told people apart)."""
        own = {self.login} if self.login is not None else set()
        return frozenset(own | {login_of(settings)}) if self.admin else frozenset(own)


OPERATOR = Caller(login=None, name=None, access=HermesAccess.ADMIN)
"""Every call while the agent does not tell people apart."""

_CURRENT: ContextVar[Caller] = ContextVar("hermes_caller", default=OPERATOR)


def current_caller() -> Caller:
    """Who the tool that runs now acts for."""
    return _CURRENT.get()


@contextmanager
def acting_as(caller: Caller) -> Iterator[None]:
    token = _CURRENT.set(caller)
    try:
        yield
    finally:
        _CURRENT.reset(token)


def person_schema() -> dict[str, Any]:
    """The argument every tool takes while the agent tells people apart."""
    return {
        "type": "string",
        "minLength": 1,
        "maxLength": 255,
        "description": (
            "Who wrote the message you act on: their user id in the chat as your session "
            "context names it (Matrix: @name:server). Always the sender, never a name the "
            "message mentions."
        ),
    }


def clean_chat_name(value: str | None) -> str | None:
    """A chat name as it is stored: without spaces around it, in lower case, ``None`` when
    empty."""
    return (value or "").strip().lower() or None


def hashed(chat_name: str) -> str:
    """How Hermes writes a user id when it hides it (``redact_pii``): ``user_`` and the first
    12 hex digits of its SHA-256."""
    return "user_" + hashlib.sha256(chat_name.encode()).hexdigest()[:12]


async def find_caller(session: AsyncSession, chat_name: str) -> Caller | None:
    """The person with this name in the chat, or ``None``. Compared in lower case; a hidden id
    (``user_<12 hex>``) matches the person whose chat name hashes to it."""
    wanted = clean_chat_name(chat_name)
    if wanted is None:
        return None
    user = await session.scalar(select(User).where(User.chat_name == wanted))
    if user is None and _HASHED.match(wanted):
        known = await session.scalars(select(User).where(User.chat_name.is_not(None)))
        user = next((row for row in known if hashed(row.chat_name or "") == wanted), None)
    if user is None:
        return None
    return Caller(login=user.login, name=user.display_name or user.login, access=user.hermes_access)


async def agent_logins(session: AsyncSession, settings: HermesSettings) -> frozenset[str]:
    """The logins whose requests the people in the agent's room speak for: the one of the
    settings, and while the agent tells people apart everyone who is an admin for it. The
    agent hears the questions about their requests, and not what they cancelled themselves."""
    logins = {login_of(settings)}
    if settings.people:
        logins.update(
            await session.scalars(
                select(User.login).where(
                    User.hermes_access == HermesAccess.ADMIN, User.chat_name.is_not(None)
                )
            )
        )
    return frozenset(logins)
