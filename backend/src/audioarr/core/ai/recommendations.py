"""Suggestions of the language model for someone's taste (UP-27, ``docs/entdecken.md``).

The row "Für dich von der KI" on the discover page. The material is the person's taste as the
other rows of the taste see it (``core/discover/taste.py``): books they heard in Audiobookshelf,
with how far they got, and books they requested, the newest first. Narrators they follow and
suggestions they turned down go with it, and optionally web search results.

The model answers with titles, authors and a reason. AudioARR looks every title up at Audible in
the person's language and keeps only hits whose title and author fit, so each suggestion is a
real catalog entry with an ASIN. For a series the person has not started, the first volume
stands in; books they know and further volumes of series they are in are left out (the row
"Weiter in der Serie" has those). The result is stored per person and language
(``ai_recommendations``) and shown until it is renewed.

With the switch ``filmarr`` → ``films_in_suggestions`` on, the films and series the person
watched in Filmarr go to the model as well, as a hint for their taste in stories and mood
(``docs/vorschlaege-gemeinsam.md``).

Runs happen in the background: every hour ``background_runs`` picks the people whose
suggestions are missing or older than ``ai_refresh_days`` (``jobs/ai.py``), so the row has
them ready when the person comes. Opening the row starts a run too when one is due, for
everything the background left out.
"""

import logging
import re
from collections import Counter
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.ai.guard import Data
from audioarr.core.ai.research import WebResearch
from audioarr.core.ai.service import AiAnswer, AiError, AiRequest, AiService
from audioarr.core.catalog import is_omnibus_position
from audioarr.core.companion.taste import Entry, Films, lines
from audioarr.core.discover.books import normalized, position_key, same_work
from audioarr.core.discover.rows import favorite_narrators
from audioarr.core.discover.taste import Liked, Taste, taste_of
from audioarr.core.settings import DiscoverSettings
from audioarr.core.types import EditionKind, Language
from audioarr.db.base import utcnow
from audioarr.db.models import AiCall, AiRecommendation, DismissedRecommendation, User
from audioarr.integrations.base import IntegrationError
from audioarr.integrations.library.base import ListeningProgress
from audioarr.integrations.metadata.base import EditionMetadata, MetadataProvider

logger = logging.getLogger(__name__)

FEATURE = "recommendations"
MATERIAL_BOOKS = 40
"""Books of the taste the model sees, the newest first."""
MATERIAL_FILMS = 40
"""Films and series of Filmarr the model sees, the newest first."""
MATERIAL_DISMISSED = 50
MAX_DISMISSED = 200
"""Suggestions turned down that are kept per person; the oldest go first."""
MAX_IDEAS = 40
PER_AUTHOR = 2
"""Suggestions by the same author at most."""
FAILED_RETRY = timedelta(hours=1)
"""A run that failed is tried again after this long."""
ACTIVE_FOR = timedelta(days=30)
"""Suggestions are made in the background for someone who logged in or opened the row in
this time. The others get new ones when they come back."""
SCHEDULE_SLACK = timedelta(hours=1)
"""A run in the background may start this much early. The check runs every hour, so the
suggestions keep their hour of the day instead of moving on by up to an hour each time."""
SEEN_EVERY = timedelta(hours=1)
"""``seen_at`` is written at most this often."""
MAX_REASON = 300
WEB_SEARCHES = 2
LEFT_EARLY = 0.3
"""Started but stopped before 30 %: may not have pleased them. Said so in the material."""

LANGUAGE_NAMES = {Language.DE: "German", Language.EN: "English"}
_SUBTITLE = re.compile(":| [-\u2013] ")
"""Where a subtitle starts in a title: a colon, or a dash between spaces."""

