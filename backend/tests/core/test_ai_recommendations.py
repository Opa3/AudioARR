"""From the model's ideas to catalog entries (UP-27, AP-271)."""

from datetime import UTC, datetime

import pytest

from audioarr.core.ai.recommendations import (
    Idea,
    RecommendationsError,
    _best,
    _find,
    _Profile,
    _resolve_all,
    _title_fits,
)
from audioarr.core.discover.taste import Liked, Taste
from audioarr.core.types import Language
from tests.fakes import RAD_1, DownMetadata, FakeMetadata, edition

WIND = edition(
    "B0WIND0001",
    "Der Name des Windes",
    authors=("Patrick Rothfuss",),
    series=(("Die Königsmörder-Chronik", "1", "B0SERKKC01"),),
)
BOX = edition(
    "B0WINDBOX1",
    "Der Name des Windes",
    authors=("Patrick Rothfuss",),
    series=(("Die Königsmörder-Chronik", "1-2", "B0SERKKC01"),),
)
OTHER_AUTHOR = edition("B0WINDFAKE", "Der Name des Windes", authors=("Anna Autorin",))


def idea(title: str, author: str, **extra: str) -> Idea:
    return Idea(title=title, author=author, reason="Passt.", **extra)


def test_titles_fit_with_and_without_subtitle() -> None:
    long = WIND.model_copy(update={"subtitle": "Die Königsmörder-Chronik. Erster Tag"})

    assert _title_fits(WIND, ["Der Name des Windes"])
    assert _title_fits(WIND, ["der name des windes (ungekürzt)"])
    assert _title_fits(long, ["Der Name des Windes: Die Königsmörder-Chronik. Erster Tag"])
    assert _title_fits(WIND, ["Der Name des Windes: Die Königsmörder-Chronik 1"])
    assert not _title_fits(WIND, ["Der Name"])
    assert not _title_fits(WIND, ["Die Furcht des Weisen"])


def test_the_author_has_to_fit_and_box_sets_come_last() -> None:
    hits = [OTHER_AUTHOR, BOX, WIND]

    assert _best(hits, ["Der Name des Windes"], "Rothfuss", Language.DE) == WIND
    assert _best([BOX], ["Der Name des Windes"], "Patrick Rothfuss", Language.DE) == BOX
    assert _best(hits, ["Der Name des Windes"], "Niemand", Language.DE) is None
    assert _best(hits, ["Der Name des Windes"], "Patrick Rothfuss", Language.EN) is None


async def test_the_original_title_is_tried_second() -> None:
    nebel = edition("B0NEBEL001", "Mistborn: Kinder des Nebels", authors=("Brandon Sanderson",))
    metadata = FakeMetadata(editions=[nebel])

    found = await _find(
        metadata,
        idea("Die Kinder des Nebels", "Brandon Sanderson", original_title="Mistborn"),
        Language.DE,
    )

    assert found == nebel
    assert metadata.calls == [
        "search:Die Kinder des Nebels Brandon Sanderson",
        "search:Mistborn Brandon Sanderson",
    ]


def _profile() -> _Profile:
    return _Profile(taste=Taste([Liked(RAD_1, datetime.now(UTC))]), narrators=[], turned_down=[])


async def test_at_most_two_by_one_author_and_the_count() -> None:
    books = [
        edition(f"B0SAND000{n}", f"Buch {n}", authors=("Brandon Sanderson",)) for n in range(4)
    ]
    metadata = FakeMetadata(editions=[*books, WIND])
    ideas = [idea(f"Buch {n}", "Brandon Sanderson") for n in range(4)]
    ideas.append(idea("Der Name des Windes", "Patrick Rothfuss"))

    picked, unresolved = await _resolve_all(metadata, ideas, _profile(), Language.DE, 12)
    few, _ = await _resolve_all(metadata, ideas, _profile(), Language.DE, 1)

    assert [p.edition.provider_id for p in picked] == ["B0SAND0000", "B0SAND0001", WIND.asin]
    assert unresolved == ["Buch 2", "Buch 3"]
    assert [p.edition.provider_id for p in few] == ["B0SAND0000"]


async def test_audible_down_for_every_idea_is_an_error() -> None:
    with pytest.raises(RecommendationsError, match="Audible"):
        await _resolve_all(
            DownMetadata(), [idea("Der Hobbit", "Tolkien")], _profile(), Language.DE, 12
        )
