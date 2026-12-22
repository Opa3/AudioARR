from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.catalog import add_edition
from audioarr.core.crypto import SecretCipher
from audioarr.core.search import (
    ABRIDGED_KEY,
    INDEXER_BLOCKED_MAX_WAIT,
    INDEXER_BLOCKED_WAIT,
    SearchBudget,
    SearchError,
    SearchLimitReachedError,
    best_release,
    blocked_wait,
    load_wish,
    search_queries,
    search_wish,
    wanted_book,
)
from audioarr.core.settings import SearchSettings
from audioarr.core.wishes import WishOptions, wish_book, wish_series
from audioarr.db.models import Book, Release, Series, WishVersion
from audioarr.integrations.base import IntegrationRateLimitError

from ..fakes import RAD_2, RAD_2_ABRIDGED, FakeIndexer, mam_hit


@pytest.fixture
def cipher(tmp_path: Path) -> SecretCipher:
    return SecretCipher.load_or_create(tmp_path / "secret.key")


async def _wish_for(session: AsyncSession) -> int:
    await add_edition(session, RAD_2_ABRIDGED)
    edition = await add_edition(session, RAD_2)
    book = await session.get(Book, edition.book_id)
    assert book is not None
    wish = await wish_book(session, book)
    await session.commit()
    return wish.id


GOOD = mam_hit("Die Jagd beginnt by Robert Jordan [GER / M4B]", freeleech=True)
MP3 = mam_hit("Die Jagd beginnt by Robert Jordan [GER / MP3]", filetypes=("mp3",))
OTHER = mam_hit("Der Drache wiedergeboren by Robert Jordan [GER / M4B]")


async def test_wanted_book_comes_from_the_catalog(session: AsyncSession) -> None:
    wish = await load_wish(session, await _wish_for(session))
    assert wish is not None

    wanted = wanted_book(wish)

    assert wanted.title == "Die Jagd beginnt"
    assert wanted.authors == ("Robert Jordan",)
    assert (wanted.series, wanted.position) == ("Das Rad der Zeit", "2")
    assert wanted.asins == {"B0RAD00002", "B0RAD0002K"}
    assert wanted.runtime_minutes == 900
    assert search_queries(wanted) == ["Die Jagd beginnt Robert Jordan", "Die Jagd beginnt"]


async def test_search_scores_and_stores_hits(session: AsyncSession, cipher: SecretCipher) -> None:
    wish = await load_wish(session, await _wish_for(session))
    assert wish is not None
    indexer = FakeIndexer({"Die Jagd beginnt Robert Jordan": [MP3, OTHER, GOOD]})

    releases = await search_wish(
        session, wish, indexer, cipher=cipher, settings=SearchSettings(), budget=SearchBudget()
    )
    await session.commit()

    assert [release.title for release in releases] == [GOOD.title, MP3.title, OTHER.title]
    assert best_release(releases) is releases[0]
    assert releases[0].book_id == wish.book_id
    assert releases[2].rejections == ["Titel passt nicht"]
    assert releases[2].book_id is None
    assert wish.last_searched_at is not None
    stored = releases[0].download_url_encrypted
    assert stored is not None and "secret-key" not in stored
    assert cipher.decrypt(stored) == GOOD.download_url
    assert "download_url" not in releases[0].attributes