TASK = """\
Suggest audiobooks for one person.

- <data kind="listening_history"> lists books they listened to in their audiobook app or \
asked for, the newest first: "finished", "heard N %" or "requested". Finished books and books \
heard far say most about their taste. A book they stopped early may not have pleased them.
- <data kind="films_watched">, if present, lists films and series they watched, the newest \
first. They are no audiobooks and no request: use them as a hint for the stories, genres, \
settings and mood they like, and suggest books that follow from it (the novel behind a film, \
the same world, the same mood). A book is never suggested because a film has the same title.
- <data kind="favorite_narrators"> lists narrators they follow.
- <data kind="not_interested"> lists suggestions they turned down. Never suggest those again \
and take them as a hint what they do not like.
- <data kind="web_search">, if present, holds web search results about books similar to \
theirs. Use them only as hints.

Suggest {count} audiobooks that they do not know yet and that fit their taste: similar \
authors, genres, settings and tone, and series like the ones they love. Mix well-known and \
lesser-known titles, at most two by the same author. Best fit first.

Rules:
- Only books that exist as audiobooks in {language}. Give title and author as the {language} \
audiobook names them; for a translation also original_title.
- Never a book of the history, another edition of one, or a further volume of a series in \
the history. For a series that is new to them, suggest its first volume and name the series \
in series.
- reason: one sentence in German, at most 200 characters, why it fits. Name the book or \
author of the history it follows from, e.g. "Weil dir „Der Name des Windes“ gefallen hat: …"."""


class Idea(AiAnswer):
    """One suggestion as the model gives it."""

    title: str
    author: str
    series: str | None = None
    original_title: str | None = None
    reason: str


class IdeasAnswer(AiAnswer):
    """What the model has to answer."""

    ideas: list[Idea] = Field(default_factory=list)


class Recommended(BaseModel):
    """One suggestion that Audible knows, as stored and shown."""

    edition: EditionMetadata
    reason: str


class RecommendationRun(BaseModel):
    """The result of one run, as the job returns it."""

    language: Language
    suggestions: int
    ideas: int
    """What the model suggested, before the check against Audible."""
    unresolved: list[str]
    """Titles Audible did not know in the language, or left out (known, in a series the
    person is in, turned down)."""
    web_search: bool
    films: int = 0
    """How many films and series of Filmarr the model saw as well (0 while that is off)."""
    model: str
    call_id: int


class RecommendationsError(Exception):
    """Nothing to suggest from, or Audible unreachable. The message is shown in the UI."""


type Listening = Callable[[str], Awaitable[Sequence[ListeningProgress]]]
"""Listening progress of an Audiobookshelf account (``ListeningHistory.of``)."""


def dedupe_subject(user_id: int, language: Language) -> str:
    return f"{user_id}:{language.value}"


# --- state --------------------------------------------------------------------------------


async def stored_recommendations(
    session: AsyncSession, user_id: int, language: Language
) -> AiRecommendation | None:
    return await session.scalar(
        select(AiRecommendation).where(
            AiRecommendation.user_id == user_id, AiRecommendation.language == language
        )
    )


def is_due(
    stored: AiRecommendation | None,
    now: datetime,
    settings: DiscoverSettings,
    *,
    slack: timedelta = timedelta(0),
) -> bool:
    """A run is due: none yet, the last one failed an hour ago, or it is old (``slack``
    earlier)."""
    if stored is None:
        return True
    if stored.status != "ok":
        return now - stored.updated_at >= FAILED_RETRY
    return now - stored.made_at >= timedelta(days=settings.ai_refresh_days) - slack


async def mark_seen(session: AsyncSession, user_id: int, language: Language, now: datetime) -> bool:
    """Note that the person opened the row (at most every ``SEEN_EVERY``). Does not commit;
    ``True`` if something was written."""
    result = await session.execute(
        update(AiRecommendation)
        .where(
            AiRecommendation.user_id == user_id,
            AiRecommendation.language == language,
            or_(AiRecommendation.seen_at.is_(None), AiRecommendation.seen_at <= now - SEEN_EVERY),
        )
        # ``updated_at`` stays: it tells when a failed run may be tried again.
        .values(seen_at=now, updated_at=AiRecommendation.updated_at)
        .execution_options(synchronize_session=False)
    )
    return bool(getattr(result, "rowcount", 0))


async def runs_today(session: AsyncSession, login: str, now: datetime) -> int:
    """Calls for ``login``'s suggestions in the last 24 hours that reached the model."""
    count = await session.scalar(
        select(func.count(AiCall.id)).where(
            AiCall.feature == FEATURE,
            AiCall.actor == login,
            AiCall.created_at >= now - timedelta(hours=24),
            AiCall.status != "limit",
        )
    )
    return int(count or 0)


def recommended(stored: AiRecommendation | None) -> list[Recommended]:
    """The stored suggestions; entries that no longer parse are skipped."""
    if stored is None:
        return []
    found = []
    for item in stored.items or []:
        try:
            found.append(Recommended.model_validate(item))
        except ValueError:
            continue
    return found


