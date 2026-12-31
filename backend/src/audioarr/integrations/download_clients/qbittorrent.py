"""qBittorrent adapter (WebAPI v2).

Written against qBittorrent 5.2 (WebAPI 2.14) and tolerant of the older answers of 4.x and 5.0.

Two ways to authenticate:

* API key (qBittorrent 5.2.0 / WebAPI 2.14.1 and newer): sent as ``Authorization: Bearer`` with
  every request, no session.
* Username and password: cookie session via ``auth/login``. The session is renewed on its own
  when qBittorrent answers 401/403, for example after it restarted or the session timed out.

Without either, requests are sent unauthenticated, which works when qBittorrent is set to
bypass authentication for AudioARR's address.
"""

import asyncio
import logging
import re
from collections.abc import Sequence
from time import monotonic
from typing import Any, Self
from urllib.parse import urljoin

import httpx
from pydantic import BaseModel, TypeAdapter, ValidationError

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
)
from audioarr.integrations.download_clients.torrent_file import (
    info_hash_from_magnet,
    info_hash_from_torrent,
    is_magnet,
)
from audioarr.integrations.http import build_client, request
from audioarr.logging import register_secret

logger = logging.getLogger(__name__)

SYSTEM = "qBittorrent"
SOURCE_SYSTEM = "Torrent source"

API_KEY_MIN_VERSION = "5.2.0"

_HASHES_PER_CALL = 40
"""Info hashes asked for in one call (``categories_of``); the address stays short."""

LOGIN_COOLDOWN_SECONDS = 300.0
"""After a rejected login, wait this long before trying again.

qBittorrent bans an address after a few failed logins in a row. Without the pause a wrong
password plus a polling job would get AudioARR banned within minutes.
"""

_MAX_SOURCE_REDIRECTS = 5
_REDIRECT_STATUS = frozenset({301, 302, 303, 307, 308})
_INFINITE_ETA = 8_640_000
_UNLIMITED = "-1"
_CLIENT_ID = re.compile(r"[0-9a-fA-F]{40}|[0-9a-fA-F]{64}")
_VERSION = re.compile(r"v?(\d+(?:\.\d+)+\S*)")

_STATES: dict[str, DownloadState] = {
    # Still downloading
    "allocating": DownloadState.DOWNLOADING,
    "downloading": DownloadState.DOWNLOADING,
    "forcedDL": DownloadState.DOWNLOADING,
    "metaDL": DownloadState.DOWNLOADING,
    "forcedMetaDL": DownloadState.DOWNLOADING,
    "stalledDL": DownloadState.STALLED,
    "queuedDL": DownloadState.QUEUED,
    "stoppedDL": DownloadState.PAUSED,
    "pausedDL": DownloadState.PAUSED,  # name before qBittorrent 5.0
    # Busy with the files, so they must not be imported yet
    "checkingDL": DownloadState.CHECKING,
    "checkingUP": DownloadState.CHECKING,
    "checkingResumeData": DownloadState.CHECKING,
    "moving": DownloadState.CHECKING,
    # Complete, files are final
    "uploading": DownloadState.SEEDING,
    "forcedUP": DownloadState.SEEDING,
    "stalledUP": DownloadState.SEEDING,
    "queuedUP": DownloadState.SEEDING,
    "stoppedUP": DownloadState.COMPLETED,
    "pausedUP": DownloadState.COMPLETED,  # name before qBittorrent 5.0
    # Broken
    "error": DownloadState.ERROR,
    "missingFiles": DownloadState.ERROR,
    "unknown": DownloadState.ERROR,
}

_STATE_ERRORS: dict[str, str] = {
    "error": "Näheres zum Torrent steht in qBittorrent",
    "missingFiles": "die Dateien des Torrents fehlen im Download-Ordner",
    "unknown": "qBittorrent kennt den Zustand dieses Torrents nicht",
}


def map_state(state: str) -> DownloadState:
    """Translate a qBittorrent torrent state. States this adapter does not know are errors."""
    return _STATES.get(state, DownloadState.ERROR)


