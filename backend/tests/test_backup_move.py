"""Backup and move with one click (UP-23): move packages, uploads, restart, takeover at the
first start, the notice after a restore, and the command line."""

import io
import json
import sqlite3
import tarfile
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, closing
from pathlib import Path
from urllib.parse import quote

import httpx
import pytest
from fastapi import FastAPI

from audioarr import __main__ as cli
from audioarr import backup_package, restart
from audioarr.api import backup_upload
from audioarr.api.security import CSRF_HEADER, SESSION_COOKIE
from audioarr.backup import (
    FULL_PREFIX,
    BackupError,
    create_backup,
    list_backups,
    pending_restore,
    read_backup,
)
from audioarr.backup_package import (
    CHUNK,
    MAGIC,
    DamagedPackageError,
    PasswordError,
    WrongPasswordError,
    check_password,
    is_package,
    open_package,
    sealer,
    store_upload,
    write_package,
)
from audioarr.config import Settings
from audioarr.core.auth import AuthMethod, Principal, Role
from audioarr.main import create_app

PASSWORD = "Umzug auf neu ü"


@pytest.fixture(autouse=True)
def _cheap_scrypt(monkeypatch: pytest.MonkeyPatch) -> None:
    """Real packages cost half a second each; the tests need many."""
    monkeypatch.setattr(backup_package, "_SCRYPT_N", 2**10)


class _FakeServer:
    should_exit = False


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[_FakeServer]:
    """As if AudioARR ran with ``audioarr serve``: a restart sets ``should_exit``."""
    fake = _FakeServer()
    monkeypatch.setattr(restart, "DELAY_SECONDS", 0)
    restart.attach(fake)
    yield fake
    restart.attach(None)


@asynccontextmanager
async def _running(settings: Settings) -> AsyncIterator[FastAPI]:
    application = create_app(settings)
    async with application.router.lifespan_context(application):
        yield application


@asynccontextmanager
async def _client(app: FastAPI, *, admin: bool = True) -> AsyncIterator[httpx.AsyncClient]:
    cookies, headers = {}, {}
    if admin:
        auth = app.state.auth
        session = auth.issue_session(Principal("admin", AuthMethod.LOCAL, Role.ADMIN))
        cookies = {SESSION_COOKIE: auth.encode_session(session)}
        headers = {CSRF_HEADER: session.csrf_token}
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test", cookies=cookies, headers=headers
    ) as http_client:
        yield http_client


def _setting(database: Path, key: str) -> object:
    with closing(sqlite3.connect(database)) as connection:
        row = connection.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return json.loads(row[0]) if row else None


def _encrypt(data: bytes, password: str = PASSWORD) -> bytes:
    seal = sealer(password)
    package = b"".join(seal.encrypt(io.BytesIO(data)))
    assert len(package) == seal.size(len(data))
    return package


def _decrypt(package: bytes, password: str = PASSWORD) -> bytes:
    return b"".join(open_package(io.BytesIO(package), password))


def _upload_headers(
    password: str | None = PASSWORD, filename: str = "umzug.audioarr"
) -> dict[str, str]:
    headers = {"Content-Type": "application/octet-stream", "X-Backup-Filename": quote(filename)}
    if password is not None:
        headers["X-Backup-Password"] = quote(password)
    return headers


# --------------------------------------------------------------------------- the package


@pytest.mark.parametrize("size", [0, 1, CHUNK - 1, CHUNK, CHUNK + 1, 2 * CHUNK, 2 * CHUNK + 7])
def test_a_package_gives_back_exactly_what_went_in(size: int) -> None:
    data = bytes(index % 251 for index in range(size))

    package = _encrypt(data)

    assert package.startswith(MAGIC)
    assert data[:64] not in package[len(MAGIC) + 200 :] or size == 0
    assert _decrypt(package) == data


def test_the_wrong_password_is_told_apart_from_a_damaged_package() -> None:
    package = _encrypt(b"x" * (CHUNK + 10))

    with pytest.raises(WrongPasswordError):
        _decrypt(package, "ein anderes Passwort")
    flipped = bytearray(package)
    flipped[-20] ^= 1
    with pytest.raises(DamagedPackageError):
        _decrypt(bytes(flipped))


