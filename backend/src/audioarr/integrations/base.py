"""Types shared by all adapters."""

from datetime import datetime, timedelta
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field


class ConnectionTestResult(BaseModel):
    """Result of the "test connection" button in the settings."""

    ok: bool
    message: str = ""
    version: str | None = None
    refused: bool = Field(default=False, exclude=True)
    """The system answered but rejected the credentials. For the watch over outages
    (``core/system/outages.py``), not part of the answer of the API."""

    @classmethod
    def failed(
        cls, error: "IntegrationError", *, message: str | None = None, version: str | None = None
    ) -> Self:
        """The result for an error of the adapter. ``message`` instead of the error's own."""
        return cls(
            ok=False,
            message=str(error) if message is None else message,
            version=version,
            refused=isinstance(error, IntegrationAuthError),
        )


class ServiceMessage(BaseModel):
    """One line a service says about itself: its own health check, its warnings.

    ``message`` is the service's own sentence (or a short one of AudioARR where the service
    only has a state, like qBittorrent's network status). The system page shows it as it is.
    """

    model_config = ConfigDict(frozen=True)

    level: Literal["notice", "warning", "error"]
    message: str
    wiki_url: str | None = None
    """Where the service explains the message (Prowlarr names a wiki page)."""
    at: datetime | None = None
    """When the service noted it, if it says (SABnzbd's warnings)."""


class IntegrationError(Exception):
    """Base class for all errors raised by adapters.

    Messages are shown in the UI and must never contain credentials. ``status_code`` is the HTTP
    status that caused the error, if there was one, so adapters can tell "not found" from
    "rate limited" without parsing the message.
    """

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class IntegrationUnavailableError(IntegrationError):
    """The system could not be reached (network error, timeout, 5xx). Worth retrying."""


class IntegrationRateLimitError(IntegrationUnavailableError):
    """The system asks to wait (HTTP 429). ``retry_after`` is how long, if it said so.

    Prowlarr answers this way for an indexer it has disabled after failures or that reached its
    query limit; asking again before ``retry_after`` only gets the same answer.
    """

    def __init__(
        self, message: str, *, status_code: int | None = None, retry_after: timedelta | None = None
    ) -> None:
        super().__init__(message, status_code=status_code)
        self.retry_after = retry_after


class IntegrationAuthError(IntegrationError):
    """The system rejected the credentials (401/403). Retrying does not help."""


class IntegrationResponseError(IntegrationError):
    """The system answered, but not in the expected way."""
