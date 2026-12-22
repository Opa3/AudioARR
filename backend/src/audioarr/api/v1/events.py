"""Live events as Server-Sent Events (AP-025): ``GET /api/v1/events``.

Every new history entry is sent as an event ``history`` with the history ID as event ID. A
browser that loses the connection reconnects by itself and sends ``Last-Event-ID``; the
stream then first sends what was missed. ``reset`` means: too much was missed, reload what the
page shows. A comment line every 15 seconds keeps proxies from closing the connection.

Admins get every entry. Portal users get only entries about their own wishes and entries that
name them in ``data.logins`` (answers to their problem reports, AP-174), without message and
details, as a signal to reload (``docs/portal.md``).

Not in the OpenAPI description: a stream that never ends does not fit there, and the test that
calls every documented route would wait for it forever. The route is tested on its own.
"""

import asyncio
import json
from collections.abc import AsyncGenerator, Awaitable, Callable
from typing import Annotated, Any

from fastapi import APIRouter, Header, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased

from audioarr.api.deps import CurrentUserDep
from audioarr.api.roles import for_users
from audioarr.core.auth import Principal
from audioarr.core.live import LiveEvent, LiveFeed
from audioarr.db.models import Wish

router = APIRouter()

KEEPALIVE_SECONDS = 15.0
BACKLOG = 200
"""Events sent after a reconnect at most. More missed events: ``reset``."""
RETRY_MS = 3000

type Visible = Callable[[LiveEvent], Awaitable[bool]]


def _frame(event: LiveEvent, *, full: bool) -> str:
    payload: dict[str, Any] = {
        "id": event.id,
        "occurred_at": event.occurred_at.isoformat(),
        "event_type": event.event_type,
        "wish_id": event.wish_id,
    }
    if full:
        payload |= {
            "actor": event.actor,
            "message": event.message,
            "data": event.data,
            "book_id": event.book_id,
            "series_id": event.series_id,
            "download_id": event.download_id,
            "import_job_id": event.import_job_id,
        }
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return f"id: {event.id}\nevent: history\ndata: {data}\n\n"


RESET_FRAME = "event: reset\ndata: {}\n\n"


def own_wishes(session_factory: async_sessionmaker[AsyncSession], login: str) -> Visible:
    """Entries about wishes of ``login`` (also volumes of their series wishes), and entries
    that name ``login`` in ``data.logins``."""
    known: dict[int, bool] = {}
    parent = aliased(Wish)

    async def visible(event: LiveEvent) -> bool:
        named = event.data.get("logins") if isinstance(event.data, dict) else None
        if isinstance(named, list) and login in named:
            return True
        if event.wish_id is None:
            return False
        if event.wish_id not in known:
            async with session_factory() as session:
                row = (
                    await session.execute(
                        select(Wish.requested_by, parent.requested_by)
                        .outerjoin(parent, Wish.parent_id == parent.id)
                        .where(Wish.id == event.wish_id)
                    )
                ).first()
            known[event.wish_id] = row is not None and login in (row[0], row[1])
        return known[event.wish_id]

    return visible


async def stream_events(
    feed: LiveFeed,
    visible: Visible,
    *,
    full: bool,
    last_event_id: int | None = None,
    keepalive: float = KEEPALIVE_SECONDS,
) -> AsyncGenerator[str]:
    yield f"retry: {RETRY_MS}\n\n"
    async with feed.subscribe() as subscription:
        sent = subscription.start
        if last_event_id is not None and last_event_id < subscription.start:
            missed = await feed.since(last_event_id, limit=BACKLOG + 1)
            if len(missed) > BACKLOG:
                yield RESET_FRAME
            else:
                for event in missed:
                    if await visible(event):
                        yield _frame(event, full=full)
        while True:
            try:
                item = await asyncio.wait_for(subscription.queue.get(), keepalive)
            except TimeoutError:
                yield ": ping\n\n"
                continue
            if not isinstance(item, LiveEvent):
                yield RESET_FRAME
                continue
            if item.id <= sent:
                continue
            sent = item.id
            if await visible(item):
                yield _frame(item, full=full)


async def _everything(_event: LiveEvent) -> bool:
    return True


def _last_event_id(value: str | None) -> int | None:
    if value is None or not value.strip().isdigit():
        return None
    return int(value.strip())


@router.get("", include_in_schema=False)
@for_users
async def events(
    request: Request,
    user: CurrentUserDep,
    last_event_id: Annotated[str | None, Header()] = None,
) -> StreamingResponse:
    feed: LiveFeed = request.app.state.live
    principal: Principal = user
    visible = (
        _everything
        if principal.is_admin
        else own_wishes(request.app.state.session_factory, principal.name)
    )
    return StreamingResponse(
        stream_events(
            feed,
            visible,
            full=principal.is_admin,
            last_event_id=_last_event_id(last_event_id),
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
