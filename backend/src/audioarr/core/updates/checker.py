"""Finds out whether a newer release than the running one exists (``docs/updates.md``).

GitHub lists the published releases of the repository. Everything newer than the running
version is kept with its notes, so the app can show what changed, and with the line for the
compose file that installs the newest one. Prereleases and drafts do not count.

The answer is kept in memory and shared by everyone who asks: a good answer for six hours, a
failed one for fifteen minutes, so a wrong token does not make AudioARR ask GitHub on every page.
"Jetzt prüfen" asks at once. Nobody is asked while the hint is switched off, and nothing runs
in the background: the first page that needs the answer asks for it.
"""

import asyncio
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Protocol

from audioarr.connections import Adapters
from audioarr.core.settings import SettingsStore, UpdatesSettings
from audioarr.db.base import utcnow
from audioarr.integrations.base import (
    IntegrationAuthError,
    IntegrationError,
    IntegrationRateLimitError,
    IntegrationResponseError,
    IntegrationUnavailableError,
)
from audioarr.integrations.github.releases import REPOSITORY

SERVICE = "audioarr"
"""Name of the container in the compose file, for the command that starts the new version."""

CACHE_FOR = timedelta(hours=6)
CACHE_FAILED_FOR = timedelta(minutes=15)
TIMEOUT = 15.0
MAX_NEWER = 10
"""Releases kept with their notes. Whoever skipped more reads the rest on GitHub."""
MAX_BODY = 8000
"""Longest notes kept per release, in characters."""
MAX_NAME = 200

type UpdateStatus = Literal[
    "off", "ok", "needs_token", "token_rejected", "rate_limited", "unreachable", "invalid"
]

_VERSION = re.compile(r"^v?(\d{1,6})\.(\d{1,6})\.(\d{1,6})$")

type Version = tuple[int, int, int]


def parse_version(text: object) -> Version | None:
    """``0.14.0`` or ``v0.14.0`` as numbers; anything else (``0.0.0+unknown``, a prerelease
    like ``1.0.0-rc1``) is no release version."""
    if not isinstance(text, str):
        return None
    found = _VERSION.fullmatch(text.strip())
    if found is None:
        return None
    major, minor, patch = found.groups()
    return int(major), int(minor), int(patch)


def image_name(repository: str = REPOSITORY) -> str:
    """The image of the repository at GHCR: ``ghcr.io/opa3/audioarr``."""
    return f"ghcr.io/{repository.lower()}"


@dataclass(frozen=True)
class Release:
    """One published release."""

    version: str
    """``0.14.0``: what the compose file calls the tag."""
    name: str
    """Its title on GitHub; the version if it has none."""
    body: str
    """The notes, in Markdown. Shown as text, never as HTML."""
    published_at: datetime
    url: str
    """The page of the release on GitHub, built from the repository and the version."""

    @property
    def numbers(self) -> Version:
        parsed = parse_version(self.version)
        if parsed is None:
            raise ValueError(f"not a release version: {self.version!r}")
        return parsed


def _time(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        when = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=UTC)


