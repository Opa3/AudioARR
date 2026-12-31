"""Wishes in one's own words (AP-104), e.g. "Hol mir die nächsten Bände von Das Rad der Zeit
auf Deutsch".

The model only says what the text asks for: a book, a series or an author, which volumes, which
language. AudioARR then looks the series up at Audible itself, so every suggestion points to a
real catalog entry. Which volumes are "next" or "missing" the web UI works out from the series
view with the current library, and the person wishes them through the normal endpoint.
"""

from collections import Counter
from typing import Literal

from pydantic import BaseModel, Field

from audioarr.core.ai.guard import Data
from audioarr.core.ai.service import AiAnswer, AiRequest, AiService
from audioarr.core.types import Language
from audioarr.integrations.base import IntegrationError
from audioarr.integrations.metadata.base import EditionMetadata, MetadataProvider

FEATURE = "wish_intent"
MAX_TEXT = 500
MAX_SERIES = 3

TASK = """\
A person describes in their own words which audiobooks they want; the text is in the \
<data kind="user_request"> element. Work out what they ask for:

- kind: "book" for one book, "series" for volumes of a series, "author" for books of an \
author without a series, "unclear" when the text does not name a book, series or author.
- title, series, author: as the person wrote them, corrected only for obvious typos. Leave out \
what the text does not say; do not add an author you only guess.
- language: "de" or "en" when the text asks for German or English (e.g. "auf Deutsch", \
"in English"), otherwise leave it out.
- volumes, for a series: "next" for the next volumes after those the person has ("die \
nächsten Bände", "wie geht es weiter"), "missing" for all volumes not yet there ("die \
fehlenden", "alle die mir fehlen"), "all" for the whole series, "positions" for named volume \
numbers (then list them in positions, e.g. ["4", "5"]).
- count: how many volumes for "next" when the text says it ("die nächsten zwei"), else leave \
it out.
- understood: one short sentence in German that says what you understood, so the person can \
check it."""


class WishIntentAnswer(AiAnswer):
    """What the model has to answer."""

    kind: Literal["book", "series", "author", "unclear"]
    title: str | None = None
    series: str | None = None
    author: str | None = None
    language: Literal["de", "en"] | None = None
    volumes: Literal["next", "missing", "all", "positions"] | None = None
    positions: list[str] = Field(default_factory=list)
    count: int | None = None
    understood: str


class SeriesChoice(BaseModel):
    asin: str
    name: str
    language: Language | None
    authors: list[str]


class WishSuggestion(BaseModel):
    """The checked answer, as the API returns it."""

    text: str
    understood: str
    kind: Literal["book", "series", "author", "unclear"]
    language: Language | None
    """From the text, else the language the person searches in; ``None``: any."""
    query: str | None
    """For books and authors: what to search in the catalog."""
    series: list[SeriesChoice]
    """For a series: the series Audible knows under this name, best first."""
    volumes: Literal["next", "missing", "all", "positions"]
    positions: list[str]
    count: int | None
    model: str
    call_id: int


class WishIntentError(Exception):
    """Nothing to ask about. The message is shown in the UI."""


async def understand_wish(
    ai: AiService,
    metadata: MetadataProvider,
    text: str,
    *,
    language: Language | None = None,
    actor: str = "system",
) -> WishSuggestion:
    text = " ".join(text.split())
    if len(text) < 3:
        raise WishIntentError("Bitte beschreibe den Wunsch in ein paar Worten")
    text = text[:MAX_TEXT]
    result = await ai.ask(
        AiRequest(
            feature=FEATURE,
            task=TASK,
            data=[Data("user_request", text)],
            output=WishIntentAnswer,
            question="What does the person ask for?",
            actor=actor,
        )
    )
    answer = result.value
    wanted_language = Language(answer.language) if answer.language else language
    kind = answer.kind
    series: list[SeriesChoice] = []
    query: str | None = None
    if kind == "series" and answer.series:
        series = await _find_series(metadata, answer.series, answer.author, wanted_language)
        if not series:
            # Audible does not know it as a series: search it like a book.
            kind = "book"
    elif kind == "series":
        kind = "author" if answer.author else "unclear"
    if kind == "book":
        query = _join(answer.title or answer.series, answer.author)
    elif kind == "author":
        query = _join(answer.author, None)
    if kind in ("book", "author") and not query:
        kind = "unclear"
    positions = [p.strip() for p in answer.positions if p.strip()][:50]
    volumes = answer.volumes or "missing"
    if volumes == "positions" and not positions:
        volumes = "missing"
    count = answer.count if answer.count is not None and 0 < answer.count <= 50 else None
    return WishSuggestion(
        text=text,
        understood=answer.understood.strip(),
        kind=kind,
        language=wanted_language,
        query=query,
        series=series,
        volumes=volumes,
        positions=positions,
        count=count,
        model=result.model,
        call_id=result.call_id,
    )


def _join(first: str | None, second: str | None) -> str | None:
    words = " ".join(part.strip() for part in (first, second) if part and part.strip())
    return words[:200] or None


async def _find_series(
    metadata: MetadataProvider, name: str, author: str | None, language: Language | None
) -> list[SeriesChoice]:
    """Series at Audible whose name fits, found through the books of a search."""
    editions: list[EditionMetadata] = []
    for query in dict.fromkeys(q for q in (_join(name, author), _join(name, None)) if q):
        try:
            editions = await metadata.search(query, language=language, limit=50)
        except IntegrationError:
            editions = []
        if editions:
            break
    words = [word for word in name.casefold().split() if len(word) > 2]
    found: dict[str, tuple[str, list[EditionMetadata]]] = {}
    for edition in editions:
        for ref in edition.series:
            if ref.provider_id:
                found.setdefault(ref.provider_id, (ref.name, []))[1].append(edition)

    def rank(item: tuple[str, tuple[str, list[EditionMetadata]]]) -> tuple[int, int]:
        series_name = item[1][0].casefold()
        return (-sum(word in series_name for word in words), -len(item[1][1]))

    choices = []
    for asin, (series_name, books) in sorted(found.items(), key=rank):
        if words and not any(word in series_name.casefold() for word in words):
            continue
        languages = Counter(book.language for book in books if book.language)
        authors = Counter(author for book in books for author in book.authors)
        choices.append(
            SeriesChoice(
                asin=asin,
                name=series_name,
                language=languages.most_common(1)[0][0] if languages else None,
                authors=[author for author, _ in authors.most_common(3)],
            )
        )
    return choices[:MAX_SERIES]
