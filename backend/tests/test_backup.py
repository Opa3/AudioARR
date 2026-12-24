"""Backup and the way back (AP-122): archive, restore, restore at start, CLI, API."""

import io
import json
import sqlite3
import tarfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, closing
from pathlib import Path

import httpx
import pytest
from alembic import command
from fastapi import FastAPI
from sqlalchemy import select

from audioarr import __main__ as cli
from audioarr.backup import (
    FULL_PREFIX,
    KEEP_DAILY,
    PENDING_FILE,
    AlreadyRunningError,
    BackupError,
    InstanceLock,
    apply_pending_restore,
    check_restorable,
    create_backup,
    list_backups,
    prune_backups,
    read_backup,
    restore_backup,
    schedule_restore,
)
from audioarr.config import Settings
from audioarr.db.migrate import (
    alembic_config,
    backup_database,
    current_revision,
    head_revision,
    upgrade_database,
)
from audioarr.db.models import HistoryEvent
from audioarr.main import create_app


@asynccontextmanager
async def _running(settings: Settings) -> AsyncIterator[FastAPI]:
    application = create_app(settings)
    async with application.router.lifespan_context(application):
        yield application


async def _set_url(app: FastAPI, url: str) -> None:
    await app.state.settings_store.update("prowlarr", {"url": url, "api_key": "geheim"})


def _url(database: Path) -> str:
    with closing(sqlite3.connect(database)) as connection:
        [value] = connection.execute(
            "SELECT value FROM settings WHERE key = 'prowlarr.url'"
        ).fetchone()
    return str(json.loads(value))


async def _events(app: FastAPI, prefix: str) -> list[HistoryEvent]:
    async with app.state.session_factory() as session:
        return list(
            await session.scalars(
                select(HistoryEvent)
                .where(HistoryEvent.event_type.startswith(prefix))
                .order_by(HistoryEvent.id)
            )
        )


def _archive(path: Path, members: dict[str, bytes]) -> Path:
    with tarfile.open(path, "w") as archive:
        for name, data in members.items():
            member = tarfile.TarInfo(name)
            member.size = len(data)
            archive.addfile(member, io.BytesIO(data))
    return path


async def test_a_full_backup_holds_database_key_and_manifest(settings: Settings) -> None:
    async with _running(settings) as app:
        await _set_url(app, "http://prowlarr.test")
        backup = create_backup(settings, label="manual")

    assert backup.name.startswith(FULL_PREFIX) and backup.name.endswith("-manual.tar")
    assert (backup.kind, backup.has_key, backup.revision) == ("full", True, head_revision())
    assert backup.path.stat().st_mode & 0o777 == 0o600
    with tarfile.open(backup.path) as archive:
        assert sorted(archive.getnames()) == ["audioarr.db", "manifest.json", "secret.key"]
        key = archive.extractfile("secret.key")
        assert key is not None and key.read() == settings.secret_key_path.read_bytes()
    assert [entry.name for entry in list_backups(settings)] == [backup.name]


def _wal(settings: Settings) -> Path:
    return Path(f"{settings.database_path}-wal")


def _break_key_and_leave_a_wal(settings: Settings) -> bytes:
    """Damage the key and leave a write-ahead log of the current database behind, which must
    never be applied to the restored one. Returns the good key."""
    key = settings.secret_key_path.read_bytes()
    settings.secret_key_path.write_bytes(b"x" * 44)
    _wal(settings).write_bytes(b"junk")
    return key


async def test_restore_brings_back_the_old_state_and_keeps_the_current_one(
    settings: Settings,
) -> None:
    async with _running(settings) as app:
        await _set_url(app, "http://old.test")
        backup = create_backup(settings, label="manual")
        await _set_url(app, "http://new.test")
    old_key = _break_key_and_leave_a_wal(settings)

    outcome = restore_backup(settings, backup.path)

    assert _url(settings.database_path) == "http://old.test"
    assert settings.secret_key_path.read_bytes() == old_key
    assert not _wal(settings).exists()
    assert outcome.safety_backup is not None
    assert outcome.safety_backup.label == "before-restore"
    async with _running(settings) as app:
        # Tokens can be decrypted again: the key came back with the database.
        prowlarr = app.state.settings_store.current.prowlarr
        assert prowlarr.api_key is not None and prowlarr.api_key.get_secret_value() == "geheim"
    # The way back from the restore: the safety backup holds the newer state.
    restore_backup(settings, outcome.safety_backup.path)
    assert _url(settings.database_path) == "http://new.test"