async def dismissed(session: AsyncSession, user_id: int) -> list[DismissedRecommendation]:
    """Suggestions the person turned down, the newest first."""
    rows = await session.scalars(
        select(DismissedRecommendation)
        .where(DismissedRecommendation.user_id == user_id)
        .order_by(DismissedRecommendation.created_at.desc(), DismissedRecommendation.id.desc())
    )
    return list(rows)


async def dismiss(session: AsyncSession, user_id: int, edition: EditionMetadata) -> None:
    """Turn a suggestion down. Flushes, does not commit."""
    await dismiss_book(
        session,
        user_id,
        asin=edition.asin or edition.provider_id,
        title=edition.title,
        authors=edition.authors,
    )


async def dismiss_book(
    session: AsyncSession, user_id: int, *, asin: str, title: str, authors: Sequence[str]
) -> None:
    """Turn a book down by the ASIN of its page, also from the recap of the request app
    ("Nein, danke", ``core/recap.py``). Flushes, does not commit."""
    found = await session.scalar(
        select(DismissedRecommendation).where(
            DismissedRecommendation.user_id == user_id, DismissedRecommendation.asin == asin
        )
    )
    if found is None:
        session.add(
            DismissedRecommendation(
                user_id=user_id, asin=asin, title=title[:500], authors=list(authors[:5])
            )
        )
    await session.flush()
    kept = await dismissed(session, user_id)
    for old in kept[MAX_DISMISSED:]:
        await session.delete(old)
    await session.flush()


async def undo_dismiss(session: AsyncSession, user_id: int, asin: str) -> None:
    """Show a suggestion again. Not having turned it down is no error. Flushes."""
    found = await session.scalar(
        select(DismissedRecommendation).where(
            DismissedRecommendation.user_id == user_id, DismissedRecommendation.asin == asin
        )
    )
    if found is not None:
        await session.delete(found)
        await session.flush()


# --- in the background ----------------------------------------------------------------------


@dataclass(frozen=True)
class BackgroundRun:
    """A run ``background_runs`` found due."""

    user_id: int
    login: str
    language: Language


def _lately(when: datetime | None, now: datetime) -> bool:
    return when is not None and now - when <= ACTIVE_FOR


async def background_runs(
    session: AsyncSession,
    settings: DiscoverSettings,
    *,
    now: datetime,
    default_language: Language,
    listening: Listening | None = None,
) -> list[BackgroundRun]:
    """The runs to start in the background now, the people in the order they came.

    For everyone who logged in or opened the row in the last ``ACTIVE_FOR``: their own
    language (the general one if they set none), and any other one whose row they opened in
    that time. Due as for ``is_due``, up to ``SCHEDULE_SLACK`` early; only with runs left
    today and something heard or requested in the language.
    """
    stored: dict[int, dict[Language, AiRecommendation]] = {}
    for row in list(await session.scalars(select(AiRecommendation))):
        stored.setdefault(row.user_id, {})[row.language] = row
    runs: list[BackgroundRun] = []
    for user in list(await session.scalars(select(User).order_by(User.id))):
        own = stored.get(user.id, {})
        if not (
            _lately(user.last_login_at, now) or any(_lately(r.seen_at, now) for r in own.values())
        ):
            continue
        first = user.default_language or default_language
        languages = [first] + [
            language
            for language, row in own.items()
            if language is not first and _lately(row.seen_at, now)
        ]
        due = [
            language
            for language in languages
            if is_due(own.get(language), now, settings, slack=SCHEDULE_SLACK)
        ]
        if not due:
            continue
        left = settings.ai_runs_per_day - await runs_today(session, user.login, now)
        if left <= 0:
            continue
        heard: Sequence[ListeningProgress] = []
        if user.abs_user_id and listening is not None:
            heard = await listening(user.abs_user_id)
        for language in due:
            if left <= 0:
                break
            if await taste_of(session, user.login, language, heard):
                runs.append(BackgroundRun(user_id=user.id, login=user.login, language=language))
                left -= 1
    return runs


# --- one run ------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Profile:
    taste: Taste
    narrators: list[str]
    turned_down: list[DismissedRecommendation]


