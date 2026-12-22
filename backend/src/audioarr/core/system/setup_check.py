"""The check of the whole set-up on one click (docs/betrieb.md#einrichtung-prüfen).

``HealthChecks`` says whether a service answers. This looks at whether the pieces fit
together, which is where a first installation goes wrong: the connections, the categories in
the download clients and the folders. It never changes anything and never looks at a download
that is not AudioARR's own.

- **Connections**: every service asks once more, at once. Prowlarr has an indexer for
  audiobooks, Audiobookshelf has the library that was chosen.
- **Categories** (qBittorrent, SABnzbd): AudioARR's category is not the one of Radarr or
  Sonarr, and the downloads AudioARR started lie in it. Someone moving them to another
  category makes them vanish for AudioARR.
- **Paths**: the library folder exists and can be written to, the download folder is as
  AudioARR sees it, library and downloads are two different folders, the files of the downloads
  are found where the client says they are, and library and downloads lie on the same disk, so
  that a hardlink works.

Each part says ok, warning or error with a German sentence and, if it can, what to do. A part
that cannot be looked at is ``skipped`` with the reason. A part that fails by itself never
spoils the others.
"""

import asyncio
import logging
import os
import posixpath
import re
import shutil
from collections import Counter
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.connections import Adapters, NotConfiguredError
from audioarr.core.downloads import (
    CLIENT_NAMES,
    COMPLETE_STAGES,
    QBITTORRENT,
    SABNZBD,
    ClientSetup,
    client_setup,
)
from audioarr.core.settings import AppSettings, SettingsStore, TransferMode
from audioarr.core.system.checks import Check, CheckStatus, HealthChecks
from audioarr.db.base import utcnow
from audioarr.db.models import Download, DownloadStage
from audioarr.integrations.base import IntegrationError
from audioarr.integrations.download_clients.base import ClientCategory, DownloadClient
from audioarr.integrations.download_clients.paths import is_inside

logger = logging.getLogger(__name__)

TIMEOUT = 20.0
"""Seconds a question to one service may take."""
GiB = 1024**3
LIBRARY_FREE_WARNING = 10 * GiB
"""Below this much free space in the library folder the check warns (as ``HealthChecks``)."""
MOST_DOWNLOADS = 300
"""Downloads whose category is looked up, the newest first."""
MOST_SAMPLES = 20
"""Complete downloads whose files are looked for."""
MOST_EXAMPLES = 5

RESERVED_CATEGORIES: dict[str, str] = {
    "radarr": "Radarr",
    "radarr-4k": "Radarr",
    "movies": "Radarr",
    "movie": "Radarr",
    "sonarr": "Sonarr",
    "tv-sonarr": "Sonarr",
    "tv": "Sonarr",
    "lidarr": "Lidarr",
    "music": "Lidarr",
    "readarr": "Readarr",
    "whisparr": "Whisparr",
    "prowlarr": "Prowlarr",
}
"""Category names the other *arr apps use out of the box. If AudioARR took one of them, it
would read the downloads of that app as its own (and the app theirs), see ``docs/betrieb.md``.
Compared in lower case."""


class Area(StrEnum):
    CONNECTIONS = "connections"
    CATEGORIES = "categories"
    PATHS = "paths"


@dataclass(frozen=True)
class Finding:
    id: str
    """Stable, for tests and the web UI: ``connection.prowlarr``, ``category.qbittorrent``,
    ``path.library``."""
    area: Area
    subject: str
    """What the line is about: ``Prowlarr``, ``qBittorrent: Kategorie``, ``Bibliothek``."""
    status: CheckStatus
    message: str
    """German sentence, shown as it is."""
    hint: str | None = None
    """What to do about it, if there is something."""
    link: str | None = None
    """Page of the web UI where it can be fixed."""
    examples: tuple[str, ...] = ()
    """Names of some of the downloads or folders concerned."""


_SEVERITY = {
    CheckStatus.SKIPPED: 0,
    CheckStatus.OK: 0,
    CheckStatus.WARNING: 1,
    CheckStatus.ERROR: 2,
}


