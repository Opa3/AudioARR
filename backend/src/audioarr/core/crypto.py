"""Encryption of secrets at rest.

Tokens and passwords entered in the web UI are stored as ciphertext. The key lives in a file
next to the database (``/config/secret.key``), not in the database: a copy of the database
alone, for example a backup handed on for debugging, reveals no credentials.
"""

import logging
import os
from pathlib import Path
from typing import Self

from cryptography.fernet import Fernet, InvalidToken

from audioarr.logging import register_secret

logger = logging.getLogger(__name__)

_KEY_FILE_MODE = 0o600


class SecretKeyError(RuntimeError):
    """The key file exists but cannot be used."""


class SecretDecryptionError(Exception):
    """A stored secret does not belong to the current key (or is damaged)."""


class SecretCipher:
    """Authenticated symmetric encryption (Fernet: AES-128-CBC with HMAC-SHA256)."""

    def __init__(self, key: bytes) -> None:
        try:
            self._fernet = Fernet(key)
        except ValueError as exc:
            raise SecretKeyError("the secret key is not a valid Fernet key") from exc
        register_secret(key.decode("ascii", errors="ignore"))

    @classmethod
    def load_or_create(cls, path: Path) -> Self:
        """Read the key file, or create it with a fresh random key on the first start."""
        try:
            key = path.read_bytes().strip()
        except FileNotFoundError:
            return cls(_create_key_file(path))

        try:
            cipher = cls(key)
        except SecretKeyError as exc:
            raise SecretKeyError(
                f"{path} is not a valid key file. Restore it from a backup, or delete it and "
                "enter all tokens again."
            ) from exc
        _restrict_permissions(path)
        return cipher

    def encrypt(self, plaintext: str) -> str:
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")

    def decrypt(self, token: str) -> str:
        try:
            return self._fernet.decrypt(token.encode("ascii")).decode("utf-8")
        except (InvalidToken, UnicodeError) as exc:
            raise SecretDecryptionError("secret cannot be decrypted with the current key") from exc


def _create_key_file(path: Path) -> bytes:
    key = Fernet.generate_key()
    path.parent.mkdir(parents=True, exist_ok=True)
    # O_EXCL: never overwrite a key that appeared in the meantime. The mode is set at creation,
    # so the key is never readable by others, not even for a moment.
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, _KEY_FILE_MODE)
    with os.fdopen(descriptor, "wb") as key_file:
        key_file.write(key + b"\n")
    logger.info("Created a new secret key at %s. Keep it in your backups of /config.", path)
    return key


def _restrict_permissions(path: Path) -> None:
    try:
        if path.stat().st_mode & 0o077:
            path.chmod(_KEY_FILE_MODE)
            logger.warning("%s was readable by others, permissions set to 600", path)
    except OSError:
        logger.warning("Could not check the permissions of %s", path)
