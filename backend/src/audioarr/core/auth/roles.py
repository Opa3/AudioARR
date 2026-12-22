"""Roles for Keycloak and proxy logins (by groups) and Audiobookshelf logins (by account type).

Keycloak (AP-180): the settings section ``roles`` maps groups and Keycloak roles to roles of
AudioARR, each a set of permissions (``core.permissions``). The first mapping that matches
decides, else the default role; without one the account does not get in. Before the roles are
saved once, the mappings come from ``oidc.admin_groups`` and ``oidc.allowed_groups``
(``effective_roles``): without admin groups every account that may log in is an admin, with
them members are admins and every other allowed account is a user of the request app.

Users of the request app log in via Keycloak only (AP-183). Proxy header and Audiobookshelf
accounts therefore give admin access or none (``proxy_role``, ``abs_role``).
"""

import json
from collections.abc import Iterable
from typing import Protocol

from audioarr.core.auth.principal import Role
from audioarr.core.permissions import BuiltinRole, Permission
from audioarr.core.settings import (
    AbsLoginSettings,
    OidcSettings,
    RoleDefinition,
    RoleMapping,
    RoleSource,
    RolesSettings,
)

SESSION_GROUPS_MAX_BYTES = 1500
"""Groups kept in the session cookie. Browsers take about 4 KB per cookie; the session is
encrypted and base64 encoded, so the groups get a bit more than a third of that."""


class GroupRules(Protocol):
    """``OidcSettings`` and ``ProxyAuthSettings``."""

    @property
    def allowed_groups(self) -> tuple[str, ...]: ...

    @property
    def admin_groups(self) -> tuple[str, ...]: ...


def oidc_role(groups: tuple[str, ...] | None, oidc: GroupRules) -> Role | None:
    """Role for these groups under the current settings, ``None``: not allowed in.

    ``groups`` is ``None`` for a session from before roles existed. Its groups are unknown;
    it was allowed in when it logged in, and it is an admin only while no admin groups are set.
    """
    admin_groups = set(oidc.admin_groups)
    if groups is None:
        return Role.USER if admin_groups else Role.ADMIN
    member_of = set(groups)
    if admin_groups & member_of:
        return Role.ADMIN
    if oidc.allowed_groups and not set(oidc.allowed_groups) & member_of:
        return None
    return Role.USER if admin_groups else Role.ADMIN


def groups_for_session(groups: tuple[str, ...], oidc: GroupRules) -> tuple[str, ...]:
    """The groups to keep in the session, so the role can be worked out on every request.

    Groups that matter under the current settings come first. Others are kept as long as they
    fit, so an admin group added later takes effect without a new login in most cases.
    """
    return names_for_session(groups, set(oidc.admin_groups) | set(oidc.allowed_groups))


def names_for_session(
    names: Iterable[str], relevant: set[str], *, max_bytes: int = SESSION_GROUPS_MAX_BYTES
) -> tuple[str, ...]:
    """Groups or Keycloak roles to keep in the session: those in ``relevant`` first."""
    unique = set(names)
    ordered = [name for name in names if name in relevant]
    ordered += sorted(name for name in unique if name not in relevant)
    kept: list[str] = []
    for name in dict.fromkeys(ordered):
        if len(json.dumps([*kept, name])) > max_bytes:
            continue
        kept.append(name)
    return tuple(kept)


SESSION_ROLES_MAX_BYTES = 600
"""Keycloak roles kept in the session, besides the groups."""


def effective_roles(roles: RolesSettings, oidc: OidcSettings) -> RolesSettings:
    """The roles section as it applies now.

    Until the roles are saved once (``configured``), the mappings come from the older fields
    of the Keycloak settings, so that nothing changes with the update: admin groups map to the
    role ``admin``, allowed groups to ``user`` (or to ``admin`` while there are no admin
    groups), and the default role is what applied to accounts outside those groups.
    """
    if roles.configured:
        return roles
    admin_groups, allowed_groups = oidc.admin_groups, oidc.allowed_groups
    others = BuiltinRole.USER if admin_groups else BuiltinRole.ADMIN
    mappings = [RoleMapping(value=group, role=BuiltinRole.ADMIN) for group in admin_groups]
    mappings += [
        RoleMapping(value=group, role=others)
        for group in allowed_groups
        if group not in admin_groups
    ]
    return roles.model_copy(
        update={
            "mappings": tuple(mappings),
            "default_role": None if allowed_groups else others.value,
        }
    )


def keycloak_role(
    groups: tuple[str, ...] | None,
    idp_roles: tuple[str, ...] | None,
    roles: RolesSettings,
    oidc: OidcSettings,
) -> RoleDefinition | None:
    """The AudioARR role of a Keycloak account, ``None``: it does not get in.

    ``groups`` is ``None`` for a session from before roles existed (AudioARR 0.2 and older):
    while the roles were never saved, it stays an admin until admin groups are set, as before.
    """
    current = effective_roles(roles, oidc)
    if groups is None and idp_roles is None and not roles.configured:
        legacy = oidc_role(None, oidc)
        return current.role(BuiltinRole.ADMIN if legacy is Role.ADMIN else BuiltinRole.USER)
    member_of = set(groups or ())
    holds = set(idp_roles or ())
    for mapping in current.mappings:
        names = member_of if mapping.source is RoleSource.GROUP else holds
        if mapping.value in names:
            return current.role(mapping.role)
    return current.role(current.default_role)


def relevant_names(roles: RolesSettings, oidc: OidcSettings) -> tuple[set[str], set[str]]:
    """Groups and Keycloak roles that the current mappings look at."""
    current = effective_roles(roles, oidc)
    groups = {m.value for m in current.mappings if m.source is RoleSource.GROUP}
    idp_roles = {m.value for m in current.mappings if m.source is RoleSource.ROLE}
    return groups, idp_roles


def principal_role(permissions: Iterable[Permission]) -> Role:
    """``admin`` for the permission ``admin``, else ``user``."""
    return Role.ADMIN if Permission.ADMIN in set(permissions) else Role.USER


def proxy_role(groups: tuple[str, ...], proxy: GroupRules) -> Role | None:
    """Role for a login via the proxy header: admin or not allowed in (AP-183).

    Same groups as for Keycloak, except that an allowed account outside the admin groups does
    not get in: users of the request app log in via Keycloak.
    """
    role = oidc_role(groups, proxy)
    return role if role is Role.ADMIN else None


def abs_role(account_type: str | None, settings: AbsLoginSettings) -> Role | None:
    """Role for an Audiobookshelf account of this type, ``None``: not allowed in.

    Only the types in ``admin_types`` get in, as admins (AP-183): users of the request app log
    in via Keycloak. Also ``None`` while the login with Audiobookshelf accounts is switched
    off, so switching it off ends those sessions.
    """
    if not settings.enabled or account_type is None:
        return None
    if account_type in settings.admin_types:
        return Role.ADMIN
    return None
