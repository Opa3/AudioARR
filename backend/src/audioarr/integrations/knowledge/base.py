"""What AudioARR asks of a knowledge base: which films and series are based on a book.

The only adapter is Wikidata (``wikidata.py``). Nobody has to log in, so there is no
connection to set up.
"""

from dataclasses import dataclass
from typing import Literal, Protocol

Via = Literal["work", "series"]
"""``work``: the film is based on this very book. ``series``: on the series of books it is
part of."""


@dataclass(frozen=True)
class Adaptation:
    """A film or a series that is based on a book."""

    id: str
    """The item in the knowledge base (``Q1234``)."""
    kind: Literal["movie", "series"]
    tmdb_id: int
    """The number at TMDB: how Filmarr and Seerr know the title."""
    names: dict[str, str]
    """The title by language, ``de`` and ``en``; a language it has no title in is left out."""
    year: int | None
    """Year of the first showing."""
    via: Via


class AdaptationKnowledge(Protocol):
    async def adaptations_of(
        self, title: str, authors: tuple[str, ...], language: str | None
    ) -> list[Adaptation]:
        """The films and series based on the book called ``title`` by ``authors``, oldest first.

        ``language`` is the language of the title (``de`` or ``en``), ``None`` if unknown.
        Empty if the knowledge base knows no such book or no adaptation of it. Raises the
        errors of ``integrations.base`` when it cannot answer.
        """
        ...

    async def aclose(self) -> None: ...
