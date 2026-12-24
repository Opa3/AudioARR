"""Where a stored secret may go: only to the server it was entered for.

A form sends only what changed, so a new address alone would send the stored password or token
to whoever answers there. ``SettingsSection.secret_destinations`` names the fields that decide
where a secret goes. When one of them leads to another server, the secret has to be entered
again, for a connection test as for saving.
"""

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

import httpx

if TYPE_CHECKING:
    from audioarr.core.settings.schema import SettingsSection

ENTER_AGAIN = (
    "Die Adresse führt zu einem anderen Server. Der gespeicherte Zugang gilt nur für den "
    "bisherigen, bitte hier neu eingeben"
)


def same_server(before: object, after: object) -> bool:
    """Whether both values lead to the same server: scheme, host and port of an address, the
    path does not matter. Anything else (a host name, a port) has to be equal."""
    if before == after:
        return True
    if not (_is_address(before) and _is_address(after)):
        return False
    try:
        # Read as the client reads it that sends the request.
        old, new = httpx.URL(str(before)), httpx.URL(str(after))
    except httpx.InvalidURL:
        return False
    return (old.scheme, old.host, _port(old)) == (new.scheme, new.host, _port(new))


def moved_secrets(
    before: "SettingsSection", after: "SettingsSection", changes: Mapping[str, Any]
) -> dict[str, str]:
    """The stored secrets that ``changes`` would send to another server, with the reason.

    A secret that is part of the changes (new, or removed) is the choice of whoever changes
    the address. Without an address nothing is sent anywhere.
    """
    refused: dict[str, str] = {}
    for secret, fields in type(after).secret_destinations.items():
        if secret in changes or getattr(before, secret) is None:
            continue
        address, *rest = fields
        if not getattr(after, address):
            continue
        if not all(
            same_server(getattr(before, field), getattr(after, field)) for field in (address, *rest)
        ):
            refused[secret] = ENTER_AGAIN
    return refused


def with_offered_secrets(
    before: "SettingsSection", changes: Mapping[str, Any], offered: Mapping[str, Any]
) -> dict[str, Any]:
    """``changes`` taken over from another app, with the secrets that belong to them: whoever
    takes over the address of another server takes over what the other app has for it. A secret
    it has none for is removed, it was for the server before."""
    complete = dict(changes)
    for secret, fields in type(before).secret_destinations.items():
        if any(
            field in changes and not same_server(getattr(before, field), changes[field])
            for field in fields
        ):
            complete.setdefault(secret, offered.get(secret))
    return complete


def _is_address(value: object) -> bool:
    return isinstance(value, str) and value.startswith(("http://", "https://"))


def _port(url: httpx.URL) -> int | None:
    return url.port or {"http": 80, "https": 443}.get(url.scheme)
