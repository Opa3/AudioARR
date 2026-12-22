"""Why a wish stands on "Eingriff nötig": its import stopped, its download needs a person, or
it failed. The wishes page filters by it and says which of the wishes it can retry at once.

The cause is not stored; it is what ``core.hermes.decisions.case_of`` finds, so the page and
the agent never disagree about what waits for whom. A series wish has the causes of its
volumes that need attention.
"""

from collections.abc import Iterable
from enum import StrEnum

from sqlalchemy import ColumnElement, select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.hermes.decisions import Reason, case_of
from audioarr.db.models import Wish, WishStatus


class Cause(StrEnum):
    IMPORT = "import"
    """The import stopped at problems or failed."""
    DOWNLOAD = "download"
    """The download needs a person: the client reports an error, too many releases failed."""
    FAILED = "failed"
    """The wish failed."""


ATTENTION_STATUSES = frozenset({WishStatus.NEEDS_ATTENTION, WishStatus.FAILED})
"""The statuses of the view "Eingriff nötig"."""

_OF_REASON = {
    Reason.IMPORT: Cause.IMPORT,
    Reason.DOWNLOAD: Cause.DOWNLOAD,
    Reason.FAILED: Cause.FAILED,
}


async def wish_causes(session: AsyncSession, wish: Wish) -> frozenset[Cause]:
    """The causes ``wish`` needs attention for; none if it needs none, or if the import it
    waits for runs again already."""
    if wish.series_id is None:
        targets: Iterable[Wish] = [wish]
    else:
        targets = await session.scalars(
            select(Wish).where(Wish.parent_id == wish.id, Wish.status.in_(ATTENTION_STATUSES))
        )
    causes: set[Cause] = set()
    for target in targets:
        case = await case_of(session, target)
        if case is not None and case.reason in _OF_REASON:
            causes.add(_OF_REASON[case.reason])
    return frozenset(causes)


async def causes_by_wish(
    session: AsyncSession, conditions: Iterable[ColumnElement[bool]]
) -> dict[int, frozenset[Cause]]:
    """The causes of every wish that matches ``conditions`` and needs attention, by wish id.
    Wishes without a cause are left out."""
    wishes = await session.scalars(
        select(Wish).where(*conditions, Wish.status.in_(ATTENTION_STATUSES)).order_by(Wish.id)
    )
    found = {wish.id: await wish_causes(session, wish) for wish in wishes}
    return {wish_id: causes for wish_id, causes in found.items() if causes}
