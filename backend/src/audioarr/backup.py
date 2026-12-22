"""Backups of AudioARR's state and the way back (AP-122).

AudioARR's state is the database (settings, wishes, downloads, history) and ``secret.key``, which
decrypts the tokens in it. A **full backup** is a tar archive with both and a manifest. The copy
taken before a migration (``db/migrate.py``) holds the database only and reveals no tokens.

Restoring replaces the database (and the key, if the backup has one) while AudioARR is stopped:
either at the next start, after ``schedule_restore`` (web UI), or with ``audioarr restore`` from
the command line. The current state is backed up first, so a restore can itself be undone.
"""

import io
import json
import logging
import os
import re
import shutil
import sqlite3
import tarfile
import tempfile
from collections.abc import Iterator
from contextlib import closing, contextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import IO, Any, Literal

from audioarr import __version__
from audioarr.config import Settings
from audioarr.db.migrate import backup_database, current_revision, known_revision

logger = logging.getLogger(__name__)

FORMAT = 1
"""Version of the archive layout. Raised when the layout changes incompatibly."""
FULL_PREFIX = "audioarr-backup-"
KEEP_DAILY = 7
"""Daily backups kept. Manual ones and those taken before a restore stay until deleted."""
KEEP_BEFORE_MIGRATION = 10
PENDING_FILE = "restore-pending.json"
LOCK_FILE = "audioarr.lock"

_MANIFEST = "manifest.json"
_DATABASE = "audioarr.db"
_KEY = "secret.key"
_NAME = re.compile(r"^audioarr-[0-9A-Za-z._-]+\.(tar|db)$")
_STAMP = re.compile(r"(\d{8}-\d{6})")

type BackupKind = Literal["full", "database"]


class BackupError(Exception):
    """The backup cannot be made, read or restored. The message is meant for people."""


class AlreadyRunningError(BackupError):
    """Another AudioARR process uses this config directory."""


@dataclass(frozen=True)
class BackupInfo:
    name: str
    path: Path
    kind: BackupKind
    """``full``: database and key. ``database``: the copy taken before a migration."""
    size: int
    created_at: datetime
    version: str | None
    """AudioARR version that wrote it. Unknown for copies taken before a migration."""
    revision: str | None
    """Database revision (Alembic) inside the backup."""
    label: str
    """``daily``, ``manual``, ``before-restore`` or ``before-<revision>``."""
    has_key: bool


@dataclass(frozen=True)
class RestoreOutcome:
    backup: str
    restored: BackupInfo | None
    safety_backup: BackupInfo | None
    error: str | None


# --------------------------------------------------------------------------- create


def create_backup(settings: Settings, *, label: str = "manual") -> BackupInfo:
    """Write a full backup into ``settings.backup_dir``. Safe while AudioARR runs (SQLite's
    online backup API). The file holds the key, so it is readable by its owner only."""
    if not re.fullmatch(r"[a-z0-9-]+", label):
        raise ValueError(f"invalid backup label {label!r}")
    if not settings.database_path.exists():
        raise BackupError("Es gibt noch keine Datenbank, die gesichert werden kann")
    backup_dir = settings.backup_dir
    backup_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now(UTC)
    target = _free_name(backup_dir, f"{FULL_PREFIX}{now:%Y%m%d-%H%M%S}-{label}", ".tar")
    with tempfile.TemporaryDirectory(dir=backup_dir, prefix=".tmp-") as scratch:
        database = backup_database(settings.database_path, Path(scratch), "copy")
        manifest = {
            "format": FORMAT,
            "version": __version__,
            "revision": current_revision(database),
            "created_at": now.isoformat(),
            "label": label,
            "has_key": settings.secret_key_path.exists(),
        }
        partial = Path(scratch) / "archive.tar"
        with tarfile.open(partial, "w") as archive:
            _add_bytes(archive, _MANIFEST, json.dumps(manifest, indent=2).encode())
            archive.add(database, arcname=_DATABASE)
            if manifest["has_key"]:
                archive.add(settings.secret_key_path, arcname=_KEY)
        partial.chmod(0o600)
        partial.replace(target)
    logger.info("Backup written to %s", target)
    return read_backup(target)


