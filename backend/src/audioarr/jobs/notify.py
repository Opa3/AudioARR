"""Notifications as jobs (AP-120, AP-152).

    history ──(every 10 s: new events after the cursor)──> notify.send per event ──> channels
    jobs    ──(failed since the last look)──────────────> history ``job.failed``

A loop in the process reads new history events after its own cursor and queues one
``notify.send`` job per event that someone wants to hear about. The job builds the messages
and sends them over every channel that is switched on, mails the person who wished
something, and reports to the chat agent what became of the requests it follows
(``core/hermes``). Each delivery is logged (``notification_deliveries``), so a retry only
sends what did not arrive yet.

The loop also turns failed jobs into history events (``job.failed``), which then take the same
way. Failures of ``notify.*`` jobs are left out, so a broken channel cannot report itself
forever.
"""

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import partial
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from audioarr.connections import Adapters, NotConfiguredError, build_email_notifier
from audioarr.core.hermes import (
    AGENT_RECIPIENT,
    Report,
    decides,
    record_ebooks_not_found,
    record_not_found,
    remind_put_off,
    report_for,
)
from audioarr.core.hermes import wanted as agent_wants
from audioarr.core.hermes.words import tidy
from audioarr.core.history import record
from audioarr.core.library.links import book_links, ebook_link
from audioarr.core.library.unlocks import locked_books
from audioarr.core.notifications import (
    admin_categories,
    admin_channels,
    admin_message,
    link_base,
)
from audioarr.core.notifications.personal import (
    EBOOK_READY,
    event_title,
    is_personal,
    personal_message,
    profile_url,
    recipients,
    root_wish,
)
from audioarr.core.notifications.push import (
    TTL,
    admin_devices,
    push_of,
    send_to_device,
    urgency_of,
)
from audioarr.core.settings import AppSettings, SettingsStore
from audioarr.core.undo import held_until
from audioarr.core.upgrades import report_of_replacement
from audioarr.core.users import can_request
from audioarr.db.base import utcnow
from audioarr.db.models import (
    Book,
    EbookRequest,
    HistoryEvent,
    Job,
    JobStatus,
    NotificationCursor,
    NotificationDelivery,
    PushSubscription,
    Wish,
)
from audioarr.integrations.base import IntegrationError
from audioarr.integrations.notify.base import Channel, Notification, Notifier
from audioarr.integrations.notify.webpush import (
    InvalidSubscriptionError,
    PushMessage,
    SubscriptionGoneError,
    Urgency,
)
from audioarr.jobs.queue import JobQueue
from audioarr.jobs.registry import JobContext, JobRegistry, JobResult

logger = logging.getLogger(__name__)

SEND_KIND = "notify.send"
COLLECT_EVERY = timedelta(seconds=10)
JOB_FAILURE_LAG = timedelta(seconds=30)
"""Failed jobs are looked at once they are this old, so the worker has surely written them."""
EVENTS_PER_PASS = 500
STOP_GRACE = timedelta(seconds=10)
"""How long ``stop`` waits for a pass that is running."""
ADMINS = "admins"
"""Recipient of the admin channels in the delivery log. With Web Push, login and device follow
(``admins:<login>:<id>``)."""
AGENT = AGENT_RECIPIENT
"""Recipient of the reports to the chat agent in the delivery log."""
SENT = "sent"
FAILED = "failed"
GONE = "gone"
"""A device that is no longer signed up for push. Its subscription is deleted."""
_MAX_ERROR = 500
AVAILABLE_EVENTS = frozenset({"import.completed", "wish.found_in_library"})
"""The book is in Audiobookshelf: the message links to it."""


class NotificationFailedError(Exception):
    """Some messages of an event did not arrive. The job is retried for those."""


@dataclass(frozen=True, slots=True)
class _Target:
    channel: Channel
    recipient: str
    title: str
    send: Callable[[], Awaitable[None]]
    device_id: int | None = None
    """The device, for Web Push."""


def build_notifier(adapters: Adapters, channel: Channel, settings: AppSettings) -> Notifier:
    """The admin channel, built from the current settings. Raises ``NotConfiguredError``. Web
    Push goes to each device on its own (``core/notifications/push.py``)."""
    if channel is Channel.NTFY:
        return adapters.ntfy(settings.ntfy)
    if channel is Channel.MATRIX:
        return adapters.matrix(settings.matrix)
    if channel is Channel.WEBHOOK:
        return adapters.webhook(settings.webhook)
    return build_email_notifier(settings.email, adapters.mailer(settings.email))


