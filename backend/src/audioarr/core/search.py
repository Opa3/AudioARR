"""Search the indexers for a wish and keep the scored hits (AP-044, AP-045, AP-046).

The caller passes the indexer adapter in; this module never builds one.

A wish can hold hits for two books: the one it asks for, and the same work in the fallback
language (``core/language_fallback.py``). A hit scored for the latter carries
``FALLBACK_KEY`` in its attributes; ``release_book_id`` says which book a hit is for.
"""

import asyncio
import time
from collections import deque
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlalchemy.orm.strategy_options import _AbstractLoad

from audioarr.core.blocklist import BLOCKED_TEXT, blocked_keys, is_blocked
from audioarr.core.catalog import is_omnibus_position, rank_editions
from audioarr.core.crypto import SecretCipher
from audioarr.core.packs import PACK_KEY, pack_attribute
from audioarr.core.releases import parse_release_name
from audioarr.core.releases.packs import Pack, pack_of
from audioarr.core.releases.parser import ParsedRelease
from audioarr.core.releases.scoring import (
    SURE_MATCH,
    ReleaseScore,
    ScoringRules,
    WantedBook,
    score_pack,
    score_release,
)
from audioarr.core.settings import PreferredProtocol, SearchSettings
from audioarr.core.upgrades import (
    DOWNLOADED_BEFORE_TEXT,
    Quality,
    downloaded_before,
    estimated_bitrate,
    is_better,
    is_report_replacement,
    item_quality,
    not_better_text,
)
from audioarr.db.base import utcnow
from audioarr.db.models import (
    AudioFormat,
    Book,
    BookAuthor,
    Edition,
    LibraryItem,
    QualityProfile,
    Release,
    SeriesBook,
    Wish,
    WishVersion,
)
from audioarr.integrations.base import IntegrationRateLimitError
from audioarr.integrations.indexers.base import DownloadProtocol, Indexer, ReleaseCandidate


class SearchError(Exception):
    """The search cannot run. The message is shown to the user."""


class SearchLimitReachedError(SearchError):
    def __init__(self, retry_after_seconds: float) -> None:
        super().__init__("Suchgrenze pro Stunde erreicht, später erneut versuchen")
        self.retry_after_seconds = retry_after_seconds


FALLBACK_KEY = "fallback"
"""Attribute of a hit that was scored for the wish's book in the fallback language:
``{"book_id": ..., "language": ...}``."""

ABRIDGED_KEY = "abridged_would_do"
"""Attribute ``True`` of a hit that is certainly the book and was only turned away because it
is abridged: with "gekürzt ist auch okay" (``WishVersion.ANY``) the search would take it. Set
while neither the request nor the quality profile allows an abridged version, so AudioARR can
ask the person (``abridged_only`` in ``core/questions.py``)."""

PACK_SEARCH_TTL = 3600.0
"""Seconds the hits of a pack search are reused for the other volumes of the series."""
AUTOMATIC_SEARCH_GAP = 10.0
"""Seconds between the start of one automatic search and the last search before it, so that a
batch of wishes (a monitored series, the recurring search) does not reach the tracker in bursts.
"""
INDEXER_BLOCKED_WAIT = timedelta(minutes=15)
"""How long to wait when Prowlarr refuses a search (HTTP 429) without saying how long."""
INDEXER_BLOCKED_MAX_WAIT = timedelta(hours=12)


def blocked_wait(retry_after: timedelta | None) -> timedelta:
    """How long automatic searches pause after Prowlarr refused one (HTTP 429)."""
    return min(
        max(retry_after or INDEXER_BLOCKED_WAIT, timedelta(minutes=1)), INDEXER_BLOCKED_MAX_WAIT
    )


