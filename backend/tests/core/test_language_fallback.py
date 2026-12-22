"""Preferred language and fallback language of wishes (core/language_fallback.py)."""

from datetime import date, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.core.ai import AiService
from audioarr.core.catalog import add_edition
from audioarr.core.crypto import SecretCipher
from audioarr.core.language_fallback import (
    FALLBACK_RECHECK,
    NEW_RELEASE_GRACE,
    Counterpart,
    FallbackError,
    accept_fallback,
    back_to_preferred,
    decline_fallback,
    fallback_for,
    fallback_language,
    find_counterpart,
    follow_release,
    languages_for,
    languages_of,
    needs_lookup,
    remember_counterpart,
)
from audioarr.core.search import FALLBACK_KEY, load_wish
from audioarr.core.settings import AiSettings, GeneralSettings, SettingsStore
from audioarr.core.types import FallbackLanguage, Language
from audioarr.core.wishes import WishAction, next_actions, wish_book
from audioarr.db.base import utcnow
from audioarr.db.models import (
    AiCall,
    Book,
    FallbackState,
    HistoryEvent,
    LibraryItem,
    Release,
    User,
    Wish,
    WishStatus,
)
from audioarr.integrations.ai.base import AiClient
from audioarr.integrations.metadata.base import EditionMetadata

from ..fakes import RAD_2, FakeAiClient, FakeMetadata, edition

type Sessions = async_sessionmaker[AsyncSession]

DUNE_DE = edition("B0DUNEDE01", "Dune", authors=("Frank Herbert",))
DUNE_EN = edition("B0DUNEEN01", "Dune", authors=("Frank Herbert",), language=Language.EN)
MARSIANER = edition("B0MARSDE01", "Der Marsianer", authors=("Andy Weir",))
MARTIAN = edition("B0MARSEN01", "The Martian", authors=("Andy Weir",), language=Language.EN)
# The German volume 2 is the second half of the English volume 1.
GREAT_HUNT = edition(
    "B0HUNT0002",
    "The Great Hunt",
    series=(("The Wheel of Time", "2", "B0WOTEN000"),),
    language=Language.EN,
)
EYE_OF_THE_WORLD = edition(
    "B0EYE00001",
    "The Eye of the World",
    series=(("The Wheel of Time", "1", "B0WOTEN000"),),
    language=Language.EN,
)

GENERAL_DE_THEN_EN = GeneralSettings(
    default_language=Language.DE, fallback_language=FallbackLanguage.EN
)
DE_THEN_EN = languages_of(GENERAL_DE_THEN_EN)
NO_FALLBACK = languages_of(GeneralSettings())


def _named(title: str | None, **values: object) -> FakeAiClient:
    payload: dict[str, object] = {
        "found": True,
        "title": title,
        "author": "Andy Weir",
        "same_volume": True,
        "confidence": "high",
        "reason": "Die deutsche Ausgabe ist die Übersetzung.",
    }
    payload.update(values)
    return FakeAiClient.json(payload)


@pytest.fixture
async def ai(session_factory: Sessions, tmp_path: Path) -> AiService:
    store = SettingsStore(session_factory, SecretCipher.load_or_create(tmp_path / "secret.key"))
    await store.load()
    await store.update("ai", {"provider": "anthropic", "anthropic_api_key": "sk-ant-test-key-1"})

    def nobody(_settings: AiSettings) -> AiClient:
        raise AssertionError("the language model must not be asked")

    return AiService(session_factory=session_factory, settings_store=store, client_factory=nobody)


def use(ai: AiService, client: FakeAiClient) -> FakeAiClient:
    def build(_settings: AiSettings) -> AiClient:
        return client

    ai.client_factory = build
    return client


async def _wish(session: AsyncSession, wished: EditionMetadata) -> Wish:
    added = await add_edition(session, wished)
    book = await session.get(Book, added.book_id)
    assert book is not None
    created = await wish_book(session, book)
    await session.commit()
    wish = await load_wish(session, created.id)
    assert wish is not None
    return wish


async def _with_counterpart(
    session: AsyncSession, wished: EditionMetadata, other: EditionMetadata, *, sure: bool
) -> tuple[Wish, Book]:
    wish = await _wish(session, wished)
    book = await remember_counterpart(
        session, wish, Counterpart(other, sure=sure, reason="Test"), now=utcnow()
    )
    assert book is not None
    await session.commit()
    return wish, book


