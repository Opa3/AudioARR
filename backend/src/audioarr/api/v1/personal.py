"""Own notifications (AP-192): occasions, way, language, the weekly summary and the devices
for Web Push.

Every logged-in person manages only their own. The "notify me" switch of a request is in
``wishes.py`` (``PUT /api/v1/wishes/{id}/notify``).
"""

from datetime import datetime
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.api.deps import (
    AdaptersDep,
    CurrentUserDep,
    SessionDep,
    SettingsStoreDep,
    SummariesDep,
)
from audioarr.api.roles import for_users
from audioarr.core.auth import AuthMethod, Principal
from audioarr.core.notifications.personal import (
    PersonalEvent,
    SummaryChoice,
    Way,
    load_preferences,
    save_preferences,
    store_defaults,
)
from audioarr.core.notifications.push import ensure_vapid_keys
from audioarr.core.notifications.summary import local_zone, zone_name
from audioarr.core.settings import AppSettings, TimeOfDay, Weekday
from audioarr.core.users import find_user
from audioarr.db.base import utcnow
from audioarr.db.models import PushSubscription, User
from audioarr.integrations.base import IntegrationError
from audioarr.integrations.notify.webpush import (
    InvalidSubscriptionError,
    PushMessage,
    SubscriptionGoneError,
    check_endpoint,
    check_keys,
)

router = APIRouter()

Language = Annotated[str, Field(pattern="^(de|en)$")]


class DeviceOut(BaseModel):
    id: int
    device: str | None
    """Name from the browser, e.g. "Firefox auf Android"."""
    service: str
    """Host of the push service, instead of the secret address."""
    created_at: datetime
    last_success_at: datetime | None
    last_error: str | None

    @classmethod
    def of(cls, row: PushSubscription) -> "DeviceOut":
        return cls(
            id=row.id,
            device=row.device,
            service=urlsplit(row.endpoint).hostname or "",
            created_at=row.created_at,
            last_success_at=row.last_success_at,
            last_error=row.last_error,
        )


class WeeklySummary(BaseModel):
    """Once a week one message: what is new, what is stuck and what waits for the person."""

    enabled: bool = False
    day: Weekday = Weekday.MONDAY
    time: TimeOfDay = "08:00"
    """``HH:MM``, in the time zone ``OwnNotificationsOut.timezone``."""


class NotificationChoice(BaseModel):
    events: list[PersonalEvent]
    way: Way
    new_requests: bool = True
    """Only used for people who approve requests."""
    language: Language = "de"
    summary: WeeklySummary | None = None
    """Left out: the weekly summary stays as it is."""


class OwnNotificationsOut(NotificationChoice):
    summary: WeeklySummary
    summary_next_at: datetime | None
    """When the next weekly summary is due, ``None`` while it is off."""
    timezone: str
    """Time zone of the server, in which weekday and time are meant, e.g. ``Europe/Berlin``."""
    stored: bool
    """False: nothing chosen yet, these are the defaults."""
    can_approve: bool
    """Whether ``new_requests`` applies."""
    email: str | None
    """Address the mails go to, from the login."""
    email_enabled: bool
    """Whether the admin lets AudioARR send mails to people at all."""
    push_public_key: str
    """``applicationServerKey`` for ``pushManager.subscribe``."""
    devices: list[DeviceOut]


class SubscriptionKeys(BaseModel):
    p256dh: str = Field(max_length=128)
    auth: str = Field(max_length=64)


class SubscriptionIn(BaseModel):
    """What ``PushSubscription.toJSON()`` gives in the browser, plus a name for the device."""

    endpoint: str = Field(max_length=2048)
    keys: SubscriptionKeys
    device: str | None = Field(default=None, max_length=255)
    language: Language = "de"
    """Used for the defaults if nothing was chosen yet."""


class EndpointIn(BaseModel):
    endpoint: str = Field(max_length=2048)


class TestResult(BaseModel):
    sent: int
    failed: list[str]
    """Error per device that did not get the message."""


class SummaryResult(BaseModel):
    sent: int
    """Messages that went out: one per device and one for the e-mail."""
    failed: list[str]
    """Channel and error per message that did not arrive."""
    skipped: str | None
    """Why nothing was sent: ``no_way`` (no device for push and no e-mail that may be used),
    ``no_channel`` (admins: no channel switched on)."""


async def own_user(
    session: AsyncSession,
    principal: Principal,
    *,
    refusal: str = "Nachrichten gibt es nur für angemeldete Personen",
) -> User:
    """The row of the logged-in person, created if they never logged in since it exists.
    The API key has none: 400 with ``refusal``."""
    if principal.method is AuthMethod.API_KEY:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, refusal)
    user = await find_user(session, principal.name)
    if user is None:
        user = User(login=principal.name, role=principal.role.value)
        session.add(user)
        await session.flush()
    return user


def _email_enabled(settings: AppSettings) -> bool:
    return settings.email.notify_requesters and bool(settings.email.host)


async def _out(
    session: AsyncSession, user: User, principal: Principal, settings: AppSettings, key: str
) -> OwnNotificationsOut:
    preferences = (await load_preferences(session, [user.id]))[user.id]
    devices = await session.scalars(
        select(PushSubscription)
        .where(PushSubscription.user_id == user.id)
        .order_by(PushSubscription.id)
    )
    now = utcnow()
    return OwnNotificationsOut(
        events=sorted(preferences.events),
        way=preferences.way,
        new_requests=preferences.new_requests,
        language=preferences.language,
        summary=WeeklySummary(
            enabled=preferences.summary.enabled,
            day=preferences.summary.day,
            time=preferences.summary.time,
        ),
        summary_next_at=preferences.summary_next_at,
        timezone=zone_name(local_zone(), now),
        stored=preferences.stored,
        can_approve=principal.is_admin,
        email=user.email,
        email_enabled=_email_enabled(settings),
        push_public_key=key,
        devices=[DeviceOut.of(row) for row in devices],
    )


