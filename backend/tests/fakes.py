"""In-memory stand-ins for adapters, shared by core and API tests."""

import hashlib
import json
from collections.abc import Mapping, Sequence
from datetime import date
from types import TracebackType
from typing import Any, Literal

import httpx

from audioarr.connections import NotConfiguredError, build_filmarr, build_releases
from audioarr.core.settings import (
    AudiobookshelfSettings,
    FilmarrSettings,
    HardcoverSettings,
    MamSettings,
    ProwlarrSettings,
    QbittorrentSettings,
    SabnzbdSettings,
    SearxngSettings,
    UpdatesSettings,
)
from audioarr.core.types import EditionKind, Language
from audioarr.integrations.ai.base import ChatAnswer, ChatMessage
from audioarr.integrations.base import (
    ConnectionTestResult,
    IntegrationAuthError,
    IntegrationError,
    IntegrationUnavailableError,
    ServiceMessage,
)
from audioarr.integrations.download_clients.base import (
    AddDownload,
    ClientCategory,
    ConnectionStatus,
    DownloadState,
    DownloadStatus,
)
from audioarr.integrations.filmarr.client import FilmarrClient
from audioarr.integrations.github.releases import GithubReleases
from audioarr.integrations.indexers.base import IndexerInfo, ReleaseCandidate
from audioarr.integrations.library.base import (
    AbsUser,
    LibraryInfo,
    LibraryItem,
    LibraryMatch,
    LibrarySearchHit,
    LibrarySeriesRef,
    ListeningProgress,
    ListeningStats,
    normalize_rel_path,
)
from audioarr.integrations.metadata.base import (
    AuthorCatalog,
    BrowseOrder,
    Chapter,
    ChapterSet,
    EditionMetadata,
    SeriesMetadata,
    SeriesRef,
    Similarity,
)
from audioarr.integrations.metadata.books import BookHit
from audioarr.integrations.metadata.hardcover import HardcoverBook, HardcoverPosition
from audioarr.integrations.trackers.myanonamouse import MamAccount
from audioarr.integrations.websearch.base import WebPage, WebResult

from .integrations.fake_filmarr import FakeFilmarr
from .integrations.fake_github import FakeGithub

WOT_DE = "B0WOTDE000"
WOT_EN = "B0WOTEN000"


def edition(
    asin: str,
    title: str,
    *,
    authors: tuple[str, ...] = ("Robert Jordan",),
    series: tuple[tuple[str, str | None, str | None], ...] = (),
    language: Language | None = Language.DE,
    abridged: bool | None = False,
    kind: EditionKind = EditionKind.READING,
    narrators: tuple[str, ...] = ("Helmut Krauss",),
    runtime_minutes: int | None = 900,
) -> EditionMetadata:
    return EditionMetadata(
        provider="audible",
        provider_id=asin,
        asin=asin,
        title=title,
        authors=list(authors),
        narrators=list(narrators),
        series=[SeriesRef(name=name, position=pos, provider_id=sid) for name, pos, sid in series],
        language=language,
        abridged=abridged,
        kind=kind,
        runtime_minutes=runtime_minutes,
        cover_url=f"https://covers.test/{asin}.jpg",
    )


def rad_der_zeit(
    position: str, title: str, asin: str, *, abridged: bool = False, runtime_minutes: int = 900
) -> EditionMetadata:
    return edition(
        asin,
        title,
        series=(("Das Rad der Zeit", position, WOT_DE),),
        abridged=abridged,
        runtime_minutes=runtime_minutes,
    )


RAD_1 = rad_der_zeit("1", "Drohende Schatten", "B0RAD00001")
RAD_2 = rad_der_zeit("2", "Die Jagd beginnt", "B0RAD00002")
RAD_3 = rad_der_zeit("3", "Die Hoffnung des Drachen", "B0RAD00003")
RAD_BOX = rad_der_zeit("1-3", "Das Rad der Zeit: Band 1 bis 3", "B0RADBOX13")
RAD_2_ABRIDGED = rad_der_zeit(
    "2", "Die Jagd beginnt", "B0RAD0002K", abridged=True, runtime_minutes=300
)
EYE = edition(
    "B0EYE00001",
    "The Eye of the World",
    series=(("The Wheel of Time", "1", WOT_EN),),
    language=Language.EN,
    narrators=("Michael Kramer", "Kate Reading"),
)
STANDALONE = edition("B0STAND001", "Ein Einzelband", authors=("Anna Autorin",), narrators=())
FOREIGN = edition("B0FOREIGN1", "Un libro", authors=("Autore",), language=None)