@pytest.mark.parametrize(
    "cut",
    [
        pytest.param(lambda package: package[:-1], id="one byte short"),
        pytest.param(lambda package: package[: -(10 + 16)], id="last record missing"),
        pytest.param(lambda package: package[:30], id="header cut"),
    ],
)
def test_a_cut_off_package_is_noticed(cut: object) -> None:
    package = _encrypt(b"y" * (CHUNK + 10))

    with pytest.raises((DamagedPackageError, BackupError)):
        _decrypt(cut(package))  # type: ignore[operator]


def test_a_package_from_elsewhere_cannot_demand_any_cost() -> None:
    package = _encrypt(b"z")
    length = int.from_bytes(package[len(MAGIC) : len(MAGIC) + 4])
    start = len(MAGIC) + 4
    header = json.loads(package[start : start + length])
    header["n"] = 2**24
    encoded = json.dumps(header).encode()
    forged = MAGIC + len(encoded).to_bytes(4) + encoded + package[start + length :]

    with pytest.raises(DamagedPackageError):
        _decrypt(forged)


@pytest.mark.parametrize("password", ["kurz", " " * 12, "x" * 257])
def test_weak_passwords_are_refused(password: str) -> None:
    with pytest.raises(PasswordError):
        check_password(password)


def test_the_password_is_compared_in_one_unicode_form() -> None:
    composed = "Umzug Grüße 2026"
    decomposed = "Umzug Grüße 2026"
    assert composed != decomposed

    assert _decrypt(_encrypt(b"data", composed), decomposed) == b"data"


# --------------------------------------------------------------------------- uploads


async def test_an_uploaded_package_becomes_a_restorable_backup(
    settings: Settings, tmp_path: Path
) -> None:
    async with _running(settings) as app:
        await app.state.settings_store.update("prowlarr", {"url": "http://alt.test"})
        original = create_backup(settings, label="export")
    package = write_package(original.path, tmp_path / "umzug.audioarr", PASSWORD)
    assert is_package(package)
    other = Settings(config_dir=tmp_path / "neu", static_dir=tmp_path / "static")

    stored = store_upload(other, package, PASSWORD, filename="umzug.audioarr")

    assert (stored.kind, stored.label, stored.has_key) == ("full", "uploaded", True)
    assert stored.revision == original.revision
    assert stored.version == original.version
    assert stored.path.stat().st_mode & 0o777 == 0o600
    assert read_backup(stored.path).created_at == original.created_at
    with tarfile.open(stored.path) as archive:
        manifest = json.loads(archive.extractfile("manifest.json").read())  # type: ignore[union-attr]
    assert manifest["source_label"] == "export"
    assert [path.name for path in other.backup_dir.iterdir()] == [stored.name]


async def test_a_plain_backup_archive_can_be_uploaded_too(
    settings: Settings, tmp_path: Path
) -> None:
    async with _running(settings):
        original = create_backup(settings, label="manual")
    other = Settings(config_dir=tmp_path / "neu", static_dir=tmp_path / "static")

    stored = store_upload(other, original.path, None, filename=original.name)

    assert stored.label == "uploaded"
    assert original.path.exists()


@pytest.mark.parametrize(
    ("content", "password", "error", "message"),
    [
        pytest.param(b"kein Archiv", None, BackupError, "weder", id="garbage"),
        pytest.param(None, None, PasswordError, "fehlt das Passwort", id="no password"),
        pytest.param(None, "falsches Passwort", WrongPasswordError, "stimmt nicht", id="wrong"),
    ],
)
def test_uploads_that_cannot_be_used_are_refused(
    settings: Settings,
    tmp_path: Path,
    content: bytes | None,
    password: str | None,
    error: type[Exception],
    message: str,
) -> None:
    upload = tmp_path / "upload"
    upload.write_bytes(content if content is not None else _encrypt(b"egal"))

    with pytest.raises(error, match=message):
        store_upload(settings, upload, password)

    assert not [path for path in settings.backup_dir.iterdir() if not path.name.startswith(".")]


def test_an_upload_from_a_newer_version_is_refused(settings: Settings, tmp_path: Path) -> None:
    database = tmp_path / "audioarr.db"
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("CREATE TABLE alembic_version (version_num TEXT)")
        connection.execute("INSERT INTO alembic_version VALUES ('9999_from_the_future')")
        connection.commit()
    upload = tmp_path / "neuer.tar"
    with tarfile.open(upload, "w") as archive:
        manifest = json.dumps({"format": 1, "label": "manual"}).encode()
        info = tarfile.TarInfo("manifest.json")
        info.size = len(manifest)
        archive.addfile(info, io.BytesIO(manifest))
        archive.add(database, arcname="audioarr.db")

    with pytest.raises(BackupError, match="neueren AudioARR-Version"):
        store_upload(settings, upload, None, filename="neuer.tar")


