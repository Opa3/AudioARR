"""Comparing the names of books and people the way two sources spell them.

Audible and Wikidata write the same author and title a little differently ("J.K. Rowling" and
"J. K. Rowling", "Dune: Roman" and "Dune"). These helpers decide when two spellings are the
same; they are strict on purpose, because a wrong book would list the wrong films.
"""

import re
import unicodedata

_NOT_AN_AUTHOR = re.compile(
    r"\s[-\u2013]\s*(translator|übersetzer(in)?|editor|herausgeber(in)?|foreword|vorwort)\b",
    re.IGNORECASE,
)
_PUNCTUATION = re.compile(r"[^\w\s]", re.UNICODE)
_BRACKETS = re.compile(r"\s*[(\[][^)\]]*[)\]]")
_ARTICLE = re.compile(r"^(the|der|die|das|ein|eine|a|an)\s+")
_SUBTITLE = re.compile(r"\s*[:\u2013\u2014]\s+|\s+-\s+")


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).casefold().replace("ß", "ss")
    return "".join(char for char in text if not unicodedata.combining(char))


def authors_only(names: tuple[str, ...] | list[str]) -> tuple[str, ...]:
    """The authors among the names Audible lists: translators and editors are left out."""
    return tuple(name for name in names if not _NOT_AN_AUTHOR.search(name))


def _words(name: str) -> list[str]:
    return " ".join(_PUNCTUATION.sub(" ", _fold(name)).split()).split()


def same_person(left: str, right: str) -> bool:
    """The same last name and the same first letter of the first name: "Joanne Rowling" and
    "J.K. Rowling" are the same, "Frank Herbert" and "Brian Herbert" are not. Two names of two
    words in the other order ("Liu Cixin", "Cixin Liu") are the same too."""
    a, b = _words(left), _words(right)
    if not a or not b:
        return False
    if a == b or (a[-1] == b[-1] and a[0][0] == b[0][0]):
        return True
    # Family name first, as Wikidata often writes East Asian names: "Liu Cixin", "Cixin Liu".
    return len(a) == 2 and len(b) == 2 and a[0] == b[1] and a[1] == b[0]


def person_key(name: str) -> str:
    """What ``same_person`` compares: the first letter of the first name and the last name."""
    words = _words(name)
    return f"{words[0][0]} {words[-1]}" if words else ""


def title_key(text: str) -> str:
    """A title as a comparable key: no brackets, no article at the start, no punctuation."""
    text = " ".join(_PUNCTUATION.sub(" ", _fold(_BRACKETS.sub("", text))).split())
    return _ARTICLE.sub("", text)


_GENERIC_SUBTITLES = frozenset(
    {
        "roman",
        "novel",
        "thriller",
        "krimi",
        "erzahlung",
        "story",
        "horbuch",
        "audiobook",
        "ungekurzt",
        "unabridged",
        "ungekurzte lesung",
        "memoir",
        "autobiografie",
        "biografie",
        "biography",
    }
)
"""Subtitles that only say what kind of book it is: ``Dune: Roman``, ``Project Hail Mary: A
Novel``. Folded like ``title_key`` does, so articles and accents are gone."""


def matches_with_subtitle(title: str, known: set[str]) -> bool:
    """The title is one of the ``known`` ones (as ``title_key`` writes them) with a subtitle
    that adds nothing: ``Dune: Roman`` is ``Dune``, and so is ``Dune - Der Wüstenplanet`` when
    that is another known title of the book. ``Dune: Messiah`` is not ``Dune``: it is another
    book, and a wrong book would list the wrong films."""
    plain = _BRACKETS.sub("", title).strip()
    parts = _SUBTITLE.split(plain, maxsplit=1)
    if len(parts) < 2:
        return False
    head, tail = title_key(parts[0]), title_key(parts[1])
    return bool(head and tail and head in known and (tail in _GENERIC_SUBTITLES or tail in known))


def search_texts(text: str) -> list[str]:
    """What to search for: the title without brackets, then its part before a subtitle."""
    plain = _BRACKETS.sub("", text).strip()
    texts = [plain] if plain else []
    head = _SUBTITLE.split(plain, maxsplit=1)[0].strip()
    if head and head not in texts:
        texts.append(head)
    return texts