async def _release(session: AsyncSession, wish: Wish, book: Book | None) -> Release:
    release = Release(
        wish_id=wish.id,
        indexer_id="1",
        indexer_name="MyAnonamouse",
        guid=f"mam:{book.id if book else 'wished'}",
        title="Ein Release",
        attributes=(
            {FALLBACK_KEY: {"book_id": book.id, "language": book.language.value}} if book else {}
        ),
    )
    session.add(release)
    await session.flush()
    return release


async def _events(session: AsyncSession) -> list[str]:
    events = await session.scalars(
        select(HistoryEvent)
        .where(HistoryEvent.event_type.startswith("wish.f"))
        .order_by(HistoryEvent.id)
    )
    return [event.event_type for event in events]


# --- Which language a wish falls back to ---------------------------------------------------


def test_only_the_preferred_language_falls_back() -> None:
    assert fallback_language(DE_THEN_EN, Language.DE) is Language.EN
    # A wish for an English book asked for English: it does not turn German.
    assert fallback_language(DE_THEN_EN, Language.EN) is None
    assert fallback_language(NO_FALLBACK, Language.DE) is None
    same = GeneralSettings(default_language=Language.DE, fallback_language=FallbackLanguage.DE)
    assert fallback_language(languages_of(same), Language.DE) is None


def _person(
    default_language: Language | None = None, fallback: FallbackLanguage | None = None
) -> User:
    return User(login="mia", default_language=default_language, fallback_language=fallback)


def test_own_languages_come_before_the_general_ones() -> None:
    general = GeneralSettings()  # German, no fallback

    # Nothing chosen: the general settings, also for a wish of nobody.
    assert languages_of(general, _person()) == languages_of(general) == NO_FALLBACK
    assert languages_of(GENERAL_DE_THEN_EN, _person()) == DE_THEN_EN

    # Mia takes English when there is no German, though nobody else does.
    own = languages_of(general, _person(fallback=FallbackLanguage.EN))
    assert (own.preferred, own.fallback) == (Language.DE, Language.EN)
    assert fallback_language(own, Language.DE) is Language.EN

    # ... and stays with her book where everybody else falls back.
    never = languages_of(GENERAL_DE_THEN_EN, _person(fallback=FallbackLanguage.NONE))
    assert (never.preferred, never.fallback) == (Language.DE, None)

    # Her languages the other way round: her English wishes fall back, her German ones not.
    turned = languages_of(GENERAL_DE_THEN_EN, _person(Language.EN, FallbackLanguage.DE))
    assert fallback_language(turned, Language.EN) is Language.DE
    assert fallback_language(turned, Language.DE) is None


def test_an_own_preferred_language_does_not_turn_the_general_fallback_around() -> None:
    # English preferred, nothing said about falling back: the general "then English" is the
    # same language and counts as none. German is not assumed.
    own = languages_of(GENERAL_DE_THEN_EN, _person(Language.EN))

    assert (own.preferred, own.fallback) == (Language.EN, None)
    same = languages_of(GeneralSettings(), _person(Language.EN, FallbackLanguage.EN))
    assert same.fallback is None


async def test_the_languages_of_a_wish_are_those_of_who_asked(session: AsyncSession) -> None:
    session.add(_person(fallback=FallbackLanguage.EN))
    await session.commit()
    general = GeneralSettings()

    assert (await languages_for(session, general, "mia")).fallback is Language.EN
    # Someone who never logged in, and a wish of nobody.
    assert await languages_for(session, general, "ghost") == NO_FALLBACK
    assert await languages_for(session, general, None) == NO_FALLBACK


async def test_a_plain_wish_may_fall_back(session: AsyncSession) -> None:
    wish = await _wish(session, MARSIANER)

    assert fallback_for(wish, DE_THEN_EN, date(2026, 11, 22)) is Language.EN
    assert fallback_for(wish, NO_FALLBACK, date(2026, 11, 22)) is None


async def test_a_new_book_waits_before_it_falls_back(session: AsyncSession) -> None:
    wish = await _wish(session, MARSIANER)
    assert wish.book is not None
    today = date(2026, 11, 22)

    wish.book.release_date = today - NEW_RELEASE_GRACE + timedelta(days=1)
    assert fallback_for(wish, DE_THEN_EN, today) is None

    wish.book.release_date = today - NEW_RELEASE_GRACE
    assert fallback_for(wish, DE_THEN_EN, today) is Language.EN