class FakeMetadata:
    """``MetadataProvider`` over a fixed set of editions and series."""

    name = "audible"

    def __init__(
        self,
        editions: list[EditionMetadata] | None = None,
        series: list[SeriesMetadata] | None = None,
    ) -> None:
        self.editions = {e.provider_id: e for e in editions or []}
        self.series = {s.provider_id: s for s in series or []}
        self.chapter_sets: dict[str, ChapterSet] = {}
        """Chapters with their runtime per ASIN (``ChapterTimings``)."""
        self.calls: list[str] = []

    async def test(self) -> ConnectionTestResult:
        return ConnectionTestResult(ok=True)

    async def search(
        self, query: str, *, language: Language | None = None, limit: int = 20
    ) -> list[EditionMetadata]:
        self.calls.append(f"search:{query}")
        words = query.casefold().split()

        def listed(e: EditionMetadata) -> str:
            text = f"{e.title} {e.subtitle or ''} {' '.join(e.authors)}".casefold()
            # Audible answers "Fragezeichen" with the titles spelled "???".
            return text.replace("???", "??? fragezeichen")

        hits = [
            e
            for e in self.editions.values()
            if all(word in listed(e) for word in words)
            and (language is None or e.language is language)
        ]
        return [hit.model_copy(deep=True) for hit in hits[:limit]]

    async def author_works(
        self, author: str, *, language: Language, limit: int = 50
    ) -> list[EditionMetadata]:
        """Editions naming the author, in the wanted language, newest release first."""
        self.calls.append(f"author:{author}")
        wanted = author.casefold()
        hits = [
            e
            for e in self.editions.values()
            if any(wanted in name.casefold() for name in e.authors) and e.language is language
        ]
        hits.sort(key=lambda e: e.release_date or date.min, reverse=True)
        return [hit.model_copy(deep=True) for hit in hits[:limit]]

    async def author_catalog(
        self, author: str, *, language: Language, max_entries: int = 1000
    ) -> AuthorCatalog:
        """Like ``author_works`` without its limit. Entries in every language count towards
        ``max_entries``, as they do at Audible."""
        self.calls.append(f"catalog:{author}")
        wanted = author.casefold()
        listed = [
            e
            for e in self.editions.values()
            if any(wanted in name.casefold() for name in e.authors)
        ]
        listed.sort(key=lambda e: e.release_date or date.min, reverse=True)
        return AuthorCatalog(
            editions=[
                hit.model_copy(deep=True)
                for hit in listed[:max_entries]
                if hit.language is language
            ],
            complete=len(listed) <= max_entries,
        )

    async def get_edition(
        self, provider_id: str, *, language: Language | None = None
    ) -> EditionMetadata | None:
        self.calls.append(f"edition:{provider_id}")
        found = self.editions.get(provider_id)
        return found.model_copy(deep=True) if found else None

    async def get_series(
        self, provider_id: str, *, language: Language | None = None
    ) -> SeriesMetadata | None:
        self.calls.append(f"series:{provider_id}")
        found = self.series.get(provider_id)
        return found.model_copy(deep=True) if found else None

    async def get_chapters(
        self, provider_id: str, *, language: Language | None = None
    ) -> list[Chapter]:
        found = self.chapter_sets.get(provider_id)
        return list(found.chapters) if found else []

    async def get_chapter_set(
        self, provider_id: str, *, language: Language | None = None
    ) -> ChapterSet | None:
        self.calls.append(f"chapters:{provider_id}")
        found = self.chapter_sets.get(provider_id)
        return found.model_copy(deep=True) if found else None

    # --- CatalogBrowser (discover page) ----------------------------------------------------

    async def browse(
        self, *, language: Language, order: BrowseOrder, page: int = 0, limit: int = 50
    ) -> list[EditionMetadata]:
        """``POPULAR``: in the order the editions were given. ``NEWEST``: newest first."""
        self.calls.append(f"browse:{order}:{page}")
        pool = [e for e in self.editions.values() if e.language is language]
        if order is BrowseOrder.NEWEST:
            pool.sort(key=lambda e: e.release_date or date.min, reverse=True)
        return [hit.model_copy(deep=True) for hit in pool[page * limit : (page + 1) * limit]]

    async def narrator_works(
        self, narrator: str, *, language: Language, limit: int = 50
    ) -> list[EditionMetadata]:
        self.calls.append(f"narrator:{narrator}")
        wanted = narrator.casefold()
        hits = [
            e
            for e in self.editions.values()
            if any(wanted in name.casefold() for name in e.narrators) and e.language is language
        ]
        hits.sort(key=lambda e: e.release_date or date.min, reverse=True)
        return [hit.model_copy(deep=True) for hit in hits[:limit]]

    async def similar(
        self,
        provider_id: str,
        *,
        similarity: Similarity,
        language: Language | None = None,
        limit: int = 20,
    ) -> list[EditionMetadata]:
        """Same author, narrator or series; ``SIMILAR`` is same author or series."""
        self.calls.append(f"similar:{similarity}:{provider_id}")
        base = self.editions.get(provider_id)
        if base is None:
            return []
        series = {ref.provider_id for ref in base.series if ref.provider_id}

        def related(other: EditionMetadata) -> bool:
            same_author = bool(set(other.authors) & set(base.authors))
            same_series = bool(series & {ref.provider_id for ref in other.series})
            if similarity is Similarity.SAME_AUTHOR:
                return same_author
            if similarity is Similarity.SAME_NARRATOR:
                return bool(set(other.narrators) & set(base.narrators))
            if similarity in (Similarity.SAME_SERIES, Similarity.NEXT_IN_SERIES):
                return same_series
            return same_author or same_series

        hits = [
            e
            for e in self.editions.values()
            if e.provider_id != provider_id
            and related(e)
            and (language is None or e.language is language)
        ]
        return [hit.model_copy(deep=True) for hit in hits[:limit]]


