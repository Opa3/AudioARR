"""Rights like in Seerr (AP-180): single permissions, roles as named sets of them.

A role comes from Keycloak (groups or roles in the ID token, mapped in the settings section
``roles``). Every login that is not via Keycloak (local admin, API key, Audiobookshelf account,
proxy header) is an admin. A user's row in ``users`` can grant or take away single permissions
(``permission_overrides``), except ``admin``.

``Permission.ADMIN`` includes every other permission: ``Principal.can`` answers yes for it.
"""

from collections.abc import Iterable, Mapping
from enum import StrEnum
from typing import Any, Protocol


class Permission(StrEnum):
    REQUEST = "request"
    """Request single books."""
    REQUEST_SERIES = "request_series"
    """Request a whole series (every missing volume) and follow it (volumes that come out
    later are requested on their release day)."""
    AUTO_APPROVE = "auto_approve"
    """Own requests start at once, without approval."""
    REQUEST_ADVANCED = "request_advanced"
    """Choose the quality profile, have a series monitored and connect own lists."""
    VIEW_REQUESTS = "view_requests"
    """See the requests of everyone."""
    MANAGE_REQUESTS = "manage_requests"
    """Approve, reject, change and cancel requests of everyone, request for others."""
    REPORT_ISSUES = "report_issues"
    """Report a problem with a book (UP-19)."""
    MANAGE_ISSUES = "manage_issues"
    """Handle reported problems (UP-19)."""
    MANAGE_USERS = "manage_users"
    """See users, set their limits and permissions."""
    ADMIN = "admin"
    """Everything: settings, library, activity, system."""


ALL_PERMISSIONS: tuple[Permission, ...] = tuple(Permission)

ADMIN_AREA_PERMISSIONS = frozenset(
    {Permission.MANAGE_REQUESTS, Permission.MANAGE_ISSUES, Permission.MANAGE_USERS}
)
"""Who has one of these works in the admin area (AP-183), the others in the request app."""

OVERRIDABLE = frozenset(ALL_PERMISSIONS) - {Permission.ADMIN}
"""Permissions an admin can grant or take away for a single user."""


class BuiltinRole(StrEnum):
    """Roles every installation has. Their permissions can be changed, except ``admin``."""

    ADMIN = "admin"
    APPROVER = "approver"
    TRUSTED = "trusted"
    USER = "user"
    GUEST = "guest"


BUILTIN_PERMISSIONS: Mapping[BuiltinRole, frozenset[Permission]] = {
    BuiltinRole.ADMIN: frozenset({Permission.ADMIN}),
    BuiltinRole.APPROVER: frozenset(
        {
            Permission.REQUEST,
            Permission.REQUEST_SERIES,
            Permission.AUTO_APPROVE,
            Permission.REQUEST_ADVANCED,
            Permission.VIEW_REQUESTS,
            Permission.MANAGE_REQUESTS,
            Permission.REPORT_ISSUES,
            Permission.MANAGE_ISSUES,
        }
    ),
    BuiltinRole.TRUSTED: frozenset(
        {
            Permission.REQUEST,
            Permission.REQUEST_SERIES,
            Permission.AUTO_APPROVE,
            Permission.REPORT_ISSUES,
        }
    ),
    BuiltinRole.USER: frozenset(
        {Permission.REQUEST, Permission.REQUEST_SERIES, Permission.REPORT_ISSUES}
    ),
    BuiltinRole.GUEST: frozenset(),
}


def effective(
    granted: Iterable[Permission], overrides: Mapping[str, bool] | None = None
) -> frozenset[Permission]:
    """The permissions of a role, changed by the overrides of one user.

    ``overrides`` maps a permission to ``True`` (grant) or ``False`` (take away). Unknown names
    and ``admin`` are ignored, so a user row can never make someone an admin.
    """
    result = set(granted)
    for name, allowed in (overrides or {}).items():
        try:
            permission = Permission(name)
        except ValueError:
            continue
        if permission not in OVERRIDABLE:
            continue
        if allowed:
            result.add(permission)
        else:
            result.discard(permission)
    return frozenset(result)


def has(permissions: Iterable[Permission], wanted: Permission) -> bool:
    """``admin`` includes every permission."""
    held = set(permissions)
    return Permission.ADMIN in held or wanted in held


def clean_overrides(overrides: Mapping[str, Any] | None) -> dict[str, bool]:
    """Only known, overridable permissions with a yes or no, in a stable order."""
    result: dict[str, bool] = {}
    for permission in ALL_PERMISSIONS:
        if permission in OVERRIDABLE and overrides and isinstance(overrides.get(permission), bool):
            result[permission.value] = bool(overrides[permission])
    return result


class StoredUser(Protocol):
    """The parts of a row in ``users`` that the permissions need."""

    @property
    def role(self) -> str: ...

    @property
    def permission_overrides(self) -> dict[str, bool] | None: ...