async def test_pinned_and_upgrade_wishes_do_not_fall_back(session: AsyncSession) -> None:
    wish = await _wish(session, MARSIANER)
    today = date(2026, 11, 22)
    assert wish.book is not None

    wish.edition_id = wish.book.editions[0].id
    assert fallback_for(wish, DE_THEN_EN, today) is None

    wish.edition_id = None
    item = LibraryItem(book_id=wish.book.id, path="Andy Weir/Der Marsianer")
    session.add(item)
    await session.flush()
    wish.replaces_item_id = item.id
    assert fallback_for(wish, DE_THEN_EN, today) is None


async def test_when_the_counterpart_is_looked_up(session: AsyncSession) -> None:
    wish, _ = await _with_counterpart(session, DUNE_DE, DUNE_EN, sure=True)
    now = utcnow()

    assert not needs_lookup(wish, now)

    wish.fallback_state = FallbackState.DECLINED
    wish.fallback_book_id = None
    assert not needs_lookup(wish, now + timedelta(days=400))

    wish.fallback_state = FallbackState.UNKNOWN
    wish.fallback_checked_at = now
    assert not needs_lookup(wish, now + FALLBACK_RECHECK - timedelta(hours=1))
    assert needs_lookup(wish, now + FALLBACK_RECHECK)

    wish.fallback_state = None
    assert needs_lookup(wish, now)

    # The other book was removed from the catalog meanwhile.
    wish.fallback_state = FallbackState.READY
    assert needs_lookup(wish, now)


# --- Finding the same work in the other language ---------------------------------------------


async def test_the_same_title_by_the_same_author_is_sure(
    session: AsyncSession, ai: AiService
) -> None:
    wish = await _wish(session, DUNE_DE)
    assert wish.book is not None
    metadata = FakeMetadata([DUNE_DE, DUNE_EN])

    found = await find_counterpart(wish.book, Language.EN, metadata, ai)

    assert found is not None
    assert (found.edition.asin, found.sure) == ("B0DUNEEN01", True)
    assert metadata.calls == ["search:Dune Frank Herbert"]


async def test_another_title_is_named_by_the_model_and_checked_at_audible(
    session: AsyncSession, ai: AiService
) -> None:
    wish = await _wish(session, MARSIANER)
    assert wish.book is not None
    metadata = FakeMetadata([MARSIANER, MARTIAN])
    fake = use(ai, _named("The Martian"))

    found = await find_counterpart(wish.book, Language.EN, metadata, ai, wish_id=wish.id)

    assert found is not None
    assert (found.edition.asin, found.sure) == ("B0MARSEN01", False)
    assert found.reason == "Die deutsche Ausgabe ist die Übersetzung."
    assert metadata.calls == ["search:Der Marsianer Andy Weir", "search:The Martian Andy Weir"]
    [(messages, _schema)] = fake.asked
    prompt = "\n".join(message.content for message in messages)
    assert "Title: Der Marsianer" in prompt
    assert "Authors: Andy Weir" in prompt
    assert "Language: German" in prompt
    call = await session.scalar(select(AiCall))
    assert call is not None
    assert (call.feature, call.wish_id, call.book_id) == ("other_language", wish.id, wish.book.id)


@pytest.mark.parametrize(
    "answer",
    [
        {"found": False, "title": None},
        {"confidence": "low"},
        # The German edition is only a part of the English volume.
        {"same_volume": False},
        {"title": "  "},
    ],
)
async def test_an_unsure_answer_of_the_model_is_no_counterpart(
    session: AsyncSession, ai: AiService, answer: dict[str, object]
) -> None:
    wish = await _wish(session, MARSIANER)
    assert wish.book is not None
    metadata = FakeMetadata([MARSIANER, MARTIAN])
    use(ai, _named(**{"title": "The Martian", **answer}))  # type: ignore[arg-type]

    assert await find_counterpart(wish.book, Language.EN, metadata, ai) is None
    assert metadata.calls == ["search:Der Marsianer Andy Weir"]


