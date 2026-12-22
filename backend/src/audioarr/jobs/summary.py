"""The weekly summary as jobs (``core/notifications/summary.py``).

    summary.check  (every 5 min) ──> whose weekday and time has come ──> one summary.send each
    summary.send   ──> a person: Web Push to their devices, e-mail
                   └─> the admins: every admin channel that is switched on

``summary.check`` notes the next weekday and time right away, so a summary is queued once.
A summary that was due while AudioARR was down goes out after the start. Each delivery is
logged like every other message (``notification_deliveries``, history id 0), one row per
channel and recipient that is used again every week; a retry only sends what did not arrive.
"""

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, tzinfo
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.connections import Adapters, NotConfiguredError
from audioarr.core.hermes.follow import answering_login
from audioarr.core.notifications import link_base
from audioarr.core.notifications.personal import load_preferences, summary_choice
from audioarr.core.notifications.summary import (
    ADMINS,
    EVENT_TYPE,
    PUSH_TTL,
    SummaryText,
    build_summary,
    local_zone,
    next_slot,
    reader_of,
    render,
    schedule_signature,
)
from audioarr.core.settings import AppSettings, NotificationSettings, SettingsStore
from audioarr.db.base import utcnow
from audioarr.db.models import (
    NotificationCursor,
    NotificationDelivery,
    NotificationPreference,
    PushSubscription,
    User,
)
from audioarr.integrations.base import IntegrationError
from audioarr.integrations.notify.base import Channel
from audioarr.integrations.notify.webpush import InvalidSubscriptionError, SubscriptionGoneError
from audioarr.jobs.notify import (
    ADMINS as ADMIN_RECIPIENT,
)
from audioarr.jobs.notify import (
    FAILED,
    GONE,
    SENT,
    admin_channels,
    build_notifier,
    send_with,
)
from audioarr.jobs.queue import JobQueue
from audioarr.jobs.registry import JobContext, JobRegistry, JobResult

logger = logging.getLogger(__name__)

SUMMARY_CHECK = "summary.check"
SUMMARY_SEND = "summary.send"
CHECK_EVERY = timedelta(minutes=5)
ADMIN_CURSOR = "summary"
LOG_HISTORY_ID = 0
"""``history_id`` of the summary in the delivery log: it reports no single event."""
_MAX_ERROR = 500


class SummaryFailedError(Exception):
    """Some messages of a summary did not arrive. The job is retried for those."""


class Skipped:
    """Why a summary was not sent at all."""

    EMPTY = "empty"
    """Nothing new, nothing stuck, nothing waiting."""
    NO_WAY = "no_way"
    """A person without a device for push and without an e-mail address that may be used."""
    NO_CHANNEL = "no_channel"
    """No admin channel is switched on."""
    GONE = "gone"
    """The person does not exist any more."""


@dataclass(slots=True)
class Outcome:
    sent: int = 0
    failed: list[str] = field(default_factory=list)
    """One line per message that did not arrive: channel and error."""
    skipped: str | None = None

    def result(self) -> dict[str, Any]:
        return {"sent": self.sent, "failed": self.failed, "skipped": self.skipped}


@dataclass(frozen=True, slots=True)
class _Target:
    channel: Channel
    recipient: str
    title: str
    send: Callable[[], Awaitable[None]]