@dataclass(frozen=True)
class SetupReport:
    checked_at: datetime
    findings: tuple[Finding, ...]

    @property
    def status(self) -> CheckStatus:
        worst = max((_SEVERITY[finding.status] for finding in self.findings), default=0)
        return {0: CheckStatus.OK, 1: CheckStatus.WARNING, 2: CheckStatus.ERROR}[worst]


@dataclass
class _Client:
    """One download client that is set up, with what the check found out about it."""

    key: str
    setup: ClientSetup
    reachable: bool
    adapter_name: str = field(init=False)

    def __post_init__(self) -> None:
        self.adapter_name = CLIENT_NAMES[self.key]


@dataclass
class SetupChecker:
    """Runs the set-up check. One run at a time; ``latest`` is the last result."""

    session_factory: async_sessionmaker[AsyncSession]
    settings_store: SettingsStore
    adapters: Adapters
    health: HealthChecks
    clock: Callable[[], datetime] = utcnow
    timeout: float = TIMEOUT
    _latest: SetupReport | None = field(default=None, init=False)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock, init=False)

    @property
    def latest(self) -> SetupReport | None:
        return self._latest

    async def run(self) -> SetupReport:
        """Check everything now. A second call waits for the first and gets a fresh run."""
        async with self._lock:
            settings = self.settings_store.current
            health = await self.health.report(force=True)
            checks = {check.name: check for check in health.checks}
            findings: list[Finding] = []
            findings += await self._connections(settings, checks)
            clients = _clients(settings, checks)
            findings += await self._categories(settings, clients)
            findings += await self._paths(settings, clients)
            self._latest = SetupReport(checked_at=self.clock(), findings=tuple(findings))
            return self._latest

    # ------------------------------------------------------------------------ connections

    async def _connections(self, settings: AppSettings, checks: dict[str, Check]) -> list[Finding]:
        found: list[Finding] = []
        required = {"prowlarr": True, "audiobookshelf": True}
        for name, subject in _SERVICES.items():
            check = checks.get(name)
            if check is None:
                continue
            found.append(_connection(name, subject, check, required=required.get(name, False)))
        clients = [checks.get("qbittorrent"), checks.get("sabnzbd")]
        if all(c is not None and c.status is CheckStatus.SKIPPED for c in clients):
            found.append(
                Finding(
                    "connection.download_client",
                    Area.CONNECTIONS,
                    "Download-Client",
                    CheckStatus.ERROR,
                    "Weder qBittorrent noch SABnzbd ist eingerichtet, AudioARR kann nichts laden.",
                    hint="Mindestens einen der beiden unter Einstellungen → Verbindungen "
                    "eintragen.",
                    link="/settings/connections#qbittorrent-title",
                )
            )
        found += await self._guard(
            "connection.prowlarr_indexers",
            Area.CONNECTIONS,
            "Indexer in Prowlarr",
            self._indexers(settings, checks.get("prowlarr")),
        )
        found += await self._guard(
            "connection.library",
            Area.CONNECTIONS,
            "Bibliothek in Audiobookshelf",
            self._abs_library(settings, checks.get("audiobookshelf")),
        )
        return found

    async def _indexers(self, settings: AppSettings, check: Check | None) -> list[Finding]:
        subject, link = "Indexer in Prowlarr", "/settings/connections#prowlarr-title"
        if check is None or check.status is not CheckStatus.OK:
            return [_not_checked("connection.prowlarr_indexers", Area.CONNECTIONS, subject)]
        indexer = self.adapters.indexer(settings.prowlarr)
        try:
            indexers = await asyncio.wait_for(indexer.list_indexers(), timeout=self.timeout)
        finally:
            await _close(indexer.aclose)
        usable = [i for i in indexers if i.enabled and i.supports_audiobooks]
        wanted = settings.prowlarr.indexer_id
        if wanted and not any(i.id == wanted for i in indexers):
            return [
                Finding(
                    "connection.prowlarr_indexers",
                    Area.CONNECTIONS,
                    subject,
                    CheckStatus.WARNING,
                    f"Der Indexer mit der Nummer {wanted} gibt es in Prowlarr nicht.",
                    hint="Die Nummer in den Einstellungen leeren (dann nimmt AudioARR den "
                    "besten) oder die richtige eintragen.",
                    link=link,
                )
            ]
        if not usable:
            return [
                Finding(
                    "connection.prowlarr_indexers",
                    Area.CONNECTIONS,
                    subject,
                    CheckStatus.ERROR,
                    "Prowlarr hat keinen eingeschalteten Indexer, der Hörbücher kennt.",
                    hint="In Prowlarr den Indexer für MyAnonamouse anlegen und einschalten.",
                    link=link,
                )
            ]
        names = ", ".join(i.name for i in sorted(usable, key=lambda i: i.priority)[:3])
        return [
            Finding(
                "connection.prowlarr_indexers",
                Area.CONNECTIONS,
                subject,
                CheckStatus.OK,
                f"{len(usable)} Indexer für Hörbücher: {names}.",
            )
        ]

    async def _abs_library(self, settings: AppSettings, check: Check | None) -> list[Finding]:
        subject, link = "Bibliothek in Audiobookshelf", "/settings/connections#audiobookshelf-title"
        if check is None or check.status is not CheckStatus.OK:
            return [_not_checked("connection.library", Area.CONNECTIONS, subject)]
        chosen = settings.audiobookshelf.library_id
        if not chosen:
            return [
                Finding(
                    "connection.library",
                    Area.CONNECTIONS,
                    subject,
                    CheckStatus.ERROR,
                    "Es ist keine Bibliothek ausgewählt, AudioARR weiß nicht, wohin die Bücher "
                    "gehören.",
                    hint="Unter Einstellungen → Verbindungen → Audiobookshelf die Bibliothek "
                    "wählen.",
                    link=link,
                )
            ]
        library = self.adapters.library_target(settings.audiobookshelf)
        try:
            libraries = await asyncio.wait_for(library.list_libraries(), timeout=self.timeout)
        finally:
            await _close(library.aclose)
        match = next((lib for lib in libraries if lib.id == chosen), None)
        if match is None:
            return [
                Finding(
                    "connection.library",
                    Area.CONNECTIONS,
                    subject,
                    CheckStatus.ERROR,
                    "Die gewählte Bibliothek gibt es in Audiobookshelf nicht (mehr).",
                    hint="Die Bibliothek unter Einstellungen → Verbindungen neu wählen.",
                    link=link,
                )
            ]
        if match.media_type != "book":
            return [
                Finding(
                    "connection.library",
                    Area.CONNECTIONS,
                    subject,
                    CheckStatus.ERROR,
                    f"„{match.name}“ ist keine Bibliothek für Bücher.",
                    hint="Eine Hörbuch-Bibliothek wählen, keine für Podcasts.",
                    link=link,
                )
            ]
        folders = ", ".join(match.folders) or "ohne Ordner"
        return [
            Finding(
                "connection.library",
                Area.CONNECTIONS,
                subject,
                CheckStatus.OK,
                f"„{match.name}“ ({folders}).",
            )
        ]

    # -------------------------------------------------------------------------- categories

    async def _categories(self, settings: AppSettings, clients: list[_Client]) -> list[Finding]:
        found: list[Finding] = []
        for client in clients:
            subject = f"{client.adapter_name}: Kategorie"
            if not client.reachable:
                found.append(
                    _not_checked(
                        f"category.{client.key}", Area.CATEGORIES, subject, "antwortet nicht"
                    )
                )
                continue
            found += await self._guard(
                f"category.{client.key}",
                Area.CATEGORIES,
                subject,
                self._category(settings, client),
            )
        return found

    async def _category(self, settings: AppSettings, client: _Client) -> list[Finding]:
        key, name = client.key, client.adapter_name
        subject = f"{name}: Kategorie"
        link = f"/settings/connections#{key}-title"
        adapter = self._download_client(settings, key)
        try:
            known = await asyncio.wait_for(adapter.list_categories(), timeout=self.timeout)
            moved = await self._moved(adapter, client)
        finally:
            await _close(adapter.aclose)

        found = [_category_finding(client, subject, link, known)]
        if moved is not None:
            found.append(moved)
        return found

    async def _moved(self, adapter: DownloadClient, client: _Client) -> Finding | None:
        """The downloads AudioARR started that lie in another category of the client."""
        async with self.session_factory() as session:
            rows = list(
                await session.scalars(
                    select(Download)
                    .where(
                        Download.client == client.key,
                        Download.client_id.is_not(None),
                        Download.removed_at.is_(None),
                        Download.stage.not_in((DownloadStage.PENDING, DownloadStage.REMOVED)),
                    )
                    .order_by(Download.id.desc())
                    .limit(MOST_DOWNLOADS)
                )
            )
        ids = [row.client_id for row in rows if row.client_id]
        if not ids:
            return None
        located = await asyncio.wait_for(adapter.categories_of(ids), timeout=self.timeout)
        if not located:
            return None  # the client does not know any of them: not a matter of categories
        wanted = client.setup.category
        elsewhere = {
            client_id: category
            for client_id, category in located.items()
            if _differs(category, wanted, client.key)
        }
        subject = f"{client.adapter_name}: Downloads von AudioARR"
        if not elsewhere:
            return Finding(
                f"category.{client.key}.moved",
                Area.CATEGORIES,
                subject,
                CheckStatus.OK,
                f"Der bekannte Download liegt in der Kategorie „{wanted}“."
                if len(located) == 1
                else f"Alle {len(located)} bekannten Downloads liegen in der Kategorie „{wanted}“.",
            )
        counts = Counter(category or "ohne Kategorie" for category in elsewhere.values())
        where = ", ".join(f"„{category}“ ({count})" for category, count in counts.most_common())
        names = [row.name for row in rows if row.client_id in elsewhere][:MOST_EXAMPLES]
        many = len(elsewhere)
        return Finding(
            f"category.{client.key}.moved",
            Area.CATEGORIES,
            subject,
            CheckStatus.ERROR,
            f"{many} {'Download' if many == 1 else 'Downloads'} von AudioARR "
            f"{'liegt' if many == 1 else 'liegen'} in {client.adapter_name} nicht in „{wanted}“, "
            f"sondern in {where}. AudioARR sieht sie dort nicht und meldet sie als verschwunden.",
            hint=f"In {client.adapter_name} die Downloads in die Kategorie „{wanted}“ verschieben. "
            "Bei automatischem Torrent-Management zieht der Client die Dateien dabei in den "
            "Ordner der neuen Kategorie um.",
            link=f"/settings/connections#{client.key}-title",
            examples=tuple(names),
        )

    def _download_client(self, settings: AppSettings, key: str) -> DownloadClient:
        if key == SABNZBD:
            return self.adapters.usenet_client(settings.sabnzbd)
        return self.adapters.download_client(settings.qbittorrent)

    # ------------------------------------------------------------------------------ paths

    async def _paths(self, settings: AppSettings, clients: list[_Client]) -> list[Finding]:
        samples = await self._samples(clients)
        found: list[Finding] = []
        found += await self._guard(
            "path.library",
            Area.PATHS,
            "Bibliothek",
            asyncio.to_thread(_library_folder, settings.library.root),
        )
        for client in clients:
            found += await self._guard(
                f"path.download.{client.key}",
                Area.PATHS,
                f"{client.adapter_name}: Download-Ordner",
                asyncio.to_thread(_download_folder, client),
            )
        found += await self._guard(
            "path.separate",
            Area.PATHS,
            "Bibliothek und Download-Ordner",
            asyncio.to_thread(_separate, settings.library.root, clients, samples),
        )
        found += await self._guard(
            "path.files",
            Area.PATHS,
            "Dateien der Downloads",
            asyncio.to_thread(_files_found, clients, samples),
        )
        found += await self._guard(
            "path.hardlink",
            Area.PATHS,
            "Hardlinks",
            asyncio.to_thread(
                _same_disk, settings.library.root, settings.library.transfer_mode, clients, samples
            ),
        )
        return found

    async def _samples(self, clients: list[_Client]) -> list["_Sample"]:
        """Complete downloads whose files should still be there, with the path AudioARR sees."""
        by_key = {client.key: client for client in clients}
        if not by_key:
            return []
        async with self.session_factory() as session:
            rows = list(
                await session.scalars(
                    select(Download)
                    .where(
                        Download.client.in_(by_key),
                        Download.stage.in_(COMPLETE_STAGES),
                        Download.content_path.is_not(None),
                        Download.removed_at.is_(None),
                    )
                    .order_by(Download.id.desc())
                    .limit(MOST_SAMPLES * 3)
                )
            )
        samples: list[_Sample] = []
        for row in rows:
            client = by_key[row.client]
            if client.key == SABNZBD and client.setup.remove_after_import:
                continue  # the folder is deleted after the import, nothing to find
            if row.content_path:
                samples.append(_Sample(client.key, row.name, client.setup.local(row.content_path)))
        return samples[:MOST_SAMPLES]

    # ------------------------------------------------------------------------------ helpers

    async def _guard(
        self, finding_id: str, area: Area, subject: str, work: Awaitable[list[Finding]]
    ) -> list[Finding]:
        """The findings of ``work``; if it fails, one finding that says so."""
        try:
            return await work
        except NotConfiguredError:
            return [_not_checked(finding_id, area, subject)]
        except TimeoutError:
            return [
                Finding(
                    finding_id,
                    area,
                    subject,
                    CheckStatus.WARNING,
                    f"Keine Antwort in {self.timeout:.0f} Sekunden, nicht geprüft.",
                )
            ]
        except IntegrationError as exc:
            return [
                Finding(finding_id, area, subject, CheckStatus.WARNING, f"Nicht geprüft: {exc}")
            ]
        except Exception:
            logger.exception("Set-up check %s failed", finding_id)
            return [
                Finding(
                    finding_id,
                    area,
                    subject,
                    CheckStatus.WARNING,
                    "Prüfung fehlgeschlagen, siehe Protokoll.",
                )
            ]