async def test_a_title_audible_does_not_have_by_this_author_is_no_counterpart(
    session: AsyncSession, ai: AiService
) -> None:
    wish = await _wish(session, MARSIANER)
    assert wish.book is not None
    someone_else = edition(
        "B0MARSXX01", "The Martian", authors=("Ray Bradbury",), language=Language.EN
    )
    metadata = FakeMetadata([MARSIANER, someone_else])
    # The model names another author: AudioARR still looks for the author of the wished book.
    use(ai, _named("The Martian", author="Ray Bradbury"))

    assert await find_counterpart(wish.book, Language.EN, metadata, ai) is None

    use(ai, _named("A Book That Does Not Exist"))
    assert await find_counterpart(wish.book, Language.EN, metadata, ai) is None


async def test_another_volume_number_is_not_the_same_book(
    session: AsyncSession, ai: AiService
) -> None:
    wish = await _wish(session, RAD_2)
    assert wish.book is not None
    metadata = FakeMetadata([RAD_2, EYE_OF_THE_WORLD, GREAT_HUNT])
    # German volume 2 belongs to the English volume 1, whatever the model says.
    use(ai, _named("The Eye of the World", author="Robert Jordan"))

    assert await find_counterpart(wish.book, Language.EN, metadata, ai) is None

    use(ai, _named("The Great Hunt", author="Robert Jordan"))
    found = await find_counterpart(wish.book, Language.EN, metadata, ai)
    assert found is not None and found.edition.asin == "B0HUNT0002"


async def test_without_a_language_model_only_the_same_title_counts(session: AsyncSession) -> None:
    wish = await _wish(session, MARSIANER)
    assert wish.book is not None
    metadata = FakeMetadata([MARSIANER, MARTIAN])

    assert await find_counterpart(wish.book, Language.EN, metadata, None) is None


# --- Keeping and deciding the counterpart --------------------------------------------------


async def test_a_sure_counterpart_is_ready_to_be_searched(session: AsyncSession) -> None:
    wish, book = await _with_counterpart(session, DUNE_DE, DUNE_EN, sure=True)

    assert (book.title, book.language) == ("Dune", Language.EN)
    assert book.id != wish.book_id
    assert (wish.fallback_book_id, wish.fallback_state) == (book.id, FallbackState.READY)
    assert wish.fallback_checked_at is not None
    assert await _events(session) == ["wish.fallback_found"]
    assert WishAction.ACCEPT_FALLBACK not in next_actions(wish)


async def test_nothing_found_is_remembered(session: AsyncSession) -> None:
    wish = await _wish(session, MARSIANER)

    assert await remember_counterpart(session, wish, None, now=utcnow()) is None

    assert (wish.fallback_book_id, wish.fallback_state) == (None, FallbackState.UNKNOWN)
    assert await _events(session) == []


async def test_a_suggestion_of_the_model_waits_for_a_person(session: AsyncSession) -> None:
    wish, book = await _with_counterpart(session, MARSIANER, MARTIAN, sure=False)

    assert (wish.fallback_book_id, wish.fallback_state) == (book.id, FallbackState.SUGGESTED)
    assert next_actions(wish) == (
        WishAction.SEARCH,
        WishAction.CANCEL,
        WishAction.ACCEPT_FALLBACK,
        WishAction.DECLINE_FALLBACK,
    )
    # Portal users do not decide it: they can only withdraw their own request.
    wish.requested_by = "anna"
    assert next_actions(wish, admin=False, viewer="anna") == (WishAction.CANCEL,)
    assert next_actions(wish, admin=False, viewer="bert") == ()

    accepted = await accept_fallback(session, wish, by="alex")

    assert accepted.id == book.id
    assert wish.fallback_state is FallbackState.READY
    assert WishAction.ACCEPT_FALLBACK not in next_actions(wish)
    assert await _events(session) == ["wish.fallback_found", "wish.fallback_accepted"]
    with pytest.raises(FallbackError):
        await accept_fallback(session, wish, by="alex")


async def test_a_declined_suggestion_is_not_made_again(session: AsyncSession) -> None:
    wish, _ = await _with_counterpart(session, MARSIANER, MARTIAN, sure=False)
    wish.status = WishStatus.NOT_FOUND
    wish.status_message = (
        "Kein passendes Release gefunden, es wird später erneut gesucht. "
        "Vorschlag: auf die englische Ausgabe „The Martian“ ausweichen."
    )

    await decline_fallback(session, wish, by="alex")

    assert (wish.fallback_book_id, wish.fallback_state) == (None, FallbackState.DECLINED)
    assert wish.status_message == "Kein passendes Release gefunden, es wird später erneut gesucht."
    assert not needs_lookup(wish, utcnow() + timedelta(days=400))
    assert WishAction.DECLINE_FALLBACK not in next_actions(wish)
    assert await _events(session) == ["wish.fallback_found", "wish.fallback_declined"]