def _free_name(directory: Path, stem: str, suffix: str) -> Path:
    candidate = directory / f"{stem}{suffix}"
    number = 2
    while candidate.exists():
        candidate = directory / f"{stem}-{number}{suffix}"
        number += 1
    return candidate


def _add_bytes(archive: tarfile.TarFile, name: str, data: bytes) -> None:
    member = tarfile.TarInfo(name)
    member.size = len(data)
    member.mode = 0o600
    member.mtime = int(datetime.now(UTC).timestamp())
    archive.addfile(member, io.BytesIO(data))


# --------------------------------------------------------------------------- read


def list_backups(settings: Settings) -> list[BackupInfo]:
    """All backups in ``backup_dir``, newest first. Unreadable files are skipped and logged."""
    if not settings.backup_dir.is_dir():
        return []
    backups = []
    for path in settings.backup_dir.iterdir():
        if not path.is_file() or not _NAME.match(path.name):
            continue
        try:
            backups.append(read_backup(path))
        except BackupError as exc:
            logger.warning("Skipping backup %s: %s", path.name, exc)
    return sorted(backups, key=lambda backup: (backup.created_at, backup.name), reverse=True)


def find_backup(settings: Settings, name: str) -> Path:
    """The backup file called ``name``: only plain names of files in ``backup_dir``."""
    if not _NAME.match(name):
        raise BackupError(f"„{name}“ ist kein Name einer Sicherung")
    path = settings.backup_dir / name
    if not path.is_file():
        raise BackupError(f"Die Sicherung „{name}“ gibt es nicht")
    return path


def read_backup(path: Path) -> BackupInfo:
    """Read what a backup holds without unpacking it."""
    stat = path.stat()
    if path.suffix == ".db":
        label = path.stem.split("-", 3)[-1] if path.stem.count("-") >= 3 else ""
        return BackupInfo(
            name=path.name,
            path=path,
            kind="database",
            size=stat.st_size,
            created_at=_created_at(path, stat.st_mtime),
            version=None,
            revision=_revision_of(path),
            label=label,
            has_key=False,
        )
    with _open_archive(path) as (archive, manifest):
        members = {member.name for member in archive.getmembers()}
        return BackupInfo(
            name=path.name,
            path=path,
            kind="full",
            size=stat.st_size,
            created_at=_parse_time(manifest.get("created_at")) or _created_at(path, stat.st_mtime),
            version=str(manifest.get("version") or "") or None,
            revision=str(manifest.get("revision") or "") or None,
            label=str(manifest.get("label") or ""),
            has_key=_KEY in members,
        )


@contextmanager
def _open_archive(path: Path) -> Iterator[tuple[tarfile.TarFile, dict[str, Any]]]:
    try:
        archive = tarfile.open(path, "r")  # noqa: SIM115 - closed by the ``with`` below
    except (tarfile.TarError, OSError) as exc:
        raise BackupError(f"„{path.name}“ ist kein lesbares Archiv: {exc}") from exc
    with archive:
        members = archive.getmembers()
        allowed = {_MANIFEST, _DATABASE, _KEY}
        for member in members:
            if member.name not in allowed or not member.isfile():
                raise BackupError(f"„{path.name}“ enthält Unerwartetes: {member.name}")
        if {_MANIFEST, _DATABASE} - {member.name for member in members}:
            raise BackupError(f"„{path.name}“ ist unvollständig (Datenbank oder Manifest fehlt)")
        try:
            manifest = json.loads(_member(archive, _MANIFEST).read())
        except ValueError as exc:
            raise BackupError(f"„{path.name}“: Manifest nicht lesbar") from exc
        if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
            raise BackupError(
                f"„{path.name}“ hat ein unbekanntes Format ({manifest!r:.60}); "
                "sie stammt von einer anderen AudioARR-Version"
            )
        yield archive, manifest


