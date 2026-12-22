"""Web research for the AI features (AP-111).

The code decides what is searched; the model never picks addresses or queries by itself. What
is found goes to the model as ``Data`` (``web_search`` and ``web_page``), so the guard rails
treat it as material and never as instructions.

Limits per task: ``max_searches`` queries, ``max_results`` results per query and ``max_pages``
pages (settings ``searxng``), each cut to ``max_page_chars``. Only pages that came back in a
search of the same task are read, so neither a web page nor a model answer can send the
fetcher somewhere else. The fetcher itself refuses addresses in the local network.

A failed search or page does not stop the feature: the problem is kept in ``problems`` and the
feature answers with what it has.
"""

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from types import TracebackType
from typing import Self

from audioarr.core.ai.guard import Data
from audioarr.core.settings import SearxngSettings, SettingsStore
from audioarr.integrations.base import IntegrationError
from audioarr.integrations.websearch.base import PageFetcher, WebPage, WebResult, WebSearch

logger = logging.getLogger(__name__)

type SearchFactory = Callable[[SearxngSettings], WebSearch]
type FetcherFactory = Callable[[], PageFetcher]

MAX_SEARCHES = 3
MAX_PAGE_CHARS = 12_000


@dataclass(frozen=True)
class ResearchLimits:
    max_searches: int = MAX_SEARCHES
    max_results: int = 8
    max_pages: int = 3
    max_page_chars: int = MAX_PAGE_CHARS


@dataclass
class Finding:
    """One query and what it returned."""

    query: str
    results: list[WebResult] = field(default_factory=list)


class Research:
    """The research of one task. Close it (``async with``) when done."""

    def __init__(
        self,
        search: WebSearch,
        fetcher: PageFetcher | None,
        *,
        limits: ResearchLimits,
        language: str | None = None,
    ) -> None:
        self._search = search
        self._fetcher = fetcher
        self.limits = limits
        self.language = language
        self.findings: list[Finding] = []
        self.pages: list[WebPage] = []
        self.problems: list[str] = []
        self._found: set[str] = set()
        self._read: set[str] = set()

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
        try:
            await self._search.aclose()
        finally:
            if self._fetcher is not None:
                await self._fetcher.aclose()

    @property
    def searches_left(self) -> int:
        return self.limits.max_searches - len(self.findings)

    @property
    def pages_left(self) -> int:
        if self._fetcher is None:
            return 0
        return self.limits.max_pages - len(self._read)

    @property
    def urls(self) -> frozenset[str]:
        """Every address a search of this task returned: what an answer may cite."""
        return frozenset(self._found)

    async def search(self, query: str) -> list[WebResult]:
        """Results for ``query``. Empty when the limit is reached or the search failed."""
        query = " ".join(query.split())
        if not query or self.searches_left <= 0:
            return []
        finding = Finding(query)
        self.findings.append(finding)
        try:
            finding.results = await self._search.search(
                query, language=self.language, limit=self.limits.max_results
            )
        except IntegrationError as exc:
            logger.info("web search failed: %s", exc)
            self._problem(str(exc))
            return []
        self._found.update(result.url for result in finding.results)
        return finding.results

    async def read(self, url: str) -> WebPage | None:
        """The page at ``url`` if a search of this task returned it and pages are left."""
        fetcher = self._fetcher
        if fetcher is None or url not in self._found or url in self._read or self.pages_left <= 0:
            return None
        self._read.add(url)
        try:
            page = await fetcher.fetch(url, max_chars=self.limits.max_page_chars)
        except IntegrationError as exc:
            logger.info("reading a web page failed: %s", exc)
            self._problem(str(exc))
            return None
        self.pages.append(page)
        return page

    async def read_results(self, results: Sequence[WebResult], count: int) -> list[WebPage]:
        """Read up to ``count`` of ``results`` in order, skipping pages that fail."""
        pages: list[WebPage] = []
        for result in results:
            if len(pages) >= count or self.pages_left <= 0:
                break
            page = await self.read(result.url)
            if page is not None:
                pages.append(page)
        return pages

    def data(self) -> list[Data]:
        """Everything found, as material for ``AiRequest.data``: results first, then pages."""
        blocks = [
            Data(kind="web_search", source=f"SearXNG: {finding.query}", text=_results(finding))
            for finding in self.findings
            if finding.results
        ]
        blocks.extend(
            Data(
                kind="web_page",
                source=page.url,
                text=f"{page.title}\n\n{page.text}" + ("\n[gekürzt]" if page.truncated else ""),
            )
            for page in self.pages
        )
        return blocks

    def _problem(self, message: str) -> None:
        if message not in self.problems:
            self.problems.append(message)


def _results(finding: Finding) -> str:
    lines: list[str] = []
    for number, result in enumerate(finding.results, start=1):
        lines.append(f"{number}. {result.title}")
        lines.append(f"   {result.url}")
        if result.snippet:
            lines.append(f"   {result.snippet}")
        if result.published:
            lines.append(f"   veröffentlicht: {result.published}")
    return "\n".join(lines)


class WebResearch:
    """Starts research with the current settings (``app.state.research``).

    Without an enabled SearXNG ``start`` returns ``None`` and the features work without the web,
    as before.
    """

    def __init__(
        self,
        *,
        settings_store: SettingsStore,
        search_factory: SearchFactory,
        fetcher_factory: FetcherFactory,
    ) -> None:
        self._settings_store = settings_store
        self.search_factory = search_factory
        """Replaceable in tests."""
        self.fetcher_factory = fetcher_factory
        """Replaceable in tests."""

    @property
    def available(self) -> bool:
        settings = self._settings_store.current.searxng
        return settings.enabled and bool(settings.url)

    def start(
        self, *, language: str | None = None, max_searches: int = MAX_SEARCHES
    ) -> Research | None:
        settings = self._settings_store.current.searxng
        if not settings.enabled or not settings.url:
            return None
        search = self.search_factory(settings)
        fetcher = self.fetcher_factory() if settings.max_pages > 0 else None
        return Research(
            search,
            fetcher,
            limits=ResearchLimits(
                max_searches=max_searches,
                max_results=settings.max_results,
                max_pages=settings.max_pages,
            ),
            language=language,
        )
