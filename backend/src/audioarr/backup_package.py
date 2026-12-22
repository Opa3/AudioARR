"""Move packages and uploaded backups (AP-230, AP-231).

A full backup holds ``secret.key`` and with it every token. To leave the host it travels as a
**move package**: the backup archive, encrypted with a key derived from a password that
AudioARR never stores. On the new host the package (or a plain archive from ``/config/backups``
of another AudioARR) is uploaded, checked like a restore and stored as backup ``uploaded``.

Layout of a package (integers big-endian)::

    MAGIC                      b"AUDIOARR-PACKAGE\\n"
    header length              4 bytes
    header                     JSON: KDF and its parameters, salt, nonce prefix, chunk size,
                               verifier
    records                    the archive in chunks of ``chunk`` bytes, each encrypted with
                               AES-256-GCM (ciphertext and 16-byte tag), the last one shorter
                               or empty

The nonce of a record is the 7-byte prefix, the record number (4 bytes) and one byte that is 1
for the last record (the STREAM construction): records cannot be reordered, dropped or cut off
unnoticed. The whole header is the associated data of every record, so a changed parameter is
noticed too. The verifier, a hash of a second key from the same scrypt output, tells a wrong
password apart from a damaged file.
"""

import base64
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import shutil
import struct
import tarfile
import tempfile
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import IO, Any, Final

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from audioarr.backup import (
    FULL_PREFIX,
    BackupError,
    BackupInfo,
    _add_bytes,
    _check_integrity,
    _copy,
    _free_name,
    _member,
    _open_archive,
    _revision_of,
    find_backup,
    read_backup,
    revision_is_known,
)
from audioarr.config import Settings

logger = logging.getLogger(__name__)

MAGIC: Final = b"AUDIOARR-PACKAGE\n"
PACKAGE_SUFFIX: Final = ".audioarr"
MIN_PASSWORD_LENGTH: Final = 10
MAX_PASSWORD_LENGTH: Final = 256
MAX_UPLOAD_BYTES: Final = 2 * 1024**3
"""Largest file accepted as upload. A database with years of history stays far below."""

CHUNK: Final = 1024 * 1024
_TAG: Final = 16
_NONCE_PREFIX: Final = 7
_MAX_HEADER: Final = 4096
_MAX_RECORDS: Final = 2**32 - 1
_SCRYPT_N = 2**17
"""Cost of scrypt for new packages: about half a second and 128 MiB once per package."""
_SCRYPT_R: Final = 8
_SCRYPT_P: Final = 1
_MAX_SCRYPT_N: Final = 2**20
"""A package from elsewhere decides the cost of opening it; anything above is refused."""


class PasswordError(BackupError):
    """The password cannot be used for a package (too short, too long, missing)."""


class WrongPasswordError(BackupError):
    """The password does not open this package."""


class DamagedPackageError(BackupError):
    """The package was cut off or changed."""


# --------------------------------------------------------------------------- password


def check_password(password: str) -> str:
    """The password as it is used (Unicode NFC), or ``PasswordError``."""
    normalized = unicodedata.normalize("NFC", password)
    if len(normalized) < MIN_PASSWORD_LENGTH:
        raise PasswordError(f"Das Passwort braucht mindestens {MIN_PASSWORD_LENGTH} Zeichen")
    if len(normalized) > MAX_PASSWORD_LENGTH:
        raise PasswordError(f"Das Passwort darf höchstens {MAX_PASSWORD_LENGTH} Zeichen haben")
    if not normalized.strip():
        raise PasswordError("Das Passwort darf nicht nur aus Leerzeichen bestehen")
    return normalized


def _derive(password: str, salt: bytes, n: int, r: int, p: int) -> tuple[bytes, bytes]:
    """Key for AES-GCM and the verifier, from one scrypt run."""
    material = hashlib.scrypt(
        unicodedata.normalize("NFC", password).encode("utf-8"),
        salt=salt,
        n=n,
        r=r,
        p=p,
        maxmem=2 * 128 * r * n,
        dklen=64,
    )
    return material[:32], hashlib.sha256(material[32:]).digest()


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


# --------------------------------------------------------------------------- seal


