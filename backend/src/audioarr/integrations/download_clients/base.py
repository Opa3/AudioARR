"""Interface for download clients."""

from collections.abc import Sequence
from enum import StrEnum
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, Field

from audioarr.integrations.base import ConnectionTestResult, ServiceMessage


class InvalidDownloadIdError(ValueError):
    """A client id the client cannot have handed out. The adapter refuses it before it sends a
    delete or any other call that would take it for something else (a list, ``all``)."""


class DownloadState(StrEnum):
    QUEUED = "queued"
    DOWNLOADING = "downloading"
    STALLED = "stalled"
    PAUSED = "paused"
    CHECKING = "checking"
    SEEDING = "seeding"
    """Download complete, files are final and still being seeded."""
    COMPLETED = "completed"
    """Download complete and no longer seeding."""
    ERROR = "error"
    MISSING = "missing"
    """The client does not know this download any more."""


class ConnectionStatus(StrEnum):
    """Whether the client reaches the network, as its status bar shows it."""

    CONNECTED = "connected"
    FIREWALLED = "firewalled"
    """Reaches peers, but peers cannot reach it. Downloads still run, often slower."""
    DISCONNECTED = "disconnected"
    """No network, for example because the VPN in front of the client is down."""
    UNKNOWN = "unknown"


class ClientCategory(BaseModel):
    """A category the client has, with the folder it saves into (the setup check)."""

    name: str
    save_path: str | None = None
    """The folder of the category as the client sees it. ``None``: the client decides."""


class AddDownload(BaseModel):
    source: str
    """URL of a torrent file or a magnet link, for SABnzbd the URL of an NZB file."""
    torrent_file: bytes | None = None
    """The torrent file itself, already fetched (for example from MyAnonamouse with a
    freeleech wedge). The client then does not fetch ``source``."""
    category: str
    name: str | None = None
    """Name of the download in clients that let the caller choose it (SABnzbd). Torrents keep
    the name the torrent file gives them."""
    save_path: str | None = None
    tags: list[str] = Field(default_factory=list)
    paused: bool = False
    seed_ratio_limit: float | None = Field(default=None, ge=0.0)
    """Stop seeding at this share ratio. ``None`` means no limit. Usenet clients ignore both
    seed limits."""
    seed_time_limit_minutes: int | None = Field(default=None, ge=0)
    """Stop seeding after this many minutes. ``None`` means no limit.

    With both limits unset the download is seeded forever, whatever the client's own default
    limits say.
    """


class DownloadStatus(BaseModel):
    client_id: str
    """Identifier in the client, for torrents the info hash, for SABnzbd the ``nzo_id``."""
    name: str
    state: DownloadState
    progress: float = Field(ge=0.0, le=1.0)
    size_bytes: int | None = None
    category: str | None = None
    save_path: str | None = None
    content_path: str | None = None
    """Path of the downloaded file or folder as the client sees it."""
    ratio: float | None = None
    downloaded_bytes: int | None = None
    """Bytes the client received for this download so far, what had to be fetched again
    included. ``None``: the client does not say."""
    uploaded_bytes: int | None = None
    """Bytes the client sent to others. ``None``: the client does not say, or does not seed."""
    seeding_seconds: int | None = None
    ratio_limit: float | None = None
    """The share ratio at which the client stops seeding this download. ``None``: no limit of
    its own (no limit, or the client's global one)."""
    eta_seconds: int | None = None
    error: str | None = None


@runtime_checkable
class DownloadClient(Protocol):
    """A download client, seen through one category.

    AudioARR shares the client with other applications and with downloads added by hand. Every
    method that reads or changes downloads therefore takes the category AudioARR owns and must
    not see or touch anything outside of it. An empty category is never valid.
    """

    name: str

    async def test(self) -> ConnectionTestResult: ...

    async def health(self) -> list[ServiceMessage]:
        """What the service reports about itself, in its words (the system page). Empty: the
        service has nothing to say. Raises ``IntegrationError`` if it cannot be asked."""
        ...

    async def ensure_category(self, category: str, save_path: str | None = None) -> None:
        """Create the category, or point it at ``save_path`` if it exists with another folder.

        ``save_path`` is the folder as the client sees it.
        """
        ...

    async def list_categories(self) -> list[ClientCategory]:
        """The categories the client has, with their folders. Only the categories themselves:
        nothing about the downloads in them."""
        ...

    async def categories_of(self, client_ids: Sequence[str]) -> dict[str, str]:
        """In which category each of these downloads is, whatever it is.

        For the downloads AudioARR started itself and knows by their ``client_id``, to find
        those that someone moved to another category. Ids the client does not know are left
        out; a download without a category answers ``""``. Never lists anything else.
        """
        ...

    async def find(self, client_ids: Sequence[str]) -> dict[str, DownloadStatus]:
        """Status of these downloads of AudioARR's own, in whatever category they are.

        For downloads that are not in their category any more: the category setting was
        changed, or someone moved them. Ids the client does not know are left out. Never lists
        anything else.
        """
        ...

    async def add(self, download: AddDownload) -> str:
        """Add a download and return its ``client_id``.

        Adding a download that already exists in ``download.category`` changes nothing and
        returns the existing ``client_id``.
        """
        ...

    async def get(self, client_id: str, *, category: str) -> DownloadStatus | None:
        """Status of one download, or ``None`` if it does not exist in ``category``."""
        ...

    async def list(self, *, category: str) -> list[DownloadStatus]:
        """Only downloads of the given category. AudioARR never looks at foreign downloads."""
        ...

    async def remove(self, client_id: str, *, category: str, delete_files: bool) -> None:
        """Remove a download. Does nothing if it does not exist in ``category``."""
        ...

    async def set_share_limits(
        self,
        client_id: str,
        *,
        category: str,
        ratio_limit: float | None,
        seed_time_limit_minutes: int | None,
    ) -> None:
        """Change when the client stops seeding a download. ``None`` means no limit.

        Does nothing if the download does not exist in ``category``, or if the client does not
        seed (SABnzbd).
        """
        ...

    async def pause(self, client_id: str, *, category: str) -> None:
        """Stop a download until ``resume``. Does nothing if it does not exist in ``category``.
        A torrent that is complete would stop seeding: callers leave those alone."""
        ...

    async def resume(self, client_id: str, *, category: str) -> None:
        """Start a stopped download again. Does nothing if it does not exist in ``category``."""
        ...

    async def connection_status(self) -> ConnectionStatus:
        """Whether the client itself reaches the network (peers and trackers, news servers)."""
        ...

    async def aclose(self) -> None:
        """Release the HTTP connections. The adapter cannot be used afterwards."""
        ...
