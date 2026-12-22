"""Search now, while someone waits: the hits of a wish to pick one by hand.

The wish page (``POST /wishes/{id}/search``) and the chat agent (``core/hermes``) run the same
search. It picks nothing; the hits are stored with the wish and returned best first.
"""

from collections.abc import Sequence

from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.crypto import SecretCipher
from audioarr.core.language_fallback import fallback_for, fallback_obstacle, languages_for
from audioarr.core.search import (
    Asked,
    SearchBudget,
    best_release,
    load_book,
    releases_for,
    search_fallback,
    search_wish,
)
from audioarr.core.settings import AppSettings, GeneralSettings
from audioarr.db.base import utcnow
from audioarr.db.models import Book, FallbackState, Release, Wish
from audioarr.integrations.indexers.base import Indexer


async def known_fallback(
    session: AsyncSession, wish: Wish, general: GeneralSettings
) -> Book | None:
    """The same work in the fallback language, if the wish may take it now. Nothing is looked
    up here: that is left to the search job (``jobs/pipeline.py``)."""
    if wish.fallback_state is not FallbackState.READY or wish.fallback_book_id is None:
        return None
    languages = await languages_for(session, general, wish.requested_by)
    if fallback_for(wish, languages, utcnow().date()) is None:
        return None
    book = await load_book(session, wish.fallback_book_id)
    if book is None or await fallback_obstacle(session, wish, book) is not None:
        return None
    return book


async def search_now(
    session: AsyncSession,
    wish: Wish,
    indexer: Indexer,
    *,
    settings: AppSettings,
    cipher: SecretCipher,
    budget: SearchBudget,
    usenet: bool,
    query: str | None = None,
) -> Sequence[Release]:
    """Search the indexer now and return all hits of the wish, best first. Flushes, does not
    commit. ``wish`` from ``core.search.load_wish``.

    Without own search terms (``query``) and without a sure hit, the same work in the fallback
    language is searched as well, if the wish knows it (``fallback.state`` ``ready``); its hits
    carry ``FALLBACK_KEY``. ``usenet``: Usenet indexers are searched too
    (``connections.usenet_active``). Raises ``SearchError`` (also when the hourly limit is
    reached) and the errors of the indexer.
    """
    asked: Asked = {}
    releases = await search_wish(
        session,
        wish,
        indexer,
        cipher=cipher,
        settings=settings.search,
        budget=budget,
        query=query,
        interactive=True,
        usenet=usenet,
        asked=asked,
        free_upgrades=settings.upgrades.only_free,
    )
    other = None
    if query is None and best_release(releases_for(releases, wish, wish.book_id)) is None:
        other = await known_fallback(session, wish, settings.general)
    if other is not None:
        releases = await search_fallback(
            session,
            wish,
            other,
            indexer,
            cipher=cipher,
            settings=settings.search,
            budget=budget,
            interactive=True,
            usenet=usenet,
            asked=asked,
        )
    return releases
