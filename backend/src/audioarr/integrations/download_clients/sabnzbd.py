"""SABnzbd adapter, the Usenet download client (AP-048).

Written against SABnzbd 4.5 and 5.1. The API has kept these calls and fields since 3.x (the
job ids changed: ``SABnzbd_nzo_…`` before, a UUID in newer versions, both are accepted):

* ``mode=version`` (no key), ``mode=queue``, ``mode=history`` (both filter by ``cat`` and
  ``nzo_ids``), ``mode=queue&name=delete|pause|resume``, ``mode=history&name=delete``,
  ``mode=addfile``, ``mode=get_config`` and ``mode=set_config`` for the category,
  ``mode=fullstatus`` for the news servers.
* The API key goes into the query string (``apikey``): SABnzbd reads no header. A wrong key is
  answered with HTTP 403. httpx logs request URLs only at INFO, which AudioARR switches off.

A job lives in the queue while it downloads and in the history from post-processing on. The
history keeps finished and failed jobs until they are deleted.

The NZB file is fetched by AudioARR and uploaded (``mode=addfile``), as Sonarr does: SABnzbd
then needs no route to Prowlarr, and the link with Prowlarr's API key never lands in SABnzbd's
history. The NZB is fetched with a separate HTTP client, so the SABnzbd key never reaches an
indexer.

Deleting a finished job with ``del_files`` only removes SABnzbd's unfinished files, never the
folder of a completed download. AudioARR removes that folder itself after the import
(``core/downloads.py``).
"""

import logging
import posixpath
import re
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, Self
from urllib.parse import urljoin

import httpx
from pydantic import BaseModel, ConfigDict, TypeAdapter, ValidationError, field_validator

from audioarr.integrations.base import (
    ConnectionTestResult,
    IntegrationAuthError,
    IntegrationError,
    IntegrationResponseError,
    ServiceMessage,
)
from audioarr.integrations.download_clients.base import (
    AddDownload,
    ClientCategory,
    ConnectionStatus,
    DownloadState,
    DownloadStatus,
    InvalidDownloadIdError,
)
from audioarr.integrations.http import build_client, request
from audioarr.logging import redact, register_secret

logger = logging.getLogger(__name__)

SYSTEM = "SABnzbd"
SOURCE_SYSTEM = "NZB source"