class SearchBudget:
    """What all searches of the process share: limit, pace, indexer block and pack hits.

    - At most ``max_searches_per_hour`` indexer searches per hour. Interactive searches fail fast
      when the budget is used up, jobs wait for the next slot. The limit is read from the
      settings on every call, so a change applies at once.
    - Automatic searches start at least ``automatic_gap`` seconds after the last search.
    - After Prowlarr refused a search (HTTP 429), automatic searches do not ask again until the
      wait it named is over. Interactive searches still ask: someone may have lifted the block
      in Prowlarr, and while it holds Prowlarr answers without asking the tracker.
    """

    def __init__(
        self,
        clock: Callable[[], float] = time.monotonic,
        *,
        automatic_gap: float = AUTOMATIC_SEARCH_GAP,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._clock = clock
        self._sleep = sleep
        self._automatic_gap = automatic_gap
        self._calls: deque[float] = deque()
        self._packs: dict[str, tuple[float, list[ReleaseCandidate]]] = {}
        self._blocked: tuple[float, str] | None = None

    def take(self, max_per_hour: int) -> None:
        """Count one search, or raise ``SearchLimitReachedError``."""
        now = self._clock()
        while self._calls and now - self._calls[0] >= 3600:
            self._calls.popleft()
        if len(self._calls) >= max_per_hour:
            raise SearchLimitReachedError(3600 - (now - self._calls[0]))
        self._calls.append(now)

    def remaining(self, max_per_hour: int) -> int:
        """Searches left in this hour. What runs on the side asks first and leaves the
        wishes their share (the automatic upgrades, ``jobs/upgrades.py``)."""
        now = self._clock()
        while self._calls and now - self._calls[0] >= 3600:
            self._calls.popleft()
        return max(max_per_hour - len(self._calls), 0)

    async def pace(self) -> None:
        """Wait until an automatic search may start (``automatic_gap`` after the last one)."""
        if not self._calls or self._automatic_gap <= 0:
            return
        wait = self._calls[-1] + self._automatic_gap - self._clock()
        if wait > 0:
            await self._sleep(wait)

    def note_blocked(self, error: IntegrationRateLimitError) -> timedelta:
        """Remember that Prowlarr refuses searches. Returns how long automatic searches pause."""
        wait = blocked_wait(error.retry_after)
        self._blocked = (self._clock() + wait.total_seconds(), str(error))
        return wait

    def blocked(self) -> IntegrationRateLimitError | None:
        """The refusal automatic searches still respect, with the wait that is left."""
        if self._blocked is None:
            return None
        until, message = self._blocked
        left = until - self._clock()
        if left <= 0:
            self._blocked = None
            return None
        return IntegrationRateLimitError(
            message, status_code=429, retry_after=timedelta(seconds=left)
        )

    def clear_blocked(self) -> None:
        self._blocked = None

    def remembered_packs(self, query: str) -> list[ReleaseCandidate] | None:
        """Hits of a pack search in the last ``PACK_SEARCH_TTL`` seconds. The volumes of a series
        are searched one after the other: they share one pack search."""
        found = self._packs.get(query)
        if found is None or self._clock() - found[0] >= PACK_SEARCH_TTL:
            return None
        return found[1]

    def remember_packs(self, query: str, candidates: list[ReleaseCandidate]) -> None:
        now = self._clock()
        self._packs = {
            key: value for key, value in self._packs.items() if now - value[0] < PACK_SEARCH_TTL
        }
        self._packs[query] = (now, candidates)


def _book_options() -> list[_AbstractLoad]:
    return [
        selectinload(Book.author_links).selectinload(BookAuthor.author),
        selectinload(Book.series_links).selectinload(SeriesBook.series),
        selectinload(Book.editions),
    ]


async def load_wish(session: AsyncSession, wish_id: int, *, fresh: bool = False) -> Wish | None:
    """A wish with everything the search needs. ``fresh``: read again what is loaded already,
    after the wish changed its book."""
    query = (
        select(Wish)
        .where(Wish.id == wish_id)
        .options(
            selectinload(Wish.book).options(*_book_options()),
            selectinload(Wish.edition),
            selectinload(Wish.quality_profile),
            selectinload(Wish.replaces_item).selectinload(LibraryItem.edition),
        )
    )
    if fresh:
        query = query.execution_options(populate_existing=True)
    return await session.scalar(query)


async def load_book(session: AsyncSession, book_id: int) -> Book | None:
    """A book with everything ``wanted_of`` needs."""
    return await session.scalar(select(Book).where(Book.id == book_id).options(*_book_options()))


def preferred_book_id(wish: Wish) -> int | None:
    """The book the wish asked for first, also while it has taken its fallback."""
    return wish.preferred_book_id or wish.book_id


def release_book_id(release: Release, wish: Wish) -> int | None:
    """The book a stored hit of ``wish`` was scored for."""
    tag = (release.attributes or {}).get(FALLBACK_KEY)
    if isinstance(tag, dict) and isinstance(tag.get("book_id"), int):
        return int(tag["book_id"])
    return preferred_book_id(wish)


def releases_for(releases: Sequence[Release], wish: Wish, book_id: int | None) -> list[Release]:
    """The hits of ``wish`` that were scored for ``book_id``, in the given order."""
    return [release for release in releases if release_book_id(release, wish) == book_id]


async def profile_for(session: AsyncSession, wish: Wish) -> QualityProfile | None:
    if wish.quality_profile is not None:
        return wish.quality_profile
    return await session.scalar(
        select(QualityProfile).order_by(QualityProfile.is_default.desc(), QualityProfile.id)
    )


def wanted_book(wish: Wish) -> WantedBook:
    """What the wish asks for: the book from the catalog, with the version and the narrator
    the person chose with the request. ``wish`` must come from ``load_wish``."""
    book = wish.book
    if book is None:
        raise SearchError("Nur Wünsche für einzelne Bücher werden gesucht")
    return wanted_of(book, wish.edition, version=wish.wanted_version, narrator=wish.wanted_narrator)


def wanted_of(
    book: Book,
    edition: Edition | None = None,
    *,
    version: WishVersion | None = None,
    narrator: str | None = None,
) -> WantedBook:
    """A book as the search wants it. ``edition``: only this edition of it counts.
    ``version`` and ``narrator``: chosen with the request (``core/wishes.py``). ``book`` must
    come from ``load_wish`` or ``load_book``."""
    primary = next((link for link in book.series_links if link.is_primary), None)
    editions = [edition] if edition is not None else list(book.editions)
    best = rank_editions(editions)
    if version is WishVersion.ABRIDGED:
        # The size is checked against the runtime: an abridged release is far shorter than
        # the unabridged edition, so only the runtime of an abridged edition says anything.
        best = [found for found in best if found.abridged is True]
    abridged_runtime = None
    if version is WishVersion.ANY:
        abridged_runtime = next(
            (
                found.runtime_minutes
                for found in rank_editions(editions)
                if found.abridged is True and found.runtime_minutes
            ),
            None,
        )
    return WantedBook(
        title=book.title,
        authors=tuple(link.author.name for link in book.author_links),
        language=book.language,
        series=primary.series.name if primary else None,
        position=primary.position if primary else None,
        asins=frozenset(edition.asin for edition in editions if edition.asin),
        narrators=frozenset(name for edition in editions for name in edition.narrators),
        runtime_minutes=next(
            (edition.runtime_minutes for edition in best if edition.runtime_minutes), None
        ),
        kind=edition.kind if edition is not None else None,
        version=version,
        wished_narrator=narrator,
        abridged_runtime_minutes=abridged_runtime,
        other_titles=frozenset(
            name
            for name in (
                book.subtitle,
                *(found.title for found in book.editions),
                *(found.subtitle for found in book.editions),
            )
            if name
        ),
    )


def scoring_rules(
    profile: QualityProfile | None, settings: SearchSettings, *, usenet: bool = False
) -> ScoringRules:
    """``usenet``: Usenet is searched too, so the preferred protocol counts."""
    preferred = None
    if usenet and settings.preferred_protocol is not PreferredProtocol.NONE:
        preferred = DownloadProtocol(settings.preferred_protocol.value)
    rules = ScoringRules(
        min_seeders=settings.min_seeders,
        prefer_freeleech=settings.prefer_freeleech,
        freeleech_only=settings.freeleech_only,
        preferred_protocol=preferred,
    )
    if profile is None:
        return rules
    return replace(
        rules,
        formats=tuple(AudioFormat(value) for value in profile.formats),
        prefer_unabridged=profile.prefer_unabridged,
        allow_abridged=profile.allow_abridged,
        preferred_kind=profile.preferred_kind,
        min_bitrate_kbps=profile.min_bitrate_kbps,
        mp3_policy=profile.mp3_policy,
        upgrade_until_format=profile.upgrade_until_format,
        upgrade_until_bitrate_kbps=profile.upgrade_until_bitrate_kbps,
    )


def search_queries(wanted: WantedBook) -> list[str]:
    """Most specific first. The next one is only used if the previous found nothing."""
    title = wanted.title.split(":")[0].strip()
    queries = []
    if wanted.authors:
        queries.append(f"{title} {wanted.authors[0]}")
    queries.append(title)
    return list(dict.fromkeys(queries))


def best_release(
    releases: Sequence[Release], *, min_confidence: float = SURE_MATCH, packs: bool = True
) -> Release | None:
    """The release to download without asking: accepted, certainly the book, best score.

    ``min_confidence``: another threshold than ``SURE_MATCH``, only for requests approved by
    themselves (``core.auto_approval``), where the admin chose it. ``packs`` false leaves packs
    out (AP-049). ``releases`` come best first (``release_order``).
    """
    sure = [
        release
        for release in releases
        if not release.rejections
        and float(release.attributes.get("confidence", 0.0)) >= min_confidence
        and not release.attributes.get("blocked")
        and (packs or PACK_KEY not in release.attributes)
    ]
    return sure[0] if sure else None


def release_order(release: Release) -> tuple[bool, bool, bool, int, int]:
    """Accepted, sure, single volumes before packs, then by score and seeders."""
    confidence = float(release.attributes.get("confidence", 0.0))
    return (
        bool(release.rejections),
        confidence < SURE_MATCH,
        PACK_KEY in (release.attributes or {}),
        -(release.score or 0),
        -(release.seeders or 0),
    )


def pack_series(wish: Wish) -> tuple[int, str] | None:
    """``(series_id, query)`` for a pack search: the wish's book is a volume of a series."""
    book = wish.book
    if book is None:
        return None
    primary = next((link for link in book.series_links if link.is_primary), None)
    if primary is None or not primary.position or is_omnibus_position(primary.position):
        return None
    authors = [link.author.name for link in book.author_links]
    name = primary.series.name
    return primary.series_id, f"{name} {authors[0]}" if authors else name


type Asked = dict[str, list[ReleaseCandidate]]
"""What the indexer answered per search text in one run. A wish and its fallback often share
a text (same title in both languages): it is asked once."""


def _asker(
    indexer: Indexer,
    settings: SearchSettings,
    budget: SearchBudget,
    asked: Asked,
    *,
    interactive: bool,
) -> Callable[[str], Awaitable[list[ReleaseCandidate]]]:
    async def ask(text: str) -> list[ReleaseCandidate]:
        if text in asked:
            return asked[text]
        if not interactive and (blocked := budget.blocked()) is not None:
            raise blocked
        budget.take(settings.max_searches_per_hour)
        try:
            found = await indexer.search(text)
        except IntegrationRateLimitError as exc:
            budget.note_blocked(exc)
            raise
        budget.clear_blocked()
        asked[text] = found
        return found

    return ask


async def _stored(session: AsyncSession, wish: Wish) -> dict[tuple[str, str], Release]:
    return {
        (release.indexer_id, release.guid): release
        for release in await session.scalars(select(Release).where(Release.wish_id == wish.id))
    }


async def search_wish(
    session: AsyncSession,
    wish: Wish,
    indexer: Indexer,
    *,
    cipher: SecretCipher,
    settings: SearchSettings,
    budget: SearchBudget,
    query: str | None = None,
    interactive: bool = False,
    usenet: bool = False,
    pack_search: bool = True,
    now: datetime | None = None,
    asked: Asked | None = None,
    free_upgrades: bool = False,
) -> list[Release]:
    """Search, score and store the hits of one book wish. Flushes, does not commit.

    ``usenet``: the indexer searches Usenet as well (``connections.usenet_active``).
    ``pack_search`` false: no extra search for a pack of the series.
    ``free_upgrades``: an upgrade AudioARR asked for on its own (no ``requested_by``) only
    accepts what costs no ratio, freeleech or Usenet (``upgrades.only_free``).

    ``query`` replaces the generated search terms (interactive search). Returns the wish's
    releases best first, including those of earlier searches. ``interactive``: someone waits
    for the answer, so a known block of the indexer is asked again instead of respected (see
    ``SearchBudget``); a refusal raises ``IntegrationRateLimitError`` either way.

    A volume of a series that no single release fits is also searched as a pack of the series
    (AP-049): only hits that are packs are kept, scored by ``score_pack``.

    ``asked``: pass the same dict to ``search_fallback`` afterwards, so a search text both
    share is asked once.
    """
    book = wish.book
    if book is None:
        raise SearchError("Nur Wünsche für einzelne Bücher werden gesucht")
    wanted = wanted_book(wish)
    rules = scoring_rules(await profile_for(session, wish), settings, usenet=usenet)
    item = wish.replaces_item
    replaced = item_quality(item, item.edition) if item is not None else None
    # After a problem report (AP-174) any good release replaces the item, not only a better one.
    any_quality = item is not None and await is_report_replacement(session, wish.id)
    tried: frozenset[tuple[str, str]] = frozenset()
    if item is not None and not any_quality:
        tried = frozenset(await downloaded_before(session, book.id))
        if free_upgrades and wish.requested_by is None:
            rules = replace(rules, freeleech_only=True)
    series = pack_series(wish)
    if_abridged = None
    if wish.wanted_version is None and not rules.allow_abridged and item is None:
        if_abridged = wanted_of(
            book, wish.edition, version=WishVersion.ANY, narrator=wish.wanted_narrator
        )
    ask = _asker(indexer, settings, budget, {} if asked is None else asked, interactive=interactive)

    candidates: list[ReleaseCandidate] = []
    for text in [query] if query else search_queries(wanted):
        candidates = await ask(text)
        if candidates:
            break

    existing = await _stored(session, wish)
    target = _Target(
        book,
        wanted,
        rules,
        replaced=replaced,
        series=series,
        any_quality=any_quality,
        tried=tried,
        if_abridged=if_abridged,
    )
    await _store(session, wish, candidates, existing, target, cipher)

    no_single = best_release(releases_for(list(existing.values()), wish, book.id)) is None
    if pack_search and query is None and replaced is None and series is not None and no_single:
        packs = budget.remembered_packs(series[1])
        if packs is None:
            found = await ask(series[1])
            packs = [hit for hit in found if pack_of(hit.title, parse_release_name(hit.title))]
            budget.remember_packs(series[1], packs)
        await _store(session, wish, packs, existing, replace(target, any_quality=False), cipher)

    wish.last_searched_at = now or utcnow()
    await session.flush()
    return sorted(existing.values(), key=release_order)


@dataclass(frozen=True)
class UpgradeProbe:
    """What a look at the indexers found for a book in the library, without a wish."""

    hits: int
    """Releases that are certainly the book, better or not."""
    better: int
    """Of them: accepted by the profile and better than what is there."""


async def probe_upgrade(
    session: AsyncSession,
    book: Book,
    item: LibraryItem,
    indexer: Indexer,
    *,
    profile: QualityProfile | None,
    settings: SearchSettings,
    budget: SearchBudget,
    edition: Edition | None = None,
    usenet: bool = False,
    free_only: bool = False,
) -> UpgradeProbe:
    """Ask the indexers whether a better release of ``item`` exists. Stores nothing.

    The automatic upgrades (``jobs/upgrades.py``) look before they wish: only a book with a
    better release gets an upgrade wish, so the wishes are not filled with books nothing
    better exists for. Judged exactly like the search of the upgrade wish would
    (``search_wish``): ``edition`` is the one the wish would be pinned to, ``free_only`` is
    ``upgrades.only_free``. ``book`` from ``load_book``, ``item`` with its edition loaded.
    Counts against the search limit like every automatic search.
    """
    wanted = wanted_of(book, edition)
    rules = scoring_rules(profile, settings, usenet=usenet)
    if free_only:
        rules = replace(rules, freeleech_only=True)
    target = _Target(
        book,
        wanted,
        rules,
        replaced=item_quality(item, item.edition),
        tried=frozenset(await downloaded_before(session, book.id)),
    )
    ask = _asker(indexer, settings, budget, {}, interactive=False)
    candidates: list[ReleaseCandidate] = []
    for text in search_queries(wanted):
        candidates = await ask(text)
        if candidates:
            break
    blocked = await blocked_keys(
        session,
        [(candidate.indexer_id, candidate.guid) for candidate in candidates],
        [candidate.attributes.get("info_hash") for candidate in candidates],
    )
    hits = better = 0
    for candidate in candidates:
        is_hit_blocked = is_blocked(
            candidate.indexer_id, candidate.guid, candidate.attributes.get("info_hash"), blocked
        )
        result = _score(candidate, target, blocked=is_hit_blocked).result
        if result.confidence >= SURE_MATCH:
            hits += 1
            better += result.accepted
    return UpgradeProbe(hits=hits, better=better)


async def search_fallback(
    session: AsyncSession,
    wish: Wish,
    book: Book,
    indexer: Indexer,
    *,
    cipher: SecretCipher,
    settings: SearchSettings,
    budget: SearchBudget,
    interactive: bool = False,
    usenet: bool = False,
    asked: Asked | None = None,
) -> list[Release]:
    """Search the same work in the fallback language for a wish whose own book found no
    release (``core/language_fallback.py``). Flushes, does not commit.

    ``book`` from ``load_book``. Its hits are stored with the wish and carry ``FALLBACK_KEY``;
    single volumes only, no pack search. Returns all releases of the wish, best first.
    """
    # The version holds in every language, the narrator belongs to the wished edition.
    wanted = wanted_of(book, version=wish.wanted_version)
    rules = scoring_rules(await profile_for(session, wish), settings, usenet=usenet)
    ask = _asker(indexer, settings, budget, {} if asked is None else asked, interactive=interactive)
    candidates: list[ReleaseCandidate] = []
    for text in search_queries(wanted):
        candidates = await ask(text)
        if candidates:
            break
    existing = await _stored(session, wish)
    await _store(session, wish, candidates, existing, _Target(book, wanted, rules), cipher)
    await session.flush()
    return sorted(existing.values(), key=release_order)


@dataclass(frozen=True)
class _Target:
    """The book one search of a wish is for, and how its hits are judged."""

    book: Book
    wanted: WantedBook
    rules: ScoringRules
    replaced: Quality | None = None
    """An upgrade wish: the quality of the library item to replace."""
    series: tuple[int, str] | None = None
    """The book is a volume of this series: a pack of it is scored as a pack."""
    any_quality: bool = False
    """The item is replaced after a problem report, it need not be bettered."""
    tried: frozenset[tuple[str, str]] = frozenset()
    """An upgrade wish: releases downloaded for the book before, as ``(indexer id, guid)``."""
    if_abridged: WantedBook | None = None
    """The book as wanted with "gekürzt ist auch okay": a hit turned away that this would take
    is marked (``ABRIDGED_KEY``). ``None``: an abridged version is allowed already, or the
    wish is an upgrade."""


@dataclass(frozen=True)
class _Scored:
    parsed: ParsedRelease
    pack: Pack | None
    result: ReleaseScore
    abridged_would_do: bool = False


async def _store(
    session: AsyncSession,
    wish: Wish,
    candidates: list[ReleaseCandidate],
    existing: dict[tuple[str, str], Release],
    target: _Target,
    cipher: SecretCipher,
) -> None:
    blocked = await blocked_keys(
        session,
        [(candidate.indexer_id, candidate.guid) for candidate in candidates],
        [candidate.attributes.get("info_hash") for candidate in candidates],
    )
    for candidate in candidates:
        is_hit_blocked = is_blocked(
            candidate.indexer_id, candidate.guid, candidate.attributes.get("info_hash"), blocked
        )
        scored = _score(candidate, target, blocked=is_hit_blocked)
        release = existing.get((candidate.indexer_id, candidate.guid))
        if release is None:
            release = Release(wish_id=wish.id, indexer_id=candidate.indexer_id, guid=candidate.guid)
            session.add(release)
            existing[(candidate.indexer_id, candidate.guid)] = release
        elif release_book_id(release, wish) != target.book.id and not (
            scored.result.accepted and scored.result.language is target.wanted.language
        ):
            # Known as a hit for the wish's other book (wished and fallback often share a
            # search text): it stays that, unless it is this book in this language.
            continue
        _fill(release, candidate, scored, target, cipher, wish, blocked=is_hit_blocked)


def _score(candidate: ReleaseCandidate, target: _Target, *, blocked: bool) -> _Scored:
    parsed = parse_release_name(candidate.title)
    pack = pack_of(candidate.title, parsed) if target.series is not None else None
    if pack is not None:
        result = score_pack(candidate, parsed, target.wanted, target.rules, pack.positions)
        if target.replaced is not None:
            result.reject("Sammel-Release: Upgrades nur mit einzelnen Bänden")
    else:
        result = score_release(candidate, parsed, target.wanted, target.rules)
    if blocked:
        result.reject(BLOCKED_TEXT)
    if target.replaced is not None and not target.any_quality:
        # A name rarely gives the bitrate: the size over the runtime of the edition does.
        bitrate = result.bitrate_kbps or estimated_bitrate(
            candidate.size_bytes, target.wanted.runtime_minutes
        )
        found = Quality(result.audio_format, result.abridged, bitrate)
        if not is_better(found, target.replaced, target.rules):
            result.reject(not_better_text(target.replaced))
        if (candidate.indexer_id, candidate.guid) in target.tried:
            result.reject(DOWNLOADED_BEFORE_TEXT)
    abridged_would_do = (
        target.if_abridged is not None
        and pack is None
        and not blocked
        and result.abridged is True
        and not result.accepted
        and score_release(candidate, parsed, target.if_abridged, target.rules).sure
    )
    return _Scored(parsed, pack, result, abridged_would_do)


def _fill(
    release: Release,
    candidate: ReleaseCandidate,
    scored: _Scored,
    target: _Target,
    cipher: SecretCipher,
    wish: Wish,
    *,
    blocked: bool,
) -> None:
    parsed, pack, result = scored.parsed, scored.pack, scored.result
    book = target.book
    series_id = target.series[0] if target.series else None
    # Not the book the wish asked for first: the same work in the fallback language.
    fallback = book.id != preferred_book_id(wish)

    release.indexer_name = candidate.indexer_name
    release.title = candidate.title
    release.size_bytes = candidate.size_bytes
    if candidate.download_url:
        release.download_url_encrypted = cipher.encrypt(candidate.download_url)
    release.info_url = candidate.info_url
    release.published_at = candidate.published_at
    release.seeders = candidate.seeders
    release.leechers = candidate.leechers
    release.grabs = candidate.grabs
    release.freeleech = candidate.freeleech
    release.language = result.language
    release.abridged = result.abridged
    release.kind = result.kind
    release.audio_format = result.audio_format
    release.bitrate_kbps = result.bitrate_kbps
    release.score = result.score
    release.rejections = list(result.rejections)
    release.book_id = book.id if result.sure and pack is None else None
    release.attributes = {
        **candidate.attributes,
        "protocol": candidate.protocol.value,
        "confidence": result.confidence,
        "score_parts": [{"points": p.points, "reason": p.reason} for p in result.parts],
        "parsed": parsed.model_dump(mode="json", exclude={"raw"}),
        "blocked": blocked,
        **(
            {PACK_KEY: pack_attribute(series_id, pack.positions)}
            if pack is not None and series_id is not None
            else {}
        ),
        **(
            {FALLBACK_KEY: {"book_id": book.id, "language": book.language.value}}
            if fallback
            else {}
        ),
        **({ABRIDGED_KEY: True} if scored.abridged_would_do else {}),
    }
