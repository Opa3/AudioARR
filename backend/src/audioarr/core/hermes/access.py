"""The token the agent shows at ``/mcp``.

A token of its own, not the API key of the admins: whoever holds it can search, request and
look, nothing else. Only its SHA-256 is stored (settings section ``hermes_access``), so it is
shown once when it is created.
"""

import hashlib
import hmac
import logging
import secrets

from audioarr.core.settings import SettingsStore
from audioarr.logging import register_secret

logger = logging.getLogger(__name__)

_SECTION = "hermes_access"


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def token_set(store: SettingsStore) -> bool:
    return store.current.hermes_access.token_hash is not None


def check_token(store: SettingsStore, token: str) -> bool:
    """Whether ``token`` is the one that was created last."""
    stored = store.current.hermes_access.token_hash
    if stored is None or not token:
        return False
    if not hmac.compare_digest(_hash(token), stored.get_secret_value()):
        return False
    register_secret(token)
    return True


async def create_token(store: SettingsStore) -> str:
    """A new token, returned only this once. The old one stops working."""
    token = secrets.token_urlsafe(32)
    register_secret(token)
    await store.update(_SECTION, {"token_hash": _hash(token)})
    logger.info("New token for the chat agent created")
    return token


async def delete_token(store: SettingsStore) -> None:
    await store.update(_SECTION, {"token_hash": None})
    logger.info("Token of the chat agent deleted")
