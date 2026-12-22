"""Read the releases of a repository on GitHub (``docs/updates.md``).

- ``GET /repos/{owner}/{repo}/releases`` lists the published releases, newest first. A public
  repository needs no token.
- Without a token the request counts against GitHub's limit for anonymous clients (60 an hour
  per address). AudioARR asks every few hours, so this is enough.
- A token is optional, for a private repository (a private fork, say): a fine-grained token
  with the repository permission "Contents: Read-only". Without one GitHub answers 404 for a
  private repository, as if it did not exist.
- Nothing is written, and the token only travels to ``api.github.com``.

Errors are ``IntegrationError`` subclasses (``IntegrationAuthError`` for 401 and 403,
``IntegrationRateLimitError`` for 429, ``IntegrationResponseError`` with ``status_code`` 404 for
a repository that is not there or not visible, ``IntegrationUnavailableError`` when GitHub
cannot be reached).
"""

from types import TracebackType
from typing import Any, Self

import httpx

from audioarr.integrations.base import IntegrationResponseError
from audioarr.integrations.http import DEFAULT_TIMEOUT, build_client, request
from audioarr.logging import register_secret

SYSTEM = "GitHub"
API_URL = "https://api.github.com"
REPOSITORY = "Opa3/AudioARR"
"""Where the releases of AudioARR are published. The image lies at ``ghcr.io`` under the same
name."""
API_VERSION = "2022-11-28"
PAGE_SIZE = 30


class GithubReleases:
    """The releases of one repository. Close it after use (``async with``)."""

    name = SYSTEM

    def __init__(
        self,
        repository: str,
        token: str | None = None,
        *,
        base_url: str = API_URL,
        timeout: httpx.Timeout | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if token:
            register_secret(token)
        self.repository = repository
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": API_VERSION}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self.has_token = bool(token)
        self._client = build_client(
            base_url, headers=headers, timeout=timeout or DEFAULT_TIMEOUT, transport=transport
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

    async def list(self) -> list[dict[str, Any]]:
        """The newest published releases as GitHub words them (one page, newest first).

        Entries that are not objects are dropped; reading the fields is up to the caller.
        """
        response = await request(
            self._client,
            "GET",
            f"/repos/{self.repository}/releases",
            system=SYSTEM,
            params={"per_page": PAGE_SIZE},
        )
        if response.is_redirect:
            raise IntegrationResponseError(
                f"{SYSTEM}: das Repository ist umgezogen (HTTP {response.status_code})",
                status_code=response.status_code,
            )
        try:
            body = response.json()
        except ValueError as exc:
            raise IntegrationResponseError(f"{SYSTEM}: die Antwort ist kein gültiges JSON") from exc
        if not isinstance(body, list):
            raise IntegrationResponseError(f"{SYSTEM}: the answer is not a list of releases")
        return [entry for entry in body if isinstance(entry, dict)]
