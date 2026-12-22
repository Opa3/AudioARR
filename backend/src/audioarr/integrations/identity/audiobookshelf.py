"""Check a user name and password against Audiobookshelf (AP-092).

Endpoints used:

- ``POST /login``   user name and password, answers with the account (``user.type`` is
  ``root``, ``admin``, ``user`` or ``guest``) or HTTP 401
- ``POST /logout``  ends the session Audiobookshelf opened for the check

Audiobookshelf 2.26 and newer open a session with a refresh token for every login. The header
``x-return-tokens`` asks for it in the answer instead of a cookie, so the check can end that
session right away. Older versions answer with the account only, the logout then does nothing.
Only accounts with an own password in Audiobookshelf can log in; accounts that log in there via
Keycloak have none.
"""

import logging
from dataclasses import dataclass
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from audioarr.integrations.base import IntegrationError, IntegrationResponseError
from audioarr.integrations.http import build_client, request

logger = logging.getLogger(__name__)

SYSTEM = "Audiobookshelf"


@dataclass(frozen=True, slots=True)
class AbsAccount:
    username: str
    """As stored in Audiobookshelf, not as typed."""
    type: str
    """``root``, ``admin``, ``user`` or ``guest``."""
    active: bool


class _WireUser(BaseModel):
    model_config = ConfigDict(extra="ignore")

    username: str
    type: str
    is_active: bool = Field(default=True, alias="isActive")
    refresh_token: str | None = Field(default=None, alias="refreshToken")


class _WireLogin(BaseModel):
    model_config = ConfigDict(extra="ignore")

    user: _WireUser


async def check_abs_account(
    base_url: str,
    username: str,
    password: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> AbsAccount:
    """The account behind this user name and password.

    Raises ``IntegrationAuthError`` for a wrong user name or password,
    ``IntegrationRateLimitError`` while Audiobookshelf refuses logins from AudioARR's address,
    and other ``IntegrationError`` subclasses if Audiobookshelf cannot be asked.
    """
    if not base_url:
        raise IntegrationError(f"{SYSTEM}: keine Adresse eingetragen")
    async with build_client(
        base_url, headers={"Accept": "application/json"}, transport=transport
    ) as client:
        response = await request(
            client,
            "POST",
            "/login",
            system=SYSTEM,
            json={"username": username, "password": password},
            headers={"x-return-tokens": "true"},
        )
        try:
            login = _WireLogin.model_validate(response.json())
        except (ValueError, ValidationError):
            raise IntegrationResponseError(
                f"{SYSTEM}: unerwartete Antwort auf die Anmeldung"
            ) from None
        await _logout(client, login.user.refresh_token)
    user = login.user
    return AbsAccount(username=user.username, type=user.type, active=user.is_active)


async def _logout(client: httpx.AsyncClient, refresh_token: str | None) -> None:
    """End the session the check opened. Failing here changes nothing for the login."""
    headers: dict[str, Any] = {}
    if refresh_token:
        headers["x-refresh-token"] = refresh_token
    try:
        await request(client, "POST", "/logout", system=SYSTEM, headers=headers)
    except IntegrationError as exc:
        logger.debug("Logout at Audiobookshelf after the check failed: %s", exc)