def test_an_older_backup_is_migrated_at_the_next_start(tmp_path: Path) -> None:
    settings = Settings(config_dir=tmp_path / "config")
    settings.config_dir.mkdir()
    old = tmp_path / "old.db"
    command.upgrade(alembic_config(old), "0007")
    copy = backup_database(old, settings.backup_dir, "before-0008")
    assert read_backup(copy).label == "before-0008"
    upgrade_database(settings.database_path, settings.backup_dir)

    outcome = restore_backup(settings, copy)

    assert outcome.restored is not None and outcome.restored.kind == "database"
    assert current_revision(settings.database_path) == "0007"
    upgrade_database(settings.database_path, settings.backup_dir)
    assert current_revision(settings.database_path) == head_revision()


def test_a_backup_from_a_newer_version_is_refused(settings: Settings) -> None:
    settings.backup_dir.mkdir(parents=True)
    database = settings.backup_dir / "newer.db"
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
        connection.execute("INSERT INTO alembic_version VALUES ('9999')")
        connection.commit()
    path = _archive(
        settings.backup_dir / f"{FULL_PREFIX}20990101-000000-manual.tar",
        {
            "manifest.json": json.dumps({"format": 1, "revision": "9999"}).encode(),
            "audioarr.db": database.read_bytes(),
        },
    )

    with pytest.raises(BackupError, match="neueren AudioARR-Version"):
        check_restorable(path)
    with pytest.raises(BackupError, match="neueren"):
        restore_backup(settings, path)
    assert not settings.database_path.exists()
    # A manifest that lies about the revision does not get the database in either.
    lying = _archive(
        settings.backup_dir / f"{FULL_PREFIX}20990101-000001-manual.tar",
        {
            "manifest.json": json.dumps({"format": 1, "revision": head_revision()}).encode(),
            "audioarr.db": database.read_bytes(),
        },
    )
    check_restorable(lying)
    with pytest.raises(BackupError, match="Revision 9999"):
        restore_backup(settings, lying)
    assert not settings.database_path.exists()


@pytest.mark.parametrize(
    "members",
    [
        {"manifest.json": b'{"format": 1}', "audioarr.db": b"", "../evil": b"x"},
        {"manifest.json": b'{"format": 1}'},
        {"manifest.json": b'{"format": 99}', "audioarr.db": b""},
        {"manifest.json": b"kein json", "audioarr.db": b""},
    ],
    ids=["foreign file", "no database", "unknown format", "broken manifest"],
)
def test_odd_archives_are_refused(settings: Settings, members: dict[str, bytes]) -> None:
    settings.backup_dir.mkdir(parents=True)
    path = _archive(settings.backup_dir / f"{FULL_PREFIX}odd.tar", members)

    with pytest.raises(BackupError):
        check_restorable(path)
    assert list_backups(settings) == []


async def test_only_the_last_daily_backups_are_kept(settings: Settings) -> None:
    async with _running(settings):
        pass
    daily = [create_backup(settings, label="daily") for _ in range(KEEP_DAILY + 2)]
    manual = create_backup(settings, label="manual")

    deleted = prune_backups(settings)

    assert len(deleted) == 2
    left = {backup.name for backup in list_backups(settings)}
    assert manual.name in left
    assert len(left) == KEEP_DAILY + 1
    assert {backup.name for backup in daily} - left == set(deleted)


async def test_a_planned_restore_runs_at_the_next_start(
    settings: Settings,
) -> None:
    async with _running(settings) as app:
        await _set_url(app, "http://old.test")
        backup = create_backup(settings, label="manual")
        await _set_url(app, "http://new.test")
        schedule_restore(settings, backup.name)

    async with _running(settings) as app:
        assert app.state.settings_store.current.prowlarr.url == "http://old.test"
        [event] = await _events(app, "system.restore")
        assert event.event_type == "system.restored"
        assert event.data is not None and event.data["backup"] == backup.name
    assert not (settings.config_dir / PENDING_FILE).exists()


