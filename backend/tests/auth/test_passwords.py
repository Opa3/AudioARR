import pytest

from audioarr.core.auth.passwords import (
    PasswordPolicyError,
    check_password_policy,
    hash_password,
    verify_password,
)


def test_hash_verifies_only_the_same_password() -> None:
    encoded = hash_password("correct horse battery")

    assert encoded.startswith("scrypt$32768$8$1$")
    assert "correct horse" not in encoded
    assert verify_password("correct horse battery", encoded)
    assert not verify_password("correct horse batterY", encoded)


def test_same_password_gets_a_new_salt_each_time() -> None:
    assert hash_password("correct horse battery") != hash_password("correct horse battery")


@pytest.mark.parametrize(
    "encoded",
    ["", "plain", "bcrypt$1$2$3$4$5", "scrypt$x$8$1$salt$hash", "scrypt$32768$8$1$!!$!!"],
)
def test_damaged_hashes_never_match(encoded: str) -> None:
    assert not verify_password("anything at all", encoded)


def test_absurdly_long_input_is_refused_without_hashing() -> None:
    encoded = hash_password("correct horse battery")

    assert not verify_password("x" * 10_000, encoded)


@pytest.mark.parametrize("password", ["short", "         ", "x" * 300])
def test_policy_refuses_weak_or_absurd_passwords(password: str) -> None:
    with pytest.raises(PasswordPolicyError):
        check_password_policy(password)


def test_policy_accepts_a_passphrase() -> None:
    check_password_policy("Hörbuch und Kaffee")