class SummaryRunner:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings_store: SettingsStore,
        adapters: Callable[[], Adapters],
        queue: JobQueue,
        clock: Callable[[], datetime] = utcnow,
        zone: Callable[[], tzinfo] = local_zone,
    ) -> None:
        """``adapters`` is asked at every send, so the channels follow what the app uses."""
        self._sessions = session_factory
        self._store = settings_store
        self._adapters = adapters
        self._queue = queue
        self._clock = clock
        self._zone = zone

    def register(self, registry: JobRegistry) -> None:
        registry.register(SUMMARY_CHECK, self.check, max_attempts=1, concurrency=1)
        registry.register(SUMMARY_SEND, self.send, max_attempts=4)
        registry.add_recurring(SUMMARY_CHECK, SUMMARY_CHECK, every=CHECK_EVERY, run_at_start=True)

    # --- Whose time has come -------------------------------------------------------------

    async def check(self, _context: JobContext) -> JobResult:
        now = self._clock()
        zone = self._zone()
        queued = 0
        async with self._sessions() as session:
            if await self._admins_due(session, self._store.current.notifications, now, zone):
                await self._queue.enqueue(
                    SUMMARY_SEND,
                    {"admins": True, "due": now.isoformat()},
                    dedupe_key=f"{SUMMARY_SEND}:admins",
                    session=session,
                )
                queued += 1
            rows = await session.scalars(
                select(NotificationPreference).where(NotificationPreference.summary)
            )
            for row in rows:
                choice = summary_choice(row)
                due = row.summary_next_at
                if due is None or due <= now:
                    row.summary_next_at = next_slot(now, choice.day, choice.time, zone)
                if due is None or due > now:
                    continue
                # Same transaction: the summary is queued exactly if its next time is noted.
                await self._queue.enqueue(
                    SUMMARY_SEND,
                    {"user_id": row.user_id, "due": now.isoformat()},
                    dedupe_key=f"{SUMMARY_SEND}:user:{row.user_id}",
                    session=session,
                )
                queued += 1
            await session.commit()
        return {"queued": queued}

    async def _admins_due(
        self,
        session: AsyncSession,
        notifications: NotificationSettings,
        now: datetime,
        zone: tzinfo,
    ) -> bool:
        """Whether the summary of the admins is due now. Its next time is kept in a cursor,
        worked out again whenever weekday or time were changed in the settings."""
        cursor = await session.get(NotificationCursor, ADMIN_CURSOR)
        if not notifications.weekly_summary:
            if cursor is not None:
                await session.delete(cursor)
            return False
        day, at = notifications.weekly_summary_day, notifications.weekly_summary_time
        signature = schedule_signature(day, at)
        upcoming = next_slot(now, day, at, zone)
        if cursor is None:
            session.add(
                NotificationCursor(name=ADMIN_CURSOR, position=signature, checked_at=upcoming)
            )
            return False
        due = cursor.checked_at
        changed = cursor.position != signature
        if changed or due is None or due <= now:
            cursor.position = signature
            cursor.checked_at = upcoming
        return not changed and due is not None and due <= now

    # --- Sending -------------------------------------------------------------------------

    async def send(self, context: JobContext) -> JobResult:
        due = datetime.fromisoformat(str(context.payload["due"]))
        if context.payload.get("admins"):
            outcome = await self.send_to_admins(due=due)
        else:
            outcome = await self.send_to_user(int(context.payload["user_id"]), due=due)
        if outcome.failed:
            raise SummaryFailedError(
                f"{len(outcome.failed)} von {outcome.sent + len(outcome.failed)} "
                f"Nachrichten nicht zugestellt: {'; '.join(outcome.failed)}"[:_MAX_ERROR]
            )
        return outcome.result()

    async def send_to_user(
        self, user_id: int, *, due: datetime | None = None, force: bool = False
    ) -> Outcome:
        """The summary of one person, the way they chose for their notifications.

        ``due``: since when a logged message counts as "arrived already" (a retry).
        ``force``: asked for by hand: also sent when it is empty, and sent again.
        """
        settings = self._store.current
        now = self._clock()
        async with self._sessions() as session:
            user = await session.get(User, user_id)
            if user is None:
                return Outcome(skipped=Skipped.GONE)
            preferences = (await load_preferences(session, [user.id]))[user.id]
            reader = reader_of(user, settings)
            summary = await build_summary(
                session, reader, now=now, agent=answering_login(settings.hermes)
            )
            if summary.empty and not force:
                return Outcome(skipped=Skipped.EMPTY)
            text = render(
                summary, reader, language=preferences.language, base_url=_base_url(settings)
            )
            targets: list[_Target] = []
            if preferences.email and user.email and settings.email.notify_requesters:
                subject, body = text.mail(user.login, preferences.language)
                targets.append(
                    _Target(
                        Channel.EMAIL,
                        user.login,
                        subject,
                        self._mail([user.email], subject, body, settings),
                    )
                )
            if preferences.push:
                devices = await session.scalars(
                    select(PushSubscription)
                    .where(PushSubscription.user_id == user.id)
                    .order_by(PushSubscription.id)
                )
                targets += [
                    _Target(
                        Channel.PUSH,
                        f"{user.login}:{device.id}",
                        text.subject,
                        self._push(session, device, text, settings),
                    )
                    for device in devices
                ]
            if not targets:
                return Outcome(skipped=Skipped.NO_WAY)
            return await self._deliver(session, targets, due=due or now, force=force)

    async def send_to_admins(self, *, due: datetime | None = None, force: bool = False) -> Outcome:
        """The summary of everything, over every admin channel that is switched on."""
        settings = self._store.current
        now = self._clock()
        channels = admin_channels(settings)
        if not channels:
            return Outcome(skipped=Skipped.NO_CHANNEL)
        async with self._sessions() as session:
            summary = await build_summary(
                session, ADMINS, now=now, agent=answering_login(settings.hermes)
            )
            if summary.empty and not force:
                return Outcome(skipped=Skipped.EMPTY)
            text = render(summary, ADMINS, language="de", base_url=_base_url(settings))
            # The same key for a retry, so Matrix drops the repeat; a new one when asked again.
            stamp = now if force else (due or now)
            notification = text.notification(
                waiting=summary.waiting.total > 0, key=f"audioarr-summary-{stamp:%Y%m%d%H%M%S}"
            )
            targets = []
            for channel in channels:

                async def deliver(channel: Channel = channel) -> None:
                    notifier = build_notifier(self._adapters(), channel, settings)
                    await send_with(notifier, notification)

                targets.append(_Target(channel, ADMIN_RECIPIENT, text.subject, deliver))
            return await self._deliver(session, targets, due=due or now, force=force)

    async def _deliver(
        self, session: AsyncSession, targets: list[_Target], *, due: datetime, force: bool
    ) -> Outcome:
        logged = {
            (row.channel, row.recipient): row
            for row in await session.scalars(
                select(NotificationDelivery).where(
                    NotificationDelivery.history_id == LOG_HISTORY_ID,
                    NotificationDelivery.recipient.in_({target.recipient for target in targets}),
                )
            )
        }
        outcome = Outcome()
        for target in targets:
            row = logged.get((target.channel.value, target.recipient))
            this_week = row is not None and row.updated_at >= due
            if row is not None and this_week and not force and row.status in (SENT, GONE):
                continue  # arrived at an earlier attempt
            status, error = await self._attempt(target)
            if row is None:
                row = NotificationDelivery(
                    history_id=LOG_HISTORY_ID,
                    event_type=EVENT_TYPE,
                    channel=target.channel.value,
                    recipient=target.recipient,
                    attempts=0,
                )
                session.add(row)
            row.title = target.title[:255]
            row.status = status
            row.error = error
            row.attempts = (row.attempts or 0) + 1 if this_week else 1
            row.updated_at = self._clock()
            # Committed per message: a crash in between must not lose what arrived.
            await session.commit()
            if status == SENT:
                outcome.sent += 1
            elif status == FAILED:
                # The adapters name their service themselves ("ntfy: nicht erreichbar").
                why = error or ""
                outcome.failed.append(why if ": " in why else f"{target.channel.value}: {why}")
        return outcome

    async def _attempt(self, target: _Target) -> tuple[str, str | None]:
        try:
            await target.send()
        except (SubscriptionGoneError, InvalidSubscriptionError) as exc:
            return GONE, str(exc)[:_MAX_ERROR]
        except (IntegrationError, NotConfiguredError) as exc:
            return FAILED, str(exc)[:_MAX_ERROR]
        except Exception:
            logger.exception("Weekly summary: %s failed", target.channel.value)
            return FAILED, "Unerwarteter Fehler, Einzelheiten im Log"
        return SENT, None

    def _mail(
        self, to: list[str], subject: str, body: str, settings: AppSettings
    ) -> Callable[[], Awaitable[None]]:
        async def deliver() -> None:
            mailer = self._adapters().mailer(settings.email)
            await mailer.send_mail(to, subject, body)

        return deliver

    def _push(
        self,
        session: AsyncSession,
        device: PushSubscription,
        text: SummaryText,
        settings: AppSettings,
    ) -> Callable[[], Awaitable[None]]:
        async def deliver() -> None:
            sender = self._adapters().web_push(settings)
            try:
                await sender.send(
                    device.endpoint,
                    device.p256dh,
                    device.auth,
                    text.push(),
                    now=self._clock(),
                    ttl=PUSH_TTL,
                    topic="summary",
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
            device.last_success_at = self._clock()
            device.last_error = None

        return deliver


def _base_url(settings: AppSettings) -> str:
    return link_base(settings.notifications.link_url, settings.oidc.public_url)