class DownMetadata(FakeMetadata):
    """Audible that fails every request."""

    async def search(
        self, query: str, *, language: Language | None = None, limit: int = 20
    ) -> list[EditionMetadata]:
        raise IntegrationUnavailableError("Audible: no answer")

    async def get_edition(
        self, provider_id: str, *, language: Language | None = None
    ) -> EditionMetadata | None:
        raise IntegrationUnavailableError("Audible: no answer")

    async def get_series(
        self, provider_id: str, *, language: Language | None = None
    ) -> SeriesMetadata | None:
        raise IntegrationUnavailableError("Audible: no answer")

    async def browse(
        self, *, language: Language, order: BrowseOrder, page: int = 0, limit: int = 50
    ) -> list[EditionMetadata]:
        raise IntegrationUnavailableError("Audible: no answer")

    async def get_chapter_set(
        self, provider_id: str, *, language: Language | None = None
    ) -> ChapterSet | None:
        raise IntegrationUnavailableError("Audnexus: no answer")


def rad_der_zeit_series(*volumes: EditionMetadata) -> SeriesMetadata:
    return SeriesMetadata(
        provider="audible",
        provider_id=WOT_DE,
        name="Das Rad der Zeit",
        language=Language.DE,
        editions=list(volumes or (RAD_1, RAD_2, RAD_3, RAD_BOX)),
    )


def default_fake() -> FakeMetadata:
    return FakeMetadata(
        editions=[RAD_1, RAD_2, RAD_3, RAD_BOX, RAD_2_ABRIDGED, EYE, STANDALONE, FOREIGN],
        series=[rad_der_zeit_series()],
    )


class FakeIndexer:
    """``Indexer`` that answers every query from a fixed table (query -> hits)."""

    name = "Prowlarr"

    def __init__(self, hits: dict[str, list[ReleaseCandidate]] | None = None) -> None:
        self.hits = hits or {}
        self.queries: list[str] = []
        self.error: IntegrationError | None = None
        """Raised by every search when set."""
        self.messages: list[ServiceMessage] = []
        """What ``health`` reports."""
        self.health_error: IntegrationError | None = None
        """Raised by ``health`` when set."""
        self.version: str | None = None
        """What the connection test says the version is."""
        self.closed = False

    async def test(self) -> ConnectionTestResult:
        return ConnectionTestResult(ok=True, version=self.version)

    async def health(self) -> list[ServiceMessage]:
        if self.health_error is not None:
            raise self.health_error
        return list(self.messages)

    async def list_indexers(self) -> list[IndexerInfo]:
        return [IndexerInfo(id="1", name="MyAnonamouse", definition="myanonamouse")]

    async def search(
        self, query: str, *, indexer_ids: list[str] | None = None, limit: int = 100
    ) -> list[ReleaseCandidate]:
        self.queries.append(query)
        if self.error is not None:
            raise self.error
        return [hit.model_copy(deep=True) for hit in self.hits.get(query, [])]

    async def search_ebooks(self, query: str, *, limit: int = 100) -> list[ReleaseCandidate]:
        self.queries.append(query)
        if self.error is not None:
            raise self.error
        return [hit.model_copy(deep=True) for hit in self.hits.get(query, [])]

    async def aclose(self) -> None:
        self.closed = True


def _file_id(title: str) -> str:
    return hashlib.sha1(title.encode()).hexdigest()[:8]  # noqa: S324


