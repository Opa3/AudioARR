import stat
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from audioarr.core.crypto import SecretCipher, SecretDecryptionError, SecretKeyError


def test_first_start_creates_a_private_key_file(tmp_path: Path) -> None:
    key_path = tmp_path / "config" / "secret.key"

    SecretCipher.load_or_create(key_path)

    assert stat.S_IMODE(key_path.stat().st_mode) == 0o600
    Fernet(key_path.read_bytes().strip())  # raises if the file is not a usable key


def test_the_same_key_file_decrypts_after_a_restart(tmp_path: Path) -> None:
    key_path = tmp_path / "secret.key"
    token = SecretCipher.load_or_create(key_path).encrypt("prowlarr-api-key-123")

    assert "prowlarr-api-key-123" not in token
    assert SecretCipher.load_or_create(key_path).decrypt(token) == "prowlarr-api-key-123"


def test_encrypting_twice_gives_different_ciphertext(tmp_path: Path) -> None:
    cipher = SecretCipher.load_or_create(tmp_path / "secret.key")

    assert cipher.encrypt("same") != cipher.encrypt("same")


def test_a_different_key_cannot_decrypt(tmp_path: Path) -> None:
    token = SecretCipher.load_or_create(tmp_path / "a.key").encrypt("geheim")
    other = SecretCipher.load_or_create(tmp_path / "b.key")

    with pytest.raises(SecretDecryptionError):
        other.decrypt(token)


def test_tampered_ciphertext_is_refused(tmp_path: Path) -> None:
    cipher = SecretCipher.load_or_create(tmp_path / "secret.key")
    token = cipher.encrypt("geheim")
    tampered = token[:-4] + ("AAAA" if not token.endswith("AAAA") else "BBBB")

    with pytest.raises(SecretDecryptionError):
        cipher.decrypt(tampered)


def test_a_broken_key_file_is_reported_and_not_replaced(tmp_path: Path) -> None:
    key_path = tmp_path / "secret.key"
    key_path.write_text("not a key")

    with pytest.raises(SecretKeyError, match=r"secret\.key"):
        SecretCipher.load_or_create(key_path)

    assert key_path.read_text() == "not a key"


def test_permissions_of_an_existing_key_file_are_tightened(tmp_path: Path) -> None:
    key_path = tmp_path / "secret.key"
    key_path.write_bytes(Fernet.generate_key())
    key_path.chmod(0o644)

    SecretCipher.load_or_create(key_path)

    assert stat.S_IMODE(key_path.stat().st_mode) == 0o600


def test_the_key_itself_never_shows_up_in_logs(tmp_path: Path) -> None:
    from audioarr.logging import redact

    key_path = tmp_path / "secret.key"
    SecretCipher.load_or_create(key_path)
    key = key_path.read_text().strip()

    assert key not in redact(f"key is {key}")