_SERVICES = {
    "prowlarr": "Prowlarr",
    "audiobookshelf": "Audiobookshelf",
    "qbittorrent": "qBittorrent",
    "sabnzbd": "SABnzbd",
    "searxng": "SearXNG (Websuche)",
    "filmarr": "Filmarr",
}
"""The services whose connection the check lists, in this order. MyAnonamouse is not one: its
check is about the account, not about the set-up."""


@dataclass(frozen=True)
class _Sample:
    """One complete download and where AudioARR looks for its files."""

    client: str
    name: str
    path: str


def _connection(name: str, subject: str, check: Check, *, required: bool) -> Finding:
    finding_id = f"connection.{name}"
    link = check.link
    if check.status is CheckStatus.SKIPPED:
        if required:
            return Finding(
                finding_id,
                Area.CONNECTIONS,
                subject,
                CheckStatus.ERROR,
                "Nicht eingerichtet, ohne den geht es nicht.",
                hint="Adresse und Zugang unter Einstellungen → Verbindungen eintragen.",
                link=link,
            )
        return Finding(
            finding_id,
            Area.CONNECTIONS,
            subject,
            CheckStatus.SKIPPED,
            "Nicht eingerichtet.",
            link=link,
        )
    return Finding(
        finding_id,
        Area.CONNECTIONS,
        subject,
        check.status,
        check.message if check.message.endswith((".", "!", "?")) else check.message + ".",
        hint=None
        if check.status is CheckStatus.OK
        else "Adresse, Zugang und ob der Dienst läuft prüfen.",
        link=link,
    )