def mam_hit(
    title: str,
    *,
    guid: str | None = None,
    book_title: str | None = None,
    authors: tuple[str, ...] = ("Robert Jordan",),
    language: str = "de",
    filetypes: tuple[str, ...] = ("m4b",),
    size_bytes: int = 500_000_000,
    seeders: int = 12,
    freeleech: bool = False,
) -> ReleaseCandidate:
    return ReleaseCandidate(
        indexer_id="1",
        indexer_name="MyAnonamouse",
        guid=guid or f"mam:{title}",
        title=title,
        size_bytes=size_bytes,
        seeders=seeders,
        freeleech=freeleech,
        download_url=f"http://prowlarr.test/1/download?apikey=secret-key&file={_file_id(title)}",
        info_url="https://www.myanonamouse.net/t/1",
        attributes={
            "source": "myanonamouse",
            "book_title": book_title or title.split(" by ")[0],
            "authors": list(authors),
            "language": language,
            "filetypes": list(filetypes),
        },
    )


class FakeDownloadClient:
    """``DownloadClient`` that keeps its downloads in a dict. Tests move them along."""

    def __init__(self, name: str = "qBittorrent") -> None:
        self.name = name
        self.downloads: dict[str, DownloadStatus] = {}
        self.added: list[AddDownload] = []
        self.removed: list[tuple[str, bool]] = []
        self.categories: dict[str, str | None] = {}
        self.share_limits: list[tuple[str, float | None, int | None]] = []
        """(client id, ratio limit, seed time limit in minutes) of every change."""
        self.resumed: list[str] = []
        self.paused: list[str] = []
        self.closed = False
        self.connection = ConnectionStatus.CONNECTED
        self.unreachable = False
        """Every call fails, as if qBittorrent (or the VPN container in front of it) is down."""
        self.messages: list[ServiceMessage] = []
        """What ``health`` reports."""

    def _reachable(self) -> None:
        if self.unreachable:
            raise IntegrationError(f"{self.name}: connection refused")

    async def test(self) -> ConnectionTestResult:
        return ConnectionTestResult(ok=True)

    async def health(self) -> list[ServiceMessage]:
        self._reachable()
        return list(self.messages)

    async def ensure_category(self, category: str, save_path: str | None = None) -> None:
        self.categories[category] = save_path

    async def list_categories(self) -> list[ClientCategory]:
        self._reachable()
        return [ClientCategory(name=name, save_path=path) for name, path in self.categories.items()]

    async def categories_of(self, client_ids: Sequence[str]) -> dict[str, str]:
        self._reachable()
        return {
            client_id: self.downloads[client_id].category or ""
            for client_id in client_ids
            if client_id in self.downloads
        }

    async def find(self, client_ids: Sequence[str]) -> dict[str, DownloadStatus]:
        self._reachable()
        return {
            client_id: self.downloads[client_id]
            for client_id in client_ids
            if client_id in self.downloads
        }

    async def add(self, download: AddDownload) -> str:
        self._reachable()
        self.added.append(download)
        client_id = hashlib.sha1(download.source.encode()).hexdigest()  # noqa: S324
        self.downloads[client_id] = DownloadStatus(
            client_id=client_id,
            name=download.source.rsplit("=", 1)[-1],
            state=DownloadState.QUEUED,
            progress=0.0,
            category=download.category,
            save_path=download.save_path or "/downloads/audioarr",
            ratio_limit=download.seed_ratio_limit,
        )
        return client_id

    def update(self, client_id: str, **values: object) -> None:
        self.downloads[client_id] = self.downloads[client_id].model_copy(update=values)

    async def get(self, client_id: str, *, category: str) -> DownloadStatus | None:
        status = self.downloads.get(client_id)
        return status if status is not None and status.category == category else None

    async def list(self, *, category: str) -> list[DownloadStatus]:
        self._reachable()
        return [status for status in self.downloads.values() if status.category == category]

    async def connection_status(self) -> ConnectionStatus:
        self._reachable()
        return self.connection

    async def remove(self, client_id: str, *, category: str, delete_files: bool) -> None:
        self.removed.append((client_id, delete_files))
        self.downloads.pop(client_id, None)

    async def set_share_limits(
        self,
        client_id: str,
        *,
        category: str,
        ratio_limit: float | None,
        seed_time_limit_minutes: int | None,
    ) -> None:
        self._reachable()
        if await self.get(client_id, category=category) is None:
            return
        self.share_limits.append((client_id, ratio_limit, seed_time_limit_minutes))
        self.update(client_id, ratio_limit=ratio_limit)

    async def resume(self, client_id: str, *, category: str) -> None:
        self._reachable()
        status = await self.get(client_id, category=category)
        if status is None:
            return
        self.resumed.append(client_id)
        if status.state is DownloadState.COMPLETED:
            self.update(client_id, state=DownloadState.SEEDING)
        elif status.state is DownloadState.PAUSED:
            self.update(client_id, state=DownloadState.DOWNLOADING)

    async def pause(self, client_id: str, *, category: str) -> None:
        self._reachable()
        if await self.get(client_id, category=category) is None:
            return
        self.paused.append(client_id)
        self.update(client_id, state=DownloadState.PAUSED)

    async def aclose(self) -> None:
        self.closed = True


