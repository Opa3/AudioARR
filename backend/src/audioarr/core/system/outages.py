"""Outages of the services: what a check changes, and which outages are open.

The job ``services.check`` (``jobs/services.py``) asks every service that is set up every two
minutes and hands the checks to ``apply_checks``. An outage counts once a second check
confirms it, so the nightly restart of a container is no news. Then it goes into the history
once, and once more when the service is back:

- ``service.down``: ``data`` has ``service`` (``prowlarr``), ``name`` (``Prowlarr``), ``state``
  (``down`` or ``refused``), ``error`` (the reason, a German sentence) and ``since``.
- ``service.up``: ``data`` has ``service``, ``name`` and ``since``.
"""

from collections.abc import Iterable
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.history import record
from audioarr.core.service_names import SERVICE_NAMES
from audioarr.core.system.checks import Check, Reach
from audioarr.db.models import HistoryEvent, ServiceState

CONFIRM_AFTER = timedelta(seconds=90)
"""How long a service has been failing when another failed check makes it an outage."""
CONFIRM_WITHIN = timedelta(minutes=10)
"""A check longer ago does not count as the one before (AudioARR was not running)."""
_NO_REASON = frozenset({"", "nicht erreichbar"})


async def service_states(session: AsyncSession) -> list[ServiceState]:
    """Every service that is set up, as the last check found it."""
    return list(await session.scalars(select(ServiceState).order_by(ServiceState.name)))


async def open_outages(session: AsyncSession) -> list[ServiceState]:
    """The services that are away right now, the one away longest first."""
    return list(
        await session.scalars(
            select(ServiceState)
            .where(ServiceState.reported_at.is_not(None))
            .order_by(ServiceState.failing_since, ServiceState.name)
        )
    )


async def apply_checks(
    session: AsyncSession, checks: Iterable[Check], now: datetime
) -> list[HistoryEvent]:
    """Store what the checks found and record what changed. Does not commit."""
    states = {state.name: state for state in await service_states(session)}
    events: list[HistoryEvent] = []
    for check in checks:
        state = states.get(check.name)
        if check.reach is None:
            continue
        if check.reach is Reach.UNSET:
            if state is not None:
                await session.execute(delete(ServiceState).where(ServiceState.name == check.name))
            continue
        if state is None:
            state = ServiceState(name=check.name, checked_at=now, refused=False)
            session.add(state)
        event = (
            _up(session, state, now)
            if check.reach is Reach.UP
            else _failing(session, state, check, now)
        )
        state.checked_at = now
        if event is not None:
            events.append(event)
    return events


def _failing(
    session: AsyncSession, state: ServiceState, check: Check, now: datetime
) -> HistoryEvent | None:
    name = SERVICE_NAMES[state.name]
    refused = check.reach is Reach.REFUSED
    reason = check.message.removeprefix(f"{name}: ").strip()
    state.refused = refused
    state.error = reason
    if state.failing_since is None:
        state.failing_since = now
        return None
    confirmed = (
        now - state.failing_since >= CONFIRM_AFTER and now - state.checked_at <= CONFIRM_WITHIN
    )
    if state.reported_at is not None or not confirmed:
        return None
    state.reported_at = now
    said = f"{name} lässt AudioARR nicht herein" if refused else f"{name} ist nicht erreichbar"
    return record(
        session,
        "service.down",
        said if reason.lower() in _NO_REASON else f"{said}: {reason}",
        data={
            "service": state.name,
            "name": name,
            "state": check.reach.value if check.reach else None,
            "error": reason,
            "since": state.failing_since.isoformat(),
        },
    )


def _up(session: AsyncSession, state: ServiceState, now: datetime) -> HistoryEvent | None:
    since, reported = state.failing_since, state.reported_at is not None
    state.failing_since = None
    state.reported_at = None
    state.refused = False
    state.error = None
    state.last_ok_at = now
    if since is None or not reported:
        return None
    name = SERVICE_NAMES[state.name]
    return record(
        session,
        "service.up",
        f"{name} ist wieder erreichbar (war {duration_words(now - since)} weg)",
        data={"service": state.name, "name": name, "since": since.isoformat()},
    )


def duration_words(span: timedelta) -> str:
    """``12 Minuten``, ``5 Stunden``, ``3 Tage``."""
    minutes = max(1, int(span.total_seconds() // 60))
    if minutes < 120:
        return f"{minutes} Minuten" if minutes != 1 else "1 Minute"
    hours = minutes // 60
    return f"{hours} Stunden" if hours < 48 else f"{hours // 24} Tage"