# --- Taking the fallback when a release is downloaded ------------------------------------------


async def test_a_release_of_the_other_edition_turns_the_wish(session: AsyncSession) -> None:
    wish, book = await _with_counterpart(session, DUNE_DE, DUNE_EN, sure=True)
    german = wish.book_id
    release = await _release(session, wish, book)

    await follow_release(session, wish, release)

    assert (wish.book_id, wish.language) == (book.id, Language.EN)
    assert wish.preferred_book_id == german
    assert await _events(session) == ["wish.fallback_found", "wish.fell_back"]
    event = await session.scalar(
        select(HistoryEvent).where(HistoryEvent.event_type == "wish.fell_back")
    )
    assert event is not None
    assert event.message == (
        "Kein Release der deutschen Ausgabe „Dune“ gefunden, "
        "ausgewichen auf die englische Ausgabe „Dune“"
    )
    # It asks for the English book now: nothing further to fall back to.
    assert fallback_for(wish, DE_THEN_EN, date(2026, 11, 22)) is None


async def test_a_release_of_the_wished_book_leaves_the_wish_alone(session: AsyncSession) -> None:
    wish, _ = await _with_counterpart(session, DUNE_DE, DUNE_EN, sure=True)
    german = wish.book_id

    await follow_release(session, wish, await _release(session, wish, None))

    assert (wish.book_id, wish.preferred_book_id) == (german, None)


async def test_a_release_of_an_undecided_or_declined_edition_is_refused(
    session: AsyncSession,
) -> None:
    wish, book = await _with_counterpart(session, MARSIANER, MARTIAN, sure=False)
    release = await _release(session, wish, book)
    await decline_fallback(session, wish, by=None)

    with pytest.raises(FallbackError, match="nicht mehr ausweicht"):
        await follow_release(session, wish, release)


async def test_the_other_edition_is_not_taken_twice(session: AsyncSession) -> None:
    wish, book = await _with_counterpart(session, DUNE_DE, DUNE_EN, sure=True)
    release = await _release(session, wish, book)
    session.add(LibraryItem(book_id=book.id, path="Frank Herbert/Dune"))
    await session.flush()

    with pytest.raises(FallbackError, match="schon in der Bibliothek"):
        await follow_release(session, wish, release)


async def test_a_failed_fallback_goes_back_to_the_wished_book(session: AsyncSession) -> None:
    wish, book = await _with_counterpart(session, DUNE_DE, DUNE_EN, sure=True)
    german = wish.book_id
    await follow_release(session, wish, await _release(session, wish, book))

    assert await back_to_preferred(session, wish)

    assert (wish.book_id, wish.language, wish.preferred_book_id) == (german, Language.DE, None)
    # The counterpart stays known: the next search may take it again.
    assert (wish.fallback_book_id, wish.fallback_state) == (book.id, FallbackState.READY)
    assert await _events(session) == [
        "wish.fallback_found",
        "wish.fell_back",
        "wish.fallback_undone",
    ]
    assert not await back_to_preferred(session, wish)


async def test_the_choice_made_with_the_request_goes_before_the_settings(
    session: AsyncSession,
) -> None:
    german = await _wish(session, MARSIANER)
    english = await _wish(session, MARTIAN)
    today = date(2026, 11, 22)
    # "Nur Deutsch": never, whatever the settings say.
    german.fallback_choice = FallbackLanguage.NONE
    assert fallback_for(german, DE_THEN_EN, today) is None

    # "Deutsch, sonst Englisch": also with the fallback switched off.
    german.fallback_choice = FallbackLanguage.EN
    assert fallback_for(german, NO_FALLBACK, today) is Language.EN

    # The other direction works too: the settings only fall back from the preferred language.
    assert fallback_for(english, DE_THEN_EN, today) is None
    english.fallback_choice = FallbackLanguage.DE
    assert fallback_for(english, DE_THEN_EN, today) is Language.DE

    # A wish cannot fall back to its own language, and the other rules still hold.
    german.fallback_choice = FallbackLanguage.DE
    assert fallback_for(german, DE_THEN_EN, today) is None
    german.fallback_choice = FallbackLanguage.EN
    assert german.book is not None
    german.edition_id = german.book.editions[0].id
    assert fallback_for(german, NO_FALLBACK, today) is None
