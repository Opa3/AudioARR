"""Roles of AudioARR for Keycloak accounts and single permissions (AP-180)."""

import pytest

from audioarr.core.auth import AuthMethod, Principal, Role
from audioarr.core.auth.principal import Area
from audioarr.core.auth.roles import effective_roles, keycloak_role, names_for_session
from audioarr.core.permissions import Permission, clean_overrides, effective
from audioarr.core.settings import OidcSettings, RolesSettings


def oidc(**fields: object) -> OidcSettings:
    return OidcSettings.model_validate(fields)


def roles(**fields: object) -> RolesSettings:
    return RolesSettings.model_validate({"configured": True, **fields})


@pytest.mark.parametrize(
    ("settings", "groups", "role"),
    [
        # Before the portal: every allowed account is an admin.
        ({}, (), "admin"),
        ({"allowed_groups": ["audioarr"]}, ("audioarr",), "admin"),
        ({"allowed_groups": ["audioarr"]}, ("other",), None),
        # With admin groups: members are admins, the others users.
        ({"admin_groups": ["admins"]}, ("admins",), "admin"),
        ({"admin_groups": ["admins"]}, ("family",), "user"),
        ({"admin_groups": ["admins"], "allowed_groups": ["family"]}, ("family",), "user"),
        ({"admin_groups": ["admins"], "allowed_groups": ["family"]}, ("admins",), "admin"),
        ({"admin_groups": ["admins"], "allowed_groups": ["family"]}, ("other",), None),
    ],
)
def test_older_group_fields_keep_working_until_the_roles_are_saved(
    settings: dict[str, object], groups: tuple[str, ...], role: str | None
) -> None:
    found = keycloak_role(groups, (), RolesSettings(), oidc(**settings))

    assert (found.id if found else None) == role


def test_sessions_from_before_roles_keep_their_old_role() -> None:
    assert keycloak_role(None, None, RolesSettings(), oidc()).id == "admin"  # type: ignore[union-attr]
    found = keycloak_role(None, None, RolesSettings(), oidc(admin_groups=["admins"]))
    assert found is not None and found.id == "user"


def test_the_first_matching_mapping_decides() -> None:
    settings = roles(
        mappings=[
            {"source": "role", "value": "audioarr-approver", "role": "approver"},
            {"value": "family", "role": "trusted"},
            {"value": "admins", "role": "admin"},
        ],
        default_role="guest",
    )

    def role_of(groups: tuple[str, ...], idp_roles: tuple[str, ...] = ()) -> str | None:
        found = keycloak_role(groups, idp_roles, settings, oidc(admin_groups=["ignored"]))
        return found.id if found else None

    assert role_of(("family", "admins")) == "trusted"
    assert role_of(("admins",)) == "admin"
    assert role_of(("family",), ("audioarr-approver",)) == "approver"
    # A group with the name of a Keycloak role is not that role.
    assert role_of(("audioarr-approver",)) == "guest"
    assert role_of(()) == "guest"
    # The older fields do not count any more once the roles are saved.
    assert role_of(("ignored",)) == "guest"


def test_without_default_role_unmapped_accounts_stay_out() -> None:
    settings = roles(mappings=[{"value": "family", "role": "user"}])

    assert keycloak_role(("other",), (), settings, oidc()) is None


def test_derived_mappings_are_shown_like_saved_ones() -> None:
    shown = effective_roles(
        RolesSettings(), oidc(admin_groups=["admins"], allowed_groups=["family", "admins"])
    )

    assert [(m.value, m.role) for m in shown.mappings] == [("admins", "admin"), ("family", "user")]
    assert shown.default_role is None
    assert shown.configured is False


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"roles": [{"id": "admin", "name": "Admin", "permissions": ["admin"]}]}, "built-in"),
        (
            {
                "roles": [
                    *RolesSettings().model_dump()["roles"][1:],
                    {"id": "admin", "name": "Admin", "permissions": ["request"]},
                ]
            },
            "every permission",
        ),
        ({"mappings": [{"value": "family", "role": "nobody"}]}, "unknown role"),
        ({"default_role": "nobody"}, "unknown"),
        (
            {
                "roles": [
                    *RolesSettings().model_dump()["roles"],
                    {"id": "boss", "name": "Chef", "permissions": ["admin"]},
                ]
            },
            "only the role 'admin'",
        ),
    ],
)
def test_roles_must_be_consistent(fields: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        RolesSettings.model_validate(fields)


def test_overrides_never_make_an_admin() -> None:
    granted = effective(
        {Permission.REQUEST},
        {"admin": True, "auto_approve": True, "request": False, "nonsense": True},
    )

    assert granted == {Permission.AUTO_APPROVE}
    assert clean_overrides({"admin": True, "request": "yes", "view_requests": False}) == {
        "view_requests": False
    }


def test_principal_permissions_and_area() -> None:
    approver = Principal(
        "anna",
        AuthMethod.OIDC,
        Role.USER,
        role_id="approver",
        grants=frozenset({Permission.MANAGE_REQUESTS}),
    )
    user = Principal("ben", AuthMethod.OIDC, Role.USER)
    admin = Principal("alex", AuthMethod.LOCAL, Role.ADMIN)

    assert approver.area is Area.ADMIN and approver.can(Permission.MANAGE_REQUESTS)
    assert not approver.can(Permission.ADMIN)
    assert user.area is Area.APP and user.can(Permission.REQUEST)
    assert not user.can(Permission.AUTO_APPROVE)
    assert admin.can(Permission.MANAGE_USERS) and admin.permissions == {Permission.ADMIN}


def test_relevant_keycloak_roles_are_kept_first() -> None:
    many = tuple(f"role-{index:03}" for index in range(200))

    kept = names_for_session((*many, "audioarr-approver"), {"audioarr-approver"}, max_bytes=100)

    assert kept[0] == "audioarr-approver"
    assert len(kept) < 20
