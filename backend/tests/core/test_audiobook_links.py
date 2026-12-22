"""Which audiobook is the book that another app names by title and author."""

import pytest

from audioarr.core.audiobook_links import find_audiobook
from audioarr.core.types import Language
from audioarr.integrations.base import IntegrationUnavailableError
from audioarr.integrations.metadata.base import EditionMetadata
from tests.fakes import FakeMetadata, edition

HERBERT = ("Frank Herbert",)
DUNE_DE = edition("B0DUNEDE01", "Der Wüstenplanet", authors=HERBERT, language=Language.DE)
DUNE_EN = edition("B0DUNEEN01", "Dune", authors=HERBERT, language=Language.EN)
TITLES = ["Der Wüstenplanet", "Dune"]


def catalogue(*editions: EditionMetadata) -> FakeMetadata:
    return FakeMetadata(editions=list(editions))


async def test_the_book_is_found_by_either_of_its_titles_in_the_preferred_language() -> None:
    metadata = catalogue(DUNE_EN, DUNE_DE)

    german = await find_audiobook(metadata, TITLES, HERBERT, preferred=Language.DE)
    english = await find_audiobook(metadata, TITLES, HERBERT, preferred=Language.EN)

    assert german is not None and german.provider_id == "B0DUNEDE01"
    assert english is not None and english.provider_id == "B0DUNEEN01"


async def test_a_book_of_another_author_or_another_title_is_not_the_book() -> None:
    other_author = edition("B0BRIAN001", "Dune", authors=("Brian Herbert",), language=Language.EN)
    messiah = edition("B0MESSIAH1", "Dune Messiah", authors=HERBERT, language=Language.EN)

    found = await find_audiobook(
        catalogue(other_author, messiah), TITLES, HERBERT, preferred=Language.DE
    )

    assert found is None


async def test_translators_and_editors_do_not_make_a_book_theirs() -> None:
    translated = edition(
        "B0TRANSL01", "Dune", authors=("Somebody Else", "Frank Herbert - translator")
    )

    found = await find_audiobook(catalogue(translated), TITLES, HERBERT, preferred=Language.DE)

    assert found is None


async def test_unabridged_comes_before_abridged_in_the_same_language() -> None:
    abridged = edition("B0ABRIDGED", "Dune", authors=HERBERT, language=Language.EN, abridged=True)
    full = edition("B0UNABR001", "Dune", authors=HERBERT, language=Language.EN, abridged=False)

    found = await find_audiobook(catalogue(abridged, full), TITLES, HERBERT, preferred=Language.DE)

    assert found is not None and found.provider_id == "B0UNABR001"


async def test_the_title_as_written_beats_the_title_with_a_subtitle_that_adds_nothing() -> None:
    novel = edition("B0NOVEL001", "Dune: Roman", authors=HERBERT, language=Language.DE)

    only_novel = await find_audiobook(catalogue(novel), ["Dune"], HERBERT, preferred=Language.DE)
    both = await find_audiobook(catalogue(novel, DUNE_EN), ["Dune"], HERBERT, preferred=Language.DE)

    # With nothing better, "Dune: Roman" is the book: the subtitle only says what it is ...
    assert only_novel is not None and only_novel.provider_id == "B0NOVEL001"
    # ... but a book that is called exactly that comes first.
    assert both is not None and both.provider_id == "B0DUNEEN01"


async def test_another_volume_with_a_subtitle_of_its_own_is_not_the_book() -> None:
    messiah = edition("B0SUBTITLE", "Dune: Messiah", authors=HERBERT, language=Language.EN)
    sibling = edition(
        "B0PERCY002", "Percy Jackson - Im Bann des Zyklopen", authors=("Rick Riordan",)
    )

    assert await find_audiobook(catalogue(messiah), ["Dune"], HERBERT, preferred=None) is None
    assert (
        await find_audiobook(
            catalogue(sibling),
            ["Percy Jackson - Diebe im Olymp"],
            ("Rick Riordan",),
            preferred=None,
        )
        is None
    )


@pytest.mark.parametrize(
    ("titles", "authors"),
    [([], HERBERT), (["Dune"], ()), (["  "], HERBERT), (["Dune"], ("X - translator",))],
)
async def test_nothing_is_asked_without_a_title_and_an_author(
    titles: list[str], authors: tuple[str, ...]
) -> None:
    metadata = catalogue(DUNE_EN)

    assert await find_audiobook(metadata, titles, authors, preferred=None) is None
    assert metadata.calls == []


async def test_the_search_names_the_title_and_the_first_author() -> None:
    metadata = catalogue(DUNE_DE)

    await find_audiobook(metadata, ["Der Wüstenplanet", "Dune", "dune"], HERBERT, preferred=None)

    # Titles that differ only in case, article or punctuation are asked once.
    assert metadata.calls == ["search:Der Wüstenplanet Frank Herbert", "search:Dune Frank Herbert"]


async def test_a_failing_catalogue_raises() -> None:
    class Down(FakeMetadata):
        async def search(
            self, query: str, *, language: Language | None = None, limit: int = 20
        ) -> list[EditionMetadata]:
            raise IntegrationUnavailableError("Audible is down")

    with pytest.raises(IntegrationUnavailableError):
        await find_audiobook(Down(), TITLES, HERBERT, preferred=None)
