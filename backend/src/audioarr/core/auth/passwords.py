"""Password hashing with scrypt from the standard library.

Stored form: ``scrypt$<n>$<r>$<p>$<salt>$<hash>`` (salt and hash URL-safe base64). The cost
parameters travel with the hash, so they can be raised later without breaking old hashes.
Hashing takes around 100 ms on purpose; call it through ``asyncio.to_thread``.
"""

import base64
import hashlib
import hmac
import secrets

MIN_PASSWORD_LENGTH = 10
MAX_PASSWORD_LENGTH = 256

_N = 2**15
_R = 8
_P = 1
_SALT_BYTES = 16
_HASH_BYTES = 32
# scrypt needs 128 * r * n bytes; the default limit of OpenSSL is lower than that.
_MAXMEM = 2 * 128 * _R * _N


class PasswordPolicyError(ValueError):
    """The new password does not meet the rules. The message is safe to show."""


def check_password_policy(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise PasswordPolicyError(f"at least {MIN_PASSWORD_LENGTH} characters")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise PasswordPolicyError(f"at most {MAX_PASSWORD_LENGTH} characters")
    if not password.strip():
        raise PasswordPolicyError("must not be only whitespace")


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(_SALT_BYTES)
    digest = _scrypt(password, salt, _N, _R, _P, _HASH_BYTES)
    return "$".join(("scrypt", str(_N), str(_R), str(_P), _b64(salt), _b64(digest)))


def verify_password(password: str, encoded: str) -> bool:
    """Constant-time check. A damaged or unknown hash never matches."""
    try:
        scheme, n, r, p, salt, expected = encoded.split("$")
        if scheme != "scrypt":
            return False
        expected_bytes = _unb64(expected)
        digest = _scrypt(password, _unb64(salt), int(n), int(r), int(p), len(expected_bytes))
    except ValueError:
        return False
    return hmac.compare_digest(digest, expected_bytes)


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int, length: int) -> bytes:
    if len(password) > MAX_PASSWORD_LENGTH:
        # Never spend time on absurd input; such a password cannot have been set.
        raise ValueError("password too long")
    return hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=n, r=r, p=p, maxmem=_MAXMEM, dklen=length
    )


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
