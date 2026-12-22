"""The search of a wish falls back to the other language (general.fallback_language, or the
own one of whoever asked)."""

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.connections import Adapters
from audioarr.core.ai import AiService
from audioarr.core.catalog import add_edition
from audioarr.core.crypto import SecretCipher
from audioarr.core.downloads import MISSING_GRACE
from audioarr.core.language_fallback import accept_fallback
from audioarr.core.questions import IN_LIBRARY_MESSAGE
from audioarr.core.search import FALLBACK_KEY, SearchBudget
from audioarr.core.settings import AiSettings, SettingsStore
from audioarr.core.types import FallbackLanguage, Language
from audioarr.core.wishes import wish_book
from audioarr.db.base import utcnow
from audioarr.db.models import (
    Book,
    FallbackState,
    HistoryEvent,
    LibraryItem,
    QuestionReason,
    Release,
    User,
    Wish,
    WishQuestion,
    WishStatus,
)
from audioarr.integrations.ai.base import AiClient
from audioarr.integrations.metadata.base import EditionMetadata
from audioarr.jobs import JobQueue, JobRegistry
from audioarr.jobs.pipeline import POLL_DOWNLOADS, SEARCH_WISH, WishPipeline
from audioarr.jobs.registry import JobContext

from .fakes import (
    DownMetadata,
    FakeAdapters,
    FakeAiClient,
    FakeIndexer,
    FakeMetadata,
    edition,
    mam_hit,
)

type Sessions = async_sessionmaker[AsyncSession]

HERBERT = ("Frank Herbert",)
WEIR = ("Andy Weir",)
DUNE_DE = edition("B0DUNEDE01", "Dune", authors=HERBERT)
DUNE_EN = edition("B0DUNEEN01", "Dune", authors=HERBERT, language=Language.EN)
MARSIANER = edition("B0MARSDE01", "Der Marsianer", authors=WEIR)
MARTIAN = edition("B0MARSEN01", "The Martian", authors=WEIR, language=Language.EN)
SAME_TITLE = edition("B0MARSEN02", "Der Marsianer", authors=WEIR, language=Language.EN)

DUNE_QUERY = "Dune Frank Herbert"
GERMAN = mam_hit("Dune by Frank Herbert [GER / M4B]", authors=HERBERT, freeleech=True)
ENGLISH = mam_hit("Dune by Frank Herbert [ENG / M4B]", authors=HERBERT, language="en")
# Nothing says which language it is: a possible hit for a person to judge.
UNCLEAR = mam_hit("Dune by Frank Herbert", authors=HERBERT).model_copy(
    update={
        "attributes": {
            "source": "myanonamouse",
            "book_title": "Dune",
            "authors": ["Frank Herbert"],
            "filetypes": ["m4b"],
        }
    }
)
MARTIAN_HIT = mam_hit("The Martian by Andy Weir [ENG / M4B]", authors=WEIR, language="en")

SUGGESTION = "Vorschlag: auf die englische Ausgabe „The Martian“ ausweichen."


class Clock:
    def __init__(self) -> None:
        self.now = utcnow()

    def __call__(self) -> datetime:
        return self.now

    def advance(self, span: timedelta) -> None:
        self.now += span


@pytest.fixture
def cipher(tmp_path: Path) -> SecretCipher:
    return SecretCipher.load_or_create(tmp_path / "secret.key")


@pytest.fixture
async def store(session_factory: Sessions, cipher: SecretCipher) -> SettingsStore:
    settings_store = SettingsStore(session_factory, cipher)
    await settings_store.load()
    await settings_store.update("prowlarr", {"url": "http://prowlarr.test", "api_key": "k"})
    await settings_store.update("qbittorrent", {"url": "http://qbittorrent.test:8080"})
    await settings_store.update("general", {"fallback_language": "en"})
    return settings_store


@pytest.fixture
def adapters() -> FakeAdapters:
    return FakeAdapters(FakeIndexer({DUNE_QUERY: [ENGLISH]}))


@pytest.fixture
def metadata() -> FakeMetadata:
    return FakeMetadata([DUNE_DE, DUNE_EN, MARSIANER, MARTIAN])


@pytest.fixture
def clock() -> Clock:
    return Clock()


