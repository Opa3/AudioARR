"""The row "Weiterhören": what someone is listening to, and the volume after it.

For people linked with an account in Audiobookshelf (AP-173, ``docs/entdecken.md``). The row
has two kinds of entries, the newest progress first:

- A book they started and did not finish. Any progress counts, as on Audiobookshelf's own shelf
  "Continue Listening", and what they took off that shelf stays away here too.
- A book they finished in the last months, if its series goes on: the entry is there for the
  volume that follows.

Either comes with the next volume of its series, as long as the book is the furthest they got
in that series. The page offers to request that volume, or to open it if it is in the library
already. Books of every language show up: this is someone's own listening, not the catalog.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from audioarr.core.catalog import is_omnibus_position
from audioarr.core.discover.books import position_key
from audioarr.core.discover.rows import book_options, edition_metadata
from audioarr.core.discover.taste import next_volume
from audioarr.core.types import Language
from audioarr.db.models import LibraryItem
from audioarr.integrations.base import IntegrationError
from audioarr.integrations.library.base import ListeningProgress
from audioarr.integrations.metadata.base import EditionMetadata, MetadataProvider, SeriesMetadata

logger = logging.getLogger(__name__)

MAX_PROGRESS = 200
"""Books of the listening history looked at, the newest first."""
MAX_SERIES = 8
"""Series asked for their next volume per call; the provider keeps them for hours."""
FINISHED_DAYS = 180
"""How long a finished book still brings up the volume after it."""


@dataclass(frozen=True)
class Listened:
    """A book someone is listening to or finished lately, with what comes after it."""

    edition: EditionMetadata
    progress: float
    """0 to 1."""
    finished: bool
    seconds_left: int | None
    """Listening time to the end; ``None`` for finished books and without a known length."""
    at: datetime | None
    """The last progress."""
    next_volume: EditionMetadata | None = None
    """The volume after this one, if this is the furthest they got in the series."""


@dataclass(frozen=True)
class _Heard:
    edition: EditionMetadata
    state: ListeningProgress
    in_library: bool
    """The files are still there, so the book can be opened."""


type _Lookups = dict[tuple[str, Language | None], SeriesMetadata | None]


async def continue_listening(
    session: AsyncSession,
    metadata: MetadataProvider,
    heard: Sequence[ListeningProgress],
    *,
    now: datetime,
    limit: int = 20,
) -> list[Listened]:
    """The entries of the row for one account, at most ``limit``.

    ``heard`` is the account's progress in Audiobookshelf, newest first. Never fails for the
    provider: a series it cannot load only leaves its book without a next volume.
    """
    started = [state for state in heard if state.is_finished or state.progress > 0]
    known = await _known(session, started[:MAX_PROGRESS])
    reached = _reached(known)
    since = now - timedelta(days=FINISHED_DAYS)
    lookups: _Lookups = {}
    found: list[Listened] = []
    for entry in known:
        if len(found) >= limit:
            break
        state = entry.state
        if state.hidden:
            continue
        if state.is_finished:
            when = state.finished_at or state.last_update
            if when is None or when < since:
                continue
        elif not entry.in_library:
            continue
        following = await _following(metadata, entry.edition, reached, lookups)
        if state.is_finished and following is None:
            # Nothing to go on with.
            continue
        found.append(
            Listened(
                edition=entry.edition,
                progress=1.0 if state.is_finished else min(1.0, max(0.0, state.progress)),
                finished=state.is_finished,
                seconds_left=_seconds_left(state, entry.edition),
                at=state.last_update,
                next_volume=following,
            )
        )
    return found


async def _known(session: AsyncSession, progress: Sequence[ListeningProgress]) -> list[_Heard]:
    """The books of ``progress`` that AudioARR knows from the library, in the same order.

    Each book once, with its newest progress: two folders of one book share an entry.
    """
    ids = list({state.library_item_id for state in progress})
    if not ids:
        return []
    items = await session.scalars(
        select(LibraryItem)
        .where(LibraryItem.abs_item_id.in_(ids))
        .options(
            selectinload(LibraryItem.book).options(*book_options()),
            selectinload(LibraryItem.edition),
        )
    )
    by_id = {item.abs_item_id: item for item in items}
    known: dict[str, _Heard] = {}
    for state in progress:
        item = by_id.get(state.library_item_id)
        if item is None or item.book is None:
            continue
        edition = edition_metadata(item.book, item.edition)
        if edition is not None:
            known.setdefault(
                edition.provider_id, _Heard(edition, state, in_library=not item.is_missing)
            )
    return list(known.values())


def _place(edition: EditionMetadata) -> tuple[str, float] | None:
    """The series the edition counts for (its first one with a volume number) and the number."""
    for ref in edition.series:
        if ref.provider_id is None or is_omnibus_position(ref.position):
            continue
        position = position_key(ref.position)
        if position != float("inf"):
            return ref.provider_id, position
    return None


def _reached(known: Sequence[_Heard]) -> dict[str, float]:
    """Per series (provider id) the highest volume started or finished."""
    reached: dict[str, float] = {}
    for entry in known:
        place = _place(entry.edition)
        if place is not None:
            series_id, position = place
            reached[series_id] = max(reached.get(series_id, position), position)
    return reached


async def _following(
    metadata: MetadataProvider,
    edition: EditionMetadata,
    reached: dict[str, float],
    lookups: _Lookups,
) -> EditionMetadata | None:
    """The volume after ``edition`` in its own language, if nothing later was started."""
    place = _place(edition)
    if place is None:
        return None
    series_id, position = place
    if position < reached.get(series_id, position):
        return None
    key = (series_id, edition.language)
    if key not in lookups:
        if len(lookups) >= MAX_SERIES:
            return None
        try:
            lookups[key] = await metadata.get_series(series_id, language=edition.language)
        except IntegrationError as exc:
            logger.warning("Series %s not loaded for its next volume: %s", series_id, exc)
            lookups[key] = None
    series = lookups[key]
    if series is None:
        return None
    volumes = [
        volume
        for volume in series.editions
        if edition.language is None or volume.language is edition.language
    ]
    return next_volume(volumes, series_id, position)


def _seconds_left(state: ListeningProgress, edition: EditionMetadata) -> int | None:
    if state.is_finished:
        return None
    duration = state.duration_seconds
    if duration is not None and duration > 0:
        at = state.current_seconds
        if at is None:
            at = state.progress * duration
        return max(0, round(duration - at))
    if edition.runtime_minutes:
        return max(0, round(edition.runtime_minutes * 60 * (1 - state.progress)))
    return None
