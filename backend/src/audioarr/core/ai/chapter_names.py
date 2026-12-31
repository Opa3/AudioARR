"""Names for chapters that say nothing (AP-102).

When the files of a book only carry "Track 03" or the book title with a number, the merged M4B
gets "Kapitel 1", "Kapitel 2" (``core/m4b/chapters.py``). Many books have real chapter names,
though, listed in the table of contents. Here AudioARR searches the web for it (when SearXNG is
set up), the language model maps what it finds onto the chapters and suggests names. The web
UI puts the suggestions into the chapter editor, and the names are stored only when a person
saves them there (``PUT /api/v1/m4b/conversions/{id}/chapters``).

The answer is checked against what was asked: only chapters that have a generic name now,
indexes that exist, names that say more than a number, no name twice for the same chapter, and
only sources this research returned. The timing of the chapters is never part of a suggestion.
"""

import re
import unicodedata
from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.ai.guard import Data
from audioarr.core.ai.research import Research, WebResearch
from audioarr.core.ai.service import AiAnswer, AiRequest, AiService
from audioarr.core.m4b import conversions
from audioarr.core.m4b.chapters import (
    MAX_TITLE_LENGTH,
    ChapterPlan,
    PreparedChapter,
    is_generic_title,
)
from audioarr.core.m4b.conversions import CatalogDetails
from audioarr.core.types import Language

FEATURE = "chapter_names"
MAX_CHAPTERS = 400
"""More chapters than this are not sent; such books rarely have a table of contents online."""

TASK = """\
The <data kind="book"> element describes an audiobook, the <data kind="chapters"> element lists \
its chapters as AudioARR has them: one line per chapter with its number, start time, length \
and current name; "(nichtssagend)" marks names that say nothing beyond a number. The \
<data kind="web_search"> and <data kind="web_page"> elements, if there are any, are what a web \
search for the table of contents found.

Suggest real names for the chapters marked "(nichtssagend)" where the material shows them, for \
example from a table of contents or a list of chapters of this book in this language:
- index: the chapter number from the list.
- title: the chapter name in the language of the book, as the book names it (e.g. "Prolog: \
Feuer und Schatten" or "1. Der Wolf"). Keep the numbering the book uses.
- Audiobooks often have an extra track at the start or the end (opening and closing credits, \
"Intro", "Abspann") and their chapters can be split differently from the printed book. Use \
the start times and lengths to match: when the count or order does not fit, suggest only the \
chapters you can match safely, or none.
- Do not invent names. When the material does not give the chapter names of this book, \
suggest nothing and say so in the summary.

Give a confidence (high, medium, low), the URLs of the sources you used and a short summary in \
German of what you found."""


class ChapterTitle(AiAnswer):
    index: int
    title: str


class ChapterNamesAnswer(AiAnswer):
    """What the model has to answer."""

    summary: str
    confidence: Literal["high", "medium", "low"]
    titles: list[ChapterTitle] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)


class ChapterSuggestion(BaseModel):
    index: int
    """From 1, as in ``GET /m4b/conversions/{id}/chapters``."""
    current: str
    suggested: str


class ChapterNamesAdvice(BaseModel):
    """The checked answer, as the API returns it."""

    conversion_id: int
    summary: str
    confidence: Literal["high", "medium", "low"]
    suggestions: list[ChapterSuggestion]
    sources: list[str]
    """Only addresses this research returned."""
    chapter_count: int
    """Chapters the suggestion was made for. If the chapters changed since, it no longer fits."""
    web_search: bool
    queries: list[str]
    pages: list[str]
    problems: list[str]
    model: str
    call_id: int


class ChapterNamesError(Exception):
    """Nothing to ask about. The message is shown in the UI."""


