"""Films and series based on a book, asked from the knowledge base and remembered.

Wikidata answers in a second or two and its data changes rarely, so the answer is kept in
memory: a day when it found films, six hours when it found none, five minutes when Wikidata did
not answer (so an open page does not ask over and over while it is down). A restart forgets it.
Switched off in the settings, nobody is asked (``docs/verfilmungen.md``).
"""

import logging
from dataclasses import dataclass
from typing import Literal

from audioarr.integrations.base import IntegrationError
from audioarr.integrations.knowledge.base import Adaptation, AdaptationKnowledge
from audioarr.integrations.knowledge.names import authors_only, person_key, title_key
from audioarr.integrations.metadata.cache import TTLCache

logger = logging.getLogger(__name__)

FOUND_TTL = 24 * 3600.0
NONE_TTL = 6 * 3600.0
FAILED_TTL = 300.0

State = Literal["found", "none", "unavailable"]


@dataclass(frozen=True)
class AdaptationLookup:
    state: State
    items: tuple[Adaptation, ...] = ()


def _ttl(lookup: AdaptationLookup) -> float:
    return {"found": FOUND_TTL, "none": NONE_TTL, "unavailable": FAILED_TTL}[lookup.state]


class Adaptations:
    """One per application. Every edition of a book shares the answer."""

    def __init__(self, knowledge: AdaptationKnowledge, *, cache: TTLCache | None = None) -> None:
        self._knowledge = knowledge
        self._cache = cache if cache is not None else TTLCache(max_entries=2000)

    async def of(
        self, title: str, authors: list[str] | tuple[str, ...], language: str | None
    ) -> AdaptationLookup:
        """The films and series of the book. Never raises: a failing knowledge base answers
        ``unavailable``."""
        writers = authors_only(tuple(authors))
        if not title_key(title) or not writers:
            return AdaptationLookup("none")
        key = (title_key(title), tuple(sorted(person_key(name) for name in writers)), language)

        async def load() -> AdaptationLookup:
            try:
                found = await self._knowledge.adaptations_of(title, writers, language)
            except IntegrationError as error:
                logger.warning("Adaptation lookup failed: %s", error)
                return AdaptationLookup("unavailable")
            return AdaptationLookup("found" if found else "none", tuple(found))

        return await self._cache.get_or_load(key, load, ttl=_ttl)

    def forget(self) -> None:
        self._cache.clear()

    async def aclose(self) -> None:
        await self._knowledge.aclose()
