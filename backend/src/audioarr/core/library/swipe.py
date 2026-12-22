"""Go through the proposals of the library check one book at a time (swipe mode).

The deck holds every present book folder the check proposes another place for (``misplaced``
or ``review`` with a target) that nobody has decided on yet. A decision is kept on the row of
the check, so it survives a reload and another device:

- **approve** (swipe right): ``approved``. Nothing moves by that alone. ``start_approved`` plans
  all approved books again and starts one run through ``sorting``, the same way the review page
  does after its dry run: only ``rename``, never over an existing folder, with undo.
- **keep** (swipe left): ``ignored``, the "So lassen" of the review page.
- **reset**: neither, the card is back in the deck.

An approval holds for the proposal it was given for (``approved_key``): when the check proposes
something else later, it asks again (``review.check_library``).

Before a card is shown, the language model has looked at the folder (``core/ai/library_check``).
That is queued by ``jobs/ai.py`` (``ai.library_check_ahead``); here is only what the library
knows.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from urllib.parse import quote, quote_plus

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from audioarr.core.library import sorting
from audioarr.core.library.moves import MoveCode, MoveNote, MoveStep
from audioarr.core.library.review import ignored_key
from audioarr.core.settings.schema import LibrarySettings
from audioarr.db.models import Book, LibraryCheck, LibraryItem, LibraryMove

type Card = tuple[LibraryCheck, LibraryItem]


class Decision(StrEnum):
    APPROVE = "approve"
    """Move the book to the proposed place with the next run."""
    KEEP = "keep"
    """Leave the book as it is."""
    RESET = "reset"
    """Take the decision back."""


class SwipeError(Exception):
    """The decision cannot be taken. The message is shown in the UI."""


class UnknownCardError(SwipeError):
    """No such book folder, or the check has not seen it yet."""


@dataclass(frozen=True)
class Refused:
    """An approval that cannot stand, with what the dry run found."""

    step: MoveStep


# --- the deck -----------------------------------------------------------------------------


async def _cards(session: AsyncSession, *, approved: bool) -> list[Card]:
    # A book of a run that has not finished is on its way already: no card until the run and
    # the check after it are through.
    moving = (
        select(LibraryMove.id)
        .where(
            LibraryMove.library_item_id == LibraryItem.id,
            LibraryMove.status.in_([status.value for status in sorting.OPEN_MOVE]),
        )
        .exists()
    )
    rows = await session.execute(
        select(LibraryCheck, LibraryItem)
        .join(LibraryItem, LibraryItem.id == LibraryCheck.library_item_id)
        .where(
            LibraryCheck.status.in_([status.value for status in sorting.MOVABLE]),
            LibraryCheck.expected_path.is_not(None),
            LibraryCheck.expected_path != LibraryItem.path,
            LibraryCheck.ignored.is_(False),
            LibraryCheck.approved.is_(approved),
            LibraryItem.is_missing.is_(False),
            ~moving,
        )
        .order_by(func.lower(LibraryItem.path), LibraryItem.id)
    )
    return [(check, item) for check, item in rows]


async def waiting(session: AsyncSession) -> list[Card]:
    """Books with a proposal nobody decided on, by path (so the volumes of a series follow
    each other)."""
    return await _cards(session, approved=False)


def unnumbered(cards: Iterable[Card]) -> set[int]:
    """The cards of linked books the check knows no volume number for. Which series such a
    book belongs to, the language model decides (``review.shelf_entry``), so its check has to
    be one that was asked for that."""
    return {
        item.id
        for check, item in cards
        if item.book_id is not None and not (check.identity or {}).get("position")
    }


async def approved(session: AsyncSession) -> list[Card]:
    """Books whose move a person approved and that wait for the run."""
    return await _cards(session, approved=True)


async def covers(session: AsyncSession, item_ids: Sequence[int]) -> dict[int, str]:
    """A cover per folder that is linked to a book with one: of its own edition first."""
    if not item_ids:
        return {}
    items = await session.scalars(
        select(LibraryItem)
        .where(LibraryItem.id.in_(list(item_ids)))
        .options(
            selectinload(LibraryItem.edition),
            selectinload(LibraryItem.book).selectinload(Book.editions),
        )
    )
    found: dict[int, str] = {}
    for item in items:
        editions = [item.edition] if item.edition is not None else []
        if item.book is not None:
            editions += sorted(item.book.editions, key=lambda edition: edition.id)
        url = next((edition.cover_url for edition in editions if edition.cover_url), None)
        if url:
            found[item.id] = url
    return found


def audible_url(check: LibraryCheck) -> str | None:
    """The page of the book at Audible, to look at what the check took the folder for. With an
    ASIN the product page, else a search for title and author. German books at audible.de,
    everything else at audible.com (where the catalog entries come from)."""
    identity = check.identity or {}
    shop = "de" if identity.get("language") == "de" else "com"
    asin = str(identity.get("asin") or "").strip()
    if asin:
        return f"https://www.audible.{shop}/pd/{quote(asin, safe='')}"
    title = str(identity.get("title") or "").strip()
    if not title:
        return None
    authors = identity.get("authors") or []
    words = f"{title} {authors[0]}" if authors else title
    return f"https://www.audible.{shop}/search?keywords={quote_plus(words)}"


# --- the dry run of one card --------------------------------------------------------------


async def plan_card(
    session: AsyncSession,
    settings: LibrarySettings,
    card: Card,
    pile: Sequence[Card],
) -> MoveStep:
    """What would happen with this book alone, and whether an approved book goes to the same
    place already. Changes nothing."""
    check, item = card
    [step] = await sorting.plan(session, settings, [item.id])
    if step.can_move:
        target = (check.expected_path or "").casefold()
        other = next(
            (
                other_item
                for other_check, other_item in pile
                if other_item.id != item.id
                and (other_check.expected_path or "").casefold() == target
            ),
            None,
        )
        if other is not None:
            step.problems.append(MoveNote(MoveCode.DUPLICATE_TARGET, other.path))
    return step


# --- decisions ----------------------------------------------------------------------------


async def _load(session: AsyncSession, item_id: int) -> Card:
    check = await session.get(LibraryCheck, item_id)
    item = await session.get(LibraryItem, item_id)
    if check is None or item is None:
        raise UnknownCardError(f"Ordner {item_id} wurde nicht geprüft")
    return check, item


def _proposed(check: LibraryCheck, item: LibraryItem) -> bool:
    return (
        check.status in {status.value for status in sorting.MOVABLE}
        and bool(check.expected_path)
        and check.expected_path != item.path
        and not item.is_missing
    )


def clear_approval(check: LibraryCheck) -> None:
    check.approved = False
    check.approved_key = check.approved_by = None
    check.approved_at = None


def set_ignored(check: LibraryCheck, *, user: str, now: datetime) -> None:
    """Leave the book as it is, until the check proposes something else."""
    check.ignored = True
    check.ignored_key = ignored_key(check)
    check.ignored_by = user
    check.ignored_at = now


def clear_ignored(check: LibraryCheck) -> None:
    check.ignored = False
    check.ignored_key = check.ignored_by = None
    check.ignored_at = None


async def decide(
    session: AsyncSession,
    settings: LibrarySettings,
    item_id: int,
    decision: Decision,
    *,
    user: str,
    now: datetime,
) -> Refused | None:
    """Store a decision. Flushes, does not commit.

    An approval is planned on the disk first: a book that cannot be moved now (no write
    access, the target exists, an import is running) is not approved, and what speaks against
    it comes back as ``Refused``.
    """
    check, item = await _load(session, item_id)
    if decision is Decision.RESET:
        clear_approval(check)
        clear_ignored(check)
    elif decision is Decision.KEEP:
        clear_approval(check)
        set_ignored(check, user=user, now=now)
    else:
        if not _proposed(check, item):
            raise SwipeError("Für dieses Buch gibt es keinen Vorschlag mehr")
        clear_ignored(check)
        step = await plan_card(session, settings, (check, item), await approved(session))
        if not step.can_move:
            clear_approval(check)
            await session.flush()
            return Refused(step)
        check.approved = True
        check.approved_key = ignored_key(check)
        check.approved_by = user
        check.approved_at = now
    await session.flush()
    return None


# --- the run ------------------------------------------------------------------------------


async def start_approved(
    session: AsyncSession, settings: LibrarySettings, *, user: str
) -> tuple[str, list[LibraryMove], list[MoveStep]]:
    """Plan all approved books again and write those that may go ahead as one run. Returns the
    run, its moves and the steps that were refused. Flushes, does not commit; the caller queues
    ``library.move`` in the same transaction.

    The approvals are used up: a book in the run has no proposal any more once it is moved, and
    a refused one goes back into the deck, where its card says why. Only a book that is busy
    right now (an import, a conversion, another run) stays approved for the next run.
    """
    pile = await approved(session)
    if not pile:
        raise SwipeError("Es ist nichts genehmigt")
    steps = await sorting.plan(session, settings, [item.id for _check, item in pile])
    run_id, moves = await sorting.start_run(session, steps, requested_by=user)
    by_id = {step.item_id: step for step in steps}
    for check, item in pile:
        step = by_id.get(item.id)
        busy = step is not None and any(note.code is MoveCode.BUSY for note in step.problems)
        if not busy:
            clear_approval(check)
    await session.flush()
    return run_id, moves, [step for step in steps if not step.can_move]


__all__ = [
    "Card",
    "Decision",
    "Refused",
    "SwipeError",
    "UnknownCardError",
    "approved",
    "audible_url",
    "clear_approval",
    "clear_ignored",
    "covers",
    "decide",
    "plan_card",
    "set_ignored",
    "start_approved",
    "unnumbered",
    "waiting",
]