class Setup:
    """A pipeline whose Audible and language model the test may swap."""

    def __init__(
        self,
        session_factory: Sessions,
        store: SettingsStore,
        adapters: FakeAdapters,
        cipher: SecretCipher,
        metadata: FakeMetadata,
        clock: Clock,
    ) -> None:
        self.metadata = metadata
        self.ai: AiService | None = None
        self._sessions = session_factory
        self._store = store
        registry = JobRegistry()
        self.pipeline = WishPipeline(
            session_factory=session_factory,
            settings_store=store,
            adapters=cast(Adapters, adapters),
            cipher=cipher,
            # No pause between automatic searches: tests search several times in a row.
            budget=SearchBudget(automatic_gap=0),
            queue=JobQueue(session_factory, registry),
            clock=clock,
            metadata=lambda: self.metadata,
            ai=lambda: self.ai,
        )
        self.pipeline.register(registry)

    async def use_ai(self, client: FakeAiClient) -> FakeAiClient:
        await self._store.update(
            "ai", {"provider": "anthropic", "anthropic_api_key": "sk-ant-test-key-1"}
        )

        def build(_settings: AiSettings) -> AiClient:
            return client

        self.ai = AiService(
            session_factory=self._sessions, settings_store=self._store, client_factory=build
        )
        return client

    async def search(self, wish_id: int) -> Any:
        context = JobContext(
            job_id=1, kind=SEARCH_WISH, payload={"wish_id": wish_id}, attempt=1, max_attempts=4
        )
        return await self.pipeline.search_wish(context)

    async def poll(self) -> Any:
        context = JobContext(job_id=2, kind=POLL_DOWNLOADS, payload={}, attempt=1, max_attempts=1)
        return await self.pipeline.poll_downloads(context)


@pytest.fixture
def setup(
    session_factory: Sessions,
    store: SettingsStore,
    adapters: FakeAdapters,
    cipher: SecretCipher,
    metadata: FakeMetadata,
    clock: Clock,
) -> Setup:
    return Setup(session_factory, store, adapters, cipher, metadata, clock)


async def _wish(
    session_factory: Sessions, wished: EditionMetadata = DUNE_DE, *, by: str | None = None
) -> int:
    async with session_factory() as session:
        added = await add_edition(session, wished)
        book = await session.get(Book, added.book_id)
        assert book is not None
        wish = await wish_book(session, book, requested_by=by)
        await session.commit()
        return wish.id


async def _person(session_factory: Sessions, login: str, fallback: FallbackLanguage) -> None:
    async with session_factory() as session:
        session.add(User(login=login, fallback_language=fallback))
        await session.commit()


async def _get(session_factory: Sessions, wish_id: int) -> Wish:
    async with session_factory() as session:
        wish = await session.get(Wish, wish_id)
        assert wish is not None
        return wish


async def _book(session_factory: Sessions, asin_title: str, language: Language) -> Book:
    async with session_factory() as session:
        book = await session.scalar(
            select(Book).where(Book.title == asin_title, Book.language == language)
        )
        assert book is not None
        return book


async def _events(session_factory: Sessions) -> list[str]:
    async with session_factory() as session:
        events = await session.scalars(
            select(HistoryEvent)
            .where(HistoryEvent.event_type.startswith("wish.f"))
            .order_by(HistoryEvent.id)
        )
        return [event.event_type for event in events]


async def _releases(session_factory: Sessions, wish_id: int) -> list[Release]:
    async with session_factory() as session:
        found = await session.scalars(
            select(Release).where(Release.wish_id == wish_id).order_by(Release.id)
        )
        return list(found)


def _named(title: str) -> FakeAiClient:
    return FakeAiClient.json(
        {
            "found": True,
            "title": title,
            "author": "Andy Weir",
            "same_volume": True,
            "confidence": "high",
            "reason": "Übersetzung des englischen Originals.",
        }
    )


