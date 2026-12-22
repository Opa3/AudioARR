"""The same work in the other language, for wishes that fall back (``core/language_fallback.py``).

A German and an English edition of a book have different titles, and Audible does not link
them. The model only names the title the work has in the other language. AudioARR then looks
that title up at Audible itself and takes an edition only if it is by the same author and, in
a series, the same volume number. Even then it stays a suggestion: a person accepts it at the
wish before anything is searched or downloaded for it.
"""

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel

from audioarr.core.ai.guard import Data
from audioarr.core.ai.service import AiRequest, AiService
from audioarr.core.types import Language

FEATURE = "other_language"
MAX_TITLE = 300

LANGUAGE_NAMES = {Language.DE: "German", Language.EN: "English"}

TASK = """\
The <data kind="book"> element describes an audiobook in {source}. Name the same work in \
{target}: the original if the book was translated from {target}, otherwise its published \
{target} translation.

- found: true only when you know this exact work and its {target} title. If you do not know \
the book or are unsure which volume it is, answer false; never invent a title.
- title: the {target} title as published, without the series name and without a volume number.
- author: the author as credited on the {target} edition.
- same_volume: true when the {target} book holds the same text as this one book. false when \
this {source} edition is only a part of the {target} volume (publishers often split a long \
novel into two or more volumes for the translation), or when it collects several {target} \
volumes.
- confidence: "high" when you are certain of the title and the volume, "medium" when it is \
likely, "low" when you are guessing.
- reason: one short sentence in German saying how the two belong together."""


class OtherLanguageAnswer(BaseModel):
    """What the model has to answer."""

    found: bool
    title: str | None = None
    author: str | None = None
    same_volume: bool = False
    confidence: Literal["high", "medium", "low"] = "low"
    reason: str = ""


@dataclass(frozen=True)
class BookFacts:
    """What the model gets to know about the book."""

    title: str
    subtitle: str | None
    authors: tuple[str, ...]
    language: Language
    series: str | None = None
    position: str | None = None


@dataclass(frozen=True)
class OtherTitle:
    """The checked answer: a title worth looking up."""

    title: str
    author: str | None
    reason: str


def book_text(facts: BookFacts) -> str:
    lines = [f"Title: {facts.title}"]
    if facts.subtitle:
        lines.append(f"Subtitle: {facts.subtitle}")
    if facts.authors:
        lines.append(f"Authors: {', '.join(facts.authors)}")
    if facts.series:
        volume = f", volume {facts.position}" if facts.position else ""
        lines.append(f"Series: {facts.series}{volume}")
    lines.append(f"Language: {LANGUAGE_NAMES[facts.language]}")
    return "\n".join(lines)


async def other_language_title(
    ai: AiService,
    facts: BookFacts,
    target: Language,
    *,
    wish_id: int | None = None,
    book_id: int | None = None,
) -> OtherTitle | None:
    """The title of the same work in ``target``, or ``None`` when the model does not know it,
    is only guessing, or the two editions do not hold the same text. Raises ``AiError``."""
    result = await ai.ask(
        AiRequest(
            feature=FEATURE,
            task=TASK.format(source=LANGUAGE_NAMES[facts.language], target=LANGUAGE_NAMES[target]),
            data=[Data("book", book_text(facts), ref=str(book_id) if book_id else None)],
            output=OtherLanguageAnswer,
            question=f"Name the same work in {LANGUAGE_NAMES[target]}.",
            wish_id=wish_id,
            book_id=book_id,
        )
    )
    answer = result.value
    title = " ".join((answer.title or "").split())[:MAX_TITLE]
    if not answer.found or not title or not answer.same_volume or answer.confidence == "low":
        return None
    author = " ".join((answer.author or "").split()) or None
    return OtherTitle(title=title, author=author, reason=" ".join(answer.reason.split()))
