"""The Wikidata adapter against answers in the formats of its two services.

The answers are written by hand after the documented formats (``wbsearchentities`` and the
standard SPARQL result format); no test speaks to Wikidata.
"""

from typing import Any

import httpx
import pytest

from audioarr.integrations.base import IntegrationResponseError, IntegrationUnavailableError
from audioarr.integrations.knowledge.wikidata import (
    WikidataAdaptations,
    parse_adaptations,
    parse_search,
)

ENTITY = "http://www.wikidata.org/entity/"
FRANK = ("Q7934", "mul", "Frank Herbert")


def cell(value: str, language: str | None = None) -> dict[str, str]:
    found = {"type": "literal", "value": value}
    if language:
        found["xml:lang"] = language
    return found


def uri(item: str) -> dict[str, str]:
    return {"type": "uri", "value": f"{ENTITY}{item}"}


def column(prefix: str, language: str) -> str:
    """The column that holds a label: ``workDe``, ``authorMul``, ``filmEn``."""
    return f"{prefix}{language.capitalize()}"


def row(
    work: str,
    label: tuple[str, str],
    author: tuple[str, str, str] = FRANK,
    film: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """One row: a work with one label and one name of an author, and maybe one film of it."""
    found: dict[str, Any] = {
        "work": uri(work),
        column("work", label[0]): cell(label[1], label[0]),
        "author": uri(author[0]),
        column("author", author[1]): cell(author[2], author[1]),
    }
    if film:
        found.update(film)
    return found


def film(
    item: str,
    title: tuple[str, str],
    *,
    movie: int | None = None,
    tv: int | None = None,
    year: int | None = None,
    via: str = "work",
) -> dict[str, Any]:
    found: dict[str, Any] = {
        "film": uri(item),
        column("film", title[0]): cell(title[1], title[0]),
        "via": cell(via),
    }
    if movie is not None:
        found["movieId"] = cell(str(movie))
    if tv is not None:
        found["tvId"] = cell(str(tv))
    if year is not None:
        found["year"] = {"type": "literal", "value": str(year)}
    return found


def answer(*rows: dict[str, Any]) -> dict[str, Any]:
    return {"head": {"vars": []}, "results": {"bindings": list(rows)}}


DUNE_ROWS = [
    row("Q190192", ("en", "Dune"), film=film("Q1", ("en", "Dune"), movie=438631, year=2021)),
    row(
        "Q190192",
        ("en", "Dune"),
        film=film("Q2", ("en", "Dune: Part Two"), movie=693134, year=2024),
    ),
    row(
        "Q190192",
        ("de", "Der Wüstenplanet"),
        film=film("Q2", ("de", "Dune: Teil Zwei"), movie=693134),
    ),
]


def test_the_films_of_a_book_by_title_and_author() -> None:
    found, adaptations = parse_adaptations(
        answer(*DUNE_ROWS), title="Dune", authors=("Frank Herbert",)
    )

    assert found is True
    assert [(a.kind, a.tmdb_id, a.year, a.via) for a in adaptations] == [
        ("movie", 438631, 2021, "work"),
        ("movie", 693134, 2024, "work"),
    ]
    assert adaptations[1].names == {"de": "Dune: Teil Zwei", "en": "Dune: Part Two"}
    assert adaptations[0].id == "Q1"


def test_a_series_is_a_series_and_a_film_of_the_whole_series_says_so() -> None:
    rows = [
        row(
            "Q9",
            ("en", "A Game of Thrones"),
            ("Q181677", "en", "George R. R. Martin"),
            film("Q3", ("en", "Game of Thrones"), tv=1399, year=2011, via="series"),
        )
    ]

    _, adaptations = parse_adaptations(
        answer(*rows), title="A Game of Thrones", authors=("George R. R. Martin",)
    )

    assert [(a.kind, a.tmdb_id, a.via) for a in adaptations] == [("series", 1399, "series")]


def test_a_film_that_is_based_on_the_book_directly_wins_over_the_series() -> None:
    both = [
        row("Q9", ("en", "Dune"), film=film("Q1", ("en", "Dune"), movie=1, via="series")),
        row("Q9", ("en", "Dune"), film=film("Q1", ("en", "Dune"), movie=1, via="work")),
    ]

    _, adaptations = parse_adaptations(answer(*both), title="Dune", authors=("Frank Herbert",))

    assert [a.via for a in adaptations] == ["work"]


def test_a_book_of_the_same_title_by_another_author_is_not_this_book() -> None:
    rows = [
        row(
            "Q5",
            ("en", "Dune"),
            ("Q1", "en", "Somebody Else"),
            film("Q8", ("en", "Not Dune"), movie=5),
        )
    ]

    found, adaptations = parse_adaptations(answer(*rows), title="Dune", authors=("Frank Herbert",))

    assert (found, adaptations) == (False, [])


def test_a_book_with_another_title_is_not_this_book() -> None:
    rows = [row("Q5", ("en", "Dune Messiah"), film=film("Q8", ("en", "Children of Dune"), tv=3))]

    found, adaptations = parse_adaptations(answer(*rows), title="Dune", authors=("Frank Herbert",))

    assert (found, adaptations) == (False, [])


def test_the_title_of_the_edition_may_carry_a_subtitle_and_a_german_title_counts() -> None:
    _, adaptations = parse_adaptations(
        answer(*DUNE_ROWS), title="Der Wüstenplanet (Ungekürzt)", authors=("Frank Herbert",)
    )
    assert len(adaptations) == 2
    _, adaptations = parse_adaptations(
        answer(*DUNE_ROWS), title="Dune: Roman", authors=("Frank Herbert",)
    )
    assert len(adaptations) == 2


def test_the_title_as_written_beats_the_title_without_its_subtitle() -> None:
    messiah = row("Q5", ("en", "Dune Messiah"), film=film("Q8", ("en", "Messiah"), movie=77))
    rows = [*DUNE_ROWS, messiah]

    _, adaptations = parse_adaptations(
        answer(*rows), title="Dune: Messiah", authors=("Frank Herbert",)
    )
    assert [a.tmdb_id for a in adaptations] == [77]

    # No book is called "Dune Roman": the subtitle only says what kind of book it is.
    _, adaptations = parse_adaptations(
        answer(*rows), title="Dune: Roman", authors=("Frank Herbert",)
    )
    assert [a.tmdb_id for a in adaptations] == [438631, 693134]
    # Nor is "Dune - Der Wüstenplanet" another book: that is the German title of this one.
    _, adaptations = parse_adaptations(
        answer(*rows), title="Dune - Der Wüstenplanet", authors=("Frank Herbert",)
    )
    assert [a.tmdb_id for a in adaptations] == [438631, 693134]


def test_a_book_with_a_subtitle_of_its_own_is_not_the_book_before_the_colon() -> None:
    # Wikidata knows "Dune" but not "Dune Messiah": the films of Dune are not the book's.
    found, adaptations = parse_adaptations(
        answer(*DUNE_ROWS), title="Dune: Messiah", authors=("Frank Herbert",)
    )

    assert (found, adaptations) == (False, [])


def test_numbers_that_are_no_numbers_do_not_break_the_answer() -> None:
    odd = [
        row("Q190192", ("en", "Dune"), film=film("Q1", ("en", "A"), movie=1)),
        row("Q190192", ("en", "Dune"), film=film("Q2", ("en", "B"), year=2000)),
    ]
    odd[0]["movieId"] = cell("438631²")
    odd[1]["movieId"] = cell("9" * 5000)
    odd[1]["year"] = cell("-0044")

    found, adaptations = parse_adaptations(answer(*odd), title="Dune", authors=("Frank Herbert",))

    assert (found, adaptations) == (True, [])


def test_one_row_may_carry_all_three_languages_of_each_label() -> None:
    both = row("Q190192", ("en", "Dune"), film=film("Q1", ("en", "Dune"), movie=438631, year=2021))
    both["workDe"] = cell("Der Wüstenplanet", "de")
    both["authorEn"] = cell("Frank Herbert", "en")
    both["filmDe"] = cell("Dune", "de")

    found, adaptations = parse_adaptations(
        answer(both), title="Der Wüstenplanet", authors=("Frank Herbert",)
    )

    assert found is True
    assert adaptations[0].names == {"de": "Dune", "en": "Dune"}


def test_a_book_without_films_is_found_with_an_empty_list() -> None:
    found, adaptations = parse_adaptations(
        answer(row("Q190192", ("en", "Dune"))), title="Dune", authors=("Frank Herbert",)
    )

    assert (found, adaptations) == (True, [])


def test_a_film_without_a_tmdb_number_or_a_title_is_left_out() -> None:
    no_number = row("Q1", ("en", "Dune"), film=film("Q8", ("en", "Old film")))
    no_title = row("Q1", ("en", "Dune"), film=film("Q9", ("fr", "Titre"), movie=9))

    _, adaptations = parse_adaptations(
        answer(no_number, no_title), title="Dune", authors=("Frank Herbert",)
    )

    assert adaptations == []


def test_films_come_oldest_first_this_book_before_its_series_and_at_most_twelve() -> None:
    rows = [
        row(
            "Q1",
            ("en", "Dune"),
            film=film(f"Q{100 + n}", ("en", f"Film {n}"), movie=n, year=2000 + n),
        )
        for n in range(1, 16)
    ]
    rows.append(
        row("Q1", ("en", "Dune"), film=film("Q200", ("en", "Old"), tv=7, year=1990, via="series"))
    )

    _, adaptations = parse_adaptations(answer(*rows), title="Dune", authors=("Frank Herbert",))

    assert len(adaptations) == 12
    assert [a.year for a in adaptations] == list(range(2001, 2013))


@pytest.mark.parametrize("payload", [None, [], {"results": None}, {"results": {"bindings": 3}}])
def test_an_answer_of_another_shape_is_refused(payload: object) -> None:
    with pytest.raises(IntegrationResponseError):
        parse_adaptations(payload, title="Dune", authors=("Frank Herbert",))


def test_the_items_of_a_search() -> None:
    payload = {
        "searchinfo": {"search": "Dune"},
        "search": [
            {"id": "Q190192", "label": "Dune", "description": "1965 novel by Frank Herbert"},
            {"id": "Q1", "label": "Dune"},
            {"id": "Q190192"},
            {"id": "P50"},
            "nonsense",
        ],
        "success": 1,
    }

    assert parse_search(payload) == ["Q190192", "Q1"]
    with pytest.raises(IntegrationResponseError):
        parse_search({"success": 1})


class Wikidata:
    """Plays both services and records what was asked."""

    def __init__(self, found: list[str], rows: list[dict[str, Any]]) -> None:
        self.found, self.rows = found, rows
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.host == "www.wikidata.org":
            return httpx.Response(
                200, json={"search": [{"id": item, "label": "x"} for item in self.found]}
            )
        assert request.url.host == "query.wikidata.org"
        return httpx.Response(200, json=answer(*self.rows))


async def test_a_book_is_searched_by_title_then_its_items_are_read_in_one_query() -> None:
    service = Wikidata(["Q190192", "Q7"], DUNE_ROWS)

    async with WikidataAdaptations(transport=httpx.MockTransport(service)) as wikidata:
        adaptations = await wikidata.adaptations_of("Dune", ("Frank Herbert",), "de")

    assert [a.tmdb_id for a in adaptations] == [438631, 693134]
    searches = [r for r in service.requests if r.url.host == "www.wikidata.org"]
    # Once in the language of the edition, once in English.
    assert [(r.url.params["search"], r.url.params["language"]) for r in searches] == [
        ("Dune", "de"),
        ("Dune", "en"),
    ]
    assert all(r.url.params["action"] == "wbsearchentities" for r in searches)
    (sparql,) = [r for r in service.requests if r.url.host == "query.wikidata.org"]
    query = sparql.url.params["query"]
    assert "VALUES ?work { wd:Q190192 wd:Q7 }" in query
    assert "wdt:P144" in query
    # A row is a film of a work, not every combination of labels and publication dates: the
    # labels are columns of their own, the year the earliest one, the rest grouped.
    assert "?workDe" in query and "?authorMul" in query and "?filmEn" in query
    assert "(MIN(?filmYear) AS ?year)" in query
    assert "GROUP BY ?work ?author ?film" in query
    assert sparql.headers["accept"] == "application/sparql-results+json"
    assert sparql.headers["user-agent"].startswith("AudioARR/")


async def test_a_title_with_a_subtitle_is_also_searched_without_it() -> None:
    service = Wikidata(["Q190192"], DUNE_ROWS)

    async with WikidataAdaptations(transport=httpx.MockTransport(service)) as wikidata:
        await wikidata.adaptations_of("Dune: Roman", ("Frank Herbert",), "en")

    searched = [
        r.url.params["search"] for r in service.requests if r.url.host == "www.wikidata.org"
    ]
    assert searched == ["Dune: Roman", "Dune"]


async def test_nothing_found_means_no_second_question() -> None:
    service = Wikidata([], [])

    async with WikidataAdaptations(transport=httpx.MockTransport(service)) as wikidata:
        assert await wikidata.adaptations_of("Unbekannt", ("Wer Auch Immer",), "de") == []

    assert all(r.url.host == "www.wikidata.org" for r in service.requests)


async def test_without_a_title_or_an_author_nobody_is_asked() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("nobody should be asked")

    async with WikidataAdaptations(transport=httpx.MockTransport(handler)) as wikidata:
        assert await wikidata.adaptations_of("", ("Frank Herbert",), "de") == []
        assert await wikidata.adaptations_of("Dune", (), "de") == []


async def test_wikidata_not_answering_is_an_error_of_the_adapter() -> None:
    def busy(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"retry-after": "30"})

    async with WikidataAdaptations(transport=httpx.MockTransport(busy)) as wikidata:
        with pytest.raises(IntegrationUnavailableError):
            await wikidata.adaptations_of("Dune", ("Frank Herbert",), "de")