async def test_second_search_updates_instead_of_duplicating(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    wish = await load_wish(session, await _wish_for(session))
    assert wish is not None
    indexer = FakeIndexer({"Die Jagd beginnt Robert Jordan": [GOOD]})
    budget = SearchBudget()

    await search_wish(
        session, wish, indexer, cipher=cipher, settings=SearchSettings(), budget=budget
    )
    indexer.hits["Die Jagd beginnt Robert Jordan"] = [GOOD.model_copy(update={"seeders": 40})]
    await search_wish(
        session, wish, indexer, cipher=cipher, settings=SearchSettings(), budget=budget
    )
    await session.commit()

    rows = (await session.scalars(select(Release))).all()
    assert len(rows) == 1
    assert rows[0].seeders == 40


async def test_title_alone_is_tried_when_nothing_is_found(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    wish = await load_wish(session, await _wish_for(session))
    assert wish is not None
    indexer = FakeIndexer({"Die Jagd beginnt": [GOOD]})

    releases = await search_wish(
        session, wish, indexer, cipher=cipher, settings=SearchSettings(), budget=SearchBudget()
    )

    assert indexer.queries == ["Die Jagd beginnt Robert Jordan", "Die Jagd beginnt"]
    assert len(releases) == 1


async def test_own_query_replaces_the_generated_ones(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    wish = await load_wish(session, await _wish_for(session))
    assert wish is not None
    indexer = FakeIndexer()

    await search_wish(
        session,
        wish,
        indexer,
        cipher=cipher,
        settings=SearchSettings(),
        budget=SearchBudget(),
        query="Jordan Jagd",
    )

    assert indexer.queries == ["Jordan Jagd"]


async def test_budget_limits_searches_per_hour() -> None:
    now = [0.0]
    budget = SearchBudget(clock=lambda: now[0])

    budget.take(2)
    budget.take(2)
    with pytest.raises(SearchLimitReachedError) as error:
        budget.take(2)
    assert error.value.retry_after_seconds == 3600

    now[0] = 3600.0
    budget.take(2)


async def test_series_wishes_are_not_searched(session: AsyncSession) -> None:
    edition = await add_edition(session, RAD_2)
    book = await session.get(Book, edition.book_id)
    assert book is not None
    series = await session.scalar(select(Series))
    assert series is not None
    result = await wish_series(session, series)
    await session.commit()
    wish = await load_wish(session, result.wish.id)
    assert wish is not None

    with pytest.raises(SearchError):
        wanted_book(wish)


def _refusal(retry_after: timedelta | None = timedelta(minutes=5)) -> IntegrationRateLimitError:
    return IntegrationRateLimitError(
        "Prowlarr hat MAM gesperrt", status_code=429, retry_after=retry_after
    )


@pytest.mark.parametrize(
    ("retry_after", "wait"),
    [
        (timedelta(minutes=42), timedelta(minutes=42)),
        (None, INDEXER_BLOCKED_WAIT),
        (timedelta(seconds=3), timedelta(minutes=1)),
        (timedelta(days=2), INDEXER_BLOCKED_MAX_WAIT),
    ],
)
def test_blocked_wait_is_bounded(retry_after: timedelta | None, wait: timedelta) -> None:
    assert blocked_wait(retry_after) == wait


def test_budget_remembers_a_refusal_until_its_wait_is_over() -> None:
    now = [0.0]
    budget = SearchBudget(clock=lambda: now[0])
    assert budget.blocked() is None

    assert budget.note_blocked(_refusal()) == timedelta(minutes=5)
    now[0] = 60.0
    blocked = budget.blocked()

    assert blocked is not None
    assert str(blocked) == "Prowlarr hat MAM gesperrt"
    assert blocked.retry_after == timedelta(minutes=4)
    now[0] = 300.0
    assert budget.blocked() is None


async def test_budget_spaces_automatic_searches() -> None:
    now = [0.0]
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)
        now[0] += seconds

    budget = SearchBudget(clock=lambda: now[0], automatic_gap=10, sleep=sleep)
    await budget.pace()  # nothing searched yet
    budget.take(30)
    now[0] = 4.0
    await budget.pace()
    budget.take(30)
    now[0] = 30.0
    await budget.pace()

    assert slept == [6.0]


async def test_automatic_search_does_not_ask_a_blocked_indexer(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    wish = await load_wish(session, await _wish_for(session))
    assert wish is not None
    indexer = FakeIndexer({"Die Jagd beginnt Robert Jordan": [GOOD]})
    indexer.error = _refusal()
    now = [0.0]
    budget = SearchBudget(clock=lambda: now[0])
    settings = SearchSettings(max_searches_per_hour=2)

    with pytest.raises(IntegrationRateLimitError):
        await search_wish(session, wish, indexer, cipher=cipher, settings=settings, budget=budget)
    indexer.error = None
    now[0] = 120.0
    with pytest.raises(IntegrationRateLimitError) as error:
        await search_wish(session, wish, indexer, cipher=cipher, settings=settings, budget=budget)

    # The first refusal ends the search; the second search does not ask and counts nothing.
    assert indexer.queries == ["Die Jagd beginnt Robert Jordan"]
    assert error.value.retry_after == timedelta(minutes=3)
    budget.take(2)


async def test_interactive_search_asks_again_and_lifts_the_block(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    wish = await load_wish(session, await _wish_for(session))
    assert wish is not None
    indexer = FakeIndexer({"Die Jagd beginnt Robert Jordan": [GOOD]})
    budget = SearchBudget()
    budget.note_blocked(_refusal())

    releases = await search_wish(
        session,
        wish,
        indexer,
        cipher=cipher,
        settings=SearchSettings(),
        budget=budget,
        interactive=True,
    )

    assert [release.title for release in releases] == [GOOD.title]
    assert budget.blocked() is None


async def test_the_search_follows_what_was_chosen_with_the_request(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    await add_edition(session, RAD_2_ABRIDGED)
    edition = await add_edition(session, RAD_2)
    book = await session.get(Book, edition.book_id)
    assert book is not None
    created = await wish_book(
        session,
        book,
        options=WishOptions(version=WishVersion.ABRIDGED, narrator="Helmut Krauss"),
    )
    await session.commit()
    wish = await load_wish(session, created.id)
    assert wish is not None
    abridged = mam_hit("Die Jagd beginnt (gekürzt) by Robert Jordan [GER / M4B]", guid="short")
    indexer = FakeIndexer({"Die Jagd beginnt Robert Jordan": [GOOD, abridged]})

    wanted = wanted_book(wish)
    releases = await search_wish(
        session, wish, indexer, cipher=cipher, settings=SearchSettings(), budget=SearchBudget()
    )

    assert (wanted.version, wanted.wished_narrator) == (WishVersion.ABRIDGED, "Helmut Krauss")
    # The size is checked against the abridged edition, not the 15 hours of the whole book.
    assert wanted.runtime_minutes == 300
    best = best_release(releases)
    assert best is not None and best.guid == "short"
    whole = next(release for release in releases if release.guid != "short")
    assert whole.rejections == ["Nicht als gekürzt gekennzeichnet, gewünscht ist gekürzt"]


async def test_a_hit_turned_away_only_for_being_abridged_is_marked(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    wish = await load_wish(session, await _wish_for(session))
    assert wish is not None
    abridged = mam_hit("Die Jagd beginnt (gekürzt) by Robert Jordan [GER / M4B]", guid="short")
    wrong = mam_hit("Der Drache wiedergeboren (gekürzt) by Robert Jordan [GER / M4B]", guid="other")
    indexer = FakeIndexer({"Die Jagd beginnt Robert Jordan": [abridged, wrong]})

    releases = await search_wish(
        session, wish, indexer, cipher=cipher, settings=SearchSettings(), budget=SearchBudget()
    )

    short = next(release for release in releases if release.guid == "short")
    other = next(release for release in releases if release.guid == "other")
    assert short.rejections and best_release(releases) is None
    # "Gekürzt ist auch okay" would take it: AudioARR may ask the person (core/questions.py).
    assert short.attributes[ABRIDGED_KEY] is True
    assert ABRIDGED_KEY not in other.attributes  # the wrong book is no question

    # The person said "Nein, lieber warten": nothing to ask any more.
    wish.wanted_version = WishVersion.UNABRIDGED
    again = await search_wish(
        session, wish, indexer, cipher=cipher, settings=SearchSettings(), budget=SearchBudget()
    )
    assert all(ABRIDGED_KEY not in release.attributes for release in again)
