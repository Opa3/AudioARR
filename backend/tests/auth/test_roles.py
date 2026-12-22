import json

import pytest

from audioarr.core.auth import Role
from audioarr.core.auth.roles import (
    SESSION_GROUPS_MAX_BYTES,
    abs_role,
    groups_for_session,
    oidc_role,
    proxy_role,
)
from audioarr.core.settings import AbsLoginSettings, OidcSettings, ProxyAuthSettings


def oidc(**values: object) -> OidcSettings:
    return OidcSettings.model_validate(values)


@pytest.mark.parametrize(
    ("settings", "groups", "role"),
    [
        # As before roles existed: everyone allowed in is an admin.
        ({}, ("family",), Role.ADMIN),
        ({"allowed_groups": ["audioarr"]}, ("audioarr",), Role.ADMIN),
        ({"allowed_groups": ["audioarr"]}, ("family",), None),
        # With admin groups the rest are portal users.
        ({"admin_groups": ["admins"]}, ("admins", "family"), Role.ADMIN),
        ({"admin_groups": ["admins"]}, ("family",), Role.USER),
        ({"admin_groups": ["admins"]}, (), Role.USER),
        ({"admin_groups": ["admins"], "allowed_groups": ["audioarr"]}, ("audioarr",), Role.USER),
        ({"admin_groups": ["admins"], "allowed_groups": ["audioarr"]}, ("family",), None),
        # Members of an admin group always get in.
        ({"admin_groups": ["admins"], "allowed_groups": ["audioarr"]}, ("admins",), Role.ADMIN),
        # Subgroups by their path, as Keycloak sends them without the leading slash.
        ({"admin_groups": ["/home/admins"]}, ("home/admins",), Role.ADMIN),
    ],
)
def test_role_for_groups(
    settings: dict[str, object], groups: tuple[str, ...], role: Role | None
) -> None:
    assert oidc_role(groups, oidc(**settings)) is role


def test_session_from_before_roles() -> None:
    assert oidc_role(None, oidc()) is Role.ADMIN
    assert oidc_role(None, oidc(admin_groups=["admins"])) is Role.USER
    assert oidc_role(None, oidc(allowed_groups=["audioarr"])) is Role.ADMIN


def test_session_keeps_the_groups_that_matter_first() -> None:
    settings = oidc(admin_groups=["admins"], allowed_groups=["audioarr"])
    many = tuple(f"group-{index:04d}-{'x' * 40}" for index in range(100))

    kept = groups_for_session((*many, "audioarr", "admins", "admins"), settings)

    assert kept[:2] == ("audioarr", "admins")
    assert len(json.dumps(kept)) <= SESSION_GROUPS_MAX_BYTES
    assert len(kept) > 2
    assert groups_for_session(("b", "a"), oidc()) == ("a", "b")


@pytest.mark.parametrize(
    ("settings", "account_type", "role"),
    [
        ({"enabled": True}, "root", Role.ADMIN),
        ({"enabled": True}, "admin", Role.ADMIN),
        # Users of the request app log in via Keycloak only (AP-183): no portal types any more.
        ({"enabled": True}, "user", None),
        ({"enabled": True}, "guest", None),
        ({"enabled": True, "user_types": ["user", "guest"]}, "guest", None),
        ({"enabled": True, "admin_types": ["root", "user"]}, "user", Role.ADMIN),
        # A type in both lists is admin.
        ({"enabled": True, "user_types": ["admin", "user"]}, "admin", Role.ADMIN),
        ({"enabled": True, "admin_types": ["root"]}, "admin", None),
        # Switched off, nobody gets in with an Audiobookshelf account.
        ({"enabled": False}, "root", None),
        ({"enabled": True}, None, None),
        ({"enabled": True}, "something-new", None),
    ],
)
def test_role_for_audiobookshelf_accounts(
    settings: dict[str, object], account_type: str | None, role: Role | None
) -> None:
    assert abs_role(account_type, AbsLoginSettings.model_validate(settings)) is role


@pytest.mark.parametrize(
    ("settings", "groups", "role"),
    [
        ({"admin_groups": ["admins"]}, ("admins",), Role.ADMIN),
        # Allowed but not an admin: no way in through the proxy (AP-183).
        ({"admin_groups": ["admins"]}, ("family",), None),
        ({"admin_groups": ["admins"], "allowed_groups": ["family"]}, ("family",), None),
        # Without admin groups everyone allowed is an admin, as before.
        ({}, ("family",), Role.ADMIN),
        ({"allowed_groups": ["family"]}, ("family",), Role.ADMIN),
        ({"allowed_groups": ["family"]}, ("other",), None),
    ],
)
def test_role_for_proxy_logins(
    settings: dict[str, object], groups: tuple[str, ...], role: Role | None
) -> None:
    proxy = ProxyAuthSettings.model_validate(settings)

    assert proxy_role(groups, proxy) is role
