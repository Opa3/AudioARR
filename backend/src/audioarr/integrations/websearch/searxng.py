"""SearXNG, the self-hosted meta search engine (https://docs.searxng.org/dev/search_api.html).

- ``GET /search?q=...&format=json`` answers with ``{"results": [{"url", "title", "content",
  "engines", "publishedDate", ...}]}``. The JSON format must be enabled in ``settings.yml``
  (``search.formats``), otherwise SearXNG answers 403.
- ``language`` takes a code like ``de`` or ``en``; ``all`` searches every language.
- Without ``q`` it answers HTTP 400 "No query" before any engine runs, or 403 while JSON is
  off: the cheap check of the system page (``ping``).
- SearXNG has no API keys. ``api_key`` exists for a proxy in front of it and is sent as
  ``Authorization: Bearer``.
"""

from types import TracebackType
from typing import Any, Self
from urllib.parse import urlsplit

import httpx

from audioarr.integrations.base import (
    ConnectionTestResult,
    IntegrationAuthError,
    IntegrationError,
    IntegrationRateLimitError,
    IntegrationResponseError,
)
from audioarr.integrations.http import build_client, request_json
from audioarr.integrations.websearch.base import WebResult
from audioarr.logging import register_secret

SYSTEM = "SearXNG"
TEST_QUERY = "Hörbuch"
MAX_UNRESPONSIVE = 5
"""Engines named in a connection test without results."""


class SearxngClient:
    """Implements ``WebSearch`` for one SearXNG instance."""

    name = SYSTEM

    def __init__(
        self,
        base_url: str,
        *,
        api_key: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        headers: dict[str, str] = {"Accept": "application/json"}
        self._api_key = bool(api_key)
        if api_key:
            register_secret(api_key)
            headers["Authorization"] = f"Bearer {api_key}"
        self._client = build_client(base_url, headers=headers, transport=transport)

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

    async def test(self) -> ConnectionTestResult:
        """A real test search. Says which engines did not answer when nothing came back."""
        try:
            payload = await self._search({"q": TEST_QUERY})
            results = _results(payload, limit=20)
        except IntegrationError as exc:
            return ConnectionTestResult(ok=False, message=str(exc))
        if not results:
            silent = _unresponsive(payload)
            cause = (
                f"keine Antwort von: {silent}" if silent else "ist eine Suchmaschine eingeschaltet?"
            )
            return ConnectionTestResult(
                ok=True,
                message=f"{SYSTEM}: erreichbar, JSON an, aber die Testsuche findet nichts "
                f"({cause})",
            )
        return ConnectionTestResult(
            ok=True, message=f"{SYSTEM}: erreichbar, die Testsuche findet {len(results)} Treffer"
        )

    async def ping(self) -> ConnectionTestResult:
        """Reachable and JSON switched on, without asking any search engine.

        SearXNG refuses a search without ``q`` before any engine runs: HTTP 400 "No query"
        when JSON answers are on, 403 when they are off. The regular checks of the system page
        use this, so they never send searches to the engines behind SearXNG.
        """
        try:
            await self._search({})
        except IntegrationResponseError as exc:
            if exc.status_code == 400:
                return ConnectionTestResult(ok=True, message=f"{SYSTEM}: erreichbar, JSON an")
            return ConnectionTestResult(ok=False, message=str(exc))
        except IntegrationError as exc:
            return ConnectionTestResult(ok=False, message=str(exc))
        return ConnectionTestResult(ok=True, message=f"{SYSTEM}: erreichbar, JSON an")

    async def search(
        self, query: str, *, language: str | None = None, limit: int = 8
    ) -> list[WebResult]:
        params = {"q": query}
        if language:
            params["language"] = language
        return _results(await self._search(params), limit=limit)

    async def _search(self, params: dict[str, str]) -> Any:
        """``GET /search`` as JSON, with the usual causes of 403 and 429 named."""
        try:
            return await request_json(
                self._client,
                "GET",
                "/search",
                system=SYSTEM,
                params={**params, "format": "json", "safesearch": "0"},
            )
        except IntegrationAuthError as exc:
            if exc.status_code != 403:
                raise
            proxy = "der Proxy hat den Schlüssel abgelehnt, oder " if self._api_key else ""
            raise IntegrationAuthError(
                f"{SYSTEM}: Zugriff verweigert (HTTP 403): {proxy}JSON-Antworten sind abgeschaltet "
                "(json bei search.formats in settings.yml ergänzen)",
                status_code=403,
            ) from exc
        except IntegrationRateLimitError as exc:
            raise IntegrationRateLimitError(
                f"{exc} (der SearXNG-Limiter sperrt AudioARR, setze server.limiter: false)",
                status_code=exc.status_code,
                retry_after=exc.retry_after,
            ) from exc


def _results(payload: Any, *, limit: int) -> list[WebResult]:
    raw = payload.get("results") if isinstance(payload, dict) else None
    if not isinstance(raw, list):
        raise IntegrationResponseError(f"{SYSTEM}: unerwartete Antwort")
    results: list[WebResult] = []
    seen: set[str] = set()
    for item in raw:
        result = _result(item)
        if result is None or result.url in seen:
            continue
        seen.add(result.url)
        results.append(result)
        if len(results) >= limit:
            break
    return results


def _unresponsive(payload: Any) -> str:
    """``unresponsive_engines`` (pairs of engine and reason) as ``brave (timeout), ...``."""
    raw = payload.get("unresponsive_engines") if isinstance(payload, dict) else None
    if not isinstance(raw, list):
        return ""
    names: list[str] = []
    for item in raw[:MAX_UNRESPONSIVE]:
        if isinstance(item, list | tuple) and item:
            reason = f" ({_text(item[1])})" if len(item) > 1 and _text(item[1]) else ""
            names.append(f"{_text(item[0])}{reason}")
    more = len(raw) - MAX_UNRESPONSIVE
    return ", ".join(names) + (f" and {more} more" if more > 0 else "")


def _result(item: Any) -> WebResult | None:
    if not isinstance(item, dict):
        return None
    url = item.get("url")
    if not isinstance(url, str) or urlsplit(url).scheme not in ("http", "https"):
        return None
    engines = item.get("engines")
    published = item.get("publishedDate")
    return WebResult(
        title=_text(item.get("title")) or url,
        url=url,
        snippet=_text(item.get("content")),
        engines=[str(e) for e in engines] if isinstance(engines, list) else [],
        published=str(published) if published else None,
    )


def _text(value: Any) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""
