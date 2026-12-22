"""“Meintest du …?”: a spelling suggestion for a search that found nothing.

The suggestion comes from the names AudioARR already knows: titles of books, authors and
series in the catalog (which holds the library and everything looked up before). No provider
and no language model is asked, so it is fast and works offline. First the whole query is
compared with each name; if none is close enough, each word of the query is compared with the
words of the names ("Brandon Sandersen" → "Brandon Sanderson").
"""

import difflib
import re
import unicodedata
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.db.models import Author, Book, Series

WHOLE_CUTOFF = 0.8
"""How alike the query and a whole name must be (``difflib`` ratio)."""
WORD_CUTOFF = 0.8
"""How alike a word of the query and a known word must be."""
MIN_WORD = 4
"""Shorter words are left as they are: too many short words look alike."""

_SPACES = re.compile(r"\s+")
_NOT_WORD = re.compile(r"[^\w\s]")


def normalized(text: str) -> str:
    """Lower case, without accents, umlaut dots and punctuation, single spaces."""
    text = text.casefold().replace("ß", "ss")
    text = "".join(
        char for char in unicodedata.normalize("NFKD", text) if not unicodedata.combining(char)
    )
    return _SPACES.sub(" ", _NOT_WORD.sub(" ", text)).strip()


async def known_names(session: AsyncSession) -> list[str]:
    """Titles, authors and series names of the catalog, each once."""
    names: dict[str, str] = {}
    for query in (select(Book.title), select(Author.name), select(Series.name)):
        for name in await session.scalars(query.distinct()):
            if name:
                names.setdefault(normalized(name), name)
    return list(names.values())


def suggestion_for(query: str, names: list[str]) -> str | None:
    """The suggestion for ``query`` among ``names``, ``None`` when there is none or the
    query is already spelled like a known name."""
    wanted = normalized(query)
    if len(wanted) < 3 or not names:
        return None
    by_form = {normalized(name): name for name in names}
    by_form.pop("", None)
    if wanted in by_form:
        return None
    whole = difflib.get_close_matches(wanted, list(by_form), n=1, cutoff=WHOLE_CUTOFF)
    if whole:
        return by_form[whole[0]]
    return _by_words(query, by_form.values())


def _by_words(query: str, names: Iterable[str]) -> str | None:
    words: dict[str, str] = {}
    for name in names:
        for word in name.split():
            form = normalized(word)
            if len(form) >= MIN_WORD:
                words.setdefault(form, word.strip(".,:;!?()[]\"'„“”"))
    if not words:
        return None
    changed = False
    result: list[str] = []
    for word in query.split():
        form = normalized(word)
        if len(form) < MIN_WORD or form in words:
            result.append(words.get(form, word))
            continue
        close = difflib.get_close_matches(form, list(words), n=1, cutoff=WORD_CUTOFF)
        if close:
            result.append(words[close[0]])
            changed = True
        else:
            result.append(word)
    return " ".join(result) if changed else None


async def suggest(session: AsyncSession, query: str) -> str | None:
    """“Meintest du …?” for ``query``, from the names in the catalog."""
    return suggestion_for(query, await known_names(session))
