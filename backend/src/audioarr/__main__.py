"""Process entry point: ``audioarr`` console script and ``python -m audioarr``.

Without arguments it runs the server. The other commands work on ``/config`` (see
``docs/betrieb.md``)::

    audioarr backup            full backup now, also while AudioARR runs
    audioarr backups           list the backups
    audioarr restore NAME      restore a backup or a move package; AudioARR must be stopped
    audioarr export FILE       move package: full backup now, encrypted with a password
"""

import argparse
import contextlib
import getpass
import os
import sys
from collections.abc import Sequence
from pathlib import Path

import uvicorn

from audioarr import restart
from audioarr.backup import (
    BackupError,
    BackupInfo,
    InstanceLock,
    create_backup,
    find_backup,
    list_backups,
    restore_backup,
)
from audioarr.backup_package import (
    PasswordError,
    check_password,
    full_backup,
    is_package,
    store_upload,
    write_package,
)
from audioarr.config import Settings, get_settings

PASSWORD_ENV = "AUDIOARR_PACKAGE_PASSWORD"  # noqa: S105 - name of the variable
"""Password of a move package for ``export`` and ``restore`` without asking (scripts)."""


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="audioarr", description="AudioARR")
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("serve", help="run the server (default)")
    commands.add_parser("backup", help="full backup of database and key now")
    commands.add_parser("backups", help="list backups")
    restore = commands.add_parser("restore", help="restore a backup (AudioARR must be stopped)")
    restore.add_argument(
        "backup", help="name in /config/backups, or a path to a backup file or move package"
    )
    export = commands.add_parser("export", help="move package: backup encrypted with a password")
    export.add_argument("file", help="where to write the package, e.g. /config/umzug.audioarr")
    export.add_argument("--backup", help="pack this backup from /config/backups instead of a new")
    args = parser.parse_args(argv)

    settings = get_settings()
    if args.command in (None, "serve"):
        serve(settings)
        return
    try:
        if args.command == "backup":
            backup = create_backup(settings, label="manual")
            _match_owner(settings, settings.backup_dir, backup.path)
            print(f"Sicherung angelegt: {backup.path}")
        elif args.command == "backups":
            for backup in list_backups(settings):
                print(_line(backup))
        elif args.command == "restore":
            _restore(settings, args.backup)
        elif args.command == "export":
            _export(settings, Path(args.file), args.backup)
    except BackupError as exc:
        print(f"Fehler: {exc}", file=sys.stderr)
        sys.exit(1)


def serve(settings: Settings) -> None:
    config = uvicorn.Config(
        "audioarr.main:create_app",
        factory=True,
        host=settings.host,
        port=settings.port,
        # Logging is configured by the application itself (see audioarr.logging).
        log_config=None,
        # The application applies X-Forwarded-For itself, after noting the address of the
        # connection for the login via proxy header (see audioarr.api.security).
        proxy_headers=False,
        # Open live event streams (/api/v1/events) never end by themselves; without a limit
        # a stop would wait for every browser to go away.
        timeout_graceful_shutdown=5,
    )
    server = uvicorn.Server(config)
    # The web UI can restart AudioARR (AP-232): the server stops, then this process starts anew.
    restart.attach(server)
    with contextlib.suppress(KeyboardInterrupt):
        server.run()
    if not server.started:
        sys.exit(3)  # as uvicorn.run: the start failed
    if restart.requested():
        restart.replace_process()


def _restore(settings: Settings, backup: str) -> None:
    path = Path(backup) if "/" in backup else find_backup(settings, backup)
    if not path.is_file():
        raise BackupError(f"Die Datei {path} gibt es nicht")
    paths = [settings.database_path, settings.secret_key_path, settings.backup_dir]
    with InstanceLock(settings.config_dir):
        if is_package(path):
            # Decrypted, checked and kept in /config/backups first, like an upload.
            stored = store_upload(settings, path, _password(confirm=False), filename=path.name)
            paths.append(stored.path)
            print(f"Übernommen als {stored.name}")
            path = stored.path
        outcome = restore_backup(settings, path)
    if outcome.safety_backup is not None:
        paths.append(outcome.safety_backup.path)
        print(f"Bisheriger Stand gesichert: {outcome.safety_backup.path}")
    _match_owner(settings, *paths)
    revision = outcome.restored.revision if outcome.restored else None
    print(f"Eingespielt: {path.name} (Datenbank-Revision {revision or '?'})")
    print("Beim nächsten Start bringt AudioARR die Datenbank auf den Stand dieser Version.")


def _export(settings: Settings, target: Path, name: str | None) -> None:
    if target.exists():
        raise BackupError(f"{target} gibt es schon; einen anderen Namen wählen")
    password = _password(confirm=True)
    if name:
        backup = full_backup(settings, name)
    else:
        backup = create_backup(settings, label="export")
        _match_owner(settings, settings.backup_dir, backup.path)
    write_package(backup.path, target, password)
    _match_owner(settings, target)
    print(f"Umzugspaket geschrieben: {target} (aus {backup.name})")
    print("Auf dem neuen Host beim ersten Start hochladen oder: audioarr restore DATEI")


def _password(*, confirm: bool) -> str:
    """Password of a move package from ``AUDIOARR_PACKAGE_PASSWORD`` or asked for."""
    password = os.environ.get(PASSWORD_ENV)
    if password is None:
        if not sys.stdin.isatty():
            raise PasswordError(f"Passwort fehlt: im Terminal starten (-it) oder {PASSWORD_ENV}")
        password = getpass.getpass("Passwort des Umzugspakets: ")
        if confirm and getpass.getpass("Noch einmal: ") != password:
            raise PasswordError("Die beiden Passwörter sind verschieden")
    return check_password(password) if confirm else password


def _line(backup: BackupInfo) -> str:
    size = f"{backup.size / 1_000_000:.1f} MB"
    version = backup.version or "-"
    key = "mit Schlüssel" if backup.has_key else "ohne Schlüssel"
    return (
        f"{backup.name}  {backup.created_at:%Y-%m-%d %H:%M} UTC  {size}  Version {version}  "
        f"Revision {backup.revision or '?'}  {key}"
    )


def _match_owner(settings: Settings, *paths: Path) -> None:
    """Run as root (``docker exec``), new files would belong to root and AudioARR, running as
    PUID, could not read or prune them. Give them the owner of the config directory."""
    if os.geteuid() != 0:
        return
    owner = settings.config_dir.stat()
    for path in paths:
        if path.exists():
            os.chown(path, owner.st_uid, owner.st_gid)


if __name__ == "__main__":
    main()