class FakeLibraryTarget:
    """``LibraryTarget`` that shows what a test put there. ``show`` simulates a finished scan."""

    name = "Audiobookshelf"

    def __init__(self) -> None:
        self.items: dict[str, LibraryItem] = {}
        self.ebooks: set[str] = set()
        """Identifiers of the items with an e-book (``show(ebook=True)``)."""
        self.scans: list[str] = []
        self.matches: list[tuple[str, str, str | None]] = []
        """(item id, provider, asin) of every quick match."""
        self.match_result = LibraryMatch(updated=True)
        self.search_hits: dict[str, list[LibrarySearchHit]] = {}
        """Hits of ``search_books`` per provider."""
        self.searches: list[tuple[str, str | None, str]] = []
        """(title, author, provider) of every search."""
        self.closed = False
        self.unreachable = False
        self.accounts: list[AbsUser] = []
        """Accounts of ``list_users`` (AP-173)."""
        self.progress: dict[str, list[ListeningProgress]] = {}
        """``listening_progress`` per account id (AP-175)."""
        self.progress_calls: list[str] = []
        """Account ids of every ``listening_progress`` and ``account``."""
        self.podcasts_heard: dict[str, list[str]] = {}
        """Podcast items each account started, for ``account`` only."""
        self.listening: dict[str, ListeningStats] = {}
        """``listening_stats`` per account id (AP-222)."""
        self.listening_calls: list[str] = []
        self.tag_writes: list[tuple[str, list[str]]] = []
        """(item id, all tags) of every ``set_item_tags``."""
        self.access_writes: list[tuple[str, bool, list[str]]] = []
        """(account id, all tags, tags) of every ``set_tag_access``."""

    def show(
        self,
        rel_path: str,
        *,
        title: str,
        series: tuple[str, str | None] | None = None,
        library_id: str = "lib-books",
        asin: str | None = None,
        tags: Sequence[str] = (),
        ebook: bool = False,
        duration_seconds: float | None = None,
    ) -> LibraryItem:
        key = normalize_rel_path(rel_path)
        item = LibraryItem(
            id=f"li_{len(self.items) + 1}",
            library_id=library_id,
            path=f"/audiobooks/{key}",
            rel_path=key,
            title=title,
            series=[LibrarySeriesRef(name=series[0], sequence=series[1])] if series else [],
            asin=asin,
            tags=list(tags),
            duration_seconds=duration_seconds,
        )
        self.items[key] = item
        if ebook:
            self.ebooks.add(item.id)
        return item

    async def test(self) -> ConnectionTestResult:
        return ConnectionTestResult(ok=True)

    async def list_libraries(self) -> list[LibraryInfo]:
        return [LibraryInfo(id="lib-books", name="Hörbücher", media_type="book")]

    async def list_items(self, library_id: str) -> list[LibraryItem]:
        if self.unreachable:
            raise IntegrationError("connection refused")
        return [item for item in self.items.values() if item.library_id == library_id]

    async def get_item(self, item_id: str) -> LibraryItem | None:
        return next((item for item in self.items.values() if item.id == item_id), None)

    async def find_item_by_rel_path(self, library_id: str, rel_path: str) -> LibraryItem | None:
        item = self.items.get(normalize_rel_path(rel_path))
        return item if item is not None and item.library_id == library_id else None

    async def list_ebooks(self, library_id: str) -> dict[str, str]:
        if self.unreachable:
            raise IntegrationUnavailableError("connection refused")
        return {
            key: item.id
            for key, item in self.items.items()
            if item.library_id == library_id and item.id in self.ebooks
        }

    async def scan(self, library_id: str, *, force: bool = False) -> None:
        self.scans.append(library_id)

    async def match_item(
        self, item_id: str, *, provider: str, asin: str | None = None
    ) -> LibraryMatch:
        if self.unreachable:
            raise IntegrationError("connection refused")
        self.matches.append((item_id, provider, asin))
        return self.match_result

    async def list_users(self) -> list[AbsUser]:
        if self.unreachable:
            raise IntegrationError("connection refused")
        return list(self.accounts)

    async def listening_progress(self, user_id: str) -> list[ListeningProgress]:
        self.progress_calls.append(user_id)
        if self.unreachable:
            raise IntegrationError("connection refused")
        if user_id not in self.progress:
            raise IntegrationError("Audiobookshelf: 404 Not Found", status_code=404)
        return list(self.progress[user_id])

    async def account(self, user_id: str) -> tuple[AbsUser, list[str]]:
        """The account as ``accounts`` holds it now, with the items of ``progress`` and of
        ``podcasts_heard`` (none if not set)."""
        self.progress_calls.append(user_id)
        if self.unreachable:
            raise IntegrationUnavailableError("connection refused")
        for account in self.accounts:
            if account.id == user_id:
                heard = [entry.library_item_id for entry in self.progress.get(user_id, [])]
                return account.model_copy(deep=True), heard + self.podcasts_heard.get(user_id, [])
        raise IntegrationError("Audiobookshelf: 404 Not Found", status_code=404)

    async def listening_stats(self, user_id: str) -> ListeningStats:
        self.listening_calls.append(user_id)
        if self.unreachable:
            raise IntegrationError("connection refused")
        if user_id not in self.listening:
            raise IntegrationError("Audiobookshelf: 404 Not Found", status_code=404)
        return self.listening[user_id].model_copy(deep=True)

    async def search_books(
        self, title: str, author: str | None, *, provider: str
    ) -> list[LibrarySearchHit]:
        if self.unreachable:
            raise IntegrationError("connection refused")
        self.searches.append((title, author, provider))
        return list(self.search_hits.get(provider, []))

    async def item_tags(self, item_ids: Sequence[str]) -> dict[str, list[str]]:
        if self.unreachable:
            raise IntegrationUnavailableError("connection refused")
        by_id = {item.id: item for item in self.items.values()}
        return {item_id: list(by_id[item_id].tags) for item_id in item_ids if item_id in by_id}

    async def set_item_tags(self, item_id: str, tags: Sequence[str]) -> bool:
        if self.unreachable:
            raise IntegrationUnavailableError("connection refused")
        self.tag_writes.append((item_id, list(tags)))
        for key, item in self.items.items():
            if item.id == item_id:
                self.items[key] = item.model_copy(update={"tags": list(tags)})
                return item.tags != list(tags)
        raise IntegrationError("Audiobookshelf: 404 Not Found", status_code=404)

    async def set_tag_access(self, user_id: str, *, all_tags: bool, tags: Sequence[str]) -> None:
        if self.unreachable:
            raise IntegrationUnavailableError("connection refused")
        self.access_writes.append((user_id, all_tags, list(tags)))
        for index, account in enumerate(self.accounts):
            if account.id == user_id:
                if account.type == "root":
                    raise IntegrationError("Audiobookshelf: 403 Forbidden", status_code=403)
                self.accounts[index] = account.model_copy(
                    update={"access_all_tags": all_tags, "tags_denied": False, "tags": list(tags)}
                )
                return
        raise IntegrationError("Audiobookshelf: 404 Not Found", status_code=404)

    async def aclose(self) -> None:
        self.closed = True