class _Torrent(BaseModel):
    """The fields of one ``torrents/info`` entry that AudioARR uses."""

    hash: str
    name: str = ""
    state: str = "unknown"
    progress: float = 0.0
    size: int | None = None
    category: str = ""
    save_path: str | None = None
    content_path: str | None = None
    ratio: float | None = None
    downloaded: int | None = None
    uploaded: int | None = None
    seeding_time: int | None = None
    ratio_limit: float | None = None
    eta: int | None = None
    # What qBittorrent does at a share limit, from 5.2 / 5.3. Only ever sent back as it came.
    share_limit_action: Any = None
    share_limits_mode: Any = None


type _Torrents = list[_Torrent]
_TORRENTS: TypeAdapter[_Torrents] = TypeAdapter(list[_Torrent])


def _share_setting(value: object) -> str:
    """A torrent's own share limit action or mode; "Default" follows qBittorrent's settings."""
    return value if isinstance(value, str) and value else "Default"


def _counter(value: int | None) -> int | None:
    """A byte counter of qBittorrent; it answers -1 for what it does not know."""
    return value if value is not None and value >= 0 else None


def to_status(torrent: _Torrent) -> DownloadStatus:
    state = map_state(torrent.state)
    error: str | None = None
    if state is DownloadState.ERROR:
        error = _STATE_ERRORS.get(torrent.state, f"Unknown qBittorrent state: {torrent.state}")

    eta: int | None = None
    if (
        state in (DownloadState.DOWNLOADING, DownloadState.STALLED)
        and torrent.eta is not None
        and 0 <= torrent.eta < _INFINITE_ETA
    ):
        eta = torrent.eta

    return DownloadStatus(
        client_id=torrent.hash.lower(),
        name=torrent.name,
        state=state,
        progress=min(max(torrent.progress, 0.0), 1.0),
        size_bytes=torrent.size if torrent.size is not None and torrent.size >= 0 else None,
        category=torrent.category or None,
        save_path=torrent.save_path or None,
        content_path=torrent.content_path or None,
        # qBittorrent reports -1 for an infinite ratio.
        ratio=torrent.ratio if torrent.ratio is not None and torrent.ratio >= 0 else None,
        downloaded_bytes=_counter(torrent.downloaded),
        uploaded_bytes=_counter(torrent.uploaded),
        seeding_seconds=(
            torrent.seeding_time
            if torrent.seeding_time is not None and torrent.seeding_time >= 0
            else None
        ),
        # -1: no limit, -2: the global limit of qBittorrent (not known here).
        ratio_limit=(
            torrent.ratio_limit
            if torrent.ratio_limit is not None and torrent.ratio_limit >= 0
            else None
        ),
        eta_seconds=eta,
        error=error,
    )


