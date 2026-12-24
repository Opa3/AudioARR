"""Run Alembic migrations at startup, with a backup before every schema change."""

import contextlib
import logging
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine

logger = logging.getLogger(__name__)

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


class UnknownRevisionError(RuntimeError):
    """The database is from a newer AudioARR version than this one."""


@dataclass(frozen=True)
class MigrationResult:
    previous_revision: str | None
    current_revision: str
    backup_path: Path | None


def alembic_config(database_path: Path) -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR).replace("%", "%%"))
    config.attributes["database_path"] = database_path
    return config


def head_revision() -> str:
    script = ScriptDirectory(str(MIGRATIONS_DIR))
    head = script.get_current_head()
    if head is None:  # pragma: no cover - the baseline revision always exists
        raise RuntimeError("no Alembic revisions found")
    return head


def current_revision(database_path: Path) -> str | None:
    if not database_path.exists():
        return None
    engine = create_engine(f"sqlite:///{database_path}")
    try:
        with engine.connect() as connection:
            return MigrationContext.configure(connection).get_current_revision()
    finally:
        engine.dispose()


def backup_database(database_path: Path, backup_dir: Path, label: str) -> Path:
    """Consistent copy via SQLite's online backup API (safe with WAL)."""
    backup_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    target = backup_dir / f"audioarr-{timestamp}-{label}.db"
    with (
        closing(sqlite3.connect(database_path)) as source,
        closing(sqlite3.connect(target)) as destination,
    ):
        source.backup(destination)
    return target


def known_revision(revision: str) -> bool:
    """Whether this version has a migration with that revision."""
    try:
        return ScriptDirectory(str(MIGRATIONS_DIR)).get_revision(revision) is not None
    except Exception:
        return False


def _only_for_us(database_path: Path) -> None:
    """Names and requests are nobody else's business on the host. SQLite gives the files next
    to the database the same rights."""
    with contextlib.suppress(OSError):  # a share may not know rights
        database_path.touch(mode=0o600)
        for suffix in ("", "-wal", "-shm"):
            file = database_path.with_name(database_path.name + suffix)
            if file.exists():
                file.chmod(0o600)


def upgrade_database(database_path: Path, backup_dir: Path) -> MigrationResult:
    database_path.parent.mkdir(parents=True, exist_ok=True)
    _only_for_us(database_path)
    previous = current_revision(database_path)
    head = head_revision()

    backup_path: Path | None = None
    if previous is not None and previous != head:
        backup_path = backup_database(database_path, backup_dir, f"before-{head}")
        logger.info("Database backup before migration written to %s", backup_path)

    if previous is not None and not known_revision(previous):
        raise UnknownRevisionError(
            f"The database has revision {previous}, which this AudioARR version does not know: "
            "it was written by a newer version. Start that version again, or restore a backup "
            "taken before the update (docs/betrieb.md, 'Zurück auf eine ältere Version')."
        )

    if previous != head:
        logger.info("Migrating database from %s to %s", previous or "empty", head)
        command.upgrade(alembic_config(database_path), "head")

    return MigrationResult(
        previous_revision=previous, current_revision=head, backup_path=backup_path
    )