HISTORY_LIMIT = 1000
_IDS_PER_CALL = 40
"""Job ids asked for in one call (``categories_of``)."""
"""History entries read per poll. AudioARR's own jobs leave the history after the import."""
WARNINGS_SHOWN = 5
WARNINGS_FOR = timedelta(days=7)
"""SABnzbd keeps its warnings until somebody clears them; older ones are not news any more."""
PAUSED_PRIORITY = "-2"
_MAX_SOURCE_REDIRECTS = 5
_REDIRECT_STATUS = frozenset({301, 302, 303, 307, 308})
_MEBI = 1024 * 1024
_NZO_ID = re.compile(
    # Until SABnzbd 4.x: "SABnzbd_nzo_" and random characters. Newer versions hand out a UUID.
    r"SABnzbd_nzo_[A-Za-z0-9_-]+"
    r"|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
_UNSAFE_NAME = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')

QUEUE_STATES: dict[str, DownloadState] = {
    "Downloading": DownloadState.DOWNLOADING,
    "Fetching": DownloadState.DOWNLOADING,  # extra repair blocks
    "Queued": DownloadState.QUEUED,
    "Grabbing": DownloadState.QUEUED,  # fetching the NZB from a URL
    "Propagating": DownloadState.QUEUED,  # waits for the propagation delay
    "Paused": DownloadState.PAUSED,
    "Checking": DownloadState.CHECKING,  # pre-check
}
HISTORY_STATES: dict[str, DownloadState] = {
    "Completed": DownloadState.COMPLETED,
    "Failed": DownloadState.ERROR,
}
"""Any other history status is post-processing (verify, repair, unpack, move): the files are
not final yet."""


class _Slot(BaseModel):
    model_config = ConfigDict(extra="ignore")

    nzo_id: str
    status: str = ""

    @field_validator("status", mode="before")
    @classmethod
    def _text(cls, value: Any) -> str:
        return str(value or "")


class _QueueSlot(_Slot):
    filename: str = ""
    cat: str = ""
    mb: float = 0.0
    mbleft: float = 0.0
    timeleft: str = ""

    @field_validator("mb", "mbleft", mode="before")
    @classmethod
    def _number(cls, value: Any) -> float:
        try:
            return float(value)
        except (TypeError, ValueError):
            return 0.0

    @field_validator("filename", "cat", "timeleft", mode="before")
    @classmethod
    def _string(cls, value: Any) -> str:
        return str(value or "")


class _HistorySlot(_Slot):
    name: str = ""
    category: str = ""
    bytes: int = 0
    storage: str = ""
    path: str = ""
    fail_message: str = ""

    @field_validator("bytes", mode="before")
    @classmethod
    def _int(cls, value: Any) -> int:
        try:
            return int(value)
        except (TypeError, ValueError):
            return 0

    @field_validator("name", "category", "storage", "path", "fail_message", mode="before")
    @classmethod
    def _string(cls, value: Any) -> str:
        return str(value or "")


_QUEUE_SLOTS = TypeAdapter(list[_QueueSlot])
_HISTORY_SLOTS = TypeAdapter(list[_HistorySlot])


def queue_status(slot: _QueueSlot) -> DownloadStatus:
    progress = (slot.mb - slot.mbleft) / slot.mb if slot.mb > 0 else 0.0
    return DownloadStatus(
        client_id=slot.nzo_id,
        name=slot.filename,
        state=QUEUE_STATES.get(slot.status, DownloadState.QUEUED),
        progress=min(max(progress, 0.0), 1.0),
        size_bytes=round(slot.mb * _MEBI) or None,
        downloaded_bytes=round(max(slot.mb - slot.mbleft, 0.0) * _MEBI),
        category=slot.cat,
        eta_seconds=_seconds(slot.timeleft),
    )


def history_status(slot: _HistorySlot) -> DownloadStatus:
    state = HISTORY_STATES.get(slot.status, DownloadState.CHECKING)
    storage = slot.storage.rstrip("/") or None
    error = None
    if state is DownloadState.ERROR:
        error = slot.fail_message.strip() or "der Download ist fehlgeschlagen"
    return DownloadStatus(
        client_id=slot.nzo_id,
        name=slot.name,
        state=state,
        progress=0.0 if state is DownloadState.ERROR else 1.0,
        size_bytes=slot.bytes or None,
        # "bytes" in SABnzbd's history is what it downloaded, for a failed job too.
        downloaded_bytes=slot.bytes or None,
        category=slot.category,
        save_path=posixpath.dirname(storage) if storage else None,
        content_path=storage,
        error=error,
    )


def job_name(name: str) -> str:
    """A name SABnzbd keeps as it is: no path separators or characters Windows forbids."""
    cleaned = _UNSAFE_NAME.sub(" ", name)
    return " ".join(cleaned.split()).strip(" .")[:200]


class SabnzbdClient:
    """``DownloadClient`` for SABnzbd."""

    name: str = SYSTEM

    def __init__(
        self, base_url: str, api_key: str, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        register_secret(api_key)
        self._api_key = api_key
        self._client = build_client(base_url, transport=transport)
        self._sources = build_client("", transport=transport)

    async def aclose(self) -> None:
        await self._client.aclose()
        await self._sources.aclose()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()

    # --- DownloadClient ---------------------------------------------------------------------

    async def test(self) -> ConnectionTestResult:
        try:
            version = await self._api("version")
            # ``version`` needs no key: the queue shows whether the key is the API key.
            await self._api("queue", limit="1")
        except IntegrationAuthError as exc:
            return ConnectionTestResult.failed(
                exc, message=f"{exc}. Nimm den API-Key aus Config → General, nicht den NZB-Key."
            )
        except IntegrationError as exc:
            return ConnectionTestResult.failed(exc)
        text = version.get("version") if isinstance(version, dict) else None
        if not isinstance(text, str) or not text.strip():
            return ConnectionTestResult(
                ok=False, message=f"{SYSTEM}: unter dieser Adresse antwortet kein SABnzbd"
            )
        return ConnectionTestResult(ok=True, message="API-Key angenommen", version=text.strip())

    async def ensure_category(self, category: str, save_path: str | None = None) -> None:
        name = _category(category)
        payload = await self._api("get_config", section="categories", keyword=name)
        existing = _category_entry(payload, name)
        wanted = save_path or name
        if existing is None:
            await self._api("set_config", section="categories", keyword=name, dir=wanted)
            logger.info("Created SABnzbd category %r", name)
            return
        current = str(existing.get("dir") or "")
        if save_path is not None and current.rstrip("/") != save_path.rstrip("/"):
            await self._api("set_config", section="categories", keyword=name, dir=save_path)
            logger.info("Changed the folder of SABnzbd category %r", name)

    async def list_categories(self) -> list[ClientCategory]:
        payload = await self._api("get_config", section="categories")
        config = payload.get("config") if isinstance(payload, dict) else None
        entries = config.get("categories") if isinstance(config, dict) else None
        if isinstance(entries, dict):
            entries = [entries]
        if not isinstance(entries, list):
            raise IntegrationResponseError(f"{SYSTEM}: unerwartete Kategorienliste")
        found: list[ClientCategory] = []
        for entry in entries:
            name = str(entry.get("name", "")).strip() if isinstance(entry, dict) else ""
            if not name or name == "*":  # "*" is the default category, nobody's own
                continue
            folder = str(entry.get("dir") or "").strip()
            found.append(ClientCategory(name=name, save_path=folder or None))
        return found

    async def categories_of(self, client_ids: Sequence[str]) -> dict[str, str]:
        return {
            job_id: (status.category or "").lower()
            for job_id, status in (await self.find(client_ids)).items()
        }

    async def find(self, client_ids: Sequence[str]) -> dict[str, DownloadStatus]:
        # Only job ids AudioARR itself hands in: the ids are passed on as a list.
        wanted = list(dict.fromkeys(i for i in client_ids if _NZO_ID.fullmatch(i)))
        found: dict[str, DownloadStatus] = {}
        for start in range(0, len(wanted), _IDS_PER_CALL):
            batch = ",".join(wanted[start : start + _IDS_PER_CALL])
            history = await self._api(
                "history", query={"nzo_ids": batch, "limit": str(_IDS_PER_CALL)}
            )
            history_slots = history.get("history") if isinstance(history, dict) else None
            try:
                slots = _HISTORY_SLOTS.validate_python(
                    history_slots.get("slots") or [] if isinstance(history_slots, dict) else None
                )
            except ValidationError as exc:
                raise IntegrationResponseError(f"{SYSTEM}: unerwarteter Verlauf") from exc
            for slot in slots:
                if slot.nzo_id in wanted:
                    found[slot.nzo_id] = history_status(slot)
            queue = await self._api("queue", query={"nzo_ids": batch, "limit": "0"})
            queue_body = queue.get("queue") if isinstance(queue, dict) else None
            try:
                queued = _QUEUE_SLOTS.validate_python(
                    queue_body.get("slots") or [] if isinstance(queue_body, dict) else None
                )
            except ValidationError as exc:
                raise IntegrationResponseError(f"{SYSTEM}: unerwartete Warteschlange") from exc
            for waiting in queued:
                if waiting.nzo_id in wanted:
                    found.setdefault(waiting.nzo_id, queue_status(waiting))
        return found

    async def add(self, download: AddDownload) -> str:
        category = _category(download.category)
        name = job_name(download.name or "")
        if name:
            existing = await self._find(name, category)
            if existing is not None:
                return existing

        nzb = await self._fetch_nzb(download.source.strip())
        params = {"cat": category}
        if name:
            params["nzbname"] = name
        if download.paused:
            params["priority"] = PAUSED_PRIORITY
        payload = await self._api(
            "addfile",
            method="POST",
            check=False,
            files={"name": (f"{name or 'audioarr'}.nzb", nzb, "application/x-nzb")},
            query=params,
        )
        ids = payload.get("nzo_ids") if isinstance(payload, dict) else None
        if not isinstance(ids, list) or not ids or not isinstance(ids[0], str):
            raise IntegrationResponseError(f"{SYSTEM}: die NZB wurde nicht angenommen")
        return ids[0]

    async def get(self, client_id: str, *, category: str) -> DownloadStatus | None:
        found = await self._locate(client_id, category)
        return found[1] if found is not None else None

    async def remove(self, client_id: str, *, category: str, delete_files: bool) -> None:
        found = await self._locate(client_id, category)
        if found is None:
            logger.info("Not removing a job that is not in category %r", category)
            return
        files = "1" if delete_files else "0"
        if found[0] == "queue":
            await self._api("queue", check=False, name="delete", value=client_id, del_files=files)
        else:
            # Also stops a job in post-processing. ``archive=0``: really gone, not archived.
            await self._api("history", name="delete", value=client_id, del_files=files, archive="0")

    async def set_share_limits(
        self,
        client_id: str,
        *,
        category: str,
        ratio_limit: float | None,
        seed_time_limit_minutes: int | None,
    ) -> None:
        """Nothing to do: Usenet downloads are not seeded."""

    async def pause(self, client_id: str, *, category: str) -> None:
        """Pause one job of the queue. One in post-processing or done cannot be paused."""
        await self._switch("pause", client_id, category)

    async def resume(self, client_id: str, *, category: str) -> None:
        await self._switch("resume", client_id, category)

    async def _switch(self, action: str, client_id: str, category: str) -> None:
        found = await self._locate(client_id, category)
        if found is None or found[0] != "queue":
            logger.info("Not switching a job that is not in the queue of category %r", category)
            return
        await self._api("queue", check=False, name=action, value=client_id)

    async def connection_status(self) -> ConnectionStatus:
        """``disconnected`` when every active news server reports an error (VPN down,
        provider unreachable), as SABnzbd's status page shows it."""
        payload = await self._api("fullstatus", skip_dashboard="1")
        status = payload.get("status") if isinstance(payload, dict) else None
        servers = status.get("servers") if isinstance(status, dict) else None
        if not isinstance(servers, list):
            return ConnectionStatus.UNKNOWN
        active = [
            server for server in servers if isinstance(server, dict) and server.get("serveractive")
        ]
        if not active:
            return ConnectionStatus.UNKNOWN
        if all(str(server.get("servererror") or "").strip() for server in active):
            return ConnectionStatus.DISCONNECTED
        return ConnectionStatus.CONNECTED

    async def health(self) -> list[ServiceMessage]:
        """The warnings and errors SABnzbd shows at the top of its page, newest first, and the
        news servers that report an error right now (``mode=warnings``, ``mode=fullstatus``)."""
        messages: list[ServiceMessage] = []
        status = await self._api("fullstatus", skip_dashboard="1")
        servers = status.get("status", {}).get("servers") if isinstance(status, dict) else None
        for server in servers if isinstance(servers, list) else []:
            if not isinstance(server, dict) or not server.get("serveractive"):
                continue
            name = _clean(server.get("servername")) or "?"
            if error := _clean(server.get("servererror")):
                messages.append(
                    ServiceMessage(level="error", message=f"Newsserver {name}: {error}")
                )
            elif warning := _clean(server.get("serverwarning")):
                messages.append(
                    ServiceMessage(level="warning", message=f"Newsserver {name}: {warning}")
                )
        payload = await self._api("warnings")
        entries = payload.get("warnings") if isinstance(payload, dict) else None
        now = datetime.now(UTC)
        recent: list[ServiceMessage] = []
        for entry in entries if isinstance(entries, list) else []:
            if not isinstance(entry, dict) or not (text := _clean(entry.get("text"))):
                continue
            moment = _moment(entry.get("time"))
            if moment is not None and now - moment > WARNINGS_FOR:
                continue
            level = str(entry.get("type") or "").upper()
            recent.append(
                ServiceMessage(
                    level="error" if level in {"ERROR", "CRITICAL"} else "warning",
                    message=text,
                    at=moment,
                )
            )
        recent.sort(
            key=lambda message: message.at or datetime.min.replace(tzinfo=UTC), reverse=True
        )
        return [*messages, *recent[:WARNINGS_SHOWN]]

    # --- internals --------------------------------------------------------------------------

    async def _queue(self, category: str, *, nzo_ids: str | None = None) -> list[_QueueSlot]:
        params = {"cat": category, "limit": "0"}
        if nzo_ids is not None:
            params["nzo_ids"] = nzo_ids
        payload = await self._api("queue", query=params)
        queue = payload.get("queue") if isinstance(payload, dict) else None
        try:
            slots = _QUEUE_SLOTS.validate_python(
                queue.get("slots") or [] if isinstance(queue, dict) else None
            )
        except ValidationError as exc:
            raise IntegrationResponseError(f"{SYSTEM}: unerwartete Warteschlange") from exc
        # SABnzbd filters already. Checking again keeps a foreign job out.
        return [slot for slot in slots if slot.cat.lower() == category]

    async def _history(self, category: str, *, nzo_ids: str | None = None) -> list[_HistorySlot]:
        params = {"cat": category, "category": category, "limit": str(HISTORY_LIMIT)}
        if nzo_ids is not None:
            params["nzo_ids"] = nzo_ids
        payload = await self._api("history", query=params)
        history = payload.get("history") if isinstance(payload, dict) else None
        try:
            slots = _HISTORY_SLOTS.validate_python(
                history.get("slots") or [] if isinstance(history, dict) else None
            )
        except ValidationError as exc:
            raise IntegrationResponseError(f"{SYSTEM}: unerwarteter Verlauf") from exc
        return [slot for slot in slots if slot.category.lower() == category]

    async def _locate(self, client_id: str, category: str) -> tuple[str, DownloadStatus] | None:
        """Where the job is (``queue`` or ``history``) and its status."""
        if not _NZO_ID.fullmatch(client_id):
            # ``value`` of the delete calls also understands "all" and lists. Never pass those.
            raise InvalidDownloadIdError("Not a SABnzbd job id")
        wanted = _category(category)
        for slot in await self._history(wanted, nzo_ids=client_id):
            if slot.nzo_id == client_id:
                return "history", history_status(slot)
        for queued in await self._queue(wanted, nzo_ids=client_id):
            if queued.nzo_id == client_id:
                return "queue", queue_status(queued)
        return None

    async def _find(self, name: str, category: str) -> str | None:
        """A job of ``category`` with this name that has not failed, so a repeated add of the
        same release does not download it twice."""
        for slot in await self._history(category):
            if slot.name == name and slot.status != "Failed":
                return slot.nzo_id
        for queued in await self._queue(category):
            if queued.filename == name:
                return queued.nzo_id
        return None

    async def _fetch_nzb(self, url: str) -> bytes:
        for _ in range(_MAX_SOURCE_REDIRECTS + 1):
            if not url.lower().startswith(("http://", "https://")):
                raise IntegrationResponseError(
                    f"{SOURCE_SYSTEM}: diese Art Link wird nicht unterstützt"
                )
            response = await request(self._sources, "GET", url, system=SOURCE_SYSTEM)
            if response.status_code not in _REDIRECT_STATUS:
                if not _looks_like_nzb(response.content):
                    raise IntegrationResponseError(
                        f"{SOURCE_SYSTEM}: hat keine NZB-Datei geliefert"
                    )
                return response.content
            url = urljoin(url, str(response.headers.get("location", "")).strip())
        raise IntegrationResponseError(f"{SOURCE_SYSTEM}: zu viele Weiterleitungen")

    async def _api(
        self,
        mode: str,
        *,
        method: str = "GET",
        check: bool = True,
        files: dict[str, tuple[str, bytes, str]] | None = None,
        query: dict[str, str] | None = None,
        **params: str,
    ) -> Any:
        """Call the API. ``check``: an answer with ``status: false`` raises (calls that answer
        with a status of their own check it themselves)."""
        everything = {
            "mode": mode,
            "output": "json",
            "apikey": self._api_key,
            **(query or {}),
            **params,
        }
        response = await request(
            self._client, method, "/api", system=SYSTEM, params=everything, files=files
        )
        text = response.text.strip()
        if text.lower().startswith("api key"):
            # Older versions answer a wrong key with 200 and plain text.
            raise IntegrationAuthError(f"{SYSTEM}: Zugriff verweigert ({text})")
        try:
            payload = response.json()
        except ValueError as exc:
            raise IntegrationResponseError(f"{SYSTEM}: die Antwort ist kein gültiges JSON") from exc
        error = payload.get("error") if isinstance(payload, dict) else None
        if isinstance(error, str) and "api key" in error.lower():
            raise IntegrationAuthError(f"{SYSTEM}: Zugriff verweigert ({error})")
        if check and isinstance(payload, dict) and payload.get("status") is False:
            raise IntegrationResponseError(f"{SYSTEM}: {error or 'Anfrage abgelehnt'}")
        return payload

    # Keep ``list`` last: inside this class body its name shadows the builtin.
    async def list(self, *, category: str) -> list[DownloadStatus]:
        wanted = _category(category)
        statuses = {slot.nzo_id: history_status(slot) for slot in await self._history(wanted)}
        for queued in await self._queue(wanted):
            # A job moving to post-processing can show up in both lists for a moment.
            statuses.setdefault(queued.nzo_id, queue_status(queued))
        return [*statuses.values()]


def _category(category: str) -> str:
    # SABnzbd stores category names in lower case. An empty one would be "*", the default.
    name = category.strip().lower()
    if not name or name in ("*", "none", "default"):
        raise ValueError("A category is required")
    return name


def _category_entry(payload: Any, name: str) -> dict[str, Any] | None:
    config = payload.get("config") if isinstance(payload, dict) else None
    categories = config.get("categories") if isinstance(config, dict) else None
    if isinstance(categories, dict):
        categories = [categories]
    if not isinstance(categories, list):
        return None
    for entry in categories:
        if isinstance(entry, dict) and str(entry.get("name", "")).lower() == name:
            return entry
    return None


def _looks_like_nzb(content: bytes) -> bool:
    head = content[:4096].lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    return head.startswith(b"<") and b"<nzb" in head


def _seconds(text: str) -> int | None:
    """``1:02:03`` or ``2:01:02:03`` (with days) as seconds. ``0:00:00`` means unknown."""
    parts = text.strip().split(":")
    try:
        numbers = [int(part) for part in parts]
    except ValueError:
        return None
    seconds = 0
    for factor, number in zip((1, 60, 3600, 86400), reversed(numbers), strict=False):
        seconds += factor * number
    return seconds or None


def _clean(value: object) -> str:
    """SABnzbd's words for people: one line, no known secret, bounded."""
    return redact(" ".join(str(value or "").split()))[:500]


def _moment(value: object) -> datetime | None:
    """A Unix time in seconds, as SABnzbd stamps its warnings."""
    try:
        return datetime.fromtimestamp(float(str(value)), tz=UTC)
    except (ValueError, OverflowError, OSError):
        return None