def _not_checked(
    finding_id: str, area: Area, subject: str, reason: str = "der Dienst ist nicht erreichbar"
) -> Finding:
    return Finding(finding_id, area, subject, CheckStatus.SKIPPED, f"Nicht geprüft: {reason}.")


def _clients(settings: AppSettings, checks: dict[str, Check]) -> list[_Client]:
    """The download clients that are set up, and whether their connection works."""
    found: list[_Client] = []
    if settings.qbittorrent.url:
        check = checks.get("qbittorrent")
        found.append(
            _Client(
                QBITTORRENT,
                client_setup(settings.qbittorrent),
                reachable=check is not None and check.status is CheckStatus.OK,
            )
        )
    if settings.sabnzbd.configured():
        check = checks.get("sabnzbd")
        found.append(
            _Client(
                SABNZBD,
                client_setup(settings.sabnzbd),
                reachable=check is not None and check.status is CheckStatus.OK,
            )
        )
    return found


def _differs(found: str, wanted: str, key: str) -> bool:
    """Whether a download lies in another category than ``wanted``. SABnzbd writes the names in
    lower case."""
    if key == SABNZBD:
        return found.lower() != wanted.lower()
    return found != wanted


def _category_finding(
    client: _Client, subject: str, link: str, known: Sequence[ClientCategory]
) -> Finding:
    wanted = client.setup.category
    finding_id = f"category.{client.key}"
    owner = RESERVED_CATEGORIES.get(wanted.lower())
    if owner is not None:
        return Finding(
            finding_id,
            Area.CATEGORIES,
            subject,
            CheckStatus.ERROR,
            f"„{wanted}“ ist die Kategorie von {owner}. AudioARR hielte dessen Downloads für "
            f"seine eigenen, und {owner} die von AudioARR für seine.",
            hint="Eine eigene Kategorie wählen, zum Beispiel „audioarr“, und Hörbücher, die schon "
            f"in „{wanted}“ liegen, in {client.adapter_name} dorthin verschieben.",
            link=link,
        )
    exists = next((c for c in known if c.name.lower() == wanted.lower()), None)
    if exists is None:
        return Finding(
            finding_id,
            Area.CATEGORIES,
            subject,
            CheckStatus.OK,
            f"„{wanted}“ gibt es in {client.adapter_name} noch nicht. AudioARR legt sie beim "
            "ersten Download an.",
        )
    folder = exists.save_path or "im Standardordner des Clients"
    return Finding(
        finding_id,
        Area.CATEGORIES,
        subject,
        CheckStatus.OK,
        f"„{wanted}“ ist nur für AudioARR da und lädt nach {folder}.",
    )


