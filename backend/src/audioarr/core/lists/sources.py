"""The source behind a list, built from its row (UP-20).

``config`` holds what may be shown (Goodreads user id and shelf, Hardcover status or list),
``secret`` what may not (feed key, own Hardcover token, Audible device), encrypted.
"""

import json
from typing import Any

from audioarr.connections import Adapters, NotConfiguredError
from audioarr.core.crypto import SecretCipher, SecretDecryptionError
from audioarr.core.settings import AppSettings
from audioarr.db.models import ImportList, ListSourceKind
from audioarr.integrations.lists.audible import (
    MARKETPLACES,
    AudibleDevice,
    AudibleLoginError,
    AudibleWishlistSource,
    Marketplace,
)
from audioarr.integrations.lists.base import ListSource
from audioarr.integrations.lists.goodreads import GoodreadsShelf, GoodreadsShelfSource
from audioarr.integrations.lists.hardcover import HardcoverListSource, HardcoverStatus
from audioarr.integrations.metadata.hardcover import HardcoverClient

FETCHED = frozenset({ListSourceKind.GOODREADS, ListSourceKind.HARDCOVER, ListSourceKind.AUDIBLE})
"""Sources read at every sync. The Goodreads export is a file, uploaded by hand."""


class ListSourceError(Exception):
    """The list cannot be read as it is set up. The message is for the UI."""


def read_secret(cipher: SecretCipher, import_list: ImportList) -> dict[str, Any]:
    if not import_list.secret:
        return {}
    try:
        data = json.loads(cipher.decrypt(import_list.secret))
    except (SecretDecryptionError, ValueError) as exc:
        raise ListSourceError(
            "Die Zugangsdaten der Liste passen nicht zum Schlüssel (secret.key), bitte neu "
            "eintragen"
        ) from exc
    return data if isinstance(data, dict) else {}


def write_secret(cipher: SecretCipher, data: dict[str, Any]) -> str | None:
    """Encrypted ``data`` without empty values; ``None`` if nothing is left."""
    kept = {key: value for key, value in data.items() if value not in (None, "")}
    return cipher.encrypt(json.dumps(kept, sort_keys=True)) if kept else None


def hardcover_client(
    secret: dict[str, Any], settings: AppSettings, adapters: Adapters
) -> HardcoverClient:
    """The list's own token, else the one from the settings."""
    token = secret.get("token")
    if isinstance(token, str) and token.strip():
        return HardcoverClient(token)
    try:
        return adapters.hardcover(settings.hardcover)
    except NotConfiguredError:
        raise ListSourceError(
            "Für Hardcover fehlt ein Token: in den Einstellungen unter Metadaten oder bei der Liste"
        ) from None


def audible_marketplace(import_list: ImportList) -> Marketplace:
    code = str((import_list.config or {}).get("marketplace") or "de")
    return MARKETPLACES.get(code, MARKETPLACES["de"])


def audible_device(secret: dict[str, Any]) -> AudibleDevice | None:
    """The registered device of an Audible list, ``None`` before it is connected."""
    data = secret.get("device")
    if not isinstance(data, dict):
        return None
    try:
        return AudibleDevice.from_secret(data)
    except AudibleLoginError as exc:
        raise ListSourceError(str(exc)) from None


def build_source(
    import_list: ImportList,
    *,
    cipher: SecretCipher,
    settings: AppSettings,
    adapters: Adapters,
) -> ListSource | None:
    """The reader for ``import_list``; ``None`` for sources without one (the export)."""
    config = import_list.config or {}
    match import_list.source:
        case ListSourceKind.GOODREADS:
            secret = read_secret(cipher, import_list)
            shelf = GoodreadsShelf(
                user_id=str(config.get("user_id") or ""),
                shelf=str(config.get("shelf") or "to-read"),
                key=secret.get("key"),
            )
            if not shelf.user_id.isdigit():
                raise ListSourceError("Bei der Liste fehlt das Goodreads-Profil")
            return GoodreadsShelfSource(shelf)
        case ListSourceKind.HARDCOVER:
            client = hardcover_client(read_secret(cipher, import_list), settings, adapters)
            list_id = config.get("list_id")
            return HardcoverListSource(
                client,
                status=HardcoverStatus(int(config.get("status") or HardcoverStatus.WANT_TO_READ)),
                list_id=int(list_id) if list_id else None,
                owns_client=True,
            )
        case ListSourceKind.GOODREADS_EXPORT:
            return None
        case ListSourceKind.AUDIBLE:
            device = audible_device(read_secret(cipher, import_list))
            if device is None:
                raise ListSourceError(
                    "Die Liste ist noch nicht mit Audible verbunden: auf ihrer Seite „Mit Audible "
                    "verbinden“"
                )
            return AudibleWishlistSource(audible_marketplace(import_list), device)
