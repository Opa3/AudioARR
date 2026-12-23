"""Text the way a person looks for it: without capitals, accents and umlaut dots.

SQLite's own ``lower`` and ``LIKE`` only know ASCII: "über" does not find "Über", and "Ärger"
sorts behind "Zorn". Every connection therefore knows ``fold`` (``db/engine.py``), in queries as
``func.fold(column)``.
"""

import unicodedata


def fold(text: str | None) -> str | None:
    """``text`` for comparing and sorting: "Über Größe" becomes "uber grosse"."""
    if text is None:
        return None
    letters = unicodedata.normalize("NFKD", text.casefold())
    return "".join(letter for letter in letters if not unicodedata.combining(letter))
