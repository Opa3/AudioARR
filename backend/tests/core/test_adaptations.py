"""What AudioARR remembers of the answers of the knowledge base."""

from audioarr.core.adaptations import (
    FAILED_TTL,
    FOUND_TTL,
    NONE_TTL,
    Adaptations,
)
from audioarr.integrations.base import IntegrationUnavailableError
from audioarr.integrations.knowledge.base import Adaptation
from audioarr.integrations.metadata.cache import TTLCache

DUNE_FILM = Adaptation(
    id="Q1", kind="movie", tmdb_id=438631, names={"en": "Dune"}, year=2021, via="work"
)


class Knowledge:
    def __init__(self, *found: Adaptation, fail: bool = False) -> None:
        self.found = list(found)
        self.fail = fail
        self.asked: list[tuple[str, tuple[str, ...], str | None]] = []

    async def adaptations_of(
        self, title: str, authors: tuple[str, ...], language: str | None
    ) -> list[Adaptation]:
        self.asked.append((title, authors, language))
        if self.fail:
            raise IntegrationUnavailableError("Wikidata: request timed out")
        return self.found

    async def aclose(self) -> None: ...


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def service(knowledge: Knowledge, clock: Clock) -> Adaptations:
    return Adaptations(knowledge, cache=TTLCache(clock=clock))


async def test_found_films_are_kept_for_a_day_and_shared_by_every_edition() -> None:
    knowledge, clock = Knowledge(DUNE_FILM), Clock()
    adaptations = service(knowledge, clock)

    first = await adaptations.of("Dune", ["Frank Herbert"], "de")
    again = await adaptations.of("DUNE", ["Frank Herbert", "Jane Doe - translator"], "de")
    clock.now += FOUND_TTL + 1
    later = await adaptations.of("Dune", ["Frank Herbert"], "de")

    assert (first.state, first.items) == ("found", (DUNE_FILM,))
    assert again == first
    assert later == first
    assert len(knowledge.asked) == 2
    # The translator is not asked about.
    assert knowledge.asked[0][1] == ("Frank Herbert",)


async def test_none_is_kept_for_six_hours_and_a_failure_for_five_minutes() -> None:
    knowledge, clock = Knowledge(), Clock()
    adaptations = service(knowledge, clock)

    assert (await adaptations.of("Dune", ["Frank Herbert"], "de")).state == "none"
    clock.now += NONE_TTL - 1
    await adaptations.of("Dune", ["Frank Herbert"], "de")
    assert len(knowledge.asked) == 1

    knowledge.fail = True
    clock.now += 2
    failed = await adaptations.of("Dune", ["Frank Herbert"], "de")
    assert failed.state == "unavailable"
    await adaptations.of("Dune", ["Frank Herbert"], "de")
    assert len(knowledge.asked) == 2

    knowledge.fail, knowledge.found = False, [DUNE_FILM]
    clock.now += FAILED_TTL + 1
    assert (await adaptations.of("Dune", ["Frank Herbert"], "de")).state == "found"


async def test_a_book_in_another_language_is_its_own_question() -> None:
    knowledge = Knowledge(DUNE_FILM)
    adaptations = Adaptations(knowledge)

    await adaptations.of("Dune", ["Frank Herbert"], "de")
    await adaptations.of("Dune", ["Frank Herbert"], "en")

    assert len(knowledge.asked) == 2


async def test_without_a_title_or_an_author_nobody_is_asked() -> None:
    knowledge = Knowledge(DUNE_FILM)
    adaptations = Adaptations(knowledge)

    assert (await adaptations.of("", ["Frank Herbert"], "de")).state == "none"
    assert (await adaptations.of("Dune", [], "de")).state == "none"
    assert (await adaptations.of("Dune", ["Jane Doe - translator"], "de")).state == "none"
    assert knowledge.asked == []


async def test_forgetting_asks_again() -> None:
    knowledge = Knowledge(DUNE_FILM)
    adaptations = Adaptations(knowledge)

    await adaptations.of("Dune", ["Frank Herbert"], "de")
    adaptations.forget()
    await adaptations.of("Dune", ["Frank Herbert"], "de")

    assert len(knowledge.asked) == 2