async def recommend(
    session: AsyncSession,
    ai: AiService,
    metadata: MetadataProvider,
    research: WebResearch | None,
    settings: DiscoverSettings,
    *,
    user_id: int,
    language: Language,
    listening: Listening | None = None,
    films: Films | None = None,
    clock: Callable[[], datetime] = utcnow,
) -> RecommendationRun:
    """Ask the model for suggestions for one person and store them.

    A failure (no taste, a limit, the provider, Audible) is stored with the old suggestions
    kept, and raised again for the job result.
    """
    user = await session.get(User, user_id)
    if user is None:
        raise RecommendationsError(f"Nutzer {user_id} gibt es nicht")
    try:
        run = await _run(
            session,
            ai,
            metadata,
            research,
            settings,
            user=user,
            language=language,
            listening=listening,
            films=films,
            clock=clock,
        )
    except (AiError, RecommendationsError) as exc:
        await _store_failure(session, user_id, language, str(exc), clock())
        raise
    return run


async def _run(
    session: AsyncSession,
    ai: AiService,
    metadata: MetadataProvider,
    research: WebResearch | None,
    settings: DiscoverSettings,
    *,
    user: User,
    language: Language,
    listening: Listening | None,
    films: Films | None,
    clock: Callable[[], datetime],
) -> RecommendationRun:
    heard: Sequence[ListeningProgress] = []
    if user.abs_user_id and listening is not None:
        heard = await listening(user.abs_user_id)
    taste = await taste_of(session, user.login, language, heard)
    if not taste:
        raise RecommendationsError(
            "Für Vorschläge braucht die KI etwas, das du gehört oder angefragt hast"
            f" ({_language_label(language)})"
        )
    profile = _Profile(
        taste=taste,
        narrators=await favorite_narrators(session, user.id),
        turned_down=await dismissed(session, user.id),
    )
    count = settings.ai_count
    wanted = min(MAX_IDEAS, count + max(6, count // 2))
    watched: list[Entry] = []
    if films is not None:
        watched = list(await films(user.login))[:MATERIAL_FILMS]
    data = _material(profile)
    if watched:
        data.insert(1, Data("films_watched", lines(watched)))
    searched = False
    if settings.ai_web_search and research is not None:
        found = await _web_hints(research, taste, language)
        searched = bool(found)
        data.extend(found)
    result = await ai.ask(
        AiRequest(
            feature=FEATURE,
            task=TASK.format(count=wanted, language=LANGUAGE_NAMES[language]),
            data=data,
            output=IdeasAnswer,
            question=f"Which {wanted} audiobooks would this person like next?",
            actor=user.login,
        )
    )
    ideas = result.value.ideas[:MAX_IDEAS]
    picked, unresolved = await _resolve_all(metadata, ideas, profile, language, count)
    await _store(
        session,
        user.id,
        language,
        items=[_item(entry) for entry in picked],
        model=result.model,
        call_id=result.call_id,
        now=clock(),
    )
    return RecommendationRun(
        language=language,
        suggestions=len(picked),
        ideas=len(ideas),
        unresolved=unresolved,
        web_search=searched,
        films=len(watched),
        model=result.model,
        call_id=result.call_id,
    )


def _language_label(language: Language) -> str:
    return "Deutsch" if language is Language.DE else "Englisch"


def _material(profile: _Profile) -> list[Data]:
    lines = [_history_line(entry) for entry in _newest_books(profile.taste)[:MATERIAL_BOOKS]]
    data = [Data("listening_history", "\n".join(f"{n}. {line}" for n, line in enumerate(lines, 1)))]
    if profile.narrators:
        data.append(Data("favorite_narrators", "\n".join(profile.narrators[:20])))
    if profile.turned_down:
        data.append(
            Data(
                "not_interested",
                "\n".join(
                    _title_line(entry.title, entry.authors)
                    for entry in profile.turned_down[:MATERIAL_DISMISSED]
                ),
            )
        )
    return data


def _newest_books(taste: Taste) -> list[Liked]:
    """Each book once, the newest entry first; a heard entry wins over the request."""
    seen: dict[str, Liked] = {}
    for entry in taste.liked:
        key = entry.edition.provider_id
        if key not in seen or (entry.heard and not seen[key].heard):
            seen[key] = entry
    return sorted(seen.values(), key=lambda entry: entry.at, reverse=True)


def _title_line(title: str, authors: Sequence[str]) -> str:
    by = f" by {', '.join(authors[:3])}" if authors else ""
    return f'"{title}"{by}'


def _history_line(entry: Liked) -> str:
    edition = entry.edition
    parts = [_title_line(edition.title, edition.authors)]
    if edition.subtitle:
        parts.append(f"subtitle: {edition.subtitle}")
    for ref in edition.series[:1]:
        position = f", volume {ref.position}" if ref.position else ""
        parts.append(f"series: {ref.name}{position}")
    if edition.narrators:
        parts.append(f"narrated by {', '.join(edition.narrators[:3])}")
    if edition.kind is EditionKind.AUDIO_DRAMA:
        parts.append("audio drama")
    if entry.finished:
        state = "finished"
    elif entry.heard:
        share = round((entry.progress or 0.0) * 100)
        state = f"heard {share} %" + (", stopped early" if share < LEFT_EARLY * 100 else "")
    else:
        state = "requested"
    parts.append(f"{state} ({entry.at.date().isoformat()})")
    return "; ".join(parts)


async def _web_hints(research: WebResearch, taste: Taste, language: Language) -> list[Data]:
    """Search results for books like the two heard (or requested) last. Only titles and
    snippets: no pages are read."""
    started = research.start(language=language.value, max_searches=WEB_SEARCHES)
    if started is None:
        return []
    heard = [entry for entry in _newest_books(taste) if entry.heard] or _newest_books(taste)
    async with started as task:
        for entry in heard[:WEB_SEARCHES]:
            edition = entry.edition
            author = edition.authors[0] if edition.authors else ""
            if language is Language.DE:
                await task.search(f"Hörbücher ähnlich wie {edition.title} {author}")
            else:
                await task.search(f"audiobooks like {edition.title} {author}")
        return task.data()


# --- from ideas to catalog entries --------------------------------------------------------


@dataclass(frozen=True)
class _Pick:
    edition: EditionMetadata
    reason: str


async def _resolve_all(
    metadata: MetadataProvider,
    ideas: Sequence[Idea],
    profile: _Profile,
    language: Language,
    count: int,
) -> tuple[list[_Pick], list[str]]:
    taste = profile.taste
    known_series = {
        ref.provider_id for edition in taste.books for ref in edition.series if ref.provider_id
    }
    turned_down = {entry.asin for entry in profile.turned_down}
    turned_down_works = {
        (normalized(entry.title), normalized(author))
        for entry in profile.turned_down
        for author in entry.authors
    }
    picked: list[_Pick] = []
    unresolved: list[str] = []
    authors: Counter[str] = Counter()
    failures = 0
    for idea in ideas:
        if len(picked) >= count:
            break
        try:
            edition = await _find(metadata, idea, language)
        except IntegrationError as exc:
            logger.info("Suggestion %r not looked up: %s", idea.title, exc)
            failures += 1
            unresolved.append(idea.title)
            continue
        if edition is not None:
            edition = await _series_start(metadata, edition, language, known_series)
        if edition is None or not _new(edition, taste, picked, turned_down, turned_down_works):
            unresolved.append(idea.title)
            continue
        author = normalized(edition.authors[0]) if edition.authors else ""
        if author and authors[author] >= PER_AUTHOR:
            unresolved.append(idea.title)
            continue
        authors[author] += 1
        picked.append(_Pick(edition, _reason(idea.reason)))
    if not picked and ideas and failures == len(ideas):
        raise RecommendationsError("Audible antwortet nicht, die Vorschläge kommen später")
    return picked, unresolved


def _new(
    edition: EditionMetadata,
    taste: Taste,
    picked: Sequence[_Pick],
    turned_down: set[str],
    turned_down_works: set[tuple[str, str]],
) -> bool:
    if taste.knows(edition) or edition.provider_id in turned_down:
        return False
    title = normalized(edition.title)
    if any((title, normalized(author)) in turned_down_works for author in edition.authors):
        return False
    return not any(
        entry.edition.provider_id == edition.provider_id or same_work(entry.edition, edition)
        for entry in picked
    )


def _reason(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= MAX_REASON else text[: MAX_REASON - 1] + "…"


def _query(*parts: str | None) -> str | None:
    words = " ".join(part.strip() for part in parts if part and part.strip())
    return words[:200] or None


async def _find(
    metadata: MetadataProvider, idea: Idea, language: Language
) -> EditionMetadata | None:
    """The catalog entry for ``idea`` in ``language``: title and author have to fit."""
    titles = [t for t in (idea.title, idea.original_title) if t and t.strip()]
    queries = dict.fromkeys(q for q in (_query(t, idea.author) for t in titles) if q)
    error: IntegrationError | None = None
    for query in queries:
        try:
            hits = await metadata.search(query, language=language, limit=10)
        except IntegrationError as exc:
            error = exc
            continue
        found = _best(hits, titles, idea.author, language)
        if found is not None:
            return found
    if error is not None:
        raise error
    return None


def _best(
    hits: Sequence[EditionMetadata], titles: Sequence[str], author: str, language: Language
) -> EditionMetadata | None:
    fitting = [
        hit
        for hit in hits
        if hit.language is language and _author_fits(hit, author) and _title_fits(hit, titles)
    ]
    if not fitting:
        return None
    # The provider lists unabridged readings first; a box set only when nothing else fits.
    single = [
        hit for hit in fitting if not any(is_omnibus_position(r.position) for r in hit.series)
    ]
    return (single or fitting)[0]


def _surname(name: str) -> str:
    words = normalized(name).split()
    return words[-1] if words else ""


def _author_fits(hit: EditionMetadata, author: str) -> bool:
    wanted = _surname(author)
    return bool(wanted) and any(_surname(name) == wanted for name in hit.authors)


def _main_part(text: str) -> str:
    """The title without what follows a colon or a dash: "Der Name des Windes" of
    "Der Name des Windes: Die Königsmörder-Chronik 1"."""
    return _SUBTITLE.split(text, maxsplit=1)[0]


def _title_fits(hit: EditionMetadata, titles: Sequence[str]) -> bool:
    """One of ``titles`` is the hit's title, with or without subtitle or what follows a colon."""
    names = {normalized(hit.title), normalized(_main_part(hit.title))}
    if hit.subtitle:
        names.add(normalized(f"{hit.title} {hit.subtitle}"))
    for title in titles:
        wanted = {normalized(title), normalized(_main_part(title))} - {""}
        if wanted & names:
            return True
    return False


async def _series_start(
    metadata: MetadataProvider,
    edition: EditionMetadata,
    language: Language,
    known_series: set[str],
) -> EditionMetadata | None:
    """``edition``, or the first volume of its series when the person has not started it.

    ``None`` for a series the person is in: the row "Weiter in der Serie" has those.
    """
    refs = [ref for ref in edition.series if ref.provider_id]
    if any(ref.provider_id in known_series for ref in refs):
        return None
    ref = refs[0] if refs else None
    if ref is None or ref.provider_id is None or position_key(ref.position) <= 1:
        return edition
    try:
        series = await metadata.get_series(ref.provider_id, language=language)
    except IntegrationError as exc:
        logger.info("Series %s not loaded for its first volume: %s", ref.provider_id, exc)
        return edition
    if series is None:
        return edition
    volumes = []
    for volume in series.editions:
        own = next((r for r in volume.series if r.provider_id == ref.provider_id), None)
        if volume.language is not language or own is None or is_omnibus_position(own.position):
            continue
        volumes.append((position_key(own.position), volume))
    if not volumes:
        return edition
    first = min(volumes, key=lambda pair: pair[0])
    return first[1] if first[0] < position_key(ref.position) else edition


# --- storing ------------------------------------------------------------------------------


def _item(pick: _Pick) -> dict[str, object]:
    edition = pick.edition.model_dump(mode="json", exclude={"description"})
    return {"edition": edition, "reason": pick.reason}


async def _stored_or_new(
    session: AsyncSession, user_id: int, language: Language, now: datetime
) -> AiRecommendation:
    stored = await stored_recommendations(session, user_id, language)
    if stored is None:
        stored = AiRecommendation(
            user_id=user_id, language=language, items=[], model="", made_at=now
        )
        session.add(stored)
    return stored


async def _store(
    session: AsyncSession,
    user_id: int,
    language: Language,
    *,
    items: list[dict[str, object]],
    model: str,
    call_id: int,
    now: datetime,
) -> None:
    stored = await _stored_or_new(session, user_id, language, now)
    stored.status = "ok"
    stored.error = None
    stored.items = items
    stored.model = model[:128]
    stored.call_id = call_id
    stored.made_at = now
    stored.updated_at = now
    await session.commit()


async def _store_failure(
    session: AsyncSession, user_id: int, language: Language, message: str, now: datetime
) -> None:
    """Note the failure (``updated_at`` is when); the last suggestions stay with their date."""
    await session.rollback()
    stored = await _stored_or_new(session, user_id, language, now)
    stored.status = "failed"
    stored.error = message[:1000]
    stored.updated_at = now
    await session.commit()