def _revision_of(database: Path) -> str | None:
    try:
        return current_revision(database)
    except Exception as exc:
        raise BackupError(f"„{database.name}“ ist keine lesbare Datenbank: {exc}") from exc


def _created_at(path: Path, mtime: float) -> datetime:
    match = _STAMP.search(path.name)
    if match:
        with suppress(ValueError):
            return datetime.strptime(match.group(1), "%Y%m%d-%H%M%S").replace(tzinfo=UTC)
    return datetime.fromtimestamp(mtime, UTC)


def _parse_time(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


# --------------------------------------------------------------------------- prune


def prune_backups(settings: Settings) -> list[str]:
    """Delete old daily backups and old copies taken before migrations. Returns the names."""
    deleted = []
    backups = list_backups(settings)
    daily = [backup for backup in backups if backup.kind == "full" and backup.label == "daily"]
    before_migration = [
        backup
        for backup in backups
        if backup.kind == "database" and backup.label.startswith("before-")
    ]
    for backup in [*daily[KEEP_DAILY:], *before_migration[KEEP_BEFORE_MIGRATION:]]:
        backup.path.unlink(missing_ok=True)
        deleted.append(backup.name)
    return deleted


def delete_backup(settings: Settings, name: str) -> None:
    find_backup(settings, name).unlink()


# --------------------------------------------------------------------------- restore


def check_restorable(path: Path) -> BackupInfo:
    """Raise ``BackupError`` unless this version of AudioARR can start from the backup."""
    backup = read_backup(path)
    if backup.revision is None:
        raise BackupError(f"„{backup.name}“ enthält keine AudioARR-Datenbank")
    if not revision_is_known(backup.revision):
        raise BackupError(
            f"„{backup.name}“ stammt von einer neueren AudioARR-Version "
            f"(Datenbank-Revision {backup.revision}); diese Version ({__version__}) kann sie "
            "nicht verwenden"
        )
    return backup


def revision_is_known(revision: str) -> bool:
    return known_revision(revision)


def restore_backup(settings: Settings, path: Path) -> RestoreOutcome:
    """Replace the database (and the key, if the backup holds one) with the backup.

    Only while AudioARR is stopped (the caller holds the lock). Backs up the current state
    first. Migrations run at the next start as usual.
    """
    backup = check_restorable(path)
    settings.config_dir.mkdir(parents=True, exist_ok=True)
    safety = _save_current(settings) if settings.database_path.exists() else None
    with tempfile.TemporaryDirectory(dir=settings.config_dir, prefix=".restore-") as scratch:
        database = Path(scratch) / _DATABASE
        key: Path | None = None
        if backup.kind == "database":
            _copy(path.open("rb"), database)
        else:
            with _open_archive(path) as (archive, _manifest):
                _copy(_member(archive, _DATABASE), database)
                if backup.has_key:
                    key = Path(scratch) / _KEY
                    _copy(_member(archive, _KEY), key)
        _check_integrity(database, backup.name)
        actual = _revision_of(database)
        if actual is None or not known_revision(actual):
            # The manifest said otherwise: trust the database itself.
            raise BackupError(
                f"Die Datenbank in „{backup.name}“ hat die Revision {actual or 'keine'}, "
                "die diese Version nicht kennt"
            )
        # A write-ahead log of the old database must never be applied to the restored one.
        for suffix in ("-wal", "-shm"):
            Path(f"{settings.database_path}{suffix}").unlink(missing_ok=True)
        database.replace(settings.database_path)
        if key is not None:
            key.chmod(0o600)
            key.replace(settings.secret_key_path)
    logger.warning(
        "Restored %s (revision %s)%s",
        backup.name,
        backup.revision,
        f", previous state saved as {safety.name}" if safety else "",
    )
    return RestoreOutcome(backup=backup.name, restored=backup, safety_backup=safety, error=None)


def _save_current(settings: Settings) -> BackupInfo:
    try:
        return create_backup(settings, label="before-restore")
    except (BackupError, sqlite3.Error) as exc:
        # A damaged database is a reason to restore; keep the file as it is.
        logger.warning("Current database cannot be backed up normally (%s), copying it", exc)
        target = _free_name(
            settings.backup_dir, f"audioarr-{datetime.now(UTC):%Y%m%d-%H%M%S}-before-restore", ".db"
        )
        shutil.copy2(settings.database_path, target)
        target.chmod(0o600)
        return BackupInfo(
            name=target.name,
            path=target,
            kind="database",
            size=target.stat().st_size,
            created_at=datetime.now(UTC),
            version=None,
            revision=None,
            label="before-restore",
            has_key=False,
        )


def _member(archive: tarfile.TarFile, name: str) -> IO[bytes]:
    file = archive.extractfile(name)
    if file is None:  # pragma: no cover - _open_archive accepts regular files only
        raise BackupError(f"{name} fehlt in der Sicherung")
    return file


def _copy(source: IO[bytes], target: Path) -> None:
    with source, target.open("wb") as destination:
        while chunk := source.read(1024 * 1024):
            destination.write(chunk)


def _check_integrity(database: Path, name: str) -> None:
    try:
        with closing(sqlite3.connect(database)) as connection:
            [result] = connection.execute("PRAGMA integrity_check").fetchone()
    except sqlite3.Error as exc:
        raise BackupError(f"Die Datenbank in „{name}“ ist beschädigt: {exc}") from exc
    if result != "ok":
        raise BackupError(f"Die Datenbank in „{name}“ ist beschädigt: {result}")


# --------------------------------------------------------------------------- at the next start


def schedule_restore(settings: Settings, name: str) -> BackupInfo:
    """Restore ``name`` at the next start of AudioARR. Checks the backup now."""
    backup = check_restorable(find_backup(settings, name))
    marker = settings.config_dir / PENDING_FILE
    marker.write_text(
        json.dumps({"backup": backup.name, "requested_at": datetime.now(UTC).isoformat()})
    )
    return backup


def pending_restore(settings: Settings) -> str | None:
    marker = settings.config_dir / PENDING_FILE
    try:
        data = json.loads(marker.read_text())
    except FileNotFoundError:
        return None
    except ValueError:
        return "?"
    return str(data.get("backup")) if isinstance(data, dict) else "?"


def cancel_restore(settings: Settings) -> bool:
    marker = settings.config_dir / PENDING_FILE
    existed = marker.exists()
    marker.unlink(missing_ok=True)
    return existed


def apply_pending_restore(settings: Settings) -> RestoreOutcome | None:
    """Run a restore planned with ``schedule_restore``. Called at start, before migrations.

    A failed restore leaves the current state untouched and AudioARR starts as before: a broken
    backup must not keep the service down.
    """
    name = pending_restore(settings)
    if name is None:
        return None
    (settings.config_dir / PENDING_FILE).unlink(missing_ok=True)
    try:
        return restore_backup(settings, find_backup(settings, name))
    except BackupError as exc:
        logger.error("Restore of %s failed, starting with the current state: %s", name, exc)
        return RestoreOutcome(backup=name, restored=None, safety_backup=None, error=str(exc))


# --------------------------------------------------------------------------- one process


class InstanceLock:
    """Exclusive lock on the config directory, held while AudioARR runs.

    Keeps a second AudioARR (or ``audioarr restore``) away from a database in use. The kernel
    releases it when the process ends, so a crash leaves no stale lock behind.
    """

    def __init__(self, config_dir: Path) -> None:
        self._path = config_dir / LOCK_FILE
        self._fd: int | None = None

    def acquire(self) -> None:
        import fcntl

        self._path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self._path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            os.close(fd)
            raise AlreadyRunningError(
                f"AudioARR läuft bereits mit {self._path.parent} (oder eine Wiederherstellung "
                "läuft). Erst stoppen."
            ) from exc
        self._fd = fd

    def release(self) -> None:
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None

    def __enter__(self) -> "InstanceLock":
        self.acquire()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.release()
