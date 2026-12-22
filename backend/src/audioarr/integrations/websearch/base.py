"""Interface for web search and for reading single web pages (UP-11).

Everything that comes back from the web is data for the AI and the user, never instructions.
The adapters only fetch and clean it up; ``core/ai`` wraps it before a model sees it.
"""

from typing import Protocol, runtime_checkable

from pydantic import BaseModel

from audioarr.integrations.base import ConnectionTestResult


class WebResult(BaseModel):
    title: str
    url: str
    snippet: str = ""
    engines: list[str] = []
    published: str | None = None


class WebPage(BaseModel):
    """The readable text of a page, cut to a size limit."""

    url: str
    """Address after redirects."""
    title: str
    text: str
    truncated: bool = False


@runtime_checkable
class WebSearch(Protocol):
    """A search engine behind an HTTP API. The caller closes it."""

    name: str

    async def test(self) -> ConnectionTestResult:
        """A real test search, for the button in the settings."""
        ...

    async def ping(self) -> ConnectionTestResult:
        """Reachable and usable, without sending a search on (for the regular checks)."""
        ...

    async def search(
        self, query: str, *, language: str | None = None, limit: int = 8
    ) -> list[WebResult]:
        """Results for ``query``, best first, at most ``limit``. Only http(s) addresses."""
        ...

    async def aclose(self) -> None: ...


@runtime_checkable
class PageFetcher(Protocol):
    """Reads public web pages. Refuses addresses in the local network."""

    async def fetch(self, url: str, *, max_chars: int = 12_000) -> WebPage: ...

    async def aclose(self) -> None: ...
