"""Audiobookshelf's search standing in for Audible (AP-033)."""

import pytest

from audioarr.core.types import EditionKind, Language
from audioarr.integrations.base import IntegrationError, IntegrationUnavailableError
from audioarr.integrations.library.base import LibrarySearchHit
from audioarr.integrations.metadata.base import (
    Chapter,
    ChapterSet,
    ChapterTimings,
    MetadataProvider,
)
from audioarr.integrations.metadata.fallback import WithLibraryFallback, edition_from_hit

from ...fakes import RAD_2, DownMetadata, FakeLibraryTarget, default_fake


def hit(
    asin: str | None,
    title: str,
    *,
    language: str | None = "German",
    position: str | None = "2",
    abridged: bool | None = False,
) -> LibrarySearchHit:
    return LibrarySearchHit(
        title=title,
        author="Robert Jordan",
        narrator="Detlef Bierstedt, Anna Sprecherin",
        asin=asin,
        series=[("Das Rad der Zeit", position)] if position is not None else [],
        language=language,
        duration_minutes=1234,
        abridged=abridged,
        cover="https://covers.test/x.jpg",
    )


JAGD = hit("B0RAD00002", "Die Jagd beginnt")
JAGD_KURZ = hit("B0RAD0002K", "Die Jagd beginnt", abridged=True)
HUNT = hit("B0HUNT0002", "The Great Hunt", language="English")


def fallback(primary: MetadataProvider, library: FakeLibraryTarget | None) -> WithLibraryFallback:
    return WithLibraryFallback(primary, lambda: library)


async def test_audible_answers_and_audiobookshelf_is_not_asked() -> None:
    library = FakeLibraryTarget()
    provider = fallback(default_fake(), library)

    found = await provider.search("Die Jagd beginnt", language=Language.DE)

    assert [edition.asin for edition in found] == [RAD_2.asin, "B0RAD0002K"]
    assert library.searches == []


async def test_without_audible_the_search_of_audiobookshelf_answers() -> None:
    library = FakeLibraryTarget()
    library.search_hits["audible.de"] = [JAGD_KURZ, HUNT, JAGD, hit(None, "Ohne ASIN")]
    provider = fallback(DownMetadata(), library)

    found = await provider.search("Die Jagd beginnt", language=Language.DE)

    # Unabridged first, English and hits without ASIN left out.
    assert [edition.asin for edition in found] == ["B0RAD00002", "B0RAD0002K"]
    assert library.searches == [("Die Jagd beginnt", None, "audible.de")]
    assert library.closed
    first = found[0]
    assert (first.provider, first.provider_id, first.language) == (
        "audiobookshelf",
        "B0RAD00002",
        Language.DE,
    )
    assert first.narrators == ["Detlef Bierstedt", "Anna Sprecherin"]
    assert [(ref.name, ref.position, ref.provider_id) for ref in first.series] == [
        ("Das Rad der Zeit", "2", None)
    ]
    assert (first.runtime_minutes, first.abridged, first.release_date) == (1234, False, None)


async def test_without_language_both_catalogs_are_asked_german_first() -> None:
    library = FakeLibraryTarget()
    library.search_hits["audible.de"] = [JAGD]
    library.search_hits["audible"] = [HUNT, JAGD]
    provider = fallback(DownMetadata(), library)

    found = await provider.search("Jagd", limit=5)

    assert [edition.asin for edition in found] == ["B0RAD00002", "B0HUNT0002"]
    assert [provider for _, _, provider in library.searches] == ["audible.de", "audible"]


async def test_an_edition_is_found_by_its_asin() -> None:
    library = FakeLibraryTarget()
    library.search_hits["audible"] = [HUNT, JAGD]
    provider = fallback(DownMetadata(), library)

    found = await provider.get_edition("b0rad00002 ", language=Language.EN)

    assert found is not None and found.asin == "B0RAD00002"
    assert found.language is Language.DE  # like Audible: the edition as it is
    assert library.searches == [("B0RAD00002", None, "audible")]
    assert await provider.get_edition("B0NOTHERE0", language=Language.EN) is None


async def test_the_error_of_audible_stays_without_audiobookshelf() -> None:
    unavailable = FakeLibraryTarget()
    unavailable.unreachable = True

    for library in (None, unavailable):
        provider = fallback(DownMetadata(), library)
        with pytest.raises(IntegrationUnavailableError):
            await provider.search("Die Jagd beginnt", language=Language.DE)
        with pytest.raises(IntegrationUnavailableError):
            await provider.get_edition("B0RAD00002")
    # Not an ASIN: nothing to look up.
    with pytest.raises(IntegrationError):
        await fallback(DownMetadata(), FakeLibraryTarget()).get_edition("not-an-asin")


async def test_series_have_no_stand_in() -> None:
    library = FakeLibraryTarget()
    provider = fallback(DownMetadata(), library)

    with pytest.raises(IntegrationUnavailableError):
        await provider.get_series("B0WOTDE000")
    assert library.searches == []


async def test_chapters_with_their_runtime_are_passed_on() -> None:
    primary = default_fake()
    primary.chapter_sets["B0RAD00002"] = ChapterSet(
        provider_id="B0RAD00002",
        chapters=[
            Chapter(title="Prolog", start_ms=0, length_ms=600_000),
            Chapter(title="Die Jagd", start_ms=600_000, length_ms=600_000),
        ],
        runtime_ms=1_200_000,
        intro_ms=2_000,
    )
    provider = fallback(primary, FakeLibraryTarget())

    found = await provider.get_chapter_set("B0RAD00002", language=Language.DE)

    assert isinstance(provider, ChapterTimings)
    assert found is not None
    assert (found.runtime_ms, found.intro_ms, len(found.chapters)) == (1_200_000, 2_000, 2)
    assert await provider.get_chapter_set("B0RAD00001") is None
    with pytest.raises(IntegrationUnavailableError):
        await fallback(DownMetadata(), FakeLibraryTarget()).get_chapter_set("B0RAD00002")


def test_audio_dramas_are_known_by_their_title_only() -> None:
    drama = edition_from_hit(hit("B0DRAMA001", "Die Jagd beginnt (Hörspiel)"))
    reading = edition_from_hit(JAGD)
    unknown = edition_from_hit(hit("B0RAD00009", "Fremd", language="French"))

    assert drama is not None and drama.kind is EditionKind.AUDIO_DRAMA
    assert reading is not None and reading.kind is None
    assert unknown is None
