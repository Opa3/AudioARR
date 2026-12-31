"""Metadata assistant (AP-103): volume numbers of a series and missing book fields.

Audible numbers German series by its own count now and then, and leaves subtitles, release
dates or descriptions empty. Here AudioARR searches the web for the series (when SearXNG is set
up), the language model compares what was found with the catalog entries and suggests volume
numbers and the missing fields, each with a reason and its sources. The person applies a
suggestion through ``PATCH /api/v1/books/{id}`` and ``PATCH /api/v1/series/{id}/books/{id}``;
nothing is changed here.

The answer is checked against what was asked: only books of the series, volume numbers in the
usual format and different from the current one, no new number where a person set one by hand,
other fields only where the catalog has nothing (a value there may be a correction by hand),
and only sources this research returned.
"""

from collections.abc import Sequence
from datetime import UTC, date, datetime
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from audioarr.core.ai.guard import Data
from audioarr.core.ai.research import Research, WebResearch
from audioarr.core.ai.service import AiAnswer, AiRequest, AiService
from audioarr.core.catalog import clean_position
from audioarr.core.types import Language
from audioarr.db.models import Book, BookAuthor, Series, SeriesBook

FEATURE = "metadata"
MAX_BOOKS = 80
MAX_SUBTITLE = 300
MAX_DESCRIPTION = 3_000
MIN_DESCRIPTION = 40

TASK = """\
The <data kind="series"> element names an audiobook series in one language, the \
<data kind="book"> elements are its books as AudioARR has them from Audible; their ref \
attribute is the book id. The <data kind="web_search"> and <data kind="web_page"> elements, if \
there are any, are what a web search for the series found.

For each book where the material shows that something is wrong or missing, suggest:
- position: the volume number in this series in this language ("3", "2.5", "1-3" for a \
collection of volumes). German editions are often split into more volumes or numbered \
differently from the original; use the numbering of the language of the series. Only when it \
differs from the current number, and not for numbers marked as set by hand.
- subtitle, release_date (YYYY-MM-DD, first release of this audiobook edition) and description \
(three to five sentences in the language of the series, in your own words, without spoilers): \
only for books where the field is empty.
- reason: one short sentence in German saying what the suggestion is based on.
- sources: the URLs of the search results or pages that support it.

Make a suggestion only when the material supports it: a source, or the catalog entries \
themselves (e.g. a title that says "Band 4"). Leave books without suggestions out. Give a short \
summary in German of what the sources say about the order of the series."""


class BookCorrection(AiAnswer):
    """What the model suggests for one book."""

    book_id: int
    position: str | None = None
    subtitle: str | None = None
    release_date: str | None = None
    description: str | None = None
    reason: str
    sources: list[str] = Field(default_factory=list)


class MetadataAnswer(AiAnswer):
    """What the model has to answer."""

    summary: str
    corrections: list[BookCorrection] = Field(default_factory=list)


type MetadataField = Literal["position", "subtitle", "release_date", "description"]


class FieldChange(BaseModel):
    field: MetadataField
    current: str | None
    suggested: str


class BookSuggestion(BaseModel):
    book_id: int
    title: str
    position: str | None
    """The current volume number."""
    changes: list[FieldChange]
    reason: str
    sources: list[str]
    """Only addresses this research returned."""


class MetadataAdvice(BaseModel):
    """The checked answer, as the API returns it."""

    series_id: int
    summary: str
    suggestions: list[BookSuggestion]
    web_search: bool
    """``False``: SearXNG is not set up, the model had only the catalog entries."""
    queries: list[str]
    pages: list[str]
    """Web pages that were read."""
    problems: list[str]
    """Searches or pages that failed; the advice is based on the rest."""
    model: str
    call_id: int


class MetadataAdviceError(Exception):
    """Nothing to ask about. The message is shown in the UI."""


async def advise_metadata(
    session: AsyncSession,
    ai: AiService,
    research: WebResearch,
    series_id: int,
    *,
    actor: str = "system",
) -> MetadataAdvice:
    series = await session.scalar(
        select(Series)
        .where(Series.id == series_id)
        .options(
            selectinload(Series.author),
            selectinload(Series.book_links)
            .selectinload(SeriesBook.book)
            .options(
                selectinload(Book.author_links).selectinload(BookAuthor.author),
                selectinload(Book.editions),
            ),
        )
    )
    if series is None:
        raise MetadataAdviceError(f"Serie {series_id} gibt es nicht")
    links = sorted(
        series.book_links,
        key=lambda link: (link.position_sort is None, link.position_sort or 0.0, link.book_id),
    )[:MAX_BOOKS]
    if not links:
        raise MetadataAdviceError("Die Serie hat noch keine Bücher im Katalog")

    queries: list[str] = []
    pages: list[str] = []
    problems: list[str] = []
    web: list[Data] = []
    known: frozenset[str] = frozenset()
    started = research.start(language=series.language.value, max_searches=2)
    if started is not None:
        async with started as found:
            await _search(found, series)
            web = found.data()
            known = found.urls
            queries = [finding.query for finding in found.findings]
            pages = [page.url for page in found.pages]
            problems = list(found.problems)

    result = await ai.ask(
        AiRequest(
            feature=FEATURE,
            task=TASK,
            data=[series_data(series), *(book_data(link) for link in links), *web],
            output=MetadataAnswer,
            question="Which volume numbers and missing fields do you suggest?",
            actor=actor,
            series_id=series.id,
        )
    )
    return MetadataAdvice(
        series_id=series.id,
        summary=result.value.summary.strip(),
        suggestions=_checked(result.value.corrections, links, known),
        web_search=started is not None,
        queries=queries,
        pages=pages,
        problems=problems,
        model=result.model,
        call_id=result.call_id,
    )


