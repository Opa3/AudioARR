"""Interface for indexers."""

from datetime import datetime
from enum import StrEnum
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, Field

from audioarr.integrations.base import ConnectionTestResult, ServiceMessage


class DownloadProtocol(StrEnum):
    """How a release is downloaded, and so which download client gets it."""

    TORRENT = "torrent"
    """qBittorrent."""
    USENET = "usenet"
    """SABnzbd (AP-048)."""


class IndexerInfo(BaseModel):
    id: str
    name: str
    enabled: bool = True
    protocol: str = DownloadProtocol.TORRENT.value
    """``torrent`` or ``usenet`` as Prowlarr says; other values are never searched."""
    definition: str | None = None
    """Which tracker or site this is, independent of the name the user gave it."""
    supports_audiobooks: bool = True
    """Whether the indexer offers the audiobook category at all. For a Usenet indexer any
    audio category but Audio/Video counts: they file audiobooks under Audio/Other and others."""
    priority: int = 25
    """Prowlarr's priority, 1 to 50: lower comes first."""
    supports_ebooks: bool = True
    """Whether the indexer offers e-books (Books, without magazines and comics)."""


class ReleaseCandidate(BaseModel):
    """One search hit, before parsing and scoring."""

    indexer_id: str
    indexer_name: str
    guid: str
    title: str
    size_bytes: int | None = None
    download_url: str | None = None
    """Torrent file, magnet link or NZB file. May contain a passkey or an API key: never log it
    or return it via the API."""
    protocol: DownloadProtocol = DownloadProtocol.TORRENT
    info_url: str | None = None
    published_at: datetime | None = None
    seeders: int | None = None
    leechers: int | None = None
    grabs: int | None = None
    freeleech: bool = False
    categories: list[int] = Field(default_factory=list)
    attributes: dict[str, Any] = Field(default_factory=dict)
    """Extras that not every indexer knows. All keys are optional.

    Any indexer: ``author``, ``authors``, ``book_title``, ``files``, ``info_hash``,
    ``minimum_ratio``, ``minimum_seed_time_seconds``, ``download_volume_factor``,
    ``upload_volume_factor``, ``flags``.

    MyAnonamouse in addition: ``source`` (``"myanonamouse"``), ``torrent_id``,
    ``language_code`` (as the tracker writes it, for example ``"ENG"``), ``language``
    (``"de"`` or ``"en"`` when it is one of ours), ``filetypes`` and ``vip``.

    There is no ``narrator``: Prowlarr does not pass the narrator on. It has to come from
    the release name or from the metadata provider.
    """


@runtime_checkable
class Indexer(Protocol):
    name: str

    async def test(self) -> ConnectionTestResult:
        """Check URL and credentials. Reports problems in the result instead of raising."""
        ...

    async def list_indexers(self) -> list[IndexerInfo]: ...

    async def health(self) -> list[ServiceMessage]:
        """What the service reports about itself, in its words (the system page). Empty: the
        service has nothing to say. Raises ``IntegrationError`` if it cannot be asked."""
        ...

    async def search(
        self,
        query: str,
        *,
        indexer_ids: list[str] | None = None,
        limit: int = 100,
    ) -> list[ReleaseCandidate]:
        """Search the audiobook category (Prowlarr: for Usenet indexers all of Audio).

        ``indexer_ids`` names the indexers to ask. ``None`` leaves the choice to the adapter
        (for Prowlarr: one MyAnonamouse indexer, and its Usenet indexers if those are switched
        on). ``limit`` is the maximum number of hits per indexer.
        """
        ...

    async def search_ebooks(self, query: str, *, limit: int = 100) -> list[ReleaseCandidate]:
        """Search the e-book categories on the indexers that offer them: one MyAnonamouse
        indexer and, if Usenet is switched on, the Usenet indexers."""
        ...

    async def aclose(self) -> None:
        """Release the HTTP connections. The adapter cannot be used afterwards."""
        ...
