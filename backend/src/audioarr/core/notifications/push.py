"""Web Push (AP-192): AudioARR's own key pair, and sending to one device.

The keys are created at the first start and kept in the settings section ``push`` (the private
value encrypted like every secret). They never change on their own: a new key pair would make
every browser sign up again.
"""

import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.notifications.messages import link_base
from audioarr.core.settings import AppSettings, SettingsStore
from audioarr.db.models import PushSubscription, User
from audioarr.integrations.base import IntegrationError
from audioarr.integrations.notify.base import URGENT, Notification
from audioarr.integrations.notify.webpush import (
    InvalidSubscriptionError,
    PushMessage,
    SubscriptionGoneError,
    Urgency,
    VapidKeys,
    WebPushSender,
)

logger = logging.getLogger(__name__)

FALLBACK_SUBJECT = "mailto:audioarr@localhost"
TTL = timedelta(days=1)
ADMIN_LOGIN_VALID = timedelta(days=30)
"""So long after their last login the devices of an admin from Keycloak get messages."""
_MAX_ERROR = 500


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


@dataclass(frozen=True, slots=True)
class AdminDevice:
    """A device that gets the messages for the admins."""

    device: PushSubscription
    login: str

    @property
    def recipient(self) -> str:
        """How the delivery log names it."""
        return f"admins:{self.login}:{self.device.id}"


async def admin_devices(session: AsyncSession, now: datetime) -> list[AdminDevice]:
    """Every device that a person with the admin role signed up. AudioARR only learns at a login
    that someone lost the role in Keycloak, so a Keycloak login must not be too long ago."""
    rows = await session.execute(
        select(PushSubscription, User.login)
        .join(User, User.id == PushSubscription.user_id)
        .where(
            User.role == "admin",
            or_(User.role_id.is_(None), User.last_login_at >= now - ADMIN_LOGIN_VALID),
        )
        .order_by(PushSubscription.id)
    )
    return [AdminDevice(device, login) for device, login in rows]


def push_of(notification: Notification) -> PushMessage:
    """A message for the admins as Web Push. Every message stays on the device on its own, so
    an outage does not hide the one before."""
    return PushMessage(
        title=notification.title,
        body=notification.message,
        url=notification.path,
        tag=notification.key,
    )


def urgency_of(notification: Notification) -> Urgency:
    return "high" if notification.category in URGENT else "normal"


async def send_to_device(
    session: AsyncSession,
    device: PushSubscription,
    message: PushMessage,
    sender: WebPushSender,
    *,
    now: datetime,
    ttl: timedelta = TTL,
    urgency: Urgency = "normal",
    topic: str | None = None,
) -> None:
    """Send to one device, close ``sender`` and note on the device how it went. A device that
    is gone is deleted. Raises what ``WebPushSender.send`` raises; does not commit."""
    try:
        await sender.send(
            device.endpoint,
            device.p256dh,
            device.auth,
            message,
            now=now,
            ttl=ttl,
            urgency=urgency,
            topic=topic,
        )
    except (SubscriptionGoneError, InvalidSubscriptionError):
        logger.info("Web Push: removed device %s that is gone", device.id)
        await session.delete(device)
        raise
    except IntegrationError as exc:
        device.last_error = str(exc)[:_MAX_ERROR]
        raise
    finally:
        await sender.aclose()
    device.last_success_at = now
    device.last_error = None


async def try_devices(
    session: AsyncSession,
    devices: Iterable[PushSubscription],
    message: PushMessage,
    sender: Callable[[], WebPushSender],
    *,
    now: datetime,
) -> tuple[int, list[str]]:
    """Send a test message to each device, at once: how many got it, and one line per device
    that did not. Does not commit."""
    sent, failed = 0, []
    for device in devices:
        name = device.device or f"Gerät {device.id}"
        try:
            await send_to_device(session, device, message, sender(), now=now)
        except (IntegrationError, SubscriptionGoneError, InvalidSubscriptionError) as exc:
            failed.append(f"{name}: {exc}")
        else:
            sent += 1
    return sent, failed
