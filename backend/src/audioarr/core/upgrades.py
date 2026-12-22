"""Upgrades (AP-068): replace a book in the library with a better release.

A book in the library gets no ordinary wish (``AlreadyOwnedError``). An *upgrade wish* is a
wish for an owned book with ``replaces_item_id`` set: it looks for a release that is better
than the library item by the rules of its quality profile, and the import puts the new
release in place of the old one (the old folder goes to the recycle folder, see
``core/importer/executor.py``).

Better means, in this order:

1. Unabridged before abridged, if the profile prefers unabridged.
2. The format, by its place in the profile's list (first is best). A format the profile does
   not list counts as worst.
3. Not below the bitrate limit.

**Cutoff.** The profile says from where on a book is good enough: ``upgrade_until_format``
(this format or one further up in the list, without it only the first one) and
``upgrade_until_bitrate_kbps`` (without it ``min_bitrate_kbps``). Formats at or above the
cutoff count the same. An item *meets the profile* when it is not abridged, at or above the
cutoff format and not below the bitrate limit: nothing is searched for it any more.

A release must be strictly better to replace an item, and never worse in one point: a release
below the bitrate limit does not replace a book that is not. Where only the bitrate is to
gain, the release must be known to reach the limit; its bitrate comes from its name or is
estimated from its size and the runtime of the edition (``estimated_bitrate``). A release
that was downloaded for the book before is not taken again (``downloaded_before``), so no
upgrade repeats itself.

Who asks for an upgrade:

- A person, for any book in the library ("Besseres Release suchen"). The profile is the one
  the book was imported with, else the default profile, unless the person picks one.
- AudioARR, after an import that does not meet its profile, if the profile allows upgrades
  (``allow_upgrades``). Only for books AudioARR imported itself.
- AudioARR, for the whole library, if ``upgrades.automatic`` is on (job ``upgrades.scan``,
  ``jobs/upgrades.py``): a few folders a day are looked up at the indexers, and only a folder
  with a better release gets an upgrade wish. ``below_cutoff`` lists the folders,
  ``UpgradeCheck`` remembers what was looked at. The automatic leaves alone what it cannot
  judge: a format the profile does not list, and an abridged book the catalog knows no
  unabridged edition of the same kind for.

An abridged item is replaced by the unabridged edition of the same kind: the wish is pinned
to it, so the import links the new folder to that edition and the book counts as unabridged.

Upgrade wishes are searched at most once a week (``UPGRADE_SEARCH_INTERVAL``), so that books
that only exist as MP3 do not use up the searches at the tracker. Upgrades AudioARR asks for
on its own only download what costs no ratio while ``upgrades.only_free`` is on (freeleech
or Usenet).

After a problem report (AP-174, ``core/reports.py``) an admin can *search again*: that is an
upgrade wish too, only that any good release replaces the item, also one that is not better.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.catalog import rank_editions
from audioarr.core.history import record
from audioarr.core.releases.scoring import ScoringRules
from audioarr.core.types import EditionKind
from audioarr.core.wishes import (
    OPEN_STATUSES,
    AlreadyWishedError,
    WishError,
    open_wish_for_book,
    owned_item,
    resolve_profile,
)
from audioarr.db.models import (
    AudioFormat,
    Book,
    Download,
    Edition,
    ImportJob,
    LibraryItem,
    ProblemReport,
    QualityProfile,
    Release,
    UpgradeCheck,
    Wish,
)

UPGRADE_SEARCH_INTERVAL = timedelta(days=7)
"""Upgrade wishes are searched again after this long, not after ``search.interval_hours``."""


class NotOwnedError(WishError):
    """An upgrade needs a book in the library."""


class UpgradeNotNeededError(WishError):
    """The library item already meets the profile."""

    def __init__(self, message: str, library_item_id: int) -> None:
        super().__init__(message)
        self.library_item_id = library_item_id


class Reason(StrEnum):
    """Why a library item is below the cutoff of its profile."""

    ABRIDGED = "abridged"
    FORMAT = "format"
    BITRATE = "bitrate"


class Obstacle(StrEnum):
    """Why the automatic upgrades leave a folder below the cutoff alone."""

    FORMAT_UNKNOWN = "format_unknown"
    """The format is unknown or not in the profile's list: a person decides."""
    NO_UNABRIDGED = "no_unabridged"
    """Only abridged, and the catalog knows no unabridged edition of the same kind."""


