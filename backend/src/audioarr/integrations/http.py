"""HTTP helpers every adapter uses, so timeouts and error handling are the same everywhere."""

from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from audioarr import __version__
from audioarr.integrations.base import (
    IntegrationAuthError,
    IntegrationRateLimitError,
    IntegrationResponseError,
    IntegrationUnavailableError,
)

DEFAULT_TIMEOUT = httpx.Timeout(30.0, connect=10.0)
USER_AGENT = f"AudioARR/{__version__}"


def build_client(
    base_url: str,
    *,
    headers: Mapping[str, str] | None = None,
    timeout: httpx.Timeout = DEFAULT_TIMEOUT,
    transport: httpx.AsyncBaseTransport | None = None,
    proxy: str | None = None,
) -> httpx.AsyncClient:
    """Create the HTTP client for one adapter instance.

    ``transport`` exists for tests: pass an ``httpx.MockTransport`` to simulate the remote API.
    ``proxy``: an HTTP proxy for every request (``http://gluetun:8888``); ignored with a
    ``transport``.
    """
    return httpx.AsyncClient(
        base_url=base_url.rstrip("/"),
        headers={"User-Agent": USER_AGENT, **(headers or {})},
        timeout=timeout,
        transport=transport,
        proxy=(proxy or None) if transport is None else None,
        follow_redirects=False,
    )


async def request(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    system: str,
    rate_limit_message: Callable[[httpx.Response, timedelta | None], str] | None = None,
    **kwargs: Any,
) -> httpx.Response:
    """Send a request and translate failures into ``IntegrationError`` subclasses.

    Error messages name the system and the status only, never the URL, because URLs can carry
    API keys. ``rate_limit_message`` words the error of an HTTP 429 instead, from the answer and
    the ``Retry-After`` wait, for adapters whose system says why it refuses.
    """
    try:
        response = await client.request(method, url, **kwargs)
    except httpx.TimeoutException as exc:
        raise IntegrationUnavailableError(f"{system}: keine Antwort (Zeitüberschreitung)") from exc
    except httpx.TransportError as exc:
        raise IntegrationUnavailableError(f"{system}: nicht erreichbar") from exc

    status = response.status_code
    if status in (401, 403):
        raise IntegrationAuthError(
            f"{system}: Zugriff verweigert (HTTP {status})", status_code=status
        )
    if status == 429:
        retry_after = retry_after_header(response.headers.get("retry-after"))
        if rate_limit_message is not None:
            message = rate_limit_message(response, retry_after)
        else:
            wait = f", neuer Versuch in {_minutes(retry_after)} min" if retry_after else ""
            message = f"{system}: zu viele Anfragen oder vorübergehend gesperrt (HTTP 429{wait})"
        raise IntegrationRateLimitError(message, status_code=status, retry_after=retry_after)
    if status == 402:
        # Pay-as-you-go plans without credit (Ollama Cloud, Claude API): say what helps.
        raise IntegrationResponseError(
            f"{system}: kein Guthaben (HTTP 402, Zahlung erforderlich). Beim Anbieter Guthaben "
            "aufladen oder ein Abo abschließen",
            status_code=status,
        )
    if status >= 500:
        raise IntegrationUnavailableError(
            f"{system}: Serverfehler (HTTP {status})", status_code=status
        )
    if status >= 400:
        raise IntegrationResponseError(
            f"{system}: unerwarteter Status HTTP {status}", status_code=status
        )
    return response


async def request_json(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    system: str,
    **kwargs: Any,
) -> Any:
    response = await request(client, method, url, system=system, **kwargs)
    try:
        return response.json()
    except ValueError as exc:
        raise IntegrationResponseError(f"{system}: die Antwort ist kein gültiges JSON") from exc


def retry_after_header(value: str | None, *, now: datetime | None = None) -> timedelta | None:
    """Read a Retry-After header: seconds or an HTTP date. ``None`` if missing or unreadable."""
    if not value or not value.strip():
        return None
    value = value.strip()
    if value.isdigit():
        return timedelta(seconds=int(value))
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return max(when - (now or datetime.now(UTC)), timedelta(0))


def _minutes(delay: timedelta) -> int:
    return max(1, -(-int(delay.total_seconds()) // 60))
