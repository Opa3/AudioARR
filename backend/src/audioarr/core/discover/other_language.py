"""The same book in the other language, for the request dialog.

Whoever asks for a book can ask for it in the other language instead. A book is one volume in
one language and Audible does not link a translation with its original, so the edition in the
other language is looked up as for wishes that fall back (``core/language_fallback.py``): by
title and author, and if that finds nothing through the title the language model names.

The answer is kept for a while: the lookup searches Audible and may ask the model, and people
open the dialog of the same book more than once. How often the model is asked for one person
is limited: its budget is shared by everything AudioARR asks it.
"""

import logging
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial

from audioarr.core.ai.other_language import BookFacts
from audioarr.core.ai.service import AiError, AiService
from audioarr.core.language_fallback import counterpart_of
from audioarr.core.types import Language
from audioarr.integrations.metadata.base import EditionMetadata, MetadataProvider
from audioarr.integrations.metadata.cache import TTLCache

logger = logging.getLogger(__name__)

FOUND_TTL = 24 * 3600.0
NOT_FOUND_TTL = 3600.0
"""Shorter: the book may come out in the other language, or the model gets set up."""
MODEL_LOOKUPS_PER_DAY = 30
"""Books the model is asked about for one person in 24 hours, admins aside."""
_DAY = 24 * 3600.0


def other_language(language: Language) -> Language:
    return Language.EN if language is Language.DE else Language.DE


@dataclass(frozen=True)
class OtherLanguage:
    language: Language
    edition: EditionMetadata | None
    """The same work in ``language`` as the provider lists it, ``None`` when not found."""
    sure: bool = False
    """Found by title and author alone. ``False``: the language model named the title, and the
    person who asks sees the book before they take it."""


class _NotKeptError(Exception):
    """The language model did not answer or was not asked: nothing to keep."""


class OtherLanguages:
    """Editions in the other language, a day in memory."""

    def __init__(self, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._cache = TTLCache(max_entries=512)
        self._clock = clock
        self._asked: dict[str, deque[float]] = {}

    async def of(
        self,
        edition: EditionMetadata,
        metadata: MetadataProvider,
        ai: AiService | None,
        *,
        asker: str | None = None,
    ) -> OtherLanguage | None:
        """The same work as ``edition`` in the other language. ``None`` for an edition without
        a language. A failing language model counts as not found, a failing provider raises
        ``IntegrationError``. ``asker``: whose daily limit on the model counts, ``None``: no
        limit."""
        if edition.language is None:
            return None
        language = other_language(edition.language)
        try:
            return await self._cache.get_or_load(
                (edition.provider_id, language),
                partial(self._load, edition, edition.language, language, metadata, ai, asker),
                ttl=lambda found: FOUND_TTL if found.edition is not None else NOT_FOUND_TTL,
            )
        except _NotKeptError:
            return OtherLanguage(language, None)

    def _may_ask(self, asker: str | None) -> bool:
        if asker is None:
            return True
        asked = self._asked.get(asker)
        if asked is None:
            return True
        while asked and asked[0] <= self._clock() - _DAY:
            asked.popleft()
        return len(asked) < MODEL_LOOKUPS_PER_DAY

    def _count(self, asker: str | None) -> None:
        if asker is not None:
            self._asked.setdefault(asker, deque()).append(self._clock())

    async def _load(
        self,
        edition: EditionMetadata,
        source: Language,
        language: Language,
        metadata: MetadataProvider,
        ai: AiService | None,
        asker: str | None,
    ) -> OtherLanguage:
        series = edition.series[0] if edition.series else None
        facts = BookFacts(
            title=edition.title,
            subtitle=edition.subtitle,
            authors=tuple(edition.authors),
            language=source,
            series=series.name if series is not None else None,
            position=series.position if series is not None else None,
        )
        model = ai if ai is not None and ai.configured and self._may_ask(asker) else None
        try:
            found = await counterpart_of(facts, language, metadata, model)
        except AiError as exc:
            self._count(asker)
            logger.info("Other language of %s not asked: %s", edition.provider_id, exc)
            raise _NotKeptError from exc
        # A hit by title and author alone did not need the model.
        if model is not None and (found is None or not found.sure):
            self._count(asker)
        if found is None:
            if model is None and ai is not None and ai.configured:
                raise _NotKeptError
            return OtherLanguage(language, None)
        return OtherLanguage(language, found.edition, sure=found.sure)