class CheckOutcome(StrEnum):
    """What the last look of the automatic upgrades at a folder found."""

    WISHED = "wished"
    NOTHING = "nothing"


@dataclass(frozen=True)
class Quality:
    """What is known about the quality of a library item or a release."""

    audio_format: AudioFormat | None
    abridged: bool | None = None
    bitrate_kbps: int | None = None

    def describe(self) -> str:
        parts = [self.audio_format.value.upper() if self.audio_format else "Format unbekannt"]
        if self.bitrate_kbps:
            parts.append(f"{self.bitrate_kbps} kbit/s")
        if self.abridged:
            parts.append("gekürzt")
        return ", ".join(parts)


def upgrade_rules(profile: QualityProfile | None) -> ScoringRules:
    """The parts of a profile that say what is better. ``None``: the built-in defaults."""
    if profile is None:
        return ScoringRules()
    return ScoringRules(
        formats=tuple(AudioFormat(value) for value in profile.formats),
        prefer_unabridged=profile.prefer_unabridged,
        allow_abridged=profile.allow_abridged,
        min_bitrate_kbps=profile.min_bitrate_kbps,
        upgrade_until_format=profile.upgrade_until_format,
        upgrade_until_bitrate_kbps=profile.upgrade_until_bitrate_kbps,
    )


def item_quality(item: LibraryItem, edition: Edition | None = None) -> Quality:
    """Quality of a library item. ``edition``: the edition it is, if known (abridged)."""
    return _quality(
        item.audio_format,
        item.size_bytes,
        item.duration_seconds,
        edition.abridged if edition is not None else None,
    )


def _quality(
    audio_format: AudioFormat | None,
    size_bytes: int | None,
    duration_seconds: float | None,
    abridged: bool | None,
) -> Quality:
    bitrate = None
    if size_bytes and duration_seconds and duration_seconds > 0:
        bitrate = round(size_bytes * 8 / duration_seconds / 1000)
    return Quality(audio_format=audio_format, abridged=abridged, bitrate_kbps=bitrate)


def estimated_bitrate(size_bytes: int | None, runtime_minutes: int | None) -> int | None:
    """Bitrate of a release that does not name one: its size over the runtime of the edition.
    Covers and text files are too small to matter."""
    if not size_bytes or not runtime_minutes or runtime_minutes <= 0:
        return None
    return round(size_bytes * 8 / (runtime_minutes * 60) / 1000)


def bitrate_limit(rules: ScoringRules) -> int | None:
    """Below this bitrate a book is replaced: the cutoff, else the profile's minimum."""
    return rules.upgrade_until_bitrate_kbps or rules.min_bitrate_kbps


def cutoff_format(rules: ScoringRules) -> AudioFormat | None:
    """The format from which on a book is good enough. A cutoff that is no longer in the
    list does not count: the first format is it then."""
    formats = list(rules.formats)
    if rules.upgrade_until_format in formats:
        return rules.upgrade_until_format
    return formats[0] if formats else None


def _key(quality: Quality, rules: ScoringRules) -> tuple[int, int, int]:
    """Lower is better. ``(0, 0, 0)`` is the cutoff: nothing needs to be better."""
    abridged = 1 if rules.prefer_unabridged and quality.abridged is True else 0
    formats = list(rules.formats)
    fmt = quality.audio_format
    rank = formats.index(fmt) if fmt is not None and fmt in formats else len(formats)
    cutoff = cutoff_format(rules)
    good_enough = formats.index(cutoff) if cutoff is not None else 0
    limit, bitrate = bitrate_limit(rules), quality.bitrate_kbps
    low = 1 if limit and bitrate is not None and bitrate < limit else 0
    return abridged, max(rank - good_enough, 0), low