async def send_with(notifier: Notifier, notification: Notification) -> None:
    try:
        await notifier.send(notification)
    finally:
        await notifier.aclose()


class NotificationRunner:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings_store: SettingsStore,
        adapters: Adapters,
        queue: JobQueue,
        clock: Callable[[], datetime] = utcnow,
        interval: timedelta = COLLECT_EVERY,
    ) -> None:
        self._session_factory = session_factory
        self._store = settings_store
        self._adapters = adapters
        self._queue = queue
        self._clock = clock
        self._interval = interval
        self._stopping = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    def register(self, registry: JobRegistry) -> None:
        registry.register(SEND_KIND, self.send, max_attempts=5)

    # --- The loop ------------------------------------------------------------------------

    async def start(self) -> None:
        self._stopping.clear()
        self._task = asyncio.create_task(self._run(), name="notifications")

    async def stop(self) -> None:
        """Let the current pass finish, then end the loop.

        A pass writes (cursors, queued messages). Cancelling it while it waits for SQLite
        leaves that connection with an open write and the database locked for everyone else,
        even for the next start in the same process. Cancelled only after ``STOP_GRACE``.
        """
        self._stopping.set()
        task, self._task = self._task, None
        if task is None:
            return
        await asyncio.wait({task}, timeout=STOP_GRACE.total_seconds())
        if not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    async def _run(self) -> None:
        while not self._stopping.is_set():
            try:
                await self.collect()
            except Exception:
                logger.exception("Notifications: reading the history failed")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._stopping.wait(), self._interval.total_seconds())

    async def collect(self) -> int:
        """Report failed jobs, then queue a ``notify.send`` per new event that is wanted.

        Returns how many were queued. The first run only remembers where the history ends,
        so switching notifications on never sends what happened before.
        """
        settings = self._store.current
        queued = 0
        async with self._session_factory() as session:
            await self._report_failed_jobs(session)
            # For the recap of the request app and the agent (Hermes).
            await record_not_found(
                session,
                today=self._clock().date(),
                agent=settings.hermes.webhook_enabled,
                every=settings.hermes.all_requests,
            )
            await record_ebooks_not_found(
                session,
                now=self._clock(),
                agent=settings.hermes.webhook_enabled,
                every=settings.hermes.all_requests,
            )
            await remind_put_off(
                session,
                now=self._clock(),
                agent=settings.hermes.webhook_enabled and decides(settings.hermes),
            )
            await session.flush()
            cursor = await session.get(NotificationCursor, "history")
            if cursor is None:
                last = await session.scalar(select(func.max(HistoryEvent.id)))
                session.add(NotificationCursor(name="history", position=last or 0))
                await session.commit()
                return 0
            events = (
                await session.scalars(
                    select(HistoryEvent)
                    .where(HistoryEvent.id > cursor.position)
                    .order_by(HistoryEvent.id)
                    .limit(EVENTS_PER_PASS)
                )
            ).all()
            for event in events:
                if self._wanted(event, settings):
                    await self._queue.enqueue(
                        SEND_KIND,
                        {"history_id": event.id},
                        # A request that can still be taken back is told about later; taken
                        # back, its event is gone and nothing is sent.
                        run_at=held_until(event),
                        dedupe_key=f"{SEND_KIND}:{event.id}",
                        session=session,
                    )
                    queued += 1
            if events:
                cursor.position = events[-1].id
            await session.commit()
        return queued

    def _wanted(self, event: HistoryEvent, settings: AppSettings) -> bool:
        # Personal messages (AP-192): whether anyone wants one is decided when sending.
        if is_personal(event.event_type) and (
            event.wish_id is not None or event.data.get("logins")
        ):
            return True
        if agent_wants(event, settings.hermes):
            return True
        return any(
            admin_channels(settings, category) for category in admin_categories(event.event_type)
        )

    async def _report_failed_jobs(self, session: AsyncSession) -> None:
        upto = self._clock() - JOB_FAILURE_LAG
        cursor = await session.get(NotificationCursor, "jobs")
        if cursor is None:
            session.add(NotificationCursor(name="jobs", checked_at=upto))
            return
        since = cursor.checked_at
        if since is not None and since >= upto:
            return
        query = select(Job).where(
            Job.status == JobStatus.FAILED,
            Job.finished_at <= upto,
            ~Job.kind.startswith("notify."),
        )
        if since is not None:
            query = query.where(Job.finished_at > since)
        for job in await session.scalars(query.order_by(Job.finished_at, Job.id)):
            error = (job.last_error or "ohne Fehlermeldung").strip()
            if len(error) > _MAX_ERROR:
                error = error[: _MAX_ERROR - 1] + "…"
            record(
                session,
                "job.failed",
                f"Aufgabe {job.kind} ist nach {job.attempts} Versuchen fehlgeschlagen: {error}",
                data={"job_id": job.id, "kind": job.kind, "attempts": job.attempts},
            )
        cursor.checked_at = upto

    # --- Sending -------------------------------------------------------------------------

    async def send(self, context: JobContext) -> JobResult:
        history_id = int(context.payload["history_id"])
        settings = self._store.current
        async with self._session_factory() as session:
            event = await session.get(HistoryEvent, history_id)
            if event is None:
                return {"skipped": "event gone"}
            wish = await self._wish(session, event.wish_id)
            personal = await self._personal_targets(session, event, wish, settings)
            targets = await self._admin_targets(session, event, wish, settings, personal)
            targets += personal
            targets += await self._agent_targets(session, event, wish, settings)
            done = {
                (row.channel, row.recipient): row
                for row in await session.scalars(
                    select(NotificationDelivery).where(
                        NotificationDelivery.history_id == history_id
                    )
                )
            }
            sent = failed = 0
            for target in targets:
                row = done.get((target.channel.value, target.recipient))
                if row is not None and row.status in (SENT, GONE):
                    continue
                outcome, error = await self._attempt(target)
                if row is None:
                    row = NotificationDelivery(
                        history_id=history_id,
                        event_type=event.event_type,
                        channel=target.channel.value,
                        recipient=target.recipient,
                        attempts=0,
                    )
                    session.add(row)
                row.title = target.title[:255]
                row.status = outcome
                row.error = error
                row.attempts = (row.attempts or 0) + 1
                # Committed per message: a crash in between must not lose what arrived.
                await session.commit()
                if outcome == FAILED:
                    failed += 1
                elif outcome == SENT:
                    sent += 1
        if failed:
            raise NotificationFailedError(
                f"{failed} von {sent + failed} Nachrichten nicht zugestellt"
            )
        return {"sent": sent}

    async def _attempt(self, target: _Target) -> tuple[str, str | None]:
        try:
            await target.send()
        except (SubscriptionGoneError, InvalidSubscriptionError) as exc:
            return GONE, str(exc)[:_MAX_ERROR]
        except (IntegrationError, NotConfiguredError) as exc:
            return FAILED, str(exc)[:_MAX_ERROR]
        except Exception:
            logger.exception("Notifications: %s failed", target.channel.value)
            return FAILED, "Unerwarteter Fehler, Einzelheiten im Log"
        return SENT, None

    async def _wish(self, session: AsyncSession, wish_id: int | None) -> Wish | None:
        if wish_id is None:
            return None
        return await session.scalar(
            select(Wish)
            .where(Wish.id == wish_id)
            .options(
                # The editions give the link to the book page (``request_url``).
                selectinload(Wish.book).selectinload(Book.editions),
                selectinload(Wish.edition),
                selectinload(Wish.series),
                selectinload(Wish.parent),
            )
        )

    async def _admin_targets(
        self,
        session: AsyncSession,
        event: HistoryEvent,
        wish: Wish | None,
        settings: AppSettings,
        personal: list[_Target],
    ) -> list[_Target]:
        base = link_base(settings.notifications.link_url, settings.oidc.public_url)
        message = admin_message(event, wish, base_url=base)
        if message is None:
            return []
        targets = []
        for channel in admin_channels(settings, message.category):
            if channel is Channel.PUSH:
                targets += await self._admin_push(session, message.notification, settings, personal)
                continue

            async def deliver(channel: Channel = channel) -> None:
                notifier = build_notifier(self._adapters, channel, settings)
                await send_with(notifier, message.notification)

            targets.append(_Target(channel, ADMINS, message.notification.title, deliver))
        return targets

    async def _admin_push(
        self,
        session: AsyncSession,
        notification: Notification,
        settings: AppSettings,
        personal: list[_Target],
    ) -> list[_Target]:
        """To every device of the admins, except those that get a personal message about the
        same event: one is enough."""
        told = {target.device_id for target in personal}
        return [
            _Target(
                Channel.PUSH,
                admin.recipient,
                notification.title,
                partial(
                    self._push,
                    session,
                    admin.device,
                    push_of(notification),
                    settings,
                    urgency=urgency_of(notification),
                ),
                device_id=admin.device.id,
            )
            for admin in await admin_devices(session, self._clock())
            if admin.device.id not in told
        ]

    async def _personal_targets(
        self,
        session: AsyncSession,
        event: HistoryEvent,
        wish: Wish | None,
        settings: AppSettings,
    ) -> list[_Target]:
        """Messages to people (AP-152, AP-192): by mail and to each of their devices."""
        people = await recipients(session, event, wish, settings)
        if not people:
            return []
        base = link_base(settings.notifications.link_url, settings.oidc.public_url)
        title = await event_title(session, event, wish)
        library_url = None
        available = None
        if event.event_type in AVAILABLE_EVENTS and wish is not None and wish.book_id is not None:
            available = wish.book_id
            links = await book_links(session, settings.audiobookshelf, [wish.book_id])
            library_url = links.get(wish.book_id)
        elif event.event_type == EBOOK_READY:
            ebook = await session.get(EbookRequest, event.data.get("ebook_request_id") or 0)
            if ebook is not None:
                library_url = ebook_link(settings.audiobookshelf, ebook.abs_item_id)
        report_id = (
            await report_of_replacement(session, root_wish(wish).id) if wish is not None else None
        )
        targets: list[_Target] = []
        for person in people:
            # Someone who follows another person's series request does not see its volumes
            # while each person sees only their own books: no link, how to unlock it instead.
            locked = available is not None and bool(
                await locked_books(
                    session, person.user.login, [available], lock=can_request(settings)
                )
            )
            message = personal_message(
                person,
                event,
                wish,
                title=title,
                base_url=base,
                library_url=None if locked else library_url,
                locked=locked,
                report_id=report_id,
            )
            login = person.user.login
            if person.email and settings.email.notify_requesters and person.user.email:
                subject, body = message.mail(
                    login, person.preferences.language, profile_url=profile_url(base)
                )
                targets.append(
                    _Target(
                        Channel.EMAIL,
                        login,
                        subject,
                        self._mail([person.user.email], subject, body, settings),
                    )
                )
            if person.push:
                for device in person.devices:
                    targets.append(
                        _Target(
                            Channel.PUSH,
                            f"{login}:{device.id}",
                            message.subject,
                            partial(
                                self._push,
                                session,
                                device,
                                message.push(),
                                settings,
                                ttl=message.ttl,
                                topic=message.topic,
                            ),
                            device_id=device.id,
                        )
                    )
        return targets

    async def _agent_targets(
        self,
        session: AsyncSession,
        event: HistoryEvent,
        wish: Wish | None,
        settings: AppSettings,
    ) -> list[_Target]:
        """The report to the chat agent, for a request it follows or a service."""
        base = link_base(settings.notifications.link_url, settings.oidc.public_url)
        report = await report_for(session, event, wish, settings, base_url=base)
        if report is None:
            return []
        return [_Target(Channel.HERMES, AGENT, report.text, self._report(event, report, settings))]

    def _report(
        self, event: HistoryEvent, report: Report, settings: AppSettings
    ) -> Callable[[], Awaitable[None]]:
        # The same id on every attempt, so the agent drops a report it already got.
        delivery_id = f"audioarr-{event.id}-{report.kind.value}"

        async def deliver() -> None:
            async with self._adapters.hermes_webhook(settings.hermes) as webhook:
                await webhook.post(tidy(report.payload), delivery_id=delivery_id)

        return deliver

    def _mail(
        self, to: list[str], subject: str, body: str, settings: AppSettings
    ) -> Callable[[], Awaitable[None]]:
        async def deliver() -> None:
            mailer = self._adapters.mailer(settings.email)
            await mailer.send_mail(to, subject, body)

        return deliver

    async def _push(
        self,
        session: AsyncSession,
        device: PushSubscription,
        message: PushMessage,
        settings: AppSettings,
        *,
        ttl: timedelta = TTL,
        urgency: Urgency = "normal",
        topic: str | None = None,
    ) -> None:
        await send_to_device(
            session,
            device,
            message,
            self._adapters.web_push(settings),
            now=self._clock(),
            ttl=ttl,
            urgency=urgency,
            topic=topic,
        )


def describe_delivery(row: NotificationDelivery) -> dict[str, Any]:
    return {
        "id": row.id,
        "history_id": row.history_id,
        "event_type": row.event_type,
        "channel": row.channel,
        "recipient": row.recipient,
        "title": row.title,
        "status": row.status,
        "error": row.error,
        "attempts": row.attempts,
        "updated_at": row.updated_at,
    }