def queries_for(series: Series) -> list[str]:
    """What is searched: the order of the series, in the language of the series."""
    author = series.author.name if series.author else ""
    if series.language is Language.DE:
        return [
            f"{series.name} {author} Hörbuch Reihenfolge",
            f"{series.name} Reihenfolge der Bände",
        ]
    return [f"{series.name} {author} audiobook series order", f"{series.name} books in order"]


async def _search(research: Research, series: Series) -> None:
    results = []
    for query in queries_for(series):
        results.extend(await research.search(query))
    unique = list({result.url: result for result in results}.values())
    await research.read_results(unique, research.limits.max_pages)


def series_data(series: Series) -> Data:
    author = series.author.name if series.author else "unbekannt"
    language = "Deutsch" if series.language is Language.DE else "Englisch"
    return Data(
        kind="series",
        ref=str(series.id),
        text=f"Serie: {series.name}\nSprache: {language}\nAutor: {author}",
    )


def book_data(link: SeriesBook) -> Data:
    book = link.book
    position = link.position or "keine"
    if link.position_locked:
        position += " (von Hand gesetzt)"
    authors = ", ".join(author_link.author.name for author_link in book.author_links)
    asins = ", ".join(edition.asin for edition in book.editions if edition.asin)
    lines = [
        f"Band: {position}",
        f"Titel: {book.title}",
        f"Untertitel: {book.subtitle or 'leer'}",
        f"Autor: {authors or 'unbekannt'}",
        f"Erscheinungsdatum: {book.release_date.isoformat() if book.release_date else 'leer'}",
        f"Beschreibung: {'vorhanden' if book.description else 'leer'}",
    ]
    if asins:
        lines.append(f"ASIN: {asins}")
    return Data(kind="book", ref=str(book.id), text="\n".join(lines))


def _checked(
    corrections: Sequence[BookCorrection], links: Sequence[SeriesBook], known: frozenset[str]
) -> list[BookSuggestion]:
    by_book = {link.book_id: link for link in links}
    suggestions: list[BookSuggestion] = []
    seen: set[int] = set()
    for correction in corrections:
        link = by_book.get(correction.book_id)
        if link is None or correction.book_id in seen:
            continue
        seen.add(correction.book_id)
        changes = _changes(correction, link)
        if not changes:
            continue
        sources = list(dict.fromkeys(url for url in correction.sources if url in known))
        suggestions.append(
            BookSuggestion(
                book_id=link.book_id,
                title=link.book.title,
                position=link.position,
                changes=changes,
                reason=correction.reason.strip(),
                sources=sources,
            )
        )
    order = {link.book_id: index for index, link in enumerate(links)}
    return sorted(suggestions, key=lambda suggestion: order[suggestion.book_id])


def _changes(correction: BookCorrection, link: SeriesBook) -> list[FieldChange]:
    book = link.book
    changes: list[FieldChange] = []
    position = clean_position(correction.position)
    if position and position != link.position and not link.position_locked:
        changes.append(FieldChange(field="position", current=link.position, suggested=position))
    subtitle = " ".join((correction.subtitle or "").split())
    if (
        book.subtitle is None
        and subtitle
        and len(subtitle) <= MAX_SUBTITLE
        and subtitle.casefold() != book.title.casefold()
    ):
        changes.append(FieldChange(field="subtitle", current=None, suggested=subtitle))
    released = _date(correction.release_date)
    if book.release_date is None and released is not None:
        changes.append(
            FieldChange(field="release_date", current=None, suggested=released.isoformat())
        )
    description = (correction.description or "").strip()
    if book.description is None and len(description) >= MIN_DESCRIPTION:
        changes.append(
            FieldChange(field="description", current=None, suggested=description[:MAX_DESCRIPTION])
        )
    return changes


def _date(value: str | None) -> date | None:
    """A plausible release date: from 1900 up to two years ahead."""
    try:
        parsed = date.fromisoformat((value or "").strip()[:10])
    except ValueError:
        return None
    today = datetime.now(UTC).date()
    if parsed.year < 1900 or parsed > date(today.year + 2, 12, 31):
        return None
    return parsed