def meets_profile(quality: Quality, rules: ScoringRules) -> bool:
    """At the cutoff: nothing needs to be better than this."""
    return quality.audio_format is not None and _key(quality, rules) == (0, 0, 0)


def reasons_below(quality: Quality, rules: ScoringRules) -> tuple[Reason, ...]:
    """Why ``quality`` is below the cutoff, most important first. Empty: it meets it."""
    abridged, rank, low = _key(quality, rules)
    found = []
    if abridged:
        found.append(Reason.ABRIDGED)
    if rank or quality.audio_format is None:
        found.append(Reason.FORMAT)
    if low:
        found.append(Reason.BITRATE)
    return tuple(found)


def is_better(new: Quality, old: Quality, rules: ScoringRules) -> bool:
    """Whether ``new`` is strictly better than ``old``.

    A release of unknown format never is. One below the bitrate limit never replaces a book
    that is not. Where abridged and format are the same, the bitrate decides, and then the
    release must be known to reach the limit: an unknown bitrate is no gain.
    """
    if new.audio_format is None:
        return False
    new_key, old_key = _key(new, rules), _key(old, rules)
    if new_key[2] > old_key[2]:
        return False
    if new_key[:2] == old_key[:2]:
        return old_key[2] == 1 and new_key[2] == 0 and new.bitrate_kbps is not None
    return new_key < old_key


def not_better_text(old: Quality) -> str:
    return f"Nicht besser als das Vorhandene ({old.describe()})"


DOWNLOADED_BEFORE_TEXT = "Für dieses Buch schon einmal geladen"


async def downloaded_before(session: AsyncSession, book_id: int) -> set[tuple[str, str]]:
    """Releases AudioARR downloaded for a wish of this book, as ``(indexer id, guid)``. An
    upgrade never takes one of them again: it is what is there, or what did not work."""
    rows = await session.execute(
        select(Release.indexer_id, Release.guid)
        .join(Download, Download.release_id == Release.id)
        .join(Wish, Wish.id == Release.wish_id)
        .where((Wish.book_id == book_id) | (Wish.preferred_book_id == book_id))
    )
    return {(indexer_id, guid) for indexer_id, guid in rows}


def unabridged_edition(
    editions: Iterable[Edition], current: Edition | None, profile: QualityProfile | None
) -> Edition | None:
    """The edition that replaces an abridged ``current`` one: unabridged and of the same
    kind (a reading never replaces an audio drama), the best one for the profile."""
    if current is None or current.abridged is not True:
        return None
    fitting = [
        edition
        for edition in editions
        if edition.abridged is False and edition.kind is current.kind and edition.id != current.id
    ]
    return rank_editions(fitting, profile)[0] if fitting else None


async def item_profile(session: AsyncSession, item: LibraryItem) -> QualityProfile | None:
    """The profile the item was imported with, else the default profile."""
    if item.import_job_id is not None:
        profile_id = await session.scalar(
            select(Wish.quality_profile_id)
            .join(ImportJob, ImportJob.wish_id == Wish.id)
            .where(ImportJob.id == item.import_job_id)
        )
        if profile_id is not None:
            profile = await session.get(QualityProfile, profile_id)
            if profile is not None:
                return profile
    return await resolve_profile(session, None)


async def upgradable_books(
    session: AsyncSession, book_ids: Iterable[int] | None = None
) -> set[int]:
    """Books in the library that do not meet their profile (the one they were imported with,
    else the default profile): a better release could replace them. All books for ``None``."""
    query = (
        select(
            LibraryItem.book_id,
            LibraryItem.audio_format,
            LibraryItem.size_bytes,
            LibraryItem.duration_seconds,
            Edition.abridged,
            Wish.quality_profile_id,
        )
        .outerjoin(Edition, Edition.id == LibraryItem.edition_id)
        .outerjoin(ImportJob, ImportJob.id == LibraryItem.import_job_id)
        .outerjoin(Wish, Wish.id == ImportJob.wish_id)
        .where(LibraryItem.book_id.is_not(None), LibraryItem.is_missing.is_(False))
    )
    if book_ids is not None:
        ids = set(book_ids)
        if not ids:
            return set()
        query = query.where(LibraryItem.book_id.in_(ids))
    profiles = {profile.id: profile for profile in await session.scalars(select(QualityProfile))}
    default = min(
        profiles.values(), key=lambda profile: (not profile.is_default, profile.id), default=None
    )
    below: set[int] = set()
    meets: set[int] = set()
    for book_id, fmt, size, duration, abridged, profile_id in await session.execute(query):
        if book_id is None:
            continue
        profile = profiles.get(profile_id, default) if profile_id is not None else default
        quality = _quality(fmt, size, duration, abridged)
        (meets if meets_profile(quality, upgrade_rules(profile)) else below).add(book_id)
    return below - meets