class QBittorrentClient:
    """`DownloadClient` for qBittorrent."""

    name: str = SYSTEM

    def __init__(
        self,
        base_url: str,
        *,
        api_key: str | None = None,
        username: str | None = None,
        password: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if api_key and (username or password):
            raise ValueError("Use either an API key or username and password, not both")
        if bool(username) != bool(password):
            raise ValueError("Username and password must be given together")

        register_secret(api_key)
        register_secret(password)

        self._api_key = api_key or None
        self._username = username or None
        self._password = password or None

        # qBittorrent's CSRF protection wants a Referer that matches the address it is called by.
        headers = {"Referer": base_url.rstrip("/")}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        self._client = build_client(base_url, headers=headers, transport=transport)
        # Torrent files are fetched with a separate client, so that neither the API key nor the
        # session cookie of qBittorrent is ever sent to an indexer.
        self._sources = build_client("", transport=transport)

        self._login_lock = asyncio.Lock()
        self._session_generation = 0
        self._login_rejected: IntegrationAuthError | None = None
        self._login_rejected_at = 0.0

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
            version_text = (await self._api("GET", "app/version")).text.strip()
            api_version = (await self._api("GET", "app/webapiVersion")).text.strip()
        except IntegrationAuthError as exc:
            message = str(exc)
            if self._api_key:
                message += f". API keys need qBittorrent {API_KEY_MIN_VERSION} or newer."
            return ConnectionTestResult.failed(exc, message=message)
        except IntegrationError as exc:
            return ConnectionTestResult.failed(exc)

        match = _VERSION.fullmatch(version_text)
        if match is None:
            return ConnectionTestResult(
                ok=False, message=f"{SYSTEM}: unter dieser Adresse antwortet kein qBittorrent"
            )
        return ConnectionTestResult(
            ok=True, message=f"WebAPI {api_version}", version=match.group(1)
        )

    async def ensure_category(self, category: str, save_path: str | None = None) -> None:
        _require_category(category)
        categories = await self._json("GET", "torrents/categories")
        if not isinstance(categories, dict):
            raise IntegrationResponseError(f"{SYSTEM}: unerwartete Kategorienliste")

        existing = categories.get(category)
        if existing is None:
            await self._api(
                "POST",
                "torrents/createCategory",
                data={"category": category, "savePath": save_path or ""},
            )
            logger.info("Created qBittorrent category %r", category)
            return

        current = existing.get("savePath") if isinstance(existing, dict) else None
        if save_path is not None and _strip_slash(current or "") != _strip_slash(save_path):
            await self._api(
                "POST",
                "torrents/editCategory",
                data={"category": category, "savePath": save_path},
            )
            logger.info("Changed the folder of qBittorrent category %r", category)

    async def list_categories(self) -> list[ClientCategory]:
        payload = await self._json("GET", "torrents/categories")
        if not isinstance(payload, dict):
            raise IntegrationResponseError(f"{SYSTEM}: unerwartete Kategorienliste")
        found: list[ClientCategory] = []
        for name, entry in payload.items():
            save_path = entry.get("savePath") if isinstance(entry, dict) else None
            found.append(
                ClientCategory(name=str(name), save_path=str(save_path) if save_path else None)
            )
        return found

    async def categories_of(self, client_ids: Sequence[str]) -> dict[str, str]:
        return {torrent.hash.lower(): torrent.category for torrent in await self._own(client_ids)}

    async def find(self, client_ids: Sequence[str]) -> dict[str, DownloadStatus]:
        return {torrent.hash.lower(): to_status(torrent) for torrent in await self._own(client_ids)}

    async def _own(self, client_ids: Sequence[str]) -> _Torrents:
        """These torrents, in whatever category they are."""
        # Only info hashes AudioARR itself hands in: ``hashes`` also understands "all".
        wanted = list(dict.fromkeys(i.lower() for i in client_ids if _CLIENT_ID.fullmatch(i)))
        found: _Torrents = []
        for start in range(0, len(wanted), _HASHES_PER_CALL):
            batch = wanted[start : start + _HASHES_PER_CALL]
            payload = await self._json("GET", "torrents/info", params={"hashes": "|".join(batch)})
            try:
                torrents = _TORRENTS.validate_python(payload)
            except ValidationError as exc:
                raise IntegrationResponseError(f"{SYSTEM}: unerwartete Torrent-Liste") from exc
            found.extend(torrent for torrent in torrents if torrent.hash.lower() in batch)
        return found

    async def add(self, download: AddDownload) -> str:
        _require_category(download.category)

        source = download.source.strip()
        torrent_file: bytes | None = download.torrent_file
        if torrent_file is None and not is_magnet(source):
            fetched = await self._fetch_torrent(source)
            if isinstance(fetched, bytes):
                torrent_file = fetched
            else:
                source = fetched

        try:
            if torrent_file is not None:
                client_id = info_hash_from_torrent(torrent_file)
            else:
                client_id = info_hash_from_magnet(source)
        except ValueError as exc:
            raise IntegrationResponseError(
                f"{SOURCE_SYSTEM}: hat keinen gültigen Torrent geliefert"
            ) from exc

        if await self.get(client_id, category=download.category) is not None:
            return client_id

        fields = {
            "category": download.category,
            "stopped": _bool(download.paused),
            "paused": _bool(download.paused),  # name before qBittorrent 5.0
            "ratioLimit": _limit(download.seed_ratio_limit),
            "seedingTimeLimit": _limit(download.seed_time_limit_minutes),
            "inactiveSeedingTimeLimit": _UNLIMITED,
        }
        if download.tags:
            fields["tags"] = ",".join(download.tags)
        if download.save_path:
            # An explicit folder only counts when automatic torrent management is off.
            fields["savepath"] = download.save_path
            fields["autoTMM"] = "false"

        files: dict[str, tuple[str, bytes, str]] | None = None
        if torrent_file is not None:
            files = {"torrents": (f"{client_id}.torrent", torrent_file, "application/x-bittorrent")}
        else:
            fields["urls"] = source

        try:
            response = await self._api("POST", "torrents/add", data=fields, files=files)
        except IntegrationResponseError as exc:
            raise _rejected() from exc
        return _added_id(response, fallback=client_id)

    async def get(self, client_id: str, *, category: str) -> DownloadStatus | None:
        for torrent in await self._torrents(category, client_id=client_id):
            if torrent.hash.lower() == client_id.lower():
                return to_status(torrent)
        return None

    async def remove(self, client_id: str, *, category: str, delete_files: bool) -> None:
        if await self.get(client_id, category=category) is None:
            logger.info("Not removing a download that is not in category %r", category)
            return
        await self._api(
            "POST",
            "torrents/delete",
            data={"hashes": client_id.lower(), "deleteFiles": _bool(delete_files)},
        )

    async def set_share_limits(
        self,
        client_id: str,
        *,
        category: str,
        ratio_limit: float | None,
        seed_time_limit_minutes: int | None,
    ) -> None:
        torrents = await self._torrents(category, client_id=client_id)
        torrent = next((t for t in torrents if t.hash.lower() == client_id.lower()), None)
        if torrent is None:
            logger.info("Not changing a download that is not in category %r", category)
            return
        await self._api(
            "POST",
            "torrents/setShareLimits",
            data={
                "hashes": client_id.lower(),
                "ratioLimit": _limit(ratio_limit),
                "seedingTimeLimit": _limit(seed_time_limit_minutes),
                "inactiveSeedingTimeLimit": _UNLIMITED,
                # Required since qBittorrent 5.2 and 5.3. Older versions ignore them.
                "shareLimitAction": _share_setting(torrent.share_limit_action),
                "shareLimitsMode": _share_setting(torrent.share_limits_mode),
            },
        )

    async def pause(self, client_id: str, *, category: str) -> None:
        await self._switch(client_id, category, "stop", "pause")

    async def resume(self, client_id: str, *, category: str) -> None:
        await self._switch(client_id, category, "start", "resume")

    async def _switch(self, client_id: str, category: str, call: str, before_5: str) -> None:
        if await self.get(client_id, category=category) is None:
            logger.info("Not switching a download that is not in category %r", category)
            return
        data = {"hashes": client_id.lower()}
        try:
            await self._api("POST", f"torrents/{call}", data=data)
        except IntegrationResponseError as exc:
            if exc.status_code != 404:
                raise
            # Before qBittorrent 5.0 the endpoints were called "pause" and "resume".
            await self._api("POST", f"torrents/{before_5}", data=data)

    async def connection_status(self) -> ConnectionStatus:
        """``connection_status`` of ``transfer/info``: what the status bar of qBittorrent shows."""
        data = await self._json("GET", "transfer/info")
        value = data.get("connection_status") if isinstance(data, dict) else None
        try:
            return ConnectionStatus(str(value))
        except ValueError:
            return ConnectionStatus.UNKNOWN

    async def health(self) -> list[ServiceMessage]:
        """qBittorrent has no health check; its status bar is the one thing it reports."""
        status = await self.connection_status()
        if status is ConnectionStatus.DISCONNECTED:
            return [
                ServiceMessage(
                    level="error",
                    message="Keine Verbindung zum Netzwerk, Downloads stehen still "
                    "(VPN vor qBittorrent in Ordnung?)",
                )
            ]
        if status is ConnectionStatus.FIREWALLED:
            return [
                ServiceMessage(
                    level="warning",
                    message="Hinter einer Firewall: andere Teilnehmer erreichen qBittorrent "
                    "nicht, Downloads können langsamer sein",
                )
            ]
        return []

    # Keep ``list`` last: inside this class body its name shadows the builtin.
    async def list(self, *, category: str) -> list[DownloadStatus]:
        return [to_status(torrent) for torrent in await self._torrents(category)]

    # --- internals --------------------------------------------------------------------------

    async def _torrents(self, category: str, *, client_id: str | None = None) -> _Torrents:
        """Torrents of ``category``. The only place that reads torrents from qBittorrent."""
        _require_category(category)
        params = {"category": category}
        if client_id is not None:
            # ``hashes`` also understands "all" and "|"-separated lists. Never pass those on.
            if not _CLIENT_ID.fullmatch(client_id):
                raise ValueError("Not a torrent info hash")
            params["hashes"] = client_id.lower()

        payload = await self._json("GET", "torrents/info", params=params)
        try:
            torrents = _TORRENTS.validate_python(payload)
        except ValidationError as exc:
            raise IntegrationResponseError(f"{SYSTEM}: unerwartete Torrent-Liste") from exc
        # qBittorrent filters already. Checking again keeps a misbehaving server from handing
        # AudioARR a foreign download.
        return [torrent for torrent in torrents if torrent.category == category]

    async def _fetch_torrent(self, url: str) -> bytes | str:
        """Download a torrent file. Returns a magnet link if the URL redirects to one."""
        for _ in range(_MAX_SOURCE_REDIRECTS + 1):
            if not url.lower().startswith(("http://", "https://")):
                raise IntegrationResponseError(
                    f"{SOURCE_SYSTEM}: diese Art Link wird nicht unterstützt"
                )
            response = await request(self._sources, "GET", url, system=SOURCE_SYSTEM)
            if response.status_code not in _REDIRECT_STATUS:
                return response.content
            location = str(response.headers.get("location", "")).strip()
            if is_magnet(location):
                return location
            url = urljoin(url, location)
        raise IntegrationResponseError(f"{SOURCE_SYSTEM}: zu viele Weiterleitungen")

    async def _json(self, method: str, endpoint: str, **kwargs: Any) -> Any:
        response = await self._api(method, endpoint, **kwargs)
        try:
            return response.json()
        except ValueError as exc:
            raise IntegrationResponseError(f"{SYSTEM}: die Antwort ist kein gültiges JSON") from exc

    async def _api(self, method: str, endpoint: str, **kwargs: Any) -> httpx.Response:
        url = f"/api/v2/{endpoint}"
        if self._username is None:
            return await request(self._client, method, url, system=SYSTEM, **kwargs)

        generation = await self._session()
        try:
            return await request(self._client, method, url, system=SYSTEM, **kwargs)
        except IntegrationAuthError:
            # The session timed out or qBittorrent restarted: log in again and retry once.
            await self._session(stale=generation)
            return await request(self._client, method, url, system=SYSTEM, **kwargs)

    async def _session(self, stale: int | None = None) -> int:
        """Make sure there is a session newer than ``stale`` and return its generation.

        The generation keeps parallel requests that all hit an expired session from logging in
        once each.
        """
        async with self._login_lock:
            if self._session_generation == 0 or self._session_generation == stale:
                await self._login()
                self._session_generation += 1
            return self._session_generation

    async def _login(self) -> None:
        if (
            self._login_rejected is not None
            and monotonic() - self._login_rejected_at < LOGIN_COOLDOWN_SECONDS
        ):
            raise self._login_rejected

        self._client.cookies.clear()
        try:
            response = await request(
                self._client,
                "POST",
                "/api/v2/auth/login",
                system=SYSTEM,
                data={"username": self._username, "password": self._password},
            )
            # Before WebAPI 2.14 a wrong password is answered with 200 and this text.
            if response.text.strip() == "Fails.":
                raise IntegrationAuthError(f"{SYSTEM}: Benutzername oder Passwort abgelehnt")
        except IntegrationAuthError as exc:
            self._login_rejected = exc
            self._login_rejected_at = monotonic()
            raise

        self._login_rejected = None
        for cookie in self._client.cookies.jar:
            register_secret(cookie.value)


def _require_category(category: str) -> None:
    # For qBittorrent an empty category means "torrents without category", which are never ours.
    if not category.strip():
        raise ValueError("A category is required")


def _added_id(response: httpx.Response, *, fallback: str) -> str:
    try:
        body = response.json()
    except ValueError:
        body = None

    if isinstance(body, dict):  # WebAPI 2.14 and newer
        added = body.get("added_torrent_ids")
        if isinstance(added, list) and added and isinstance(added[0], str):
            return added[0].lower()
        if body.get("failure_count") and not body.get("pending_count"):
            raise _rejected()
        return fallback

    if response.text.strip() == "Fails.":
        raise _rejected()
    return fallback


def _rejected() -> IntegrationResponseError:
    return IntegrationResponseError(
        f"{SYSTEM}: der Torrent wurde nicht angenommen. Er ist ungültig oder liegt schon außerhalb "
        "der Kategorie."
    )


def _bool(value: bool) -> str:
    return "true" if value else "false"


def _limit(value: float | None) -> str:
    return _UNLIMITED if value is None else str(value)


def _strip_slash(path: str) -> str:
    return path.rstrip("/") or path
