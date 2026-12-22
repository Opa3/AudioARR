"""Rows that follow the taste (AP-175): next volumes, failing series, the listening history."""

from datetime import UTC, datetime, timedelta

from audioarr.connections import NotConfiguredError
from audioarr.core.discover.listening import ListeningHistory
from audioarr.core.discover.taste import Liked, Taste, continue_series
from audioarr.core.types import Language
from audioarr.integrations.base import IntegrationError
from audioarr.integrations.library.base import ListeningProgress
from audioarr.integrations.metadata.base import EditionMetadata, SeriesMetadata
from tests.fakes import (
    WOT_DE,
    FakeLibraryTarget,
    FakeMetadata,
    edition,
    rad_der_zeit,
    rad_der_zeit_series,
)

OTHER = "B0OTHER000"
NOW = datetime(2026, 11, 19, 12, 0, tzinfo=UTC)


def _taste(*editions: EditionMetadata) -> Taste:
    """Requests of these editions, the newest first."""
    return Taste([Liked(e, NOW - timedelta(days=i)) for i, e in enumerate(editions)])


def _other(position: str, asin: str) -> EditionMetadata:
    return edition(asin, f"Anderer Band {position}", series=(("Andere Serie", position, OTHER),))


class SeriesDown(FakeMetadata):
    async def get_series(
        self, provider_id: str, *, language: Language | None = None
    ) -> SeriesMetadata | None:
        if provider_id == OTHER:
            raise IntegrationError("Audible antwortet nicht")
        return await super().get_series(provider_id, language=language)


async def test_next_volume_after_the_highest_requested() -> None:
    half = rad_der_zeit("2.5", "Zwischenband", "B0RAD00025")
    fourth = rad_der_zeit("4", "Der Schatten erhebt sich", "B0RAD00004")
    volumes = [
        rad_der_zeit("1", "Eins", "B0RAD00001"),
        rad_der_zeit("2", "Zwei", "B0RAD00002"),
        half,
        rad_der_zeit("3-4", "Sammelband", "B0RADBOX34"),
        fourth,
    ]
    metadata = FakeMetadata(editions=volumes, series=[rad_der_zeit_series(*volumes)])

    found = await continue_series(metadata, _taste(volumes[1], volumes[0]), Language.DE)
    assert [e.provider_id for e in found.editions] == ["B0RAD00025"]

    # Past the last volume there is nothing to continue with.
    done = await continue_series(metadata, _taste(fourth), Language.DE)
    assert done.editions == []


async def test_a_series_the_provider_cannot_load_is_left_out() -> None:
    first, second = rad_der_zeit("1", "Eins", "B0RAD00001"), rad_der_zeit("2", "Zwei", "B0RAD00002")
    metadata = SeriesDown(editions=[first, second], series=[rad_der_zeit_series(first, second)])
    taste = _taste(_other("1", "B0OTHER001"), first)

    found = await continue_series(metadata, taste, Language.DE)

    assert [e.provider_id for e in found.editions] == ["B0RAD00002"]
    assert metadata.calls == [f"series:{WOT_DE}"]


def test_heard_books_count_for_the_taste_but_are_no_request() -> None:
    first, second = rad_der_zeit("1", "Eins", "B0RAD00001"), rad_der_zeit("2", "Zwei", "B0RAD00002")
    taste = Taste(
        [
            Liked(second, NOW, heard=True),
            Liked(first, NOW - timedelta(days=1)),
            Liked(first, NOW - timedelta(days=2), heard=True),
        ]
    )

    assert [e.provider_id for e in taste.books] == ["B0RAD00002", "B0RAD00001"]
    assert [e.provider_id for e in taste.requested] == ["B0RAD00001"]
    assert taste.knows(second)


class _Accounts:
    """Builds the fake client and counts how often it was asked to."""

    def __init__(self, library: FakeLibraryTarget | None) -> None:
        self.library = library
        self.built = 0

    def __call__(self) -> FakeLibraryTarget:
        self.built += 1
        if self.library is None:
            raise NotConfiguredError("Audiobookshelf", ["url", "token"])
        return self.library


async def test_listening_history_is_kept_and_never_fails() -> None:
    library = FakeLibraryTarget()
    library.progress["abs-anna"] = [ListeningProgress(library_item_id="li-1", progress=0.5)]
    accounts = _Accounts(library)
    history = ListeningHistory()

    assert [p.library_item_id for p in await history.of("abs-anna", accounts)] == ["li-1"]
    assert [p.library_item_id for p in await history.of("abs-anna", accounts)] == ["li-1"]
    assert library.progress_calls == ["abs-anna"]
    assert library.closed

    # An unknown account, or Audiobookshelf down: nothing, and not asked again right away.
    assert await history.of("abs-gone", accounts) == []
    library.unreachable = True
    assert await history.of("abs-ben", accounts) == []
    assert await history.of("abs-ben", accounts) == []
    assert library.progress_calls == ["abs-anna", "abs-gone", "abs-ben"]


async def test_listening_history_without_audiobookshelf_asks_again() -> None:
    accounts = _Accounts(None)
    history = ListeningHistory()

    assert await history.of("abs-anna", accounts) == []
    assert await history.of("abs-anna", accounts) == []
    assert accounts.built == 2