@dataclass(frozen=True, slots=True)
class Cutoff:
    """From where on a book is good enough."""

    audio_format: AudioFormat | None
    """This format or one the profile ranks higher."""
    bitrate_kbps: int | None
    unabridged: bool


def cutoff_of(rules: ScoringRules) -> Cutoff:
    return Cutoff(
        audio_format=cutoff_format(rules),
        bitrate_kbps=bitrate_limit(rules),
        unabridged=rules.prefer_unabridged,
    )


@dataclass(frozen=True)
class BelowCutoff:
    """A book whose folder in the library is below the cutoff of its profile."""

    item: LibraryItem
    book_id: int
    quality: Quality
    reasons: tuple[Reason, ...]
    profile: QualityProfile | None
    obstacle: Obstacle | None
    """Why the automatic upgrades leave it alone. A person can still ask for an upgrade."""
    check: UpgradeCheck | None
    wish: Wish | None
    """The open wish for the book, usually the upgrade wish."""

    @property
    def skipped(self) -> bool:
        return self.check is not None and self.check.skip

    @property
    def target(self) -> Cutoff:
        """What the cutoff of its profile asks for."""
        return cutoff_of(upgrade_rules(self.profile))


async def below_cutoff(
    session: AsyncSession, book_ids: Iterable[int] | None = None
) -> list[BelowCutoff]:
    """Books in the library below the cutoff of their profile (the one they were imported
    with, else the default profile), in the order of their folders.

    A book that lies in the library twice is fine as soon as one folder meets the cutoff.
    Otherwise the folder that makes the book owned stands for it (``owned_item``).
    """
    query = (
        select(LibraryItem, Edition, Wish.quality_profile_id)
        .outerjoin(Edition, Edition.id == LibraryItem.edition_id)
        .outerjoin(ImportJob, ImportJob.id == LibraryItem.import_job_id)
        .outerjoin(Wish, Wish.id == ImportJob.wish_id)
        .where(LibraryItem.book_id.is_not(None), LibraryItem.is_missing.is_(False))
        .order_by(LibraryItem.id)
    )
    if book_ids is not None:
        ids = set(book_ids)
        if not ids:
            return []
        query = query.where(LibraryItem.book_id.in_(ids))
    profiles = {profile.id: profile for profile in await session.scalars(select(QualityProfile))}
    default = min(
        profiles.values(), key=lambda profile: (not profile.is_default, profile.id), default=None
    )
    fine: set[int] = set()
    first: dict[int, tuple[LibraryItem, Edition | None, QualityProfile | None]] = {}
    for item, edition, profile_id in await session.execute(query):
        book_id = item.book_id
        if book_id is None or book_id in fine:
            continue
        profile = profiles.get(profile_id, default) if profile_id is not None else default
        if meets_profile(item_quality(item, edition), upgrade_rules(profile)):
            fine.add(book_id)
            first.pop(book_id, None)
        else:
            first.setdefault(book_id, (item, edition, profile))
    if not first:
        return []

    books = list(first)
    unabridged: set[tuple[int, EditionKind]] = {
        (book_id, kind)
        for book_id, kind in await session.execute(
            select(Edition.book_id, Edition.kind).where(
                Edition.book_id.in_(books), Edition.abridged.is_(False)
            )
        )
    }
    checks = {
        check.library_item_id: check
        for check in await session.scalars(
            select(UpgradeCheck).where(
                UpgradeCheck.library_item_id.in_([item.id for item, _, _ in first.values()])
            )
        )
    }
    wishes: dict[int, Wish] = {}
    for wish in await session.scalars(
        select(Wish)
        .where(Wish.book_id.in_(books), Wish.status.in_(OPEN_STATUSES))
        .order_by(Wish.id.desc())
    ):
        if wish.book_id is not None:
            wishes[wish.book_id] = wish

    found = []
    for book_id, (item, current, profile) in first.items():
        rules = upgrade_rules(profile)
        quality = item_quality(item, current)
        reasons = reasons_below(quality, rules)
        obstacle = None
        if quality.audio_format is None or quality.audio_format not in rules.formats:
            obstacle = Obstacle.FORMAT_UNKNOWN
        elif reasons == (Reason.ABRIDGED,) and (
            current is None or (book_id, current.kind) not in unabridged
        ):
            obstacle = Obstacle.NO_UNABRIDGED
        found.append(
            BelowCutoff(
                item=item,
                book_id=book_id,
                quality=quality,
                reasons=reasons,
                profile=profile,
                obstacle=obstacle,
                check=checks.get(item.id),
                wish=wishes.get(book_id),
            )
        )
    return found


