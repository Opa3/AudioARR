"""Settings that both apps need, entered once (``docs/einstellungen-teilen.md``).

The same module reads the same in Filmarr (``filmarr/core/companion/transfer.py``): three
groups, each a list of settings sections with the fields that make sense in both apps.

- ``ai``: the language model, with its keys and models. The limits stay per app.
- ``channels``: how messages leave the app (ntfy, Matrix, mail, webhook): the addresses and
  logins, not the switches or what each channel reports.
- ``downloads``: where Prowlarr, SABnzbd and qBittorrent are and how to log in. The categories,
  folders and mappings belong to the app and stay as they are.

One side ``offer``s its values (what it hands out to the other app's API key), the other
``compare``s them with its own and ``apply``s the ones the person chose. A field that holds
nothing (or its default) at the source is not offered: taking over never empties a field. A
field that holds nothing (or its default) here counts as "new" and is filled without asking, a
field that holds another value only when the person agrees to overwrite it.
"""

import logging
from collections.abc import Mapping
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, SecretStr

from audioarr.core.settings import (
    AiSettings,
    AppSettings,
    InvalidSettingError,
    SettingsSection,
    SettingsStore,
)
from audioarr.core.settings.destinations import with_offered_secrets

logger = logging.getLogger(__name__)

type Group = Literal["ai", "channels", "downloads"]
type Status = Literal["new", "same", "different"]

GROUPS: tuple[Group, ...] = ("ai", "channels", "downloads")

_CHANNELS: dict[str, tuple[str, ...]] = {
    "email": ("host", "port", "security", "username", "password", "sender", "to"),
    "ntfy": ("url", "topic", "token"),
    "matrix": ("homeserver_url", "room", "access_token"),
    "webhook": ("url", "format"),
}
_DOWNLOADS: dict[str, tuple[str, ...]] = {
    "prowlarr": ("url", "api_key"),
    "sabnzbd": ("url", "api_key"),
    "qbittorrent": ("url", "username", "password", "api_key"),
}


def layout(group: Group) -> dict[str, tuple[str, ...]]:
    """The sections of a group and their fields, in the order they are shown."""
    if group == "ai":
        # Everything of the section but the limits: a second app may have a smaller budget.
        return {
            "ai": tuple(name for name in AiSettings.model_fields if not name.startswith("max_"))
        }
    return _CHANNELS if group == "channels" else _DOWNLOADS


class Shared(BaseModel):
    """What one app hands out to the other: ``GET /api/v1/companion/settings/{group}``."""

    app: Literal["audioarr", "filmarr"]
    version: str
    group: Group
    sections: dict[str, dict[str, Any]]
    """Section name to field to value, secrets in plain text."""


class Row(BaseModel):
    """One field of the other app, as it compares with this one."""

    section: str
    field: str
    secret: bool
    """Secrets are compared, but never shown: ``own`` and ``other`` are ``None``."""
    status: Status
    own: Any | None = None
    other: Any | None = None


class TransferResult(BaseModel):
    applied: int
    """How many fields were written."""
    errors: dict[str, str]
    """Sections that could not be taken over, with the fields and the reason, no values."""


def plain(value: Any) -> Any:
    """A value as it goes over the wire: secrets in plain text, enums as their value."""
    if isinstance(value, SecretStr):
        return value.get_secret_value()
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, tuple | list):
        return [plain(entry) for entry in value]
    return value


def _is_default(section: SettingsSection, field: str) -> bool:
    info = type(section).model_fields[field]
    return bool(plain(getattr(section, field)) == plain(info.default))


def _empty(section: SettingsSection, field: str) -> bool:
    """Nothing is entered: no value, or the value the field starts with."""
    value = plain(getattr(section, field))
    return value is None or value in ("", []) or _is_default(section, field)


def offer(settings: AppSettings, group: Group) -> dict[str, dict[str, Any]]:
    """What this app hands out for ``group``: the fields that hold something of their own."""
    offered: dict[str, dict[str, Any]] = {}
    for name, fields in layout(group).items():
        section: SettingsSection = getattr(settings, name)
        values = {
            field: plain(getattr(section, field))
            for field in fields
            if field in type(section).model_fields and not _empty(section, field)
        }
        if values:
            offered[name] = values
    return offered


def compare(
    settings: AppSettings, group: Group, offered: Mapping[str, Mapping[str, Any]]
) -> list[Row]:
    """The other app's values against this app's, for the fields both know."""
    rows: list[Row] = []
    for name, fields in layout(group).items():
        section: SettingsSection = getattr(settings, name)
        secrets = type(section).secret_fields()
        values = offered.get(name, {})
        for field in fields:
            if field not in values or field not in type(section).model_fields:
                continue
            other = values[field]
            own = plain(getattr(section, field))
            if own == other:
                status: Status = "same"
            elif _empty(section, field):
                status = "new"
            else:
                status = "different"
            secret = field in secrets
            rows.append(
                Row(
                    section=name,
                    field=field,
                    secret=secret,
                    status=status,
                    own=None if secret else own,
                    other=None if secret else other,
                )
            )
    return rows


async def apply(
    store: SettingsStore,
    group: Group,
    offered: Mapping[str, Mapping[str, Any]],
    *,
    overwrite: bool,
) -> TransferResult:
    """Write the new fields, and the different ones if ``overwrite``. A section whose values
    are not accepted here (another version) is left as it is and named in ``errors``."""
    rows = compare(store.current, group, offered)
    wanted = {"new", "different"} if overwrite else {"new"}
    changes: dict[str, dict[str, Any]] = {}
    for row in rows:
        if row.status in wanted:
            changes.setdefault(row.section, {})[row.field] = offered[row.section][row.field]
    applied = 0
    errors: dict[str, str] = {}
    for section, chosen in changes.items():
        before: SettingsSection = getattr(store.current, section)
        values = with_offered_secrets(before, chosen, offered[section])
        try:
            await store.update(section, values)
        except InvalidSettingError as error:
            errors[section] = "; ".join(
                f"{field}: {reason}" for field, reason in error.errors.items()
            )
            logger.warning(
                "Settings of %s not taken over from the sister app: %s", section, errors[section]
            )
            continue
        applied += len(chosen)
    if applied:
        logger.info("Settings taken over from the sister app: %s (%d fields)", group, applied)
    return TransferResult(applied=applied, errors=errors)
