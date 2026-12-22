"""Who is making a request, and what they may do."""

from dataclasses import dataclass
from enum import StrEnum

from audioarr.core.permissions import (
    ADMIN_AREA_PERMISSIONS,
    BUILTIN_PERMISSIONS,
    BuiltinRole,
    Permission,
    has,
)


class AuthMethod(StrEnum):
    LOCAL = "local"
    """Local admin account (emergency access if Keycloak is down)."""
    OIDC = "oidc"
    """Keycloak or another OpenID Connect provider."""
    API_KEY = "api_key"
    """Scripts and other services, header ``X-Api-Key``."""
    AUDIOBOOKSHELF = "audiobookshelf"
    """User name and password of an Audiobookshelf account (AP-092)."""
    PROXY = "proxy"
    """Header set by a trusted reverse proxy, for example Authelia (AP-095)."""


class Role(StrEnum):
    """What a logged-in person may do (AP-093)."""

    ADMIN = "admin"
    """Everything: settings, activity, imports, library, approving wishes of others."""
    USER = "user"
    """Request portal only: search, wish, see the own wishes. Wishes wait for an admin."""


class Area(StrEnum):
    """Which of the two web interfaces someone uses (AP-183)."""

    ADMIN = "admin"
    """Today's interface: library, wishes with approvals, activity, settings, system."""
    APP = "app"
    """The request app under ``/app``: discover, search, own requests, profile."""


API_KEY_PRINCIPAL_NAME = "api"
"""Name recorded for requests made with the API key."""


@dataclass(frozen=True, slots=True)
class Principal:
    name: str
    """Login name, for example in ``wishes.requested_by``."""
    method: AuthMethod
    role: Role
    """``admin`` for every permission, else ``user``. Local admin and API key are always
    ``admin``. For Keycloak logins the role of AudioARR decides (``core.auth.roles``), for
    proxy logins the groups, for Audiobookshelf logins the account type; all of them are worked
    out again on every request."""
    groups: tuple[str, ...] | None = None
    """Groups from Keycloak or the proxy, for an Audiobookshelf login the account type
    (``("user",)``). ``None`` for other logins and for sessions from before roles existed
    (AudioARR 0.2 and older)."""
    idp_roles: tuple[str, ...] | None = None
    """Realm roles and roles of the AudioARR client from Keycloak (AP-180)."""
    role_id: str | None = None
    """Role of AudioARR (settings section ``roles``) for Keycloak logins, worked out on every
    request. ``None`` for the other logins: they are admins."""
    grants: frozenset[Permission] | None = None
    """Permissions of ``role_id`` with the overrides of this user. ``None``: those of the
    built-in role ``admin`` or ``user``, after ``role``."""

    @property
    def is_admin(self) -> bool:
        """Every permission: settings, library, activity, system."""
        return self.role is Role.ADMIN

    @property
    def permissions(self) -> frozenset[Permission]:
        if self.grants is not None:
            return self.grants
        builtin = BuiltinRole.ADMIN if self.is_admin else BuiltinRole.USER
        return BUILTIN_PERMISSIONS[builtin]

    def can(self, permission: Permission) -> bool:
        """Admins can everything."""
        return self.is_admin or has(self.permissions, permission)

    @property
    def area(self) -> Area:
        """Where the web UI sends this person after the login: admins and whoever manages
        requests, problems or users work in the admin area."""
        if self.is_admin or self.permissions & ADMIN_AREA_PERMISSIONS:
            return Area.ADMIN
        return Area.APP