async def upgrade_check(session: AsyncSession, item_id: int) -> UpgradeCheck:
    """The row of the automatic upgrades for a folder, created if it has none."""
    check = await session.get(UpgradeCheck, item_id)
    if check is None:
        check = UpgradeCheck(library_item_id=item_id)
        session.add(check)
        await session.flush()
    return check


def due_for_check(
    found: Sequence[BelowCutoff], *, now: datetime, recheck: timedelta
) -> list[BelowCutoff]:
    """The folders the automatic upgrades look at next: never looked at first, then the
    longest ago. Left out: taken out by a person, with an open wish, with an obstacle, and
    looked at within ``recheck``."""
    due = [
        entry
        for entry in found
        if not entry.skipped
        and entry.wish is None
        and entry.obstacle is None
        and (
            entry.check is None
            or entry.check.checked_at is None
            or entry.check.checked_at <= now - recheck
        )
    ]

    def order(entry: BelowCutoff) -> tuple[bool, datetime, int]:
        checked = entry.check.checked_at if entry.check is not None else None
        return (checked is not None, checked or now, entry.item.id)

    return sorted(due, key=order)


async def quality_of(session: AsyncSession, item: LibraryItem) -> Quality:
    edition = await session.get(Edition, item.edition_id) if item.edition_id else None
    return item_quality(item, edition)