# ----------------------------------------------------------------------- file system (sync)


def _library_folder(root: str) -> list[Finding]:
    subject, link = "Bibliothek", "/settings/library"
    path = Path(root)
    if not path.exists():
        return [
            Finding(
                "path.library",
                Area.PATHS,
                subject,
                CheckStatus.ERROR,
                f"Den Ordner {root} gibt es für AudioARR nicht.",
                hint="Den Ordner der Bibliothek in den Container einhängen (Volume) und unter "
                "Einstellungen → Bibliothek denselben Pfad eintragen.",
                link=link,
            )
        ]
    if not path.is_dir():
        return [
            Finding(
                "path.library",
                Area.PATHS,
                subject,
                CheckStatus.ERROR,
                f"{root} ist kein Ordner.",
                link=link,
            )
        ]
    if not _can_use(path):
        return [
            Finding(
                "path.library",
                Area.PATHS,
                subject,
                CheckStatus.ERROR,
                f"AudioARR darf in {root} nicht schreiben.",
                hint="Rechte des Ordners oder PUID und PGID des Containers prüfen.",
                link=link,
            )
        ]
    try:
        free = _free_bytes(path)
    except OSError:
        return [
            Finding(
                "path.library", Area.PATHS, subject, CheckStatus.OK, f"{root} ist beschreibbar."
            )
        ]
    if free < LIBRARY_FREE_WARNING:
        return [
            Finding(
                "path.library",
                Area.PATHS,
                subject,
                CheckStatus.WARNING,
                f"{root} ist beschreibbar, aber nur noch {_gib(free)} frei.",
                link=link,
            )
        ]
    return [
        Finding(
            "path.library",
            Area.PATHS,
            subject,
            CheckStatus.OK,
            f"{root} ist beschreibbar, {_gib(free)} frei.",
        )
    ]


