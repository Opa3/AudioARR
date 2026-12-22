"""“Meintest du …?” from the names in the catalog (``core/suggestions.py``)."""

from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.catalog import add_edition
from audioarr.core.suggestions import normalized, suggest, suggestion_for

from ..fakes import EYE, RAD_2, STANDALONE

NAMES = ["Brandon Sanderson", "Die Jagd beginnt", "Das Rad der Zeit", "Märchenmond", "Elantris"]


def test_a_misspelled_name_is_suggested() -> None:
    assert suggestion_for("brandon sandersen", NAMES) == "Brandon Sanderson"
    assert suggestion_for("Die Jagt beginnt", NAMES) == "Die Jagd beginnt"
    assert suggestion_for("Marchenmund", NAMES) == "Märchenmond"


def test_single_words_are_corrected_in_a_longer_query() -> None:
    assert suggestion_for("Sandersen Elantirs", NAMES) == "Sanderson Elantris"


def test_nothing_when_spelled_right_or_far_off() -> None:
    assert suggestion_for("Märchenmond", NAMES) is None
    assert suggestion_for("marchenmond", NAMES) is None
    assert suggestion_for("Kochbuch für Anfänger", NAMES) is None
    assert suggestion_for("ab", NAMES) is None
    assert suggestion_for("Sandersen", []) is None


def test_normalized_forms() -> None:
    assert normalized("  Straße, „Märchen“! ") == "strasse marchen"


async def test_names_come_from_the_catalog(session: AsyncSession) -> None:
    for metadata in (RAD_2, EYE, STANDALONE):
        await add_edition(session, metadata)

    assert await suggest(session, "Robert Jordon") == "Robert Jordan"
    assert await suggest(session, "Ein Einzelbnad") == "Ein Einzelband"
    assert await suggest(session, "Robert Jordan") is None