async def wish_upgrade(
    session: AsyncSession,
    book: Book,
    *,
    profile_id: int | None = None,
    requested_by: str | None = None,
    reason: str | None = None,
    searched_at: datetime | None = None,
    item: LibraryItem | None = None,
    check_quality: bool = True,
) -> Wish:
    """Wish a better release of a book in the library. Flushes, does not commit.

    ``profile_id`` ``None``: the profile the book was imported with, else the default one.
    ``searched_at`` sets ``last_searched_at``, so that the regular search waits a week.
    ``item``: the library item to replace, else the one that makes the book owned.
    ``check_quality`` false: replace the item even if it meets the profile (a problem report,
    AP-174). Raises ``NotOwnedError``, ``AlreadyWishedError``, ``UpgradeNotNeededError``.
    """
    if item is None or item.book_id != book.id or item.is_missing:
        item = await owned_item(session, book.id)
    if item is None:
        raise NotOwnedError(f"„{book.title}“ ist nicht in der Bibliothek")
    existing = await open_wish_for_book(session, book.id)
    if existing is not None:
        raise AlreadyWishedError(f"„{book.title}“ ist schon gewünscht", existing.id)
    profile = (
        await resolve_profile(session, profile_id)
        if profile_id is not None
        else await item_profile(session, item)
    )
    current = await session.get(Edition, item.edition_id) if item.edition_id else None
    quality = item_quality(item, current)
    rules = upgrade_rules(profile)
    if check_quality and meets_profile(quality, rules):
        name = f"„{profile.name}“" if profile is not None else "Standard"
        raise UpgradeNotNeededError(
            f"„{book.title}“ erfüllt das Profil {name} schon ({quality.describe()})", item.id
        )
    # An abridged book is replaced by its unabridged edition: pinned, so that the import
    # links the new folder to that edition and the book counts as unabridged afterwards.
    pinned = None
    if check_quality and rules.prefer_unabridged:
        editions = await session.scalars(select(Edition).where(Edition.book_id == book.id))
        pinned = unabridged_edition(editions, current, profile)

    wish = Wish(
        book_id=book.id,
        edition_id=pinned.id if pinned is not None else None,
        language=book.language,
        # Explicit, so that the upgrade keeps the profile even if the default changes.
        quality_profile_id=profile.id if profile is not None else None,
        requested_by=requested_by,
        replaces_item_id=item.id,
        last_searched_at=searched_at,
    )
    session.add(wish)
    await session.flush()
    message = f"Besseres Release gewünscht: {book.title} (vorhanden: {quality.describe()})"
    record(
        session,
        "wish.created",
        message + (f", {reason}" if reason else ""),
        actor=f"user:{requested_by}" if requested_by else "system",
        wish_id=wish.id,
        book_id=book.id,
        data={
            "upgrade_of": item.path,
            "library_item_id": item.id,
            "quality": quality.describe(),
            **({"reason": reason} if reason else {}),
        },
    )
    return wish


async def upgrade_after_import(
    session: AsyncSession, item: LibraryItem, wish: Wish | None, *, now: datetime
) -> Wish | None:
    """After an import: wish a better release if the profile allows upgrades and the item does
    not meet it. Only for items AudioARR imported. Flushes, does not commit."""
    if wish is None or wish.book_id is None or not item.managed:
        return None
    profile = await resolve_profile(session, wish.quality_profile_id)
    if profile is None or not profile.allow_upgrades:
        return None
    if meets_profile(await quality_of(session, item), upgrade_rules(profile)):
        return None
    book = await session.get(Book, wish.book_id)
    if book is None:
        return None
    try:
        return await wish_upgrade(
            session,
            book,
            profile_id=profile.id,
            reason="das Profil erlaubt Upgrades",
            searched_at=now,
            item=item,
        )
    except WishError:
        return None


async def report_of_replacement(session: AsyncSession, wish_id: int) -> int | None:
    """The problem report (AP-174) the wish replaces a folder for, or ``None``."""
    return await session.scalar(
        select(ProblemReport.id)
        .where(ProblemReport.replacement_wish_id == wish_id)
        .order_by(ProblemReport.id)
        .limit(1)
    )


async def is_report_replacement(session: AsyncSession, wish_id: int) -> bool:
    """Whether the wish replaces a folder after a problem report (AP-174)."""
    return await report_of_replacement(session, wish_id) is not None


async def done_before_search(session: AsyncSession, wish: Wish) -> str | None:
    """Why a book wish needs no search any more, or ``None``.

    An ordinary wish is done when the book is in the library. An upgrade wish is done when its
    library item meets the profile now. An upgrade wish whose item is gone becomes an ordinary
    wish.
    """
    if wish.book_id is None:
        return None
    if wish.replaces_item_id is not None:
        item = await session.get(LibraryItem, wish.replaces_item_id)
        if item is not None and not item.is_missing and item.book_id == wish.book_id:
            if await is_report_replacement(session, wish.id):
                return None  # the item has a problem, meeting the profile does not help
            profile = await resolve_profile(session, wish.quality_profile_id)
            quality = await quality_of(session, item)
            if meets_profile(quality, upgrade_rules(profile)):
                return f"Das Vorhandene erfüllt das Profil jetzt ({quality.describe()})"
            return None
        wish.replaces_item_id = None
    owned = await owned_item(session, wish.book_id)
    if owned is not None:
        return f"Schon in der Bibliothek: {owned.path}"
    return None