async def test_the_english_edition_is_downloaded_when_the_german_one_finds_nothing(
    setup: Setup, session_factory: Sessions, adapters: FakeAdapters
) -> None:
    wish_id = await _wish(session_factory)
    german = (await _get(session_factory, wish_id)).book_id

    result = await setup.search(wish_id)

    assert result["grabbed"] is not None
    assert len(adapters.fake_client.added) == 1
    wish = await _get(session_factory, wish_id)
    english = await _book(session_factory, "Dune", Language.EN)
    assert wish.status is WishStatus.DOWNLOADING
    assert (wish.book_id, wish.language) == (english.id, Language.EN)
    assert wish.preferred_book_id == german
    assert await _events(session_factory) == ["wish.fallback_found", "wish.fell_back"]
    # Both books share the search text: Prowlarr is asked once, Audible once.
    assert adapters.fake_indexer.queries == [DUNE_QUERY]
    assert setup.metadata.calls == [f"search:{DUNE_QUERY}"]
    [release] = await _releases(session_factory, wish_id)
    assert release.book_id == english.id
    assert release.attributes[FALLBACK_KEY] == {"book_id": english.id, "language": "en"}


async def test_a_german_release_is_taken_without_looking_for_the_english_edition(
    setup: Setup, session_factory: Sessions, adapters: FakeAdapters
) -> None:
    adapters.fake_indexer.hits[DUNE_QUERY] = [ENGLISH, GERMAN]
    wish_id = await _wish(session_factory)
    german = (await _get(session_factory, wish_id)).book_id

    result = await setup.search(wish_id)

    assert result["grabbed"] is not None
    wish = await _get(session_factory, wish_id)
    assert (wish.book_id, wish.language, wish.preferred_book_id) == (german, Language.DE, None)
    assert wish.fallback_state is None
    assert setup.metadata.calls == []
    [added] = adapters.fake_client.added
    assert added.source == GERMAN.download_url


async def test_without_a_fallback_language_only_the_wished_book_is_searched(
    setup: Setup, session_factory: Sessions, adapters: FakeAdapters, store: SettingsStore
) -> None:
    await store.update("general", {"fallback_language": "none"})
    wish_id = await _wish(session_factory)

    result = await setup.search(wish_id)

    assert result == {"releases": 1, "accepted": 0}
    wish = await _get(session_factory, wish_id)
    assert wish.status is WishStatus.NOT_FOUND
    assert wish.status_message == "Kein passendes Release gefunden, es wird später erneut gesucht"
    assert setup.metadata.calls == []
    assert adapters.fake_client.added == []


async def test_an_own_fallback_language_applies_to_the_own_wishes_only(
    setup: Setup, session_factory: Sessions, adapters: FakeAdapters, store: SettingsStore
) -> None:
    # In general wishes stay with their book. Mia said for herself: English, if need be.
    await store.update("general", {"fallback_language": "none"})
    await _person(session_factory, "mia", FallbackLanguage.EN)
    hers = await _wish(session_factory, by="mia")

    assert await setup.search(hers) == {"grabbed": 1}

    wish = await _get(session_factory, hers)
    assert wish.status is WishStatus.DOWNLOADING
    assert wish.language is Language.EN
    assert wish.preferred_book_id is not None
    [added] = adapters.fake_client.added
    assert added.source == ENGLISH.download_url


async def test_someone_who_wants_no_fallback_keeps_the_wished_book(
    setup: Setup, session_factory: Sessions, adapters: FakeAdapters
) -> None:
    # In general wishes fall back to English (the fixture). Jonas does not want that.
    await _person(session_factory, "jonas", FallbackLanguage.NONE)
    wish_id = await _wish(session_factory, by="jonas")

    assert await setup.search(wish_id) == {"releases": 1, "accepted": 0}

    wish = await _get(session_factory, wish_id)
    assert wish.status is WishStatus.NOT_FOUND
    assert (wish.language, wish.preferred_book_id) == (Language.DE, None)
    assert setup.metadata.calls == []
    assert adapters.fake_client.added == []


async def test_without_automatic_downloads_the_english_hit_waits_for_a_pick(
    setup: Setup, session_factory: Sessions, adapters: FakeAdapters, store: SettingsStore
) -> None:
    await store.update("search", {"automatic": False})
    wish_id = await _wish(session_factory)
    german = (await _get(session_factory, wish_id)).book_id

    await setup.search(wish_id)

    wish = await _get(session_factory, wish_id)
    assert wish.status is WishStatus.NOT_FOUND
    assert wish.status_message == (
        "Passendes Release der englischen Ausgabe „Dune“ gefunden, automatisches Laden ist aus"
    )
    # The wish turns English only with the download.
    assert (wish.book_id, wish.preferred_book_id) == (german, None)
    assert adapters.fake_client.added == []