# --------------------------------------------------------------------------- over the API


async def test_package_download_upload_and_restore_with_restart(
    app: FastAPI, signed_in: httpx.AsyncClient, settings: Settings, server: _FakeServer
) -> None:
    status = (await signed_in.get("/api/v1/system/status")).json()
    assert status["can_restart"] is True
    assert status["restored"] is None

    download = await signed_in.post("/api/v1/system/backups/package", json={"password": PASSWORD})

    assert download.status_code == 200, download.text
    assert download.headers["content-disposition"].startswith(
        'attachment; filename="audioarr-umzug-'
    )
    assert int(download.headers["content-length"]) == len(download.content)
    assert download.content.startswith(MAGIC)
    [export] = (await signed_in.get("/api/v1/system/backups")).json()
    assert export["label"] == "export"

    uploaded = await signed_in.post(
        "/api/v1/system/backups/upload", content=download.content, headers=_upload_headers()
    )

    assert uploaded.status_code == 201, uploaded.text
    backup = uploaded.json()
    assert (backup["label"], backup["has_key"]) == ("uploaded", True)
    planned = await signed_in.post(f"/api/v1/system/backups/{backup['name']}/restore?restart=true")
    assert planned.status_code == 202, planned.text
    assert planned.json()["restarting"] is True
    assert restart.requested()
    assert pending_restore(settings) == backup["name"]


async def test_package_of_an_existing_backup_and_refusals(
    signed_in: httpx.AsyncClient, settings: Settings
) -> None:
    short = await signed_in.post("/api/v1/system/backups/package", json={"password": "kurz"})
    assert short.status_code == 422
    assert "mindestens 10" in short.json()["detail"]
    missing = await signed_in.post(
        "/api/v1/system/backups/package",
        json={"password": PASSWORD, "backup": f"{FULL_PREFIX}20990101-000000-manual.tar"},
    )
    assert missing.status_code == 404
    daily = create_backup(settings, label="daily")

    packed = await signed_in.post(
        "/api/v1/system/backups/package", json={"password": PASSWORD, "backup": daily.name}
    )

    assert packed.status_code == 200
    assert len(list_backups(settings)) == 1  # no new backup for an existing one
    tar = _decrypt(packed.content)
    with tarfile.open(fileobj=io.BytesIO(tar)) as archive:
        assert sorted(archive.getnames()) == ["audioarr.db", "manifest.json", "secret.key"]


async def test_upload_refusals_over_the_api(
    signed_in: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch, settings: Settings
) -> None:
    package = _encrypt(b"egal")

    wrong = await signed_in.post(
        "/api/v1/system/backups/upload",
        content=package,
        headers=_upload_headers("ganz falsches Passwort"),
    )
    without = await signed_in.post(
        "/api/v1/system/backups/upload", content=package, headers=_upload_headers(None)
    )
    empty = await signed_in.post(
        "/api/v1/system/backups/upload", content=b"", headers=_upload_headers()
    )
    garbage = await signed_in.post(
        "/api/v1/system/backups/upload", content=b"x" * 600, headers=_upload_headers()
    )
    monkeypatch.setattr(backup_upload, "MAX_UPLOAD_BYTES", 100)
    large = await signed_in.post(
        "/api/v1/system/backups/upload", content=b"x" * 101, headers=_upload_headers()
    )

    assert (wrong.status_code, wrong.json()["detail"]) == (422, "Das Passwort stimmt nicht")
    assert without.status_code == 422
    assert empty.status_code == 422
    assert garbage.status_code == 409
    assert large.status_code == 413
    assert not list(settings.backup_dir.iterdir())


