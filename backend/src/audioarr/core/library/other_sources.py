"""The book databases behind Audible's search (``docs/bibliothek.md``).

Audible lists audiobooks it sells. A folder can hold a book it does not sell, or sells under
another name; then a person looks in the catalog of the German National Library and, if set
up, in Hardcover, and creates the book from a hit (``catalog.add_own_book``).
"""

import asyncio
import logging

from audioarr.connections import Adapters, NotConfiguredError
from audioarr.core.settings.schema import HardcoverSettings
from audioarr.core.types import Language
from audioarr.integrations.base import IntegrationError
from audioarr.integrations.metadata.books import BookDatabase, BookHit

logger = logging.getLogger(__name__)

PER_SOURCE = 8


def _databases(
    language: Language | None, settings: HardcoverSettings, adapters: Adapters
) -> list[BookDatabase]:
    """In the order the hits are shown: the German catalog first, except for English books."""
    found: list[BookDatabase] = [adapters.dnb()]
    if settings.enabled:
        try:
            found.append(adapters.hardcover(settings))
        except NotConfiguredError:
            logger.debug("Hardcover is switched on without a token")
    return found[::-1] if language is Language.EN else found


async def search_other_sources(
    query: str, language: Language | None, *, settings: HardcoverSettings, adapters: Adapters
) -> tuple[list[BookHit], list[str]]:
    """The hits of every database, and why one did not answer."""

    async def ask(database: BookDatabase) -> list[BookHit] | str:
        try:
            return (await database.search(query, language=language))[:PER_SOURCE]
        except IntegrationError as exc:
            return str(exc)
        finally:
            await database.aclose()

    answers = await asyncio.gather(*(ask(db) for db in _databases(language, settings, adapters)))
    hits = [hit for answer in answers if isinstance(answer, list) for hit in answer]
    return hits, [answer for answer in answers if isinstance(answer, str)]