async def test_possible_german_hits_are_judged_before_the_english_edition_is_taken(
    setup: Setup, session_factory: Sessions, adapters: FakeAdapters
) -> None:
    adapters.fake_indexer.hits[DUNE_QUERY] = [UNCLEAR, ENGLISH]
    wish_id = await _wish(session_factory)

    result = await setup.search(wish_id)

    assert result == {"releases": 2, "accepted": 1}
    wish = await _get(session_factory, wish_id)
    assert wish.status is WishStatus.NOT_FOUND
    assert wish.status_message is not None
    assert wish.status_message.startswith("1 mögliche Treffer, keiner sicher zugeordnet")
    assert wish.status_message.endswith(
        "Für die englische Ausgabe „Dune“ gibt es ein passendes Release."
    )
    assert adapters.fake_client.added == []
    by_title = {release.title: release for release in await _releases(session_factory, wish_id)}
    assert FALLBACK_KEY not in by_title[UNCLEAR.title].attributes
    assert FALLBACK_KEY in by_title[ENGLISH.title].attributes


async def test_a_title_named_by_the_model_waits_until_a_person_accepts_it(
    setup: Setup, session_factory: Sessions, adapters: FakeAdapters
) -> None:
    adapters.fake_indexer.hits = {"The Martian Andy Weir": [MARTIAN_HIT]}
    fake = await setup.use_ai(_named("The Martian"))
    wish_id = await _wish(session_factory, MARSIANER)

    result = await setup.search(wish_id)

    assert result == {"releases": 0, "accepted": 0}
    wish = await _get(session_factory, wish_id)
    english = await _book(session_factory, "The Martian", Language.EN)
    assert wish.status is WishStatus.NOT_FOUND
    assert wish.status_message == (
        f"Kein passendes Release gefunden, es wird später erneut gesucht. {SUGGESTION}"
    )
    assert (wish.fallback_book_id, wish.fallback_state) == (english.id, FallbackState.SUGGESTED)
    # Nothing was searched or downloaded for the suggestion.
    assert "The Martian Andy Weir" not in adapters.fake_indexer.queries
    assert adapters.fake_client.added == []

    # The next search neither asks the model again nor takes the suggestion.
    await setup.search(wish_id)
    assert len(fake.asked) == 1
    assert adapters.fake_client.added == []

    async with session_factory() as session:
        stored = await session.get(Wish, wish_id)
        assert stored is not None
        await accept_fallback(session, stored, by="alex")
        await session.commit()

    result = await setup.search(wish_id)

    assert result["grabbed"] is not None
    wish = await _get(session_factory, wish_id)
    assert (wish.book_id, wish.language) == (english.id, Language.EN)
    assert wish.status is WishStatus.DOWNLOADING
    assert len(fake.asked) == 1
    assert await _events(session_factory) == [
        "wish.fallback_found",
        "wish.fallback_accepted",
        "wish.fell_back",
    ]


async def test_an_unknown_counterpart_is_not_looked_up_with_every_search(
    setup: Setup, session_factory: Sessions, adapters: FakeAdapters, clock: Clock
) -> None:
    adapters.fake_indexer.hits = {}
    setup.metadata = FakeMetadata([MARSIANER])
    wish_id = await _wish(session_factory, MARSIANER)

    await setup.search(wish_id)
    await setup.search(wish_id)

    wish = await _get(session_factory, wish_id)
    assert wish.fallback_state is FallbackState.UNKNOWN
    assert wish.status_message == "Kein passendes Release gefunden, es wird später erneut gesucht"
    assert len(setup.metadata.calls) == 1

    # Audible lists the edition some day: found after the waiting time.
    setup.metadata = FakeMetadata([MARSIANER, SAME_TITLE])
    clock.advance(timedelta(days=31))
    await setup.search(wish_id)

    wish = await _get(session_factory, wish_id)
    assert wish.fallback_state is FallbackState.READY


async def test_the_english_edition_in_the_library_is_not_downloaded_again(
    setup: Setup, session_factory: Sessions, adapters: FakeAdapters
) -> None:
    async with session_factory() as session:
        owned = await add_edition(session, DUNE_EN)
        session.add(LibraryItem(book_id=owned.book_id, path="Frank Herbert/Dune"))
        await session.commit()
    wish_id = await _wish(session_factory)

    result = await setup.search(wish_id)

    assert result == {"releases": 1, "accepted": 0}
    wish = await _get(session_factory, wish_id)
    assert wish.status is WishStatus.NOT_FOUND
    assert wish.status_message == (
        "Kein passendes Release gefunden, es wird später erneut gesucht. "
        "Die englische Ausgabe „Dune“ ist schon in der Bibliothek."
    )
    assert adapters.fake_client.added == []