def _download_folder(client: _Client) -> list[Finding]:
    subject = f"{client.adapter_name}: Download-Ordner"
    link = f"/settings/connections#{client.key}-title"
    setup = client.setup
    if not setup.save_path:
        return [
            Finding(
                f"path.download.{client.key}",
                Area.PATHS,
                subject,
                CheckStatus.SKIPPED,
                f"Kein Speicherort eingetragen, {client.adapter_name} entscheidet. AudioARR "
                "nimmt dann die Pfade, die der Client meldet.",
            )
        ]
    local = setup.local(setup.save_path)
    if Path(local).is_dir():
        mapped = (
            "" if local == setup.save_path else f" (bei {client.adapter_name}: {setup.save_path})"
        )
        return [
            Finding(
                f"path.download.{client.key}",
                Area.PATHS,
                subject,
                CheckStatus.OK,
                f"{local} gibt es für AudioARR{mapped}.",
            )
        ]
    return [
        Finding(
            f"path.download.{client.key}",
            Area.PATHS,
            subject,
            CheckStatus.ERROR,
            f"Den Ordner {local} gibt es für AudioARR nicht. {client.adapter_name} nennt ihn "
            f"{setup.save_path}.",
            hint="Den Download-Ordner auch in den AudioARR-Container einhängen, an derselben "
            "Stelle wie im Client, oder unter Pfadzuordnung eintragen, wo AudioARR ihn sieht.",
            link=link,
        )
    ]


