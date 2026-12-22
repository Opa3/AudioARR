"""Roles of AudioARR and where Keycloak accounts get them (AP-180). Admins only.

Until the roles are saved once, the answer shows the mappings that follow from the older
Keycloak fields ``admin_groups`` and ``allowed_groups``; saving switches to the roles section
for good (``configured``).
"""

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from audioarr.api.deps import SettingsStoreDep
from audioarr.core.auth.roles import effective_roles
from audioarr.core.permissions import ALL_PERMISSIONS, OVERRIDABLE, Permission
from audioarr.core.settings import InvalidSettingError, RoleSource, RolesSettings

router = APIRouter()


class RoleOut(BaseModel):
    id: str
    name: str
    builtin: bool
    """Built-in roles cannot be removed; ``admin`` always has every permission."""
    permissions: list[Permission]


class MappingOut(BaseModel):
    source: RoleSource
    value: str
    role: str


class RolesView(BaseModel):
    configured: bool
    """``false``: the mappings come from the older Keycloak fields and are not saved yet."""
    roles: list[RoleOut]
    mappings: list[MappingOut]
    """The first one that matches decides."""
    default_role: str | None
    """For accounts that match no mapping. ``None``: they do not get in."""
    permissions: list[Permission]
    """Every permission, in the order the UI shows them."""
    overridable: list[Permission]
    """Permissions that can be granted or taken away per user."""


class RoleIn(BaseModel):
    id: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=64)
    permissions: list[Permission] = []


class MappingIn(BaseModel):
    source: RoleSource = RoleSource.GROUP
    value: str = Field(min_length=1, max_length=255)
    role: str = Field(min_length=1, max_length=32)


class RolesUpdate(BaseModel):
    roles: list[RoleIn]
    mappings: list[MappingIn] = []
    default_role: str | None = None


def _view(roles: RolesSettings) -> RolesView:
    order = list(Permission).index
    return RolesView(
        configured=roles.configured,
        roles=[
            RoleOut(
                id=role.id,
                name=role.name,
                builtin=role.builtin,
                permissions=sorted(role.permissions, key=order),
            )
            for role in roles.roles
        ],
        mappings=[
            MappingOut(source=mapping.source, value=mapping.value, role=mapping.role)
            for mapping in roles.mappings
        ],
        default_role=roles.default_role,
        permissions=list(ALL_PERMISSIONS),
        overridable=[permission for permission in ALL_PERMISSIONS if permission in OVERRIDABLE],
    )


@router.get("")
async def get_roles(store: SettingsStoreDep) -> RolesView:
    settings = store.current
    return _view(effective_roles(settings.roles, settings.oidc))


@router.put("", responses={422: {"model": dict[str, str]}})
async def save_roles(body: RolesUpdate, store: SettingsStoreDep) -> RolesView:
    """Replace roles, mappings and default role. Applies to every session at once."""
    changes = {
        "configured": True,
        "roles": [
            {**role.model_dump(), "permissions": list(dict.fromkeys(role.permissions))}
            for role in body.roles
        ],
        "mappings": [mapping.model_dump() for mapping in body.mappings],
        "default_role": body.default_role,
    }
    try:
        updated = await store.update("roles", changes)
    except InvalidSettingError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, exc.errors) from None
    assert isinstance(updated, RolesSettings)  # noqa: S101 - narrows the type for mypy
    return _view(updated)