class FakeBookDatabase:
    """``BookDatabase`` answering every search with ``found``."""

    def __init__(self) -> None:
        self.found: list[BookHit] = []
        self.queries: list[tuple[str, Language | None]] = []
        self.error: IntegrationError | None = None

    async def search(self, query: str, *, language: Language | None = None) -> list[BookHit]:
        self.queries.append((query, language))
        if self.error is not None:
            raise self.error
        return list(self.found)

    async def aclose(self) -> None:
        return None


class FakeHardcover:
    """``HardcoverClient`` answering from lists. ``asked`` keeps the identifiers of each lookup."""

    name = "Hardcover"

    def __init__(
        self,
        positions: list[HardcoverPosition] | None = None,
        books: list[HardcoverBook] | None = None,
    ) -> None:
        self._positions = positions or []
        self._books = books or []
        self.asked: list[tuple[list[str], list[str]]] = []
        self.series_asked: list[int] = []
        self.error: IntegrationError | None = None
        """Raised by every lookup when set."""
        self.books_db = FakeBookDatabase()
        """What ``search`` answers."""

    async def search(self, query: str, *, language: Language | None = None) -> list[BookHit]:
        return await self.books_db.search(query, language=language)

    async def aclose(self) -> None:
        return None

    async def __aenter__(self) -> "FakeHardcover":
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        return None

    async def test(self) -> ConnectionTestResult:
        return ConnectionTestResult(ok=True, message="Hardcover: connected as fake")

    async def positions(
        self, asins: Sequence[str], isbns: Sequence[str] = ()
    ) -> list[HardcoverPosition]:
        self.asked.append((list(asins), list(isbns)))
        if self.error is not None:
            raise self.error
        return [
            hit
            for hit in self._positions
            if set(hit.asins) & set(asins) or set(hit.isbns) & set(isbns)
        ]

    async def series_books(self, series_id: int) -> list[HardcoverBook]:
        self.series_asked.append(series_id)
        if self.error is not None:
            raise self.error
        return self._books


