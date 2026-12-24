"""What notifications were sent, and which did not arrive (AP-120), and the devices that get
the messages for the admins over Web Push."""

from datetime import datetime
from typing import Annotated, Literal, cast
from urllib.parse import urlsplit

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import select

from audioarr.api.deps import AdaptersDep, SessionDep, SettingsStoreDep, SummariesDep
from audioarr.core.notifications.push import admin_devices, ensure_vapid_keys, try_devices
from audioarr.db.base import utcnow
from audioarr.db.models import NotificationDelivery
from audioarr.integrations.notify.webpush import PushMessage

router = APIRouter()

type DeliveryStatus = Literal["sent", "failed", "gone"]
"""``gone``: the device was no longer signed up for push and has been removed."""


class DeliveryOut(BaseModel):
    id: int
    history_id: int
    """The history event the message reports. ``0`` for the weekly summary."""
    event_type: str
    channel: str
    """``email``, ``matrix``, ``ntfy``, ``webhook``, ``push`` or ``hermes``."""
    recipient: str
    """``admins`` or the login of the person who wished something, with Web Push followed by
    the device: ``admins:<login>:<id>`` or ``<login>:<id>``."""
    title: str
    status: DeliveryStatus
    error: str | None
    """Why the last attempt failed. Failed messages are retried a few times."""
    attempts: int
    updated_at: datetime


@router.get("/deliveries")
async def list_deliveries(
    session: SessionDep,
    status: DeliveryStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
) -> list[DeliveryOut]:
    """Sent and failed messages, newest first."""
    query = select(NotificationDelivery)
    if status is not None:
        query = query.where(NotificationDelivery.status == status)
    rows = await session.scalars(
        query.order_by(
            NotificationDelivery.updated_at.desc(), NotificationDelivery.id.desc()
        ).limit(limit)
    )
    return [
        DeliveryOut(
            id=row.id,
            history_id=row.history_id,
            event_type=row.event_type,
            channel=row.channel,
            recipient=row.recipient,
            title=row.title,
            status=cast(DeliveryStatus, row.status),
            error=row.error,
            attempts=row.attempts,
            updated_at=row.updated_at,
        )
        for row in rows
    ]


class SummaryResult(BaseModel):
    sent: int
    """Channels the summary went out over."""
    failed: list[str]
    """Channel and error per message that did not arrive."""
    skipped: str | None
    """``no_channel``: no channel is switched on that sends the summary, or only Web Push
    without a device."""


@router.post("/summary")
async def send_admin_summary(summaries: SummariesDep) -> SummaryResult:
    """Send the weekly summary of the admins now, over every channel that chose it. To try it
    out: also when it has nothing in it, and whether or not it is switched on."""
    outcome = await summaries.send_to_admins(force=True)
    return SummaryResult(sent=outcome.sent, failed=outcome.failed, skipped=outcome.skipped)


class AdminDeviceOut(BaseModel):
    """A device that gets the messages for the admins over Web Push. Everyone signs up and
    removes their own (``/me/push-subscriptions``)."""

    id: int
    login: str
    device: str | None
    """Name from the browser, e.g. "Firefox auf Android"."""
    service: str
    """Host of the push service, instead of the secret address."""
    created_at: datetime
    last_success_at: datetime | None
    last_error: str | None


class DeviceTestResult(BaseModel):
    sent: int
    failed: list[str]
    """Error per device that did not get the message."""


@router.get("/push-devices")
async def list_admin_devices(session: SessionDep) -> list[AdminDeviceOut]:
    """The devices of everyone with the admin role."""
    return [
        AdminDeviceOut(
            id=admin.device.id,
            login=admin.login,
            device=admin.device.device,
            service=urlsplit(admin.device.endpoint).hostname or "",
            created_at=admin.device.created_at,
            last_success_at=admin.device.last_success_at,
            last_error=admin.device.last_error,
        )
        for admin in await admin_devices(session, utcnow())
    ]


@router.post("/push-devices/test")
async def test_admin_devices(
    session: SessionDep, store: SettingsStoreDep, adapters: AdaptersDep
) -> DeviceTestResult:
    """A test message to every device of the admins, at once."""
    await ensure_vapid_keys(store)
    settings = store.current
    sent, failed = await try_devices(
        session,
        [admin.device for admin in await admin_devices(session, utcnow())],
        PushMessage(
            title="AudioARR",
            body="Die Meldungen für Admins kommen auf diesem Gerät an.",
            url="/settings/notifications",
            tag="audioarr-test",
        ),
        lambda: adapters.web_push(settings),
        now=utcnow(),
    )
    await session.commit()
    return DeviceTestResult(sent=sent, failed=failed)
