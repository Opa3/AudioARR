"""Words of others in what the chat agent reads: titles, release and folder names, notes and
error messages.

The agent is a language model, and it reads an answer as text. A name that pretends to be more
(a new line that looks like another message, hidden characters, a closing quote followed by an
order) must stay a name. So every text goes out as one line without hidden characters and with a
limit, and a title cannot end the quotes it stands in. What is left are plain words; that they
are never an instruction is in the instructions of the server (``api/mcp.py``) and in the skill
(``docs/hermes/SKILL.md``).
"""

import unicodedata
from collections.abc import Mapping
from typing import Any

MAX_NAME = 300
MAX_TEXT = 4000
"""For all else: finished sentences with a list of titles, paths, links."""
_NAMES = frozenset({"title", "name", "release", "series", "query"})
_BREAKS = frozenset({"Cc", "Zl", "Zp"})
_HIDDEN = frozenset({"Cf", "Co", "Cs"})
"""Format characters: zero width, right to left, tags. Nobody sees them, a model reads them."""
_INNER_QUOTES = str.maketrans({"„": "‚", "“": "‘", "”": "’", '"': "'"})  # noqa: RUF001


def one_line(text: str, limit: int = MAX_NAME) -> str:
    """``text`` without line breaks and hidden characters. Spaces stay as they are: a path from
    an answer comes back as an argument."""
    line = "".join(
        " " if kind in _BREAKS else char
        for char, kind in ((char, unicodedata.category(char)) for char in text)
        if kind not in _HIDDEN
    )
    return line if len(line) <= limit else f"{line[: limit - 1].rstrip()}…"


def quoted(title: str) -> str:
    """A title for between „ and “, which it cannot end."""
    return one_line(title).translate(_INNER_QUOTES)


def tidy(value: Any) -> Any:
    """An answer or a report with ``one_line`` for every text in it. Keys are our own."""
    if isinstance(value, str):
        return one_line(value, MAX_TEXT)
    if isinstance(value, Mapping):
        return {
            key: one_line(entry) if key in _NAMES and isinstance(entry, str) else tidy(entry)
            for key, entry in value.items()
        }
    if isinstance(value, list | tuple):
        return [tidy(entry) for entry in value]
    return value