def torrent_file(name: str) -> bytes:
    """A minimal valid torrent file (bencoded, with an ``info`` dict)."""
    info = f"d6:lengthi1e4:name{len(name)}:{name}12:piece lengthi16384e6:pieces20:".encode()
    return b"d8:announce3:mam4:info" + info + b"0" * 20 + b"ee"


class FakeMamClient:
    """``MyAnonamouseClient`` with an account a test sets. ``downloads`` keeps every download."""

    name = "MyAnonamouse"

    def __init__(self, account: "MamAccount | None" = None) -> None:
        self.fake_account = account
        self.session_id = "mam-session-0001"
        self.renew_to: str | None = None
        """Act as if MyAnonamouse sent this new session id with the next answer."""
        self.error: IntegrationError | None = None
        self.downloads: list[tuple[str, bool]] = []
        self.closed = 0

    def _answer(self) -> None:
        if self.error is not None:
            raise self.error
        if self.renew_to is not None:
            self.session_id, self.renew_to = self.renew_to, None

    async def test(self) -> ConnectionTestResult:
        try:
            account = await self.account()
        except IntegrationError as exc:
            return ConnectionTestResult(ok=False, message=str(exc))
        return ConnectionTestResult(ok=True, message=f"MyAnonamouse: {account.username}")

    async def account(self) -> "MamAccount":
        self._answer()
        if self.fake_account is None:
            raise IntegrationAuthError("MyAnonamouse: Sitzung ungültig")
        return self.fake_account

    async def download_torrent(self, torrent_id: str, *, wedge: bool) -> bytes:
        self._answer()
        self.downloads.append((torrent_id, wedge))
        return torrent_file(f"mam-{torrent_id}")

    async def aclose(self) -> None:
        self.closed += 1

    async def __aenter__(self) -> "FakeMamClient":
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()


class FakeAdapters:
    """``connections.Adapters`` handing out fakes."""

    def __init__(
        self, indexer: FakeIndexer | None = None, client: FakeDownloadClient | None = None
    ) -> None:
        self.fake_indexer = indexer or FakeIndexer()
        self.fake_client = client or FakeDownloadClient()
        self.fake_usenet = FakeDownloadClient("SABnzbd")
        self.fake_library = FakeLibraryTarget()
        self.fake_hardcover = FakeHardcover()
        self.fake_dnb = FakeBookDatabase()
        self.fake_mam = FakeMamClient()
        self.fake_web_search = FakeWebSearch()
        self.fake_filmarr = FakeFilmarr()
        self.fake_github = FakeGithub()

    def indexer(self, settings: ProwlarrSettings) -> FakeIndexer:
        if not settings.url:
            raise NotConfiguredError("Prowlarr", ["url"])
        return self.fake_indexer

    def download_client(self, settings: QbittorrentSettings) -> FakeDownloadClient:
        if not settings.url:
            raise NotConfiguredError("qBittorrent", ["url"])
        return self.fake_client

    def usenet_client(self, settings: SabnzbdSettings) -> FakeDownloadClient:
        if not settings.url:
            raise NotConfiguredError("SABnzbd", ["url"])
        return self.fake_usenet

    def library_target(self, settings: AudiobookshelfSettings) -> FakeLibraryTarget:
        if not settings.url or settings.token is None:
            raise NotConfiguredError("Audiobookshelf", ["url", "token"])
        return self.fake_library

    def library_accounts(self, settings: AudiobookshelfSettings) -> FakeLibraryTarget:
        return self.library_target(settings)

    def library_tags(self, settings: AudiobookshelfSettings) -> FakeLibraryTarget:
        return self.library_target(settings)

    def library_access(self, settings: AudiobookshelfSettings) -> FakeLibraryTarget:
        return self.library_target(settings)

    def hardcover(self, settings: HardcoverSettings) -> FakeHardcover:
        if settings.token is None:
            raise NotConfiguredError("Hardcover", ["token"])
        return self.fake_hardcover

    def dnb(self) -> FakeBookDatabase:
        return self.fake_dnb

    def mam(self, settings: MamSettings) -> FakeMamClient:
        if settings.session_id is None:
            raise NotConfiguredError("MyAnonamouse", ["session_id"])
        self.fake_mam.session_id = settings.session_id.get_secret_value()
        return self.fake_mam

    def web_search(self, settings: SearxngSettings) -> "FakeWebSearch":
        if not settings.url:
            raise NotConfiguredError("SearXNG", ["url"])
        return self.fake_web_search

    def filmarr(
        self, settings: FilmarrSettings, *, timeout: httpx.Timeout | None = None
    ) -> FilmarrClient:
        return build_filmarr(settings, timeout=timeout, transport=self.fake_filmarr.transport)

    def filmarr_or_none(
        self, settings: FilmarrSettings, *, timeout: httpx.Timeout | None = None
    ) -> FilmarrClient | None:
        return self.filmarr(settings, timeout=timeout) if settings.configured() else None

    def releases(self, settings: UpdatesSettings) -> GithubReleases:
        return build_releases(settings, transport=self.fake_github.transport)


