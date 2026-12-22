"""AudioARR's own key pair for Web Push (AP-192).

The keys are created at the first start and kept in the settings section ``push`` (the private
value encrypted like every secret). They never change on their own: a new key pair would make
every browser sign up again.
"""

import logging

from audioarr.core.notifications.messages import link_base
from audioarr.core.settings import AppSettings, SettingsStore
from audioarr.integrations.notify.webpush import VapidKeys

logger = logging.getLogger(__name__)

FALLBACK_SUBJECT = "mailto:audioarr@localhost"


async def ensure_vapid_keys(store: SettingsStore) -> VapidKeys:
    """The key pair, created and stored if there is none yet."""
    keys = vapid_keys(store.current)
    if keys is not None:
        return keys
    keys = VapidKeys.generate()
    await store.update(
        "push", {"vapid_private_key": keys.private_value, "vapid_public_key": keys.public_key}
    )
    logger.info("Created the key pair for Web Push")
    return keys


def vapid_keys(settings: AppSettings) -> VapidKeys | None:
    secret = settings.push.vapid_private_key
    if secret is None:
        return None
    return VapidKeys.from_private(secret.get_secret_value())


def vapid_subject(settings: AppSettings) -> str:
    """Contact for the push services (``sub`` of the JWT): AudioARR's HTTPS address, else the
    sender of the mails. Apple refuses messages without one."""
    base = link_base(settings.notifications.link_url, settings.oidc.public_url)
    if base.startswith("https://"):
        return base
    if settings.email.sender:
        return f"mailto:{settings.email.sender}"
    return FALLBACK_SUBJECT