def _separate(root: str, clients: list[_Client], samples: list[_Sample]) -> list[Finding]:
    subject, link = "Bibliothek und Download-Ordner", "/settings/library"
    library = posixpath.normpath(root) if root else ""
    if not library:
        return []
    downloads: dict[str, str] = {}
    for client in clients:
        if client.setup.save_path:
            downloads[client.adapter_name] = client.setup.local(client.setup.save_path)
    overlapping = [
        f"{who}: {folder}"
        for who, folder in downloads.items()
        if is_inside(folder, library) or is_inside(library, folder)
    ]
    inside = [s for s in samples if is_inside(s.path, library)]
    if overlapping or inside:
        examples = tuple(overlapping) + tuple(s.name for s in inside[:MOST_EXAMPLES])
        return [
            Finding(
                "path.separate",
                Area.PATHS,
                subject,
                CheckStatus.ERROR,
                "Ein Download-Ordner liegt in der Bibliothek (oder umgekehrt). Ein halber Download "
                "taucht dann in Audiobookshelf auf, und der Import liest die Dateien aus der "
                "Bibliothek selbst.",
                hint="Download-Ordner und Bibliothek müssen verschiedene Ordner sein, keiner "
                "darf im anderen liegen.",
                link=link,
                examples=examples[:MOST_EXAMPLES],
            )
        ]
    if not downloads and not samples:
        return [
            Finding(
                "path.separate",
                Area.PATHS,
                subject,
                CheckStatus.SKIPPED,
                "Nicht geprüft: kein Download-Ordner eingetragen und noch kein Download "
                "abgeschlossen.",
            )
        ]
    return [
        Finding(
            "path.separate",
            Area.PATHS,
            subject,
            CheckStatus.OK,
            "Bibliothek und Download-Ordner sind getrennte Ordner.",
        )
    ]


def _files_found(clients: list[_Client], samples: list[_Sample]) -> list[Finding]:
    subject, link = "Dateien der Downloads", "/settings/connections"
    if not samples:
        return []
    missing = [sample for sample in samples if not Path(sample.path).exists()]
    if not missing:
        return [
            Finding(
                "path.files",
                Area.PATHS,
                subject,
                CheckStatus.OK,
                f"Bei {len(samples)} abgeschlossenen Downloads liegen die Dateien da, wo der "
                "Client sie nennt.",
            )
        ]
    first = missing[0]
    return [
        Finding(
            "path.files",
            Area.PATHS,
            subject,
            CheckStatus.ERROR,
            f"Bei {len(missing)} von {len(samples)} abgeschlossenen Downloads findet AudioARR die "
            f"Dateien nicht, zum Beispiel unter {first.path}.",
            hint="Der Client sieht die Ordner unter einem anderen Pfad als AudioARR: den "
            "Download-Ordner im AudioARR-Container an dieselbe Stelle einhängen oder eine "
            "Pfadzuordnung eintragen.",
            link=link,
            examples=tuple(sample.name for sample in missing[:MOST_EXAMPLES]),
        )
    ]


