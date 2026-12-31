"""Names of the jobs of the wish pipeline and the library, shared by the modules that queue
them."""

from collections.abc import Sequence
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.db.models import Job, JobStatus
from audioarr.jobs.queue import JobQueue

SEARCH_WISH = "search.wish"
SEARCH_MISSING = "search.missing"
POLL_DOWNLOADS = "downloads.poll"
IMPORT_RUN = "import.run"
IMPORT_VERIFY = "import.verify"
LIBRARY_SYNC = "library.sync"
LIBRARY_LOOKUP = "library.lookup"
LIBRARY_MOVE = "library.move"
LIBRARY_VERIFY_MOVES = "library.verify_moves"
LIBRARY_TAG_REQUESTERS = "library.tag_requesters"
LIBRARY_MATCH_AI = "ai.library_match"
USERS_LIMIT_ABS = "users.limit_abs"
EBOOK_LINKS = "ebooks.links"
MONITOR_CHECK = "monitor.check"
UPGRADES_SCAN = "upgrades.scan"


def search_key(wish_id: int) -> str:
    """Dedupe key of the search of one wish: one search per wish is queued or running."""
    return f"{SEARCH_WISH}:{wish_id}"


async def queue_search(
    queue: JobQueue,
    wish_ids: Sequence[int],
    *,
    session: AsyncSession | None = None,
    delay: timedelta | None = None,
) -> None:
    """Search these wishes soon, or after ``delay``. A wish whose search is already queued
    is not queued twice."""
    for wish_id in wish_ids:
        await queue.enqueue(
            SEARCH_WISH,
            {"wish_id": wish_id},
            delay=delay,
            dedupe_key=search_key(wish_id),
            session=session,
        )


async def searches_running(session: AsyncSession, wish_ids: Sequence[int]) -> bool:
    """``True`` if the search of one of these wishes runs right now."""
    if not wish_ids:
        return False
    running = await session.scalar(
        select(Job.id)
        .where(
            Job.dedupe_key.in_([search_key(wish_id) for wish_id in wish_ids]),
            Job.status == JobStatus.RUNNING,
        )
        .limit(1)
    )
    return running is not None


async def queue_request_tags(
    queue: JobQueue,
    book_ids: Sequence[int] | None = None,
    *,
    session: AsyncSession | None = None,
    delay: timedelta | None = None,
) -> None:
    """Tag these books in Audiobookshelf with the people who requested them soon
    (``jobs/request_tags.py``). ``None``: all books. ``delay``: not before then, for a request
    that can still be taken back (``core/undo.py``).

    No dedupe key: one would also match a run that is under way and has read the wishes before
    this change, and the change would wait for the next scheduled run.
    """
    if book_ids is None:
        await queue.enqueue(LIBRARY_TAG_REQUESTERS, {}, session=session, delay=delay)
        return
    ids = sorted(set(book_ids))
    if ids:
        await queue.enqueue(LIBRARY_TAG_REQUESTERS, {"book_ids": ids}, session=session, delay=delay)


async def queue_account_limits(queue: JobQueue, *, session: AsyncSession | None = None) -> None:
    """Look at the accounts in Audiobookshelf soon (``jobs/abs_access.py``), for example after
    the settings changed. No dedupe key, like ``queue_request_tags``: a run under way may have
    read the settings before the change."""
    await queue.enqueue(USERS_LIMIT_ABS, {}, session=session)


async def queue_ebook_links(queue: JobQueue, *, session: AsyncSession | None = None) -> None:
    """Look the e-books up in Audiobookshelf soon (``jobs/ebooks.py``), for example after another
    library was chosen for them. No dedupe key, like ``queue_request_tags``."""
    await queue.enqueue(EBOOK_LINKS, {}, session=session)


async def queue_library_match(queue: JobQueue, *, actor: str = "system") -> None:
    """Let the language model look at the folders without a book soon (``jobs/ai.py``). Without
    the AI jobs, as in some tests, nothing is queued."""
    if queue.registry.get(LIBRARY_MATCH_AI) is None:
        return
    await queue.enqueue(LIBRARY_MATCH_AI, {"actor": actor}, dedupe_key=LIBRARY_MATCH_AI)


async def queue_moves(queue: JobQueue, run_id: str, *, session: AsyncSession | None = None) -> None:
    """Carry out the moves of this run (UP-25) soon."""
    await queue.enqueue(
        LIBRARY_MOVE, {"run_id": run_id}, dedupe_key=f"{LIBRARY_MOVE}:{run_id}", session=session
    )