@router.get("/me/notifications")
@for_users
async def get_own_notifications(
    session: SessionDep, store: SettingsStoreDep, user: CurrentUserDep
) -> OwnNotificationsOut:
    row = await own_user(session, user)
    keys = await ensure_vapid_keys(store)
    out = await _out(session, row, user, store.current, keys.public_key)
    await session.commit()
    return out


@router.put("/me/notifications")
@for_users
async def save_own_notifications(
    body: NotificationChoice, session: SessionDep, store: SettingsStoreDep, user: CurrentUserDep
) -> OwnNotificationsOut:
    row = await own_user(session, user)
    await save_preferences(
        session,
        row,
        events=body.events,
        way=body.way,
        new_requests=body.new_requests,
        language=body.language,
        summary=(
            SummaryChoice(
                enabled=body.summary.enabled, day=body.summary.day, time=body.summary.time
            )
            if body.summary is not None
            else None
        ),
        now=utcnow(),
        zone=local_zone(),
    )
    await session.commit()
    keys = await ensure_vapid_keys(store)
    return await _out(session, row, user, store.current, keys.public_key)


@router.post("/me/notifications/summary")
@for_users
async def send_own_summary(
    session: SessionDep, summaries: SummariesDep, user: CurrentUserDep
) -> SummaryResult:
    """Send the own weekly summary now, to try it out. Also when it has nothing in it, and
    whether or not it is switched on."""
    row = await own_user(session, user)
    await session.commit()
    outcome = await summaries.send_to_user(row.id, force=True)
    return SummaryResult(sent=outcome.sent, failed=outcome.failed, skipped=outcome.skipped)


@router.post("/me/push-subscriptions", status_code=status.HTTP_201_CREATED)
@for_users
async def add_device(body: SubscriptionIn, session: SessionDep, user: CurrentUserDep) -> DeviceOut:
    """Sign up this browser for push. The same browser signing up again replaces its row,
    also when someone else uses it now."""
    try:
        check_endpoint(body.endpoint)
        check_keys(body.keys.p256dh, body.keys.auth)
    except InvalidSubscriptionError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    row_user = await own_user(session, user)
    device = await session.scalar(
        select(PushSubscription).where(PushSubscription.endpoint == body.endpoint)
    )
    if device is None:
        device = PushSubscription(endpoint=body.endpoint, user_id=row_user.id)
        session.add(device)
    device.user_id = row_user.id
    device.p256dh = body.keys.p256dh
    device.auth = body.keys.auth
    device.device = (body.device or "").strip() or None
    device.last_error = None
    await store_defaults(session, row_user, language=body.language)
    await session.commit()
    await session.refresh(device)
    return DeviceOut.of(device)


@router.post("/me/push-subscriptions/remove", status_code=status.HTTP_204_NO_CONTENT)
@for_users
async def remove_this_device(
    body: EndpointIn, session: SessionDep, user: CurrentUserDep
) -> Response:
    """Sign off the browser that asks (it knows its own endpoint)."""
    row_user = await own_user(session, user)
    device = await session.scalar(
        select(PushSubscription).where(
            PushSubscription.endpoint == body.endpoint, PushSubscription.user_id == row_user.id
        )
    )
    if device is not None:
        await session.delete(device)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/me/push-subscriptions/{device_id}", status_code=status.HTTP_204_NO_CONTENT)
@for_users
async def remove_device(device_id: int, session: SessionDep, user: CurrentUserDep) -> Response:
    row_user = await own_user(session, user)
    device = await session.get(PushSubscription, device_id)
    if device is None or device.user_id != row_user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Gerät {device_id} gibt es nicht")
    await session.delete(device)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/me/push-subscriptions/test")
@for_users
async def test_devices(
    session: SessionDep, store: SettingsStoreDep, adapters: AdaptersDep, user: CurrentUserDep
) -> TestResult:
    """A test message to every own device, at once."""
    row_user = await own_user(session, user)
    await ensure_vapid_keys(store)
    settings = store.current
    language = (await load_preferences(session, [row_user.id]))[row_user.id].language
    message = PushMessage(
        title="AudioARR",
        body=(
            "Push-Nachrichten kommen auf diesem Gerät an."
            if language == "de"
            else "Push messages arrive on this device."
        ),
        tag="audioarr-test",
    )
    devices = list(
        await session.scalars(
            select(PushSubscription).where(PushSubscription.user_id == row_user.id)
        )
    )
    sent, failed = 0, []
    for device in devices:
        name = device.device or f"Gerät {device.id}"
        sender = adapters.web_push(settings)
        try:
            await sender.send(device.endpoint, device.p256dh, device.auth, message, now=utcnow())
        except (SubscriptionGoneError, InvalidSubscriptionError) as exc:
            await session.delete(device)
            failed.append(f"{name}: {exc}")
            continue
        except IntegrationError as exc:
            device.last_error = str(exc)[:500]
            failed.append(f"{name}: {exc}")
            continue
        finally:
            await sender.aclose()
        device.last_success_at = utcnow()
        device.last_error = None
        sent += 1
    await session.commit()
    return TestResult(sent=sent, failed=failed)
