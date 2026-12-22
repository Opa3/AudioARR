"""Approve a request by itself when the search finds the book for sure.

With ``portal.auto_approve_sure_match`` a book wish that waits for approval is searched at once
(the "pre-search"). If a release is the book for at least ``portal.auto_approve_min_match``
percent (50 to 100; the usual search downloads from 90) and the quality profile allows it,
AudioARR approves the wish itself (``wish.approved`` by ``system``) and downloads that release.
Otherwise the wish keeps waiting for an admin, and it is not searched again before someone
approves it.

Only single books: a series wish always waits, as do packs (AP-049) for a single book. Nothing
happens while automatic downloads (``search.automatic``) are off.
"""

from collections.abc import Sequence

from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.packs import PACK_KEY
from audioarr.core.search import best_release, release_order
from audioarr.core.settings import AppSettings, PortalSettings
from audioarr.core.wishes import AWAITING_MESSAGE, approve_wish
from audioarr.db.models import Release, Wish, WishStatus


def wants_presearch(wish: Wish, settings: AppSettings) -> bool:
    """A wish waiting for approval that AudioARR searches for itself first."""
    return (
        settings.portal.auto_approve_sure_match
        and settings.search.automatic
        and wish.status is WishStatus.AWAITING_APPROVAL
        and wish.parent_id is None
        and wish.book_id is not None
        and wish.replaces_item_id is None
    )


def should_search(wish: Wish, settings: AppSettings) -> bool:
    """Queue a search for this new wish: it starts, or it is pre-searched."""
    return wish.status is WishStatus.PENDING or wants_presearch(wish, settings)


def min_confidence(settings: PortalSettings) -> float:
    return round(settings.auto_approve_min_match / 100, 2)


def sure_match(releases: Sequence[Release], settings: PortalSettings) -> Release | None:
    """The release that may be downloaded without an admin, or ``None``.

    Sure hits (``SURE_MATCH``) first, by score as in the usual search. Below that, with a
    threshold under 90 %, the more certain hit goes before the better scored one.
    """
    ordered = sorted(releases, key=_order)
    return best_release(ordered, min_confidence=min_confidence(settings), packs=False)


def _order(release: Release) -> tuple[object, ...]:
    confidence = float(release.attributes.get("confidence", 0.0))
    rejected, unsure, *rest = release_order(release)
    return (rejected, unsure, -confidence if unsure else 0.0, *rest)


def percent(release: Release) -> int:
    return round(float(release.attributes.get("confidence", 0.0)) * 100)


async def approve_for_match(
    session: AsyncSession, wish: Wish, release: Release, settings: PortalSettings
) -> None:
    """Approve ``wish`` because ``release`` is the book for sure. Flushes, does not commit."""
    await approve_wish(
        session,
        wish,
        by=None,
        message=(
            f"Automatisch freigegeben: Treffer zu {percent(release)} % sicher "
            f"(ab {settings.auto_approve_min_match} %)"
        ),
        data={"automatic": True, "release_id": release.id, "confidence": percent(release)},
    )


def waiting_message(releases: Sequence[Release], settings: PortalSettings) -> str:
    """Status of a wish the pre-search could not approve. Users read it: no release names."""
    single = [
        release
        for release in releases
        if not release.rejections
        and not release.attributes.get("blocked")
        and PACK_KEY not in release.attributes
    ]
    if not single:
        return f"{AWAITING_MESSAGE}. Kein passendes Release gefunden."
    best = max(percent(release) for release in single)
    return (
        f"{AWAITING_MESSAGE}. Kein Treffer zu mindestens {settings.auto_approve_min_match} % "
        f"sicher (bester: {best} %)."
    )