async def test_restart_needs_audioarr_serve(client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/v1/system/status")).json()["can_restart"] is False

    response = await client.post("/api/v1/system/restart")

    assert response.status_code == 409
    assert "Container" in response.json()["detail"]


async def test_restart_stops_the_server(
    client: httpx.AsyncClient, server: _FakeServer, anonymous_client: httpx.AsyncClient
) -> None:
    assert (await anonymous_client.post("/api/v1/system/restart")).status_code == 401

    response = await client.post("/api/v1/system/restart")

    assert response.status_code == 202
    assert restart.requested()
    events = (await client.get("/api/v1/history", params={"event_type": "system.restart"})).json()
    assert events


# --------------------------------------------------------------------------- the whole move


async def test_a_move_to_a_new_host_with_the_setup_code(
    tmp_path: Path, server: _FakeServer
) -> None:
    old = Settings(config_dir=tmp_path / "alt", static_dir=tmp_path / "static")
    new = Settings(config_dir=tmp_path / "neu", static_dir=tmp_path / "static")
    async with _running(old) as app, _client(app) as client:
        await app.state.settings_store.update(
            "prowlarr", {"url": "http://prowlarr.alt:9696", "api_key": "geheimer-schluessel"}
        )
        await app.state.auth.setup(
            code=app.state.auth._setup_code,
            username="alex",
            password="ein langes Passwort",
            client="test",
        )
        package = (
            await client.post("/api/v1/system/backups/package", json={"password": PASSWORD})
        ).content

    async with _running(new) as app, _client(app, admin=False) as browser:
        assert (await browser.get("/api/v1/auth/status")).json()["setup_required"] is True
        code = app.state.auth._setup_code
        wrong_code = await browser.post(
            "/api/v1/auth/setup/restore",
            content=package,
            headers={**_upload_headers(), "X-Setup-Code": "AAAA-BBBB"},
        )
        assert wrong_code.status_code == 401
        assert wrong_code.json()["detail"]["code"] == "invalid_setup_code"
        wrong_password = await browser.post(
            "/api/v1/auth/setup/restore",
            content=package,
            headers={**_upload_headers("falsches Passwort!"), "X-Setup-Code": code},
        )
        assert wrong_password.status_code == 422

        taken_over = await browser.post(
            "/api/v1/auth/setup/restore",
            content=package,
            headers={**_upload_headers(), "X-Setup-Code": code},
        )

        assert taken_over.status_code == 202, taken_over.text
        assert taken_over.json()["restarting"] is True
        assert restart.requested()
        assert pending_restore(new) == taken_over.json()["backup"]

    # The restart: the next start restores the package, with the key of the old host.
    async with _running(new) as app, _client(app) as client:
        prowlarr = app.state.settings_store.current.prowlarr
        assert prowlarr.url == "http://prowlarr.alt:9696"
        assert prowlarr.api_key.get_secret_value() == "geheimer-schluessel"
        assert app.state.auth.setup_required is False
        status = (await client.get("/api/v1/system/status")).json()
        assert status["restored"]["backup"] == taken_over.json()["backup"]
        assert status["restored"]["error"] is None
        assert status["restored"]["safety_backup"]
        assert (await client.get("/api/v1/auth/status")).json()["setup_required"] is False
    async with _running(new) as app, _client(app, admin=False) as browser:
        done = await browser.post(
            "/api/v1/auth/setup/restore",
            content=package,
            headers={**_upload_headers(), "X-Setup-Code": "egal"},
        )
        assert done.status_code == 409
        assert done.json()["detail"]["code"] == "setup_done"
    assert _setting(new.database_path, "prowlarr.url") == "http://prowlarr.alt:9696"


async def test_the_command_line_exports_and_restores_a_package(
    settings: Settings,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    monkeypatch.setenv(cli.PASSWORD_ENV, PASSWORD)
    target = tmp_path / "umzug.audioarr"
    async with _running(settings) as app:
        await app.state.settings_store.update("prowlarr", {"url": "http://alt.test"})
        cli.main(["export", str(target)])
        await app.state.settings_store.update("prowlarr", {"url": "http://neu.test"})
    assert "Umzugspaket geschrieben" in capsys.readouterr().out
    assert is_package(target)
    with pytest.raises(SystemExit):
        cli.main(["export", str(target)])  # never overwrites
    assert "gibt es schon" in capsys.readouterr().err

    cli.main(["restore", str(target)])

    out = capsys.readouterr().out
    assert "Übernommen als" in out
    assert "Eingespielt" in out
    assert _setting(settings.database_path, "prowlarr.url") == "http://alt.test"
    monkeypatch.setenv(cli.PASSWORD_ENV, "falsches Passwort")
    with pytest.raises(SystemExit):
        cli.main(["restore", str(target)])
    assert "stimmt nicht" in capsys.readouterr().err