def _same_disk(
    root: str, mode: TransferMode, clients: list[_Client], samples: list[_Sample]
) -> list[Finding]:
    subject, link = "Hardlinks", "/settings/library"
    if mode is not TransferMode.HARDLINK:
        return [
            Finding(
                "path.hardlink",
                Area.PATHS,
                subject,
                CheckStatus.SKIPPED,
                "Eingestellt ist Kopieren, Hardlinks braucht es nicht.",
            )
        ]
    downloads = [
        client.setup.local(client.setup.save_path) for client in clients if client.setup.save_path
    ]
    downloads += [str(Path(sample.path).parent) for sample in samples[:3]]
    library_device = _device(root)
    download_device = next((d for d in map(_device, downloads) if d is not None), None)
    if library_device is None or download_device is None:
        return [
            Finding(
                "path.hardlink",
                Area.PATHS,
                subject,
                CheckStatus.SKIPPED,
                "Nicht geprüft: Bibliothek oder Download-Ordner nicht erreichbar.",
            )
        ]
    if library_device != download_device:
        return [
            Finding(
                "path.hardlink",
                Area.PATHS,
                subject,
                CheckStatus.WARNING,
                "Bibliothek und Downloads liegen auf verschiedenen Laufwerken oder sind getrennt "
                "eingebunden. Ein Hardlink geht dort nicht, AudioARR kopiert die Dateien und "
                "braucht den Platz doppelt.",
                hint="Beide Ordner unter einem gemeinsamen Ordner einhängen (zum Beispiel /data "
                "mit /data/downloads und /data/books), oder in den Einstellungen Kopieren wählen.",
                link=link,
            )
        ]
    return [
        Finding(
            "path.hardlink",
            Area.PATHS,
            subject,
            CheckStatus.OK,
            "Bibliothek und Downloads liegen auf demselben Laufwerk, Hardlinks gehen.",
        )
    ]


def _free_bytes(path: Path) -> int:
    return shutil.disk_usage(path).free


def _can_use(path: Path) -> bool:
    """AudioARR may read, write and enter the folder."""
    return os.access(path, os.R_OK | os.W_OK | os.X_OK)


def _device(path: str) -> tuple[int, str] | None:
    """What a hardlink cannot cross: the device and the mount point of ``path``.

    ``link()`` fails between two mounts even when both show the same disk, as two volumes of a
    container do, so the device number alone says too much.
    """
    try:
        device = Path(path).stat().st_dev
    except OSError:
        return None
    return device, _mount_point(os.path.realpath(path))


def _mount_point(path: str, mountinfo: str = "/proc/self/mountinfo") -> str:
    """The mount point ``path`` is under, "" where the system does not say (not Linux)."""
    try:
        text = Path(mountinfo).read_text(encoding="utf-8", errors="surrogateescape")
    except OSError:
        return ""
    best = ""
    for line in text.splitlines():
        fields = line.split()
        if len(fields) < 5:
            continue
        # Spaces and the like are written as octal escapes (``\040``).
        point = re.sub(r"\\([0-7]{3})", lambda code: chr(int(code.group(1), 8)), fields[4])
        inside = path == point or path.startswith(point.rstrip("/") + "/")
        if inside and len(point) > len(best):
            best = point
    return best


def _gib(size: float) -> str:
    return f"{size / GiB:.1f} GB".replace(".", ",")


async def _close(aclose: Callable[[], Awaitable[None]]) -> None:
    try:
        await aclose()
    except Exception:
        logger.debug("Closing an adapter after the set-up check failed", exc_info=True)
