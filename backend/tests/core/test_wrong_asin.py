from audioarr.core.library.wrong_asin import contradicts, pick_replacement, search_query
from audioarr.core.types import Language

from ..fakes import RAD_1, RAD_2, RAD_2_ABRIDGED, RAD_3, edition

FOLDER = {
    "title": "Die Jagd beginnt",
    "authors": ["Jordan, Robert"],
    "series": [{"name": "Das Rad der Zeit", "sequence": "02"}],
    "language": "de",
}


def test_an_answer_in_another_language_than_the_folder_is_wrong() -> None:
    english = edition("B0EN000001", "The Great Hunt", language=Language.EN)
    assert contradicts(None, FOLDER)
    assert contradicts(edition("B0ES000001", "La gran cacería", language=None), FOLDER)
    assert contradicts(english, FOLDER)
    assert not contradicts(english, {**FOLDER, "language": None})
    assert not contradicts(RAD_2, FOLDER)


def test_the_search_uses_title_and_first_author() -> None:
    assert search_query(FOLDER) == "Die Jagd beginnt Jordan, Robert"
    assert search_query({"title": " "}) is None


def test_the_unabridged_edition_of_the_same_volume_is_picked() -> None:
    hits = [RAD_2_ABRIDGED, RAD_3, RAD_2]
    picked = pick_replacement(hits, FOLDER, "B0WRONG001")
    assert picked is not None and picked.asin == "B0RAD00002"


def test_another_volume_title_author_or_the_wrong_asin_are_not_picked() -> None:
    other_volume = {**FOLDER, "series": [{"name": "Das Rad der Zeit", "sequence": "3"}]}
    other_author = {**FOLDER, "authors": ["Brandon Sanderson"]}
    assert pick_replacement([RAD_2], other_volume, "B0WRONG001") is None
    assert pick_replacement([RAD_2], other_author, "B0WRONG001") is None
    assert pick_replacement([RAD_1], FOLDER, "B0WRONG001") is None
    assert pick_replacement([RAD_2], FOLDER, "B0RAD00002") is None