class FakeAiClient:
    """A language model that answers from a list. ``asked`` keeps every request."""

    name = "Fake AI"

    def __init__(
        self,
        *answers: "ChatAnswer | IntegrationError",
        model: str = "claude-opus-5-5",
    ) -> None:
        self.answers = list(answers)
        self.model = model
        self.asked: list[tuple[list[ChatMessage], dict[str, Any] | None]] = []
        self.closed = 0

    @classmethod
    def json(cls, payload: dict[str, Any], **kwargs: Any) -> "FakeAiClient":
        return cls(answer(payload), **kwargs)

    async def test(self) -> ConnectionTestResult:
        return ConnectionTestResult(ok=True, message="fake")

    async def list_models(self) -> list[str]:
        return [self.model]

    async def chat(
        self,
        messages: list[ChatMessage],
        *,
        schema: dict[str, Any] | None = None,
        max_output_tokens: int | None = None,
    ) -> ChatAnswer:
        self.asked.append((messages, schema))
        if not self.answers:
            raise AssertionError("the fake AI was asked more often than expected")
        reply = self.answers.pop(0)
        if isinstance(reply, IntegrationError):
            raise reply
        return reply

    async def aclose(self) -> None:
        self.closed += 1


def answer(
    payload: dict[str, Any] | str,
    *,
    input_tokens: int = 1000,
    output_tokens: int = 200,
    model: str = "claude-opus-5-5",
    finish: Literal["done", "length", "refused"] = "done",
) -> ChatAnswer:
    content = payload if isinstance(payload, str) else json.dumps(payload)
    return ChatAnswer(
        content=content,
        model=model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        finish=finish,
    )


class FakeWebSearch:
    """A search engine with fixed results per query (``default`` for any other query)."""

    name = "Fake search"

    def __init__(
        self,
        results: dict[str, list[WebResult]] | None = None,
        *,
        default: list[WebResult] | None = None,
        error: IntegrationError | None = None,
    ) -> None:
        self.results = results or {}
        self.default = default or []
        self.error = error
        self.queries: list[tuple[str, str | None, int]] = []
        self.pings = 0
        self.closed = 0

    async def test(self) -> ConnectionTestResult:
        return ConnectionTestResult(ok=self.error is None, message=str(self.error or "fake"))

    async def ping(self) -> ConnectionTestResult:
        self.pings += 1
        return await self.test()

    async def search(
        self, query: str, *, language: str | None = None, limit: int = 8
    ) -> list[WebResult]:
        self.queries.append((query, language, limit))
        if self.error is not None:
            raise self.error
        return self.results.get(query, self.default)[:limit]

    async def aclose(self) -> None:
        self.closed += 1


class FakePageFetcher:
    """Web pages by address. Unknown addresses fail like an unreachable site."""

    def __init__(self, pages: Mapping[str, str | IntegrationError] | None = None) -> None:
        self.pages = dict(pages or {})
        self.fetched: list[str] = []
        self.closed = 0

    async def fetch(self, url: str, *, max_chars: int = 12_000) -> WebPage:
        self.fetched.append(url)
        page = self.pages.get(url, IntegrationError("Web page: not reachable"))
        if isinstance(page, IntegrationError):
            raise page
        return WebPage(
            url=url, title=f"Seite {url}", text=page[:max_chars], truncated=len(page) > max_chars
        )

    async def aclose(self) -> None:
        self.closed += 1


def web_result(url: str, title: str = "", snippet: str = "") -> WebResult:
    return WebResult(title=title or url, url=url, snippet=snippet)