async def test_the_english_edition_in_the_library_is_offered_to_the_person(
    setup: Setup, session_factory: Sessions, adapters: FakeAdapters
) -> None:
    async with session_factory() as session:
        owned = await add_edition(session, DUNE_EN)
        session.add(LibraryItem(book_id=owned.book_id, path="Frank Herbert/Dune"))
        session.add(User(login="anna", role="user"))
        await session.commit()
    wish_id = await _wish(session_factory, by="anna")

    first = await setup.search(wish_id)

    async with session_factory() as session:
        [question] = list(await session.scalars(select(WishQuestion)))
        assert (question.reason, question.offer_book_id) == (
            QuestionReason.IN_LIBRARY,
            owned.book_id,
        )
        assert (question.params["same_language"], question.params["language"]) == (False, "en")
    assert first == {"releases": 1, "accepted": 0, "asked": question.id}
    # Until the person answers, the search waits.
    wish = await _get(session_factory, wish_id)
    assert (wish.status, wish.status_message) == (WishStatus.PENDING, IN_LIBRARY_MESSAGE)
    assert await setup.search(wish_id) == {"skipped": "asked", "question_id": question.id}
    assert adapters.fake_client.added == []


async def test_a_declined_english_edition_in_the_library_is_not_offered(
    setup: Setup, session_factory: Sessions, adapters: FakeAdapters
) -> None:
    async with session_factory() as session:
        owned = await add_edition(session, DUNE_EN)
        session.add(LibraryItem(book_id=owned.book_id, path="Frank Herbert/Dune"))
        session.add(User(login="anna", role="user"))
        await session.commit()
    wish_id = await _wish(session_factory, by="anna")
    async with session_factory() as session:
        wish = await session.get_one(Wish, wish_id)
        # anna said no to the English edition before it came into the library.
        wish.fallback_book_id = owned.book_id
        wish.fallback_state = FallbackState.DECLINED
        await session.commit()

    assert await setup.search(wish_id) == {"releases": 1, "accepted": 0}
    async with session_factory() as session:
        assert list(await session.scalars(select(WishQuestion))) == []


async def test_audible_being_down_does_not_fail_the_search(
    setup: Setup, session_factory: Sessions, adapters: FakeAdapters
) -> None:
    setup.metadata = DownMetadata()
    wish_id = await _wish(session_factory)

    result = await setup.search(wish_id)

    assert result == {"releases": 1, "accepted": 0}
    wish = await _get(session_factory, wish_id)
    assert wish.status is WishStatus.NOT_FOUND
    # Not remembered as "no counterpart": the next search looks again.
    assert wish.fallback_state is None

    setup.metadata = FakeMetadata([DUNE_DE, DUNE_EN])
    result = await setup.search(wish_id)
    assert result["grabbed"] is not None


async def test_a_failed_english_download_looks_for_the_german_edition_first_again(
    setup: Setup, session_factory: Sessions, adapters: FakeAdapters, clock: Clock
) -> None:
    wish_id = await _wish(session_factory)
    german = (await _get(session_factory, wish_id)).book_id
    await setup.search(wish_id)
    assert (await _get(session_factory, wish_id)).preferred_book_id == german

    # The download disappears from qBittorrent and stays away past the grace period.
    adapters.fake_client.downloads.clear()
    await setup.poll()
    clock.advance(MISSING_GRACE)
    assert (await setup.poll())["failed"] == 1
    # Meanwhile the German edition shows up on the tracker.
    adapters.fake_indexer.hits[DUNE_QUERY] = [ENGLISH, GERMAN]

    result = await setup.search(wish_id)

    assert result["grabbed"] is not None
    wish = await _get(session_factory, wish_id)
    assert (wish.book_id, wish.language, wish.preferred_book_id) == (german, Language.DE, None)
    assert wish.status is WishStatus.DOWNLOADING
    assert await _events(session_factory) == [
        "wish.fallback_found",
        "wish.fell_back",
        "wish.fallback_undone",
    ]