async def test_a_failed_planned_restore_keeps_the_current_state(settings: Settings) -> None:
    async with _running(settings) as app:
        await _set_url(app, "http://current.test")
        backup = create_backup(settings, label="manual")
        schedule_restore(settings, backup.name)
    backup.path.write_bytes(b"kaputt")

    async with _running(settings) as app:
        assert app.state.settings_store.current.prowlarr.url == "http://current.test"
        [event] = await _events(app, "system.restore")
        assert event.event_type == "system.restore_failed"
    assert apply_pending_restore(settings) is None


async def test_only_one_audioarr_per_config_directory(settings: Settings) -> None:
    async with _running(settings):
        with pytest.raises(AlreadyRunningError):
            InstanceLock(settings.config_dir).acquire()
    with InstanceLock(settings.config_dir):
        pass


async def test_the_command_line_backs_up_lists_and_restores(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    async with _running(settings) as app:
        await _set_url(app, "http://old.test")
        cli.main(["backup"])
        [backup] = list_backups(settings)
        await _set_url(app, "http://new.test")
        # Not while AudioARR runs.
        with pytest.raises(SystemExit) as stopped:
            cli.main(["restore", backup.name])
        assert stopped.value.code == 1
        assert "läuft bereits" in capsys.readouterr().err

    cli.main(["backups"])
    assert backup.name in capsys.readouterr().out
    cli.main(["restore", backup.name])

    assert "Eingespielt" in capsys.readouterr().out
    assert _url(settings.database_path) == "http://old.test"
    with pytest.raises(SystemExit):
        cli.main(["restore", "audioarr-gibt-es-nicht.tar"])


async def test_backups_over_the_api(app: FastAPI, signed_in: httpx.AsyncClient) -> None:
    created = await signed_in.post("/api/v1/system/backups")

    assert created.status_code == 201, created.text
    backup = created.json()
    assert (backup["kind"], backup["label"], backup["has_key"]) == ("full", "manual", True)
    [listed] = (await signed_in.get("/api/v1/system/backups")).json()
    assert listed["name"] == backup["name"]
    download = await signed_in.get(f"/api/v1/system/backups/{backup['name']}")
    assert download.status_code == 200
    with tarfile.open(fileobj=io.BytesIO(download.content)) as archive:
        assert "audioarr.db" in archive.getnames()
    assert (await signed_in.get("/api/v1/system/backups/..%2Fsecret.key")).status_code == 404

    planned = await signed_in.post(f"/api/v1/system/backups/{backup['name']}/restore")

    assert planned.status_code == 202, planned.text
    assert planned.json() == {
        "backup": backup["name"],
        "restart_required": True,
        "restarting": False,
    }
    assert (await signed_in.get("/api/v1/system/status")).json()["pending_restore"] == backup[
        "name"
    ]
    assert (await signed_in.delete("/api/v1/system/restore")).status_code == 204
    assert (await signed_in.delete("/api/v1/system/restore")).status_code == 404
    assert (await signed_in.get("/api/v1/system/status")).json()["pending_restore"] is None
    events = [event.event_type for event in await _events(app, "system.")]
    assert events == ["system.backup", "system.restore_planned"]

    assert (await signed_in.delete(f"/api/v1/system/backups/{backup['name']}")).status_code == 204
    assert (await signed_in.get("/api/v1/system/backups")).json() == []
    missing = await signed_in.post(f"/api/v1/system/backups/{backup['name']}/restore")
    assert missing.status_code == 404


async def test_a_backup_this_version_cannot_use_is_not_planned(
    settings: Settings, signed_in: httpx.AsyncClient
) -> None:
    name = f"{FULL_PREFIX}20990101-000000-manual.tar"
    settings.backup_dir.mkdir(parents=True, exist_ok=True)
    _archive(
        settings.backup_dir / name,
        {"manifest.json": b'{"format": 2}', "audioarr.db": b""},
    )

    response = await signed_in.post(f"/api/v1/system/backups/{name}/restore")

    assert response.status_code == 409
    assert not (settings.config_dir / PENDING_FILE).exists()
