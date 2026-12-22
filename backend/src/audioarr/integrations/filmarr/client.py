"""Read from Filmarr with its API key (``docs/filmarr.md``).

- Every request carries Filmarr's API key in ``X-Api-Key``. Filmarr answers 401 without a
  valid key, also for a key that was replaced.
- ``GET /api/v1/system/status`` answers with ``{"version", "db_revision", "started_at", ...}``
  for admins and the API key only: the connection test.
- Filmarr follows no redirects of its own and sends none for the API. A 3xx here means the
  address is wrong (a proxy that sends to a login page), so it is an error, not followed.

Errors are ``IntegrationError`` subclasses: ``IntegrationUnavailableError`` (not reachable,
timeout, 5xx), ``IntegrationAuthError`` (401/403), ``IntegrationResponseError`` (anything
else). Callers that only want to show something extra let them pass and show nothing.
"""

from collections.abc import Mapping
from types import TracebackType
from typing import Any, Self

import httpx

from audioarr.integrations.base import (
    ConnectionTestResult,
    IntegrationError,
    IntegrationResponseError,
)
from audioarr.integrations.http import DEFAULT_TIMEOUT, build_client, request
from audioarr.logging import register_secret

SYSTEM = "Filmarr"
API_KEY_HEADER = "X-Api-Key"
STATUS_PATH = "/api/v1/system/status"
SETTINGS_PATH = "/api/v1/companion/settings"
TASTE_PATH = "/api/v1/companion/taste"


class FilmarrClient:
    """One Filmarr instance. Close it after use (``async with``)."""

    name = SYSTEM

    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        link_url: str | None = None,
        timeout: httpx.Timeout | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        register_secret(api_key)
        self.link_url = (link_url or base_url).rstrip("/")
        """Base of links into Filmarr that a person clicks: the public address if there is one."""
        self._client = build_client(
            base_url,
            headers={"Accept": "application/json", API_KEY_HEADER: api_key},
            timeout=timeout or DEFAULT_TIMEOUT,
            transport=transport,
        )

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()

    def link(self, path: str) -> str:
        """A link into Filmarr for the browser, ``path`` like ``/titles/12``."""
        return f"{self.link_url}/{path.lstrip('/')}"

    async def test(self) -> ConnectionTestResult:
        """Address and API key: Filmarr's status answers only to a valid key."""
        try:
            status = await self.get_json(STATUS_PATH)
        except IntegrationError as exc:
            return ConnectionTestResult(ok=False, message=str(exc))
        version = status.get("version") if isinstance(status, dict) else None
        if not isinstance(version, str):
            return ConnectionTestResult(
                ok=False, message=f"{SYSTEM}: die Adresse antwortet, aber nicht wie Filmarr"
            )
        return ConnectionTestResult(ok=True, message=f"Filmarr {version}", version=version)

    async def get_json(self, path: str, params: Mapping[str, Any] | None = None) -> Any:
        """``GET`` a path of Filmarr's API (``/api/v1/...``) and return the JSON answer."""
        response = await self._get(path, params)
        try:
            return response.json()
        except ValueError as exc:
            raise IntegrationResponseError(f"{SYSTEM}: die Antwort ist kein gültiges JSON") from exc

    async def shared_settings(self, group: str) -> Any:
        """What Filmarr hands out for ``group`` (``docs/einstellungen-teilen.md``). Filmarr
        answers 409 while its switch for sharing is off and 403 to anything but the API key."""
        return await self.get_json(f"{SETTINGS_PATH}/{group}")

    async def taste(self, login: str, *, limit: int = 40) -> Any:
        """The films and series the person with this login watched, as Filmarr hands them out
        (``docs/vorschlaege-gemeinsam.md``). A login Filmarr does not know is no error: the
        answer says ``person: "unknown"``."""
        return await self.get_json(TASTE_PATH, {"login": login, "limit": limit})

    async def get_bytes(
        self, path: str, params: Mapping[str, Any] | None = None
    ) -> tuple[bytes, str]:
        """``GET`` a path that answers with a file (a poster): the bytes and their type."""
        response = await self._get(path, params)
        return response.content, response.headers.get("content-type", "application/octet-stream")

    async def _get(self, path: str, params: Mapping[str, Any] | None) -> httpx.Response:
        if not path.startswith("/api/"):
            raise ValueError(f"not a path of Filmarr's API: {path!r}")
        response = await request(
            self._client, "GET", path, system=SYSTEM, params=dict(params or {})
        )
        if response.is_redirect:
            raise IntegrationResponseError(
                f"{SYSTEM}: die Adresse leitet weiter (HTTP {response.status_code}). Prüfe die "
                "Adresse und ob eine Anmeldeseite vor Filmarr liegt",
                status_code=response.status_code,
            )
        return response
