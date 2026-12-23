"""Which Audible edition a list entry means (AP-204)."""

import pytest

from audioarr.core.lists.matching import (
    authors_match,
    choose,
    normalize,
    search_query,
    search_title,
    title_score,
)
from audioarr.core.types import Language
from tests.fakes import edition

WIND_DE = edition("B0WIND0001", "Der Name des Windes", authors=("Patrick Rothfuss",))
WIND_DE_SHORT = edition(
    "B0WIND0002",
    "Der Name des Windes",
    authors=("Patrick Rothfuss",),
    abridged=True,
    runtime_minutes=400,
)
WIND_EN = edition(
    "B0WIND0003", "The Name of the Wind", authors=("Patrick Rothfuss",), language=Language.EN
)
OTHER = edition("B0OTHER001", "Der Name der Rose", authors=("Umberto Eco",))


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("The Way of Kings (The Stormlight Archive, #1)", "The Way of Kings"),
        ("Dune (Dune Chronicles #1)", "Dune"),
        ("Der Name des Windes (Die Königsmörder-Chronik, #1.5)", "Der Name des Windes"),
        ("Mistborn (Mistborn, #1-3)", "Mistborn"),
        ("Die Tribute von Panem (Hörbuch)", "Die Tribute von Panem (Hörbuch)"),
        ("(#1)", "(#1)"),
    ],
)
def test_search_title_drops_the_goodreads_series(title: str, expected: str) -> None:
    assert search_title(title) == expected


def test_search_query_uses_the_first_author_without_role() -> None:
    assert search_query("Dune (Dune Chronicles #1)", ["Frank Herbert", "X"]) == "Dune Frank Herbert"
    assert search_query("Dune", ["Jakob Schmidt - Übersetzer"]) == "Dune Jakob Schmidt"
    assert search_query("Dune", []) == "Dune"


def test_normalize() -> None:
    assert normalize("Straße der Ölbäume: Teil 1!") == "strasse der olbaume teil 1"


def test_title_score_ignores_subtitle_and_series() -> None:
    assert title_score("Der Name des Windes (Die Königsmörder-Chronik, #1)", WIND_DE) == 1.0
    with_subtitle = WIND_DE.model_copy(
        update={"title": "Der Name des Windes: Die Königsmörder-Chronik 1"}
    )
    assert title_score("Der Name des Windes", with_subtitle) == 1.0
    assert title_score("Der Name des Windes", OTHER) < 0.9


def test_authors_match_by_surname() -> None:
    assert authors_match(["Patrick Rothfuss"], WIND_DE) is True
    assert authors_match(["P. Rothfuss"], WIND_DE) is True
    assert authors_match(["Umberto Eco"], WIND_DE) is False
    assert authors_match([], WIND_DE) is None


def test_choose_takes_the_unabridged_hit_in_the_language() -> None:
    match = choose(
        "Der Name des Windes",
        ["Patrick Rothfuss"],
        [WIND_DE_SHORT, OTHER, WIND_DE, WIND_EN],
        language=Language.DE,
    )
    assert match.edition is not None
    assert match.edition.asin == "B0WIND0001"
    assert match.candidates == []


def test_choose_wants_a_fitting_author() -> None:
    match = choose("Der Name des Windes", ["Umberto Eco"], [WIND_DE], language=Language.DE)
    assert match.edition is None
    assert match.reason == "Kein sicherer Treffer bei Audible"
    assert [hit.asin for hit in match.candidates] == ["B0WIND0001"]


def test_choose_without_author_needs_the_same_title() -> None:
    assert choose("Der Name des Windes", [], [WIND_DE], language=Language.DE).edition is not None
    assert choose("Name des Windes", [], [WIND_DE], language=Language.DE).edition is None


def test_choose_other_language_goes_to_review() -> None:
    match = choose("The Name of the Wind", ["Patrick Rothfuss"], [WIND_EN], language=Language.DE)
    assert match.edition is None
    assert match.reason == "Nur in einer anderen Sprache gefunden"
    assert [hit.asin for hit in match.candidates] == ["B0WIND0003"]
    assert choose("The Name of the Wind", ["Rothfuss"], [WIND_EN], language=None).edition


def test_choose_without_hits() -> None:
    match = choose("Gibt es nicht", ["Niemand"], [], language=Language.DE)
    assert match.edition is None
    assert match.candidates == []
    assert match.reason == "Kein Treffer bei Audible"


def test_choose_takes_the_listed_volume_of_a_series_not_the_longest() -> None:
    prince = edition(
        "B0NARN0002",
        "Die Chroniken von Narnia: Prinz Kaspian von Narnia",
        authors=("C. S. Lewis",),
        runtime_minutes=300,
    )
    voyage = edition(
        "B0NARN0003",
        "Die Chroniken von Narnia: Die Reise auf der Morgenröte",
        authors=("C. S. Lewis",),
        runtime_minutes=420,
    )

    match = choose(prince.title, ["C. S. Lewis"], [voyage, prince], language=Language.DE)

    assert match.edition is not None
    assert match.edition.asin == "B0NARN0002"
    assert title_score(prince.title, voyage) < 0.9