async def suggest_chapter_names(
    session: AsyncSession,
    ai: AiService,
    research: WebResearch,
    conversion_id: int,
    *,
    actor: str = "system",
) -> ChapterNamesAdvice:
    conversion = await conversions.load(session, conversion_id)
    if conversion is None:
        raise ChapterNamesError(f"Umwandlung {conversion_id} gibt es nicht")
    if not conversion.chapters:
        raise ChapterNamesError("Für diese Umwandlung sind noch keine Kapitel vorbereitet")
    plan = ChapterPlan.model_validate(conversion.chapters)
    if not any(chapter.generic for chapter in plan.chapters):
        raise ChapterNamesError("Alle Kapitel haben schon Namen")
    if len(plan.chapters) > MAX_CHAPTERS:
        raise ChapterNamesError(
            f"Das Buch hat {len(plan.chapters)} Kapitel, für einen Vorschlag höchstens "
            f"{MAX_CHAPTERS}"
        )
    details = await conversions.details_for(session, conversion)
    if details is None:
        raise ChapterNamesError("Das Buch steht nicht im Katalog, es fehlt der Titel zum Suchen")
    language = plan.language or details.language

    queries: list[str] = []
    pages: list[str] = []
    problems: list[str] = []
    web: list[Data] = []
    known: frozenset[str] = frozenset()
    started = research.start(language=language.value if language else None, max_searches=2)
    if started is not None:
        async with started as found:
            await _search(found, details, language)
            web = found.data()
            known = found.urls
            queries = [finding.query for finding in found.findings]
            pages = [page.url for page in found.pages]
            problems = list(found.problems)

    result = await ai.ask(
        AiRequest(
            feature=FEATURE,
            task=TASK,
            data=[book_data(details, language), chapters_data(plan), *web],
            output=ChapterNamesAnswer,
            question="Which names do you suggest for the chapters marked (nichtssagend)?",
            actor=actor,
            book_id=conversion.book_id,
        )
    )
    answer = result.value
    suggestions = _checked(answer.titles, plan.chapters, details.context)
    return ChapterNamesAdvice(
        conversion_id=conversion.id,
        summary=answer.summary.strip(),
        confidence=answer.confidence if suggestions else "low",
        suggestions=suggestions,
        sources=list(dict.fromkeys(url for url in answer.sources if url in known)),
        chapter_count=len(plan.chapters),
        web_search=started is not None,
        queries=queries,
        pages=pages,
        problems=problems,
        model=result.model,
        call_id=result.call_id,
    )


def queries_for(details: CatalogDetails, language: Language | None) -> list[str]:
    """What is searched: the table of contents of this book in its language."""
    author = details.authors[0] if details.authors else ""
    if language is Language.EN:
        return [
            f"{details.title} {author} table of contents",
            f"{details.title} {author} chapter titles",
        ]
    return [
        f"{details.title} {author} Inhaltsverzeichnis",
        f"{details.title} {author} Kapitel",
    ]


async def _search(research: Research, details: CatalogDetails, language: Language | None) -> None:
    results = []
    for query in queries_for(details, language):
        results.extend(await research.search(query))
    unique = list({result.url: result for result in results}.values())
    await research.read_results(unique, research.limits.max_pages)


def book_data(details: CatalogDetails, language: Language | None) -> Data:
    lines = [f"Titel: {details.title}"]
    if details.subtitle:
        lines.append(f"Untertitel: {details.subtitle}")
    if details.authors:
        lines.append(f"Autor: {', '.join(details.authors)}")
    if details.narrators:
        lines.append(f"Sprecher: {', '.join(details.narrators)}")
    if details.series:
        position = f", Band {details.position}" if details.position else ""
        lines.append(f"Serie: {details.series}{position}")
    if language:
        lines.append(f"Sprache: {'Deutsch' if language is Language.DE else 'Englisch'}")
    if details.publisher:
        lines.append(f"Verlag: {details.publisher}")
    if details.year:
        lines.append(f"Jahr: {details.year}")
    if details.asin:
        lines.append(f"ASIN: {details.asin}")
    return Data(kind="book", text="\n".join(lines))


def chapters_data(plan: ChapterPlan) -> Data:
    lines = [f"Gesamtlänge {_time(plan.duration)}, {len(plan.chapters)} Kapitel"]
    for index, chapter in enumerate(plan.chapters, start=1):
        mark = " (nichtssagend)" if chapter.generic else ""
        lines.append(
            f"{index}. Start {_time(chapter.start)}, Länge {_time(chapter.end - chapter.start)}: "
            f"{chapter.title}{mark}"
        )
    return Data(kind="chapters", text="\n".join(lines))


def _time(seconds: float) -> str:
    total = max(0, round(seconds))
    return f"{total // 3600}:{total % 3600 // 60:02d}:{total % 60:02d}"


_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def _clean(title: str) -> str:
    text = _CONTROL.sub(" ", unicodedata.normalize("NFC", title))
    return " ".join(text.split())[:MAX_TITLE_LENGTH]


def _checked(
    titles: Sequence[ChapterTitle], chapters: Sequence[PreparedChapter], context: Sequence[str]
) -> list[ChapterSuggestion]:
    suggestions: dict[int, ChapterSuggestion] = {}
    for title in titles:
        if not 1 <= title.index <= len(chapters) or title.index in suggestions:
            continue
        chapter = chapters[title.index - 1]
        name = _clean(title.title)
        if (
            not chapter.generic
            or not name
            or name == chapter.title
            or is_generic_title(name, context=context)
        ):
            continue
        suggestions[title.index] = ChapterSuggestion(
            index=title.index, current=chapter.title, suggested=name
        )
    return [suggestions[index] for index in sorted(suggestions)]
