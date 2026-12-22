"""The index of the settings search: what this app tells the other one.

The models are the contract with the other app and read the same there (Filmarr:
``filmarr/core/settings_search/index.py``). A new field has a default, so an older version of
the other app still understands the index.

The entries are made at build time by the web UI, which knows the labels of the settings in
both languages (``frontend/src/routes/settings-index.json``); the build puts them next to the
rest of the UI as ``settings-index.json``. This module only reads that file, so there is one
list of what is searchable, and it cannot differ from what the pages show.
"""

import json
import logging
from pathlib import Path
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    Field,
    TypeAdapter,
    ValidationError,
    field_validator,
)

type Language = Literal["de", "en"]

APP: Literal["audioarr"] = "audioarr"
INDEX_FILE = "settings-index.json"
MAX_ENTRIES = 2000
"""The most entries an index may have. The apps send a few hundred."""

logger = logging.getLogger(__name__)


def _shortened(limit: int) -> BeforeValidator:
    """Cut a longer text instead of refusing it: the index of the other app is read, not
    trusted, and one long help text must not cost its whole part of the search."""

    def cut(value: object) -> object:
        return value[:limit] if isinstance(value, str) else value

    return BeforeValidator(cut)


Short = Annotated[str, _shortened(120)]
Title = Annotated[str, _shortened(300)]
Sentence = Annotated[str, _shortened(600)]


class SearchEntry(BaseModel):
    id: Short
    """Unique in the index: ``qbittorrent.category`` for a field, ``card:<anchor>`` for a card,
    ``tab:<path>`` for a page of the settings."""
    kind: Literal["tab", "card", "field"]
    tab: Short
    """The page of the settings it is on, as the person reads it ("Verbindungen")."""
    group: Short = ""
    """The card it is in ("qBittorrent"); empty for a page or a card."""
    label: Title
    """What it is called: the name of the field, the heading of the card, the page."""
    text: Sentence = ""
    """The help under it, in the language asked for."""
    keywords: Sentence = ""
    """Words that find it though they are not shown: the choices of a selection."""
    path: str
    """Where it is in the app that serves the index, with the anchor of the field:
    ``/settings/connections#qbittorrent-category``."""

    @field_validator("path")
    @classmethod
    def _inside_the_app(cls, value: str) -> str:
        # The page puts the address of the other app before it for a link. Anything but a
        # path would move the link elsewhere (``@host`` or ``.host`` change the host).
        if not value.startswith("/") or value.startswith("//") or "\\" in value:
            raise ValueError("a path of the app starts with one slash")
        return value


class SettingsIndex(BaseModel):
    app: Literal["audioarr", "filmarr"]
    version: Short
    entries: list[SearchEntry] = Field(max_length=MAX_ENTRIES)


_ENTRIES = TypeAdapter(list[SearchEntry])
_cache: dict[Path, tuple[tuple[int, int], dict[str, list[SearchEntry]]]] = {}


def read_entries(static_dir: Path, language: Language) -> list[SearchEntry]:
    """The entries for ``language`` from the index of the build; none if the build has none
    (development without a build, an older UI)."""
    path = static_dir / INDEX_FILE
    try:
        stat = path.stat()
    except OSError:
        return []
    stamp = (stat.st_mtime_ns, stat.st_size)
    cached = _cache.get(path)
    if cached is None or cached[0] != stamp:
        _cache[path] = (stamp, _parse(path))
    return _cache[path][1].get(language, [])


def _parse(path: Path) -> dict[str, list[SearchEntry]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("not an object")
        return {
            language: _ENTRIES.validate_python(entries)
            for language, entries in data.items()
            if isinstance(language, str)
        }
    except (OSError, ValueError, ValidationError):
        logger.warning("The index of the settings search %s could not be read", path, exc_info=True)
        return {}