@dataclass(frozen=True)
class Sealer:
    """Encrypts one archive. Built by ``sealer`` (slow: scrypt), used once."""

    prefix: bytes
    """``MAGIC``, header length and header: the start of the file and the associated data."""
    _aead: AESGCM
    _nonce: bytes

    def size(self, plain_size: int) -> int:
        """Exact size of the package for an archive of ``plain_size`` bytes."""
        records = max(1, -(-plain_size // CHUNK))
        if plain_size % CHUNK == 0 and plain_size:
            records += 1  # a full last chunk is followed by an empty final record
        return len(self.prefix) + plain_size + records * _TAG

    def encrypt(self, source: IO[bytes]) -> Iterator[bytes]:
        """The package piece by piece: the prefix, then one record per chunk."""
        yield self.prefix
        number = 0
        current = source.read(CHUNK)
        while True:
            following = source.read(CHUNK) if len(current) == CHUNK else b""
            last = not following and len(current) < CHUNK
            yield self._aead.encrypt(_nonce(self._nonce, number, last), current, self.prefix)
            if last:
                return
            number += 1
            if number > _MAX_RECORDS:  # pragma: no cover - 4 PiB
                raise BackupError("Die Sicherung ist zu groß für ein Umzugspaket")
            current = following


def sealer(password: str, *, n: int | None = None) -> Sealer:
    """Prepare the encryption with ``password`` (checked with ``check_password`` first)."""
    password = check_password(password)
    n = n or _SCRYPT_N
    salt = secrets.token_bytes(16)
    nonce = secrets.token_bytes(_NONCE_PREFIX)
    key, verifier = _derive(password, salt, n, _SCRYPT_R, _SCRYPT_P)
    header = {
        "format": 1,
        "kdf": "scrypt",
        "n": n,
        "r": _SCRYPT_R,
        "p": _SCRYPT_P,
        "salt": _b64(salt),
        "nonce": _b64(nonce),
        "chunk": CHUNK,
        "verifier": _b64(verifier),
    }
    encoded = json.dumps(header, separators=(",", ":")).encode()
    prefix = MAGIC + struct.pack(">I", len(encoded)) + encoded
    return Sealer(prefix=prefix, _aead=AESGCM(key), _nonce=nonce)


def _nonce(prefix: bytes, number: int, last: bool) -> bytes:
    return prefix + struct.pack(">I", number) + (b"\x01" if last else b"\x00")


def write_package(archive: Path, target: Path, password: str, *, n: int | None = None) -> Path:
    """Encrypt the backup ``archive`` into ``target`` (command line)."""
    seal = sealer(password, n=n)
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "wb") as out, archive.open("rb") as source:
        for piece in seal.encrypt(source):
            out.write(piece)
    return target


# --------------------------------------------------------------------------- open


def is_package(path: Path) -> bool:
    with path.open("rb") as file:
        return file.read(len(MAGIC)) == MAGIC


def _read_header(source: IO[bytes]) -> tuple[bytes, dict[str, Any]]:
    if source.read(len(MAGIC)) != MAGIC:
        raise BackupError("Die Datei ist kein Umzugspaket von AudioARR")
    raw_length = source.read(4)
    if len(raw_length) != 4:
        raise DamagedPackageError("Das Umzugspaket ist unvollständig")
    [length] = struct.unpack(">I", raw_length)
    if not 0 < length <= _MAX_HEADER:
        raise DamagedPackageError("Das Umzugspaket ist beschädigt (Kopf)")
    encoded = source.read(length)
    if len(encoded) != length:
        raise DamagedPackageError("Das Umzugspaket ist unvollständig")
    try:
        header = json.loads(encoded)
    except ValueError as exc:
        raise DamagedPackageError("Das Umzugspaket ist beschädigt (Kopf)") from exc
    if not isinstance(header, dict) or header.get("format") != 1 or header.get("kdf") != "scrypt":
        raise BackupError(
            "Das Umzugspaket hat ein unbekanntes Format; "
            "es stammt von einer neueren AudioARR-Version"
        )
    return MAGIC + raw_length + encoded, header


def _parameters(header: dict[str, Any]) -> tuple[int, int, int, bytes, bytes, bytes, int]:
    try:
        n, r, p, chunk = (int(header[key]) for key in ("n", "r", "p", "chunk"))
        salt = base64.b64decode(header["salt"], validate=True)
        nonce = base64.b64decode(header["nonce"], validate=True)
        verifier = base64.b64decode(header["verifier"], validate=True)
    except (KeyError, TypeError, ValueError) as exc:
        raise DamagedPackageError("Das Umzugspaket ist beschädigt (Kopf)") from exc
    plausible = (
        2 <= n <= _MAX_SCRYPT_N
        and n & (n - 1) == 0
        and 1 <= r <= 32
        and 1 <= p <= 4
        and chunk == CHUNK
        and len(salt) >= 16
        and len(nonce) == _NONCE_PREFIX
        and len(verifier) == 32
    )
    if not plausible:
        raise DamagedPackageError("Das Umzugspaket ist beschädigt (Kopf)")
    return n, r, p, salt, nonce, verifier, chunk


def open_package(source: IO[bytes], password: str) -> Iterator[bytes]:
    """The archive inside the package, piece by piece. Checks the password before the first
    piece; a damaged or cut-off package raises ``DamagedPackageError`` at the point where it is
    noticed, at the latest after the last piece."""
    prefix, header = _read_header(source)
    n, r, p, salt, nonce, verifier, chunk = _parameters(header)
    if len(password) > MAX_PASSWORD_LENGTH * 4:
        raise WrongPasswordError("Das Passwort stimmt nicht")
    key, expected = _derive(password, salt, n, r, p)
    if not hmac.compare_digest(expected, verifier):
        raise WrongPasswordError("Das Passwort stimmt nicht")
    return _records(source, AESGCM(key), nonce, prefix, chunk)


def _records(
    source: IO[bytes], aead: AESGCM, nonce: bytes, prefix: bytes, chunk: int
) -> Iterator[bytes]:
    size = chunk + _TAG
    number = 0
    current = source.read(size)
    while True:
        if len(current) < _TAG:
            raise DamagedPackageError("Das Umzugspaket ist unvollständig")
        following = source.read(size) if len(current) == size else b""
        last = not following
        try:
            yield aead.decrypt(_nonce(nonce, number, last), current, prefix)
        except InvalidTag as exc:
            raise DamagedPackageError("Das Umzugspaket ist beschädigt oder unvollständig") from exc
        if last:
            if source.read(1):  # pragma: no cover - a record shorter than ``size`` ends it
                raise DamagedPackageError("Das Umzugspaket hat Daten nach dem Ende")
            return
        number += 1
        current = following


# --------------------------------------------------------------------------- store uploads


def store_upload(
    settings: Settings, upload: Path, password: str | None, *, filename: str = ""
) -> BackupInfo:
    """Check an uploaded file and keep it as backup ``uploaded`` in ``backup_dir``.

    ``upload`` is a move package (needs ``password``) or a full backup archive. The database
    inside must be undamaged and known to this version, exactly as a restore will demand.
    ``filename`` is the name the file had for the person, used in messages. The file ``upload``
    itself is left alone; the caller deletes it.
    """
    backup_dir = settings.backup_dir
    backup_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=backup_dir, prefix=".tmp-") as scratch_name:
        scratch = Path(scratch_name)
        # Messages name the archive by its file name: give it the one the person knows.
        archive = scratch / _display_name(filename)
        if is_package(upload):
            if not password:
                raise PasswordError("Für ein Umzugspaket fehlt das Passwort")
            with upload.open("rb") as source, archive.open("wb") as out:
                for piece in open_package(source, password):
                    out.write(piece)
        elif tarfile.is_tarfile(upload):
            try:
                archive.hardlink_to(upload)
            except OSError:
                shutil.copyfile(upload, archive)
        else:
            raise BackupError(
                "Die Datei ist weder ein Umzugspaket noch eine Sicherung von AudioARR"
            )
        return _repack(settings, archive, scratch)