def _text(value: object, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    return value.replace("\r\n", "\n").replace("\r", "\n").strip()[:limit]


def parse_releases(raw: list[dict[str, Any]], repository: str = REPOSITORY) -> list[Release]:
    """The usable releases of GitHub's answer, the highest version first.

    A release counts if it is published (no draft, no prerelease) and its tag is a plain
    version (``v0.14.0``). The address of its page is built here from the repository and the
    version, never taken from the answer.
    """
    found: dict[Version, Release] = {}
    for entry in raw:
        if entry.get("draft") is True or entry.get("prerelease") is True:
            continue
        numbers = parse_version(entry.get("tag_name"))
        published = _time(entry.get("published_at")) or _time(entry.get("created_at"))
        if numbers is None or published is None:
            continue
        version = ".".join(str(part) for part in numbers)
        found.setdefault(
            numbers,
            Release(
                version=version,
                name=_text(entry.get("name"), MAX_NAME) or version,
                body=_text(entry.get("body"), MAX_BODY),
                published_at=published,
                url=f"https://github.com/{repository}/releases/tag/v{version}",
            ),
        )
    return [found[numbers] for numbers in sorted(found, reverse=True)]


@dataclass(frozen=True)
class UpdateState:
    """What is known about newer releases."""

    status: UpdateStatus
    message: str | None
    """Why it is not ``ok``, as the connection words it (English)."""
    current: str
    current_known: bool
    """The running version is a release version, so it can be compared."""
    latest: Release | None
    """The highest release there is, also when it is not newer than the running one."""
    newer: tuple[Release, ...]
    """Newer than the running version, the highest first, at most ``MAX_NEWER``."""
    checked_at: datetime | None

    @property
    def update_available(self) -> bool:
        return bool(self.newer)

    @property
    def image(self) -> str:
        return image_name()


class _Source(Protocol):
    has_token: bool

    async def list(self) -> list[dict[str, Any]]: ...

    async def aclose(self) -> None: ...


def classify(error: IntegrationError, *, has_token: bool) -> tuple[UpdateStatus, str]:
    """How a failed request reads for the person: the state and a sentence saying what helps."""
    if isinstance(error, IntegrationRateLimitError):
        return "rate_limited", str(error)
    if isinstance(error, IntegrationAuthError):
        if has_token:
            return (
                "token_rejected",
                f"{error}. Der Token ist falsch, abgelaufen oder darf dieses Repository nicht "
                "lesen. Ein öffentliches Repository braucht keinen",
            )
        return (
            "rate_limited",
            f"{error}. GitHub begrenzt Anfragen ohne Token; mit einem passiert das nicht",
        )
    if isinstance(error, IntegrationUnavailableError):
        return "unreachable", str(error)
    if isinstance(error, IntegrationResponseError) and error.status_code == 404:
        if has_token:
            return (
                "needs_token",
                f"GitHub zeigt {REPOSITORY} diesem Token nicht. Er braucht für das Repository "
                'die Berechtigung "Contents: Read-only"',
            )
        return (
            "needs_token",
            f"GitHub zeigt {REPOSITORY} nicht ohne Token. Ist das Repository privat, trage "
            'einen Token mit der Berechtigung "Contents: Read-only" ein',
        )
    return "invalid", str(error)


@dataclass(frozen=True)
class UpdateReading:
    """One answer of GitHub, with who it was asked for."""

    state: UpdateState
    key: tuple[bool, str]
    """The settings it was read with: switched on, and the token. Another key: read again."""
    expires: datetime


@dataclass
class UpdateChecker:
    """Reads the releases and keeps the last answer. One reading at a time."""

    settings_store: SettingsStore
    adapters: Adapters
    current: str
    """The running version (``audioarr.__version__``)."""
    clock: Callable[[], datetime] = utcnow
    timeout: float = TIMEOUT
    _latest: UpdateReading | None = field(default=None, init=False)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock, init=False)

    def _off(self) -> UpdateState:
        return self._state("off", None, [], None)

    def _state(
        self,
        status: UpdateStatus,
        message: str | None,
        releases: list[Release],
        checked_at: datetime | None,
    ) -> UpdateState:
        current = parse_version(self.current)
        newer = (
            tuple(release for release in releases if release.numbers > current)[:MAX_NEWER]
            if current is not None
            else ()
        )
        return UpdateState(
            status=status,
            message=message,
            current=self.current,
            current_known=current is not None,
            latest=releases[0] if releases else None,
            newer=newer,
            checked_at=checked_at,
        )

    async def state(self, *, force: bool = False) -> UpdateState:
        """The last answer while it is young, else a new one. ``force``: ask now."""
        settings = self.settings_store.current.updates
        if not settings.enabled:
            return self._off()
        key = (True, settings.github_token.get_secret_value() if settings.github_token else "")
        async with self._lock:
            latest = self._latest
            if (
                not force
                and latest is not None
                and latest.key == key
                and self.clock() < latest.expires
            ):
                return latest.state
            reading = await self._read(settings, key)
            self._latest = reading
            return reading.state

    async def _read(self, settings: UpdatesSettings, key: tuple[bool, str]) -> UpdateReading:
        source: _Source = self.adapters.releases(settings)
        now = self.clock()
        status: UpdateStatus
        message: str | None
        releases: list[Release] = []
        keep = CACHE_FAILED_FOR
        try:
            async with asyncio.timeout(self.timeout):
                releases = parse_releases(await source.list())
            status, message, keep = "ok", None, CACHE_FOR
        except TimeoutError:
            status, message = "unreachable", "GitHub: keine Antwort (Zeitüberschreitung)"
        except IntegrationError as error:
            status, message = classify(error, has_token=source.has_token)
        finally:
            await source.aclose()
        return UpdateReading(
            state=self._state(status, message, releases, now), key=key, expires=now + keep
        )
