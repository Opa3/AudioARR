"""Which routes users without admin rights may call (AP-150, AP-180).

Every route is for admins only, unless its endpoint is marked. So a new route can never open
data or settings to others by accident. The check runs as a dependency of the ``/api/v1``
router; login itself is checked before, in ``api.security.AuthMiddleware``.

- ``@for_users``: everyone logged in. The route checks by itself what they may see.
- ``@allow(Permission.X, ...)``: admins and whoever holds one of these permissions.

Usage (the marker goes below the route decorator)::

    @router.get("/catalog/search")
    @for_users
    async def search(...): ...

    @router.post("/wishes/{wish_id}/approve")
    @allow(Permission.MANAGE_REQUESTS)
    async def approve(...): ...
"""

from collections.abc import Callable
from typing import Any

from fastapi import HTTPException, Request, status
from fastapi.routing import APIRoute

from audioarr.api.security import PUBLIC_API_PATHS
from audioarr.core.auth import Principal
from audioarr.core.permissions import Permission

_MARK = "_audioarr_for_users"
_ALLOW = "_audioarr_allow"


def for_users[F: Callable[..., Any]](endpoint: F) -> F:
    """Open this endpoint to every user. It must check by itself what they may see."""
    setattr(endpoint, _MARK, True)
    return endpoint


def allow[F: Callable[..., Any]](*permissions: Permission) -> Callable[[F], F]:
    """Open this endpoint to users holding one of ``permissions``."""
    if not permissions:
        raise ValueError("allow() needs at least one permission")

    def mark(endpoint: F) -> F:
        setattr(endpoint, _ALLOW, frozenset(permissions))
        return endpoint

    return mark


def is_for_users(endpoint: Callable[..., Any]) -> bool:
    return bool(getattr(endpoint, _MARK, False))


def allowed_permissions(endpoint: Callable[..., Any]) -> frozenset[Permission]:
    """The permissions of ``@allow`` on this endpoint, empty without the marker."""
    return frozenset(getattr(endpoint, _ALLOW, frozenset()))


def enforce_role(request: Request) -> None:
    """Refuse users without admin rights on every route not opened to them."""
    principal: Principal | None = getattr(request.state, "principal", None)
    if principal is None or principal.is_admin or request.url.path in PUBLIC_API_PATHS:
        return
    route = request.scope.get("route")
    if isinstance(route, APIRoute):
        if is_for_users(route.endpoint):
            return
        if any(principal.can(permission) for permission in allowed_permissions(route.endpoint)):
            return
    raise HTTPException(status.HTTP_403_FORBIDDEN, "Nur für Admins")