def _display_name(filename: str) -> str:
    name = re.sub(r"[^0-9A-Za-z._ -]", "_", Path(filename).name)[:120].strip(" .")
    return name if name and name not in {"audioarr.db", "secret.key", "stored.tar"} else "Upload"


def _repack(settings: Settings, archive: Path, scratch: Path) -> BackupInfo:
    """Copy the archive with a checked database and the label ``uploaded`` into backup_dir."""
    database = scratch / "audioarr.db"
    key = scratch / "secret.key"
    with _open_archive(archive) as (opened, manifest):
        _copy(_member(opened, "audioarr.db"), database)
        names = {member.name for member in opened.getmembers()}
        has_key = "secret.key" in names
        if has_key:
            _copy(_member(opened, "secret.key"), key)
    _check_integrity(database, archive.name)
    revision = _revision_of(database)
    if revision is None:
        raise BackupError("Die Sicherung enthält keine AudioARR-Datenbank")
    if not revision_is_known(revision):
        raise BackupError(
            f"Die Sicherung stammt von einer neueren AudioARR-Version (Datenbank-Revision "
            f"{revision}). Erst AudioARR auf diesem Host aktualisieren"
        )
    now = datetime.now(UTC)
    updated = {
        **manifest,
        "revision": revision,
        "has_key": has_key,
        "label": "uploaded",
        "uploaded_at": now.isoformat(),
        "source_label": manifest.get("label"),
    }
    partial = scratch / "stored.tar"
    with tarfile.open(partial, "w") as out:
        _add_bytes(out, "manifest.json", json.dumps(updated, indent=2).encode())
        out.add(database, arcname="audioarr.db")
        if has_key:
            out.add(key, arcname="secret.key")
    partial.chmod(0o600)
    target = _free_name(settings.backup_dir, f"{FULL_PREFIX}{now:%Y%m%d-%H%M%S}-uploaded", ".tar")
    partial.replace(target)
    logger.info("Uploaded backup stored as %s (revision %s)", target.name, revision)
    return read_backup(target)


def full_backup(settings: Settings, name: str) -> BackupInfo:
    """The full backup ``name``, for packing. A copy before a migration has no key and does
    not move a whole AudioARR."""
    backup = read_backup(find_backup(settings, name))
    if backup.kind != "full":
        raise BackupError(
            f"„{name}“ ist nur eine Datenbank-Kopie ohne Schlüssel und taugt nicht für einen Umzug"
        )
    return backup


def package_name(backup: BackupInfo) -> str:
    return f"audioarr-umzug-{backup.created_at:%Y%m%d-%H%M%S}{PACKAGE_SUFFIX}"
