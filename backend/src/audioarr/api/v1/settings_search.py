"""The search in the settings (``docs/einstellungen.md#suche-in-den-einstellungen``). Admins only.

``/settings-search/index`` is what this app tells the other one: what its settings pages hold,
for admins and the API key like every route. It works whether this app searches in the other one
or not. ``/settings-search/other`` is what the page of the settings asks: the other app's index,
read for the person (nothing, while the search across both apps is off).
"""

from typing import Annotated

from fastapi import APIRouter, Query

from audioarr import __version__
from audioarr.api.deps import AdaptersDep, SettingsDep, SettingsStoreDep
from audioarr.core.settings_search.index import (
    APP,
    Language,
    SettingsIndex,
    read_entries,
)
from audioarr.core.settings_search.other import TIMEOUT, OtherSettings, read_other

router = APIRouter()

LanguageQuery = Annotated[
    Language, Query(alias="lang", description="Language of the labels and texts.")
]


@router.get("/index")
async def get_index(settings: SettingsDep, language: LanguageQuery = "de") -> SettingsIndex:
    """What the pages of the settings hold, as the other app searches it."""
    return SettingsIndex(
        app=APP, version=__version__, entries=read_entries(settings.static_dir, language)
    )


@router.get("/other")
async def get_other(
    store: SettingsStoreDep, adapters: AdaptersDep, language: LanguageQuery = "de"
) -> OtherSettings:
    """The settings of the other app. ``state`` ``off`` while the search across both is off."""
    current = store.current
    client = (
        adapters.filmarr_or_none(current.filmarr, timeout=TIMEOUT)
        if current.settings_search.other_app
        else None
    )
    return await read_other(client, current, language)
