"""metadata.json in the format Audiobookshelf writes and reads.

Checked against the Audiobookshelf source (``Book.getAbsMetadataJson`` writes it,
``abmetadataGenerator.parseJson`` reads it, as of v2.x):

- The keys below, nothing else. Series as text "Name #Sequence".
- With the default metadata priority of a library the file wins over folder names and tags.
  That is the point: the folder "Das Rad der Zeit (DE)" would otherwise give the series name
  "Das Rad der Zeit (DE)".
- Empty lists (authors, genres, tags, chapters) are ignored by the reader, so an empty
  "chapters" leaves the chapters to the audio files.
- Chapters are seconds from the start of the book: ``{"id", "start", "end", "title"}``.
- The language is written like Audiobookshelf's own Audible match does it ("German").
"""

from typing import Any

from audioarr.core.importer.models import ImportTarget
from audioarr.core.importer.naming import clean_series_name, normalize_position
from audioarr.core.types import Language
from audioarr.integrations.metadata.base import Chapter

LANGUAGE_NAMES = {Language.DE: "German", Language.EN: "English"}


def build_metadata(
    target: ImportTarget, *, chapters: list[Chapter] | None = None
) -> dict[str, Any]:
    """Content of metadata.json for ``target``. ``chapters`` only if they fit the audio."""
    series: list[str] = []
    if target.series:
        # "Harry Potter [German Edition]" would be a series of its own in Audiobookshelf.
        name = clean_series_name(target.series, target.authors)
        position = normalize_position(target.series_position)
        series.append(f"{name} #{position}" if position else name)
    year = target.release_date.year if target.release_date else None
    return {
        "tags": [],
        "chapters": [
            {
                "id": index,
                "start": round(chapter.start_ms / 1000, 3),
                "end": round((chapter.start_ms + chapter.length_ms) / 1000, 3),
                "title": chapter.title,
            }
            for index, chapter in enumerate(chapters or [])
        ],
        "title": target.title,
        "subtitle": target.subtitle,
        "authors": list(target.authors),
        "narrators": list(target.narrators),
        "series": series,
        "genres": list(target.genres),
        "publishedYear": str(year) if year else None,
        "publishedDate": None,
        "publisher": target.publisher,
        "description": target.description,
        "isbn": target.isbn,
        "asin": target.asin,
        "language": LANGUAGE_NAMES.get(target.language) if target.language else None,
        "explicit": False,
        "abridged": bool(target.abridged),
    }
