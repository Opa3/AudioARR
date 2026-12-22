"""AudioARR asks by itself while it looks for a book (``ask_by_itself``, ``questions.check``)."""

from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.core.catalog import add_edition, add_series
from audioarr.core.crypto import SecretCipher
from audioarr.core.history import record
from audioarr.core.language_fallback import accept_fallback, decline_fallback
from audioarr.core.packs import PACK_KEY, pack_attribute, primary_series
from audioarr.core.questions import (
    ASKING_SINCE,
    MAX_ASKED_PER_RUN,
    MOVED_RELEASE_AHEAD,
    answer_question,
    ask_by_itself,
    ask_question,
    change_answer,
    close_obsolete,
    remind_due,
    undo_answer,
)
from audioarr.core.search import ABRIDGED_KEY, FALLBACK_KEY
from audioarr.core.settings import GeneralSettings, SettingsStore
from audioarr.core.types import FallbackLanguage
from audioarr.core.wishes import approve_wish, change_awaiting_wish, wish_book, wish_series
from audioarr.db.models import (
    Book,
    Download,
    DownloadStage,
    FallbackState,
    HistoryEvent,
    LibraryItem,
    QuestionAnswer,
    QuestionReason,
    QuestionState,
    Release,
    User,
    Wish,
    WishQuestion,
    WishStatus,
    WishVersion,
)
from audioarr.integrations.metadata.base import EditionMetadata
from audioarr.jobs.questions import QUESTIONS_CHECK, QuestionRunner
from audioarr.jobs.registry import JobContext

from ..fakes import (
    EYE,
    RAD_1,
    RAD_2,
    RAD_2_ABRIDGED,
    RAD_3,
    RAD_BOX,
    STANDALONE,
    rad_der_zeit_series,
)

LATER = ASKING_SINCE + timedelta(days=31)
"""Long enough after asking started for "lange nicht gefunden"."""
SOON = ASKING_SINCE + timedelta(days=1)
"""Too early for "lange nicht gefunden"."""
GENERAL = GeneralSettings(fallback_language=FallbackLanguage.EN)
"""German requests may fall back to English."""


@pytest.fixture(autouse=True)
async def people(session: AsyncSession) -> None:
    """anna and berta logged in once: AudioARR asks only who sees the question."""
    session.add_all([User(login="anna", role="user"), User(login="berta", role="user")])
    await session.commit()


async def _person(session: AsyncSession, login: str = "anna") -> User:
    return await session.scalar(select(User).where(User.login == login)) or User()


async def _book(session: AsyncSession, metadata: EditionMetadata) -> Book:
    added = await add_edition(session, metadata)
    return await session.get_one(Book, added.book_id)


async def _not_found(session: AsyncSession, metadata: EditionMetadata, login: str = "anna") -> Wish:
    wish = await wish_book(session, await _book(session, metadata), requested_by=login)
    wish.status = WishStatus.NOT_FOUND
    wish.created_at = ASKING_SINCE - timedelta(days=60)
    await session.flush()
    return wish


async def _questions(session: AsyncSession) -> list[WishQuestion]:
    return list(await session.scalars(select(WishQuestion).order_by(WishQuestion.id)))


async def test_a_request_not_found_for_long_is_asked_about(session: AsyncSession) -> None:
    anna = await _person(session)
    wish = await _not_found(session, RAD_2)

    assert await ask_by_itself(session, general=GENERAL, now=ASKING_SINCE + timedelta(days=29)) == 0
    assert await ask_by_itself(session, general=GENERAL, now=LATER) == 1

    [question] = await _questions(session)
    assert (question.wish_id, question.reason, question.asked_by) == (
        wish.id,
        QuestionReason.LONG_NOT_FOUND,
        None,
    )
    # Not asked before a month after AudioARR started asking, but the days count from the request.
    assert question.params == {"days": 91}
    assert await ask_by_itself(session, general=GENERAL, now=LATER + timedelta(days=1)) == 0

    await answer_question(
        session, question, QuestionAnswer.YES, user=anna, today=LATER.date(), now=LATER
    )
    assert await ask_by_itself(session, general=GENERAL, now=LATER + timedelta(days=89)) == 0
    assert await ask_by_itself(session, general=GENERAL, now=LATER + timedelta(days=91)) == 1


async def test_what_is_not_asked_about_for_long(session: AsyncSession) -> None:
    # Approved again two weeks ago: the clock starts again.
    approved = await _not_found(session, RAD_1)
    event = record(session, "wish.approved", "Freigegeben", wish_id=approved.id)
    event.occurred_at = LATER - timedelta(days=14)
    # Not out yet.
    announced = await _not_found(session, RAD_3)
    announced.book = await session.get_one(Book, announced.book_id)
    announced.book.release_date = date(2027, 3, 1)
    # Nobody asked for it.
    nobody = await _not_found(session, STANDALONE)
    nobody.requested_by = None
    # Still searching, not "not found".
    searching = await _not_found(session, EYE)
    searching.status = WishStatus.SEARCHING
    await session.flush()

    asked = await ask_by_itself(session, general=GENERAL, now=LATER)

    assert asked == 0
    assert await _questions(session) == []
    # The approved one is asked about once its two weeks of searching add up to a month.
    assert await ask_by_itself(session, general=GENERAL, now=LATER + timedelta(days=17)) == 1
    [question] = await _questions(session)
    assert question.wish_id == approved.id


def _release(wish: Wish, *, rejected: bool = False, for_book: Book | None = None) -> Release:
    return Release(
        wish_id=wish.id,
        indexer_id="1",
        indexer_name="MyAnonamouse",
        guid=f"mam:{wish.id}:{for_book.id if for_book else 'wished'}",
        title="Ein Release",
        rejections=["Format nicht im Profil"] if rejected else [],
        attributes=({FALLBACK_KEY: {"book_id": for_book.id, "language": "en"}} if for_book else {}),
    )


async def test_what_was_found_but_not_loaded_is_not_asked_about(session: AsyncSession) -> None:
    # Possible hits for an admin to pick, or a sure one while automatic loading is off or the
    # download client failed: the release is stored without a rejection.
    hits = await _not_found(session, RAD_1)
    session.add(_release(hits))
    # Only rejected hits: nothing usable was found.
    rejected = await _not_found(session, RAD_2)
    session.add(_release(rejected, rejected=True))
    # A hit of the counterpart in the other language does not count for the wished book.
    counterpart = await _not_found(session, RAD_3)
    session.add(_release(counterpart, for_book=await _book(session, EYE)))
    # The indexer fails: nothing is known about the book.
    failing = await _not_found(session, RAD_BOX)
    failing.status_message = "Suche fehlgeschlagen: Prowlarr antwortet nicht"
    # Downloaded ten days ago, the download failed: the search started over.
    grabbed = await _not_found(session, STANDALONE)
    event = record(session, "release.grabbed", "Download gestartet", wish_id=grabbed.id)
    event.occurred_at = LATER - timedelta(days=10)
    await session.flush()

    assert await ask_by_itself(session, general=GENERAL, now=LATER) == 2

    asked = {question.wish_id for question in await _questions(session)}
    assert asked == {rejected.id, counterpart.id}


async def test_an_answer_puts_off_asking_whether_to_keep_searching(session: AsyncSession) -> None:
    anna = await _person(session)
    wish = await _not_found(session, RAD_2)
    wish.fallback_state = FallbackState.SUGGESTED
    wish.fallback_book_id = (await _book(session, EYE)).id
    await session.flush()
    earlier = LATER - timedelta(days=5)
    assert await ask_by_itself(session, general=GENERAL, now=earlier) == 1
    [question] = await _questions(session)
    assert question.reason is QuestionReason.OTHER_LANGUAGE
    await answer_question(
        session, question, QuestionAnswer.NO, user=anna, today=earlier.date(), now=earlier
    )
    # The history takes the real clock: move its entries to the day of the answer.
    await session.execute(update(HistoryEvent).values(occurred_at=earlier))

    # "Stay with German" says enough for a while.
    assert await ask_by_itself(session, general=GENERAL, now=LATER) == 0
    assert await ask_by_itself(session, general=GENERAL, now=earlier + timedelta(days=31)) == 1
    [_, again] = await _questions(session)
    assert again.reason is QuestionReason.LONG_NOT_FOUND
    assert again.params == {"days": (earlier + timedelta(days=31) - wish.created_at).days}


async def test_volumes_of_a_series_are_not_asked_about_by_themselves(
    session: AsyncSession,
) -> None:
    result = await wish_series(
        session, await add_series(session, rad_der_zeit_series()), requested_by="anna"
    )
    for volume in result.created:
        volume.status = WishStatus.NOT_FOUND
        volume.created_at = ASKING_SINCE - timedelta(days=60)
    await session.flush()

    assert await ask_by_itself(session, general=GENERAL, now=LATER) == 0


async def test_a_counterpart_only_the_language_model_named_is_asked_about(
    session: AsyncSession,
) -> None:
    wish = await wish_book(session, await _book(session, RAD_2), requested_by="anna")
    english = await _book(session, EYE)
    wish.fallback_state = FallbackState.SUGGESTED
    wish.fallback_book_id = english.id
    await session.flush()
    now = datetime.now(UTC)

    assert await ask_by_itself(session, general=GENERAL, now=now) == 1

    [question] = await _questions(session)
    assert (question.reason, question.offer_book_id) == (QuestionReason.OTHER_LANGUAGE, english.id)
    assert question.params["title"] == english.title

    # Decided elsewhere (an admin, the chat agent): the question has done its job.
    await accept_fallback(session, wish, by="admin")
    assert await ask_by_itself(session, general=GENERAL, now=now) == 0
    assert await close_obsolete(session, now=now, general=GENERAL) == 1
    # Suggested again later (the language changed and back): not before a month has passed.
    wish.fallback_state = FallbackState.SUGGESTED
    await session.flush()
    assert await ask_by_itself(session, general=GENERAL, now=now + timedelta(days=29)) == 0
    assert await ask_by_itself(session, general=GENERAL, now=now + timedelta(days=31)) == 1


async def test_at_most_a_few_new_questions_per_person_and_run(session: AsyncSession) -> None:
    for metadata in (RAD_1, RAD_2, RAD_3, RAD_BOX):
        await _not_found(session, metadata)
    await _not_found(session, STANDALONE, login="berta")

    assert await ask_by_itself(session, general=GENERAL, now=LATER) == MAX_ASKED_PER_RUN + 1
    assert await ask_by_itself(session, general=GENERAL, now=LATER + timedelta(hours=1)) == 1


async def test_a_counterpart_the_search_could_not_take_is_not_asked_about(
    session: AsyncSession,
) -> None:
    wish = await wish_book(session, await _book(session, RAD_2), requested_by="anna")
    english = await _book(session, EYE)
    wish.fallback_state = FallbackState.SUGGESTED
    wish.fallback_book_id = english.id
    await session.flush()
    now = datetime.now(UTC)

    # Falling back was turned off since the language model named it.
    assert await ask_by_itself(session, general=GeneralSettings(), now=now) == 0
    # Someone else asked for the English edition, or it is in the library already.
    other = await wish_book(session, english, requested_by="berta")
    assert await ask_by_itself(session, general=GENERAL, now=now) == 0
    await session.delete(other)
    item = LibraryItem(book_id=english.id, path="Robert Jordan/The Eye of the World")
    session.add(item)
    await session.flush()
    assert await ask_by_itself(session, general=GENERAL, now=now) == 0

    await session.delete(item)
    # The German book has hits for an admin to judge first: the search would not fall back.
    hit = _release(wish)
    session.add(hit)
    await session.flush()
    assert await ask_by_itself(session, general=GENERAL, now=now) == 0

    await session.delete(hit)
    await session.flush()
    assert await ask_by_itself(session, general=GENERAL, now=now) == 1
    # Asked, then someone else asks for the English edition: the question has done its job.
    await wish_book(session, english, requested_by="berta")
    assert await close_obsolete(session, now=now) == 1
    [question] = await _questions(session)
    assert question.state is QuestionState.OBSOLETE


async def test_an_open_question_about_the_other_language_ends_when_falling_back_does(
    session: AsyncSession,
) -> None:
    wish = await wish_book(session, await _book(session, RAD_2), requested_by="anna")
    wish.fallback_state = FallbackState.SUGGESTED
    wish.fallback_book_id = (await _book(session, EYE)).id
    await session.flush()
    now = datetime.now(UTC)
    assert await ask_by_itself(session, general=GENERAL, now=now) == 1

    assert await close_obsolete(session, now=now) == 0
    assert await close_obsolete(session, now=now, general=GENERAL) == 0
    # The admin turned falling back off: "yes" would change nothing any more.
    assert await close_obsolete(session, now=now, general=GeneralSettings()) == 1
    [question] = await _questions(session)
    assert question.state is QuestionState.OBSOLETE


async def test_a_release_of_the_agreed_counterpart_counts_as_found(session: AsyncSession) -> None:
    english = await _book(session, EYE)
    agreed = await _not_found(session, RAD_2)
    agreed.fallback_state = FallbackState.READY
    agreed.fallback_book_id = english.id
    session.add(_release(agreed, for_book=english))
    declined = await _not_found(session, RAD_1)
    declined.fallback_state = FallbackState.DECLINED
    declined.fallback_book_id = english.id
    session.add(_release(declined, for_book=english))
    await session.flush()

    assert await ask_by_itself(session, general=GENERAL, now=LATER) == 1
    [question] = await _questions(session)
    assert question.wish_id == declined.id


@pytest.mark.parametrize("block", ["fallback off", "in the library", "wished elsewhere"])
async def test_a_counterpart_release_the_search_no_longer_takes_does_not_count(
    session: AsyncSession, block: str
) -> None:
    english = await _book(session, EYE)
    wish = await _not_found(session, RAD_2)
    wish.fallback_state = FallbackState.READY
    wish.fallback_book_id = english.id
    session.add(_release(wish, for_book=english))
    general = GENERAL
    if block == "fallback off":
        general = GeneralSettings()
    elif block == "in the library":
        session.add(LibraryItem(book_id=english.id, path="Robert Jordan/The Eye of the World"))
    else:
        await wish_book(session, english, requested_by="berta")
    await session.flush()

    assert await ask_by_itself(session, general=general, now=LATER) == 1
    [question] = await _questions(session)
    assert question.wish_id == wish.id


async def _pack_download(session: AsyncSession, volume: Wish) -> Download:
    """Berta's wish downloads a pack of volumes 1 to 3 of the series of ``volume``."""
    box = await wish_book(session, await _book(session, RAD_BOX), requested_by="berta")
    link = await primary_series(session, volume.book_id or 0)
    assert link is not None
    release = Release(
        wish_id=box.id,
        indexer_id="1",
        indexer_name="MyAnonamouse",
        guid="mam:box",
        title="Das Rad der Zeit 1-3",
        attributes={PACK_KEY: pack_attribute(link.series_id, ["1", "2", "3"])},
    )
    session.add(release)
    await session.flush()
    download = Download(
        wish_id=box.id, release_id=release.id, name="x", stage=DownloadStage.DOWNLOADING
    )
    session.add(download)
    await session.flush()
    return download


async def test_nothing_is_asked_while_the_book_comes_with_a_pack(session: AsyncSession) -> None:
    long_ago = await _not_found(session, RAD_2)
    english = await _book(session, EYE)
    other_language = await _not_found(session, RAD_3)
    other_language.fallback_state = FallbackState.SUGGESTED
    other_language.fallback_book_id = english.id
    other_language.created_at = datetime.now(UTC)
    download = await _pack_download(session, long_ago)

    assert await ask_by_itself(session, general=GENERAL, now=LATER) == 0

    download.stage = DownloadStage.ERROR
    await session.flush()
    assert await ask_by_itself(session, general=GENERAL, now=LATER) == 2


async def test_a_question_asked_by_itself_ends_when_the_search_moves_on(
    session: AsyncSession,
) -> None:
    long_ago = await _not_found(session, RAD_2)
    other_language = await _not_found(session, RAD_1)
    other_language.fallback_state = FallbackState.SUGGESTED
    other_language.fallback_book_id = (await _book(session, EYE)).id
    await session.flush()
    assert await ask_by_itself(session, general=GENERAL, now=LATER) == 2
    week_later = LATER + timedelta(days=8)
    other_language.created_at = week_later  # keeps "keep searching?" out of this test

    # The book comes with Berta's pack; the German one of the other has hits to judge.
    download = await _pack_download(session, long_ago)
    hit = _release(other_language)
    session.add(hit)
    await session.flush()
    assert await close_obsolete(session, now=week_later) == 0
    assert await close_obsolete(session, now=week_later, general=GENERAL) == 2
    assert await remind_due(session, now=week_later) == 0
    assert {question.state for question in await _questions(session)} == {QuestionState.OBSOLETE}

    # The pack fails, an admin blocks the hit: both are asked again a month after the questions
    # lost their reason.
    download.stage = DownloadStage.ERROR
    hit.rejections = ["Gesperrt"]
    await session.flush()
    assert await ask_by_itself(session, general=GENERAL, now=week_later + timedelta(days=29)) == 0
    assert await ask_by_itself(session, general=GENERAL, now=week_later + timedelta(days=31)) == 2


@pytest.mark.parametrize("answer", [QuestionAnswer.YES, QuestionAnswer.NO])
async def test_an_undone_answer_lets_the_question_come_back(
    session: AsyncSession, answer: QuestionAnswer
) -> None:
    anna = await _person(session)
    wish = await wish_book(session, await _book(session, RAD_2), requested_by="anna")
    english = await _book(session, EYE)
    wish.fallback_state = FallbackState.SUGGESTED
    wish.fallback_book_id = english.id
    await session.flush()
    now = datetime.now(UTC)
    assert await ask_by_itself(session, general=GENERAL, now=now) == 1
    [question] = await _questions(session)
    await answer_question(session, question, answer, user=anna, today=now.date(), now=now)
    await undo_answer(session, question, user=anna, today=now.date())
    # Before the person answers again, the German book gets a hit for an admin to judge.
    hit = _release(wish)
    session.add(hit)
    await session.flush()
    assert await close_obsolete(session, now=now, general=GENERAL) == 1
    hit.rejections = ["Gesperrt"]
    await session.flush()

    assert await ask_by_itself(session, general=GENERAL, now=now + timedelta(days=29)) == 0
    assert await ask_by_itself(session, general=GENERAL, now=now + timedelta(days=31)) == 1
    again = (await _questions(session))[-1]
    assert (again.reason, again.offer_book_id) == (QuestionReason.OTHER_LANGUAGE, english.id)


@pytest.mark.parametrize("decide", [accept_fallback, decline_fallback])
async def test_a_fallback_decided_elsewhere_counts_as_an_answer(
    session: AsyncSession, decide: Any
) -> None:
    wish = await _not_found(session, RAD_2)
    wish.fallback_state = FallbackState.SUGGESTED
    wish.fallback_book_id = (await _book(session, EYE)).id
    await session.flush()
    # An admin or the chat agent decides, the search still finds nothing.
    await decide(session, wish, by="anna")
    event = await session.scalar(
        select(HistoryEvent).where(HistoryEvent.event_type.like("wish.fallback_%"))
    )
    assert event is not None
    decided = LATER - timedelta(days=5)
    event.occurred_at = decided
    wish.status = WishStatus.NOT_FOUND
    await session.flush()

    assert await ask_by_itself(session, general=GENERAL, now=LATER) == 0
    assert await ask_by_itself(session, general=GENERAL, now=decided + timedelta(days=31)) == 1


async def test_only_who_can_answer_is_asked(session: AsyncSession) -> None:
    # Made with the API key: nobody sees the question. The chat agent's login has no row.
    api = await _not_found(session, RAD_1, login="api")
    agent = await _not_found(session, RAD_2, login="hermes")
    anna = await _not_found(session, RAD_3)

    assert await ask_by_itself(session, general=GENERAL, now=LATER) == 1
    assert await ask_by_itself(session, general=GENERAL, now=LATER, agent="hermes") == 1

    asked = {question.wish_id for question in await _questions(session)}
    assert asked == {anna.id, agent.id}
    assert api.id not in asked


def _abridged(wish: Wish, *, for_book: Book | None = None) -> Release:
    """A hit that is certainly the book, turned away only because it is abridged."""
    release = _release(wish, rejected=True, for_book=for_book)
    release.guid += ":abridged"
    release.attributes = {**(release.attributes or {}), ABRIDGED_KEY: True}
    return release


async def test_a_book_found_only_abridged_is_asked_about_once(session: AsyncSession) -> None:
    anna = await _person(session)
    wish = await _not_found(session, RAD_2)
    await add_edition(session, RAD_2_ABRIDGED)
    session.add(_abridged(wish))
    await session.flush()

    assert await ask_by_itself(session, general=GENERAL, now=SOON) == 1

    [question] = await _questions(session)
    assert (question.wish_id, question.reason, question.asked_by) == (
        wish.id,
        QuestionReason.ABRIDGED_ONLY,
        None,
    )
    # The length of the abridged edition the catalog knows.
    assert question.params == {"runtime_minutes": 300}

    # An unabridged hit turns up: the question ends, and is not asked again after it went.
    unabridged = _release(wish)
    session.add(unabridged)
    await session.flush()
    assert await close_obsolete(session, now=SOON, general=GENERAL) == 1
    await session.delete(unabridged)
    await session.flush()
    assert await ask_by_itself(session, general=GENERAL, now=SOON) == 0

    other = await _not_found(session, RAD_3)
    session.add(_abridged(other))
    await session.flush()
    assert await ask_by_itself(session, general=GENERAL, now=SOON) == 1
    question = (await _questions(session))[-1]
    # Without an abridged edition in the catalog the question names no length.
    assert question.params == {}
    await answer_question(
        session, question, QuestionAnswer.YES, user=anna, today=SOON.date(), now=SOON
    )
    assert other.wanted_version is WishVersion.ANY


async def test_what_is_not_asked_about_being_abridged(session: AsyncSession) -> None:
    # The person said which version they want.
    unabridged = await _not_found(session, RAD_1)
    unabridged.wanted_version = WishVersion.UNABRIDGED
    session.add(_abridged(unabridged))
    # Pinned to an edition.
    pinned = await _not_found(session, RAD_2)
    pinned.edition_id = (await add_edition(session, RAD_2)).id
    session.add(_abridged(pinned))
    # The search found a hit for a person to judge as well.
    hits = await _not_found(session, RAD_3)
    session.add_all([_abridged(hits), _release(hits)])
    # Abridged was only the counterpart in the other language.
    counterpart = await _not_found(session, STANDALONE)
    session.add(_abridged(counterpart, for_book=await _book(session, EYE)))
    # Still searching.
    searching = await _not_found(session, RAD_BOX)
    searching.status = WishStatus.SEARCHING
    session.add(_abridged(searching))
    await session.flush()

    assert await ask_by_itself(session, general=GENERAL, now=SOON) == 0
    assert await _questions(session) == []


def _on(metadata: EditionMetadata, day: date) -> EditionMetadata:
    return metadata.model_copy(update={"release_date": day})


async def _announced(
    session: AsyncSession, metadata: EditionMetadata, day: date, login: str = "anna"
) -> Wish:
    """A request for a book that comes out on ``day``, made yesterday."""
    wish = await wish_book(session, await _book(session, _on(metadata, day)), requested_by=login)
    wish.created_at = datetime.now(UTC) - timedelta(days=1)
    await session.flush()
    return wish


async def test_a_release_day_moved_far_later_is_asked_about(session: AsyncSession) -> None:
    now = datetime.now(UTC)
    today = now.date()
    wish = await _announced(session, STANDALONE, today + timedelta(days=30))
    # Nothing moved yet.
    assert await ask_by_itself(session, general=GENERAL, now=now) == 0

    await add_edition(session, _on(STANDALONE, today + timedelta(days=90)), today=today)
    assert await ask_by_itself(session, general=GENERAL, now=now) == 1

    [question] = await _questions(session)
    assert (question.wish_id, question.reason) == (wish.id, QuestionReason.NOT_RELEASED)
    assert question.params == {
        "release_date": (today + timedelta(days=90)).isoformat(),
        "before": (today + timedelta(days=30)).isoformat(),
    }
    # Asked once.
    assert await ask_by_itself(session, general=GENERAL, now=now) == 0

    # Moved once more: the question about the old day ends, the new day is asked about and
    # compared with the day the request knew.
    await add_edition(session, _on(STANDALONE, today + timedelta(days=120)), today=today)
    assert await close_obsolete(session, now=now, general=GENERAL) == 1
    assert await ask_by_itself(session, general=GENERAL, now=now) == 1
    assert (await _questions(session))[-1].params == {
        "release_date": (today + timedelta(days=120)).isoformat(),
        "before": (today + timedelta(days=30)).isoformat(),
    }

    # Moved earlier again, though still later than the request knew: the question ends, and
    # nothing is asked, the person was asked about a later day already.
    await add_edition(session, _on(STANDALONE, today + timedelta(days=60)), today=today)
    assert await close_obsolete(session, now=now, general=GENERAL) == 1
    assert await ask_by_itself(session, general=GENERAL, now=now) == 0
    assert [question.state for question in await _questions(session)] == [
        QuestionState.OBSOLETE,
        QuestionState.OBSOLETE,
    ]


async def test_what_is_not_asked_about_a_moved_release_day(session: AsyncSession) -> None:
    now = datetime.now(UTC)
    today = now.date()
    near = today + MOVED_RELEASE_AHEAD
    # Moved, but not far ahead.
    soon = await _announced(session, RAD_1, today + timedelta(days=3))
    # Waits for approval, the search does not wait for the day yet.
    awaiting = await _announced(session, RAD_2, today + timedelta(days=30))
    awaiting.status = WishStatus.AWAITING_APPROVAL
    # Made after the day moved: the person saw the new day.
    await _book(session, _on(RAD_3, today + timedelta(days=30)))
    await add_edition(session, _on(RAD_3, today + timedelta(days=90)), today=today)
    await _announced(session, RAD_3, today + timedelta(days=90))
    # Nobody asked for it.
    nobody = await _announced(session, STANDALONE, today + timedelta(days=30))
    nobody.requested_by = None
    await session.flush()
    assert await ask_by_itself(session, general=GENERAL, now=now) == 0

    await add_edition(session, _on(RAD_1, near), today=today)
    for metadata in (RAD_2, STANDALONE):
        await add_edition(session, _on(metadata, today + timedelta(days=90)), today=today)

    assert await ask_by_itself(session, general=GENERAL, now=now) == 0
    assert await _questions(session) == []
    assert soon.status is WishStatus.PENDING


async def test_a_moved_release_day_counts_from_when_the_request_got_its_book(
    session: AsyncSession,
) -> None:
    now = datetime.now(UTC)
    today = now.date()
    german = await _book(session, _on(RAD_1, today + timedelta(days=60)))
    wish = await wish_book(session, german, requested_by="anna", needs_approval=True)
    # The English book moved before an admin switched the request to it: the admin chose it
    # with the new day.
    english = await _book(session, _on(EYE, today + timedelta(days=30)))
    await add_edition(session, _on(EYE, today + timedelta(days=50)), today=today)
    await change_awaiting_wish(session, wish, book=english, by="admin")
    await approve_wish(session, wish, by="admin")
    await session.refresh(wish, ["book"])
    assert wish.status is WishStatus.PENDING
    assert await ask_by_itself(session, general=GENERAL, now=now) == 0

    # A move after the switch is compared with the day the request had then.
    await add_edition(session, _on(EYE, today + timedelta(days=90)), today=today)
    assert await ask_by_itself(session, general=GENERAL, now=now) == 1
    [question] = await _questions(session)
    assert (question.wish_id, question.reason) == (wish.id, QuestionReason.NOT_RELEASED)
    assert question.params == {
        "release_date": (today + timedelta(days=90)).isoformat(),
        "before": (today + timedelta(days=50)).isoformat(),
    }


async def test_a_release_day_moved_later_and_back_asks_nothing(session: AsyncSession) -> None:
    now = datetime.now(UTC)
    today = now.date()
    await _announced(session, STANDALONE, today + timedelta(days=30))
    # Between two runs, Audible moves the day far later and back again.
    await add_edition(session, _on(STANDALONE, today + timedelta(days=90)), today=today)
    await add_edition(session, _on(STANDALONE, today + timedelta(days=30)), today=today)
    assert await ask_by_itself(session, general=GENERAL, now=now) == 0
    assert await _questions(session) == []


async def test_a_move_before_asking_started_counts_as_known(session: AsyncSession) -> None:
    now = datetime.now(UTC)
    today = now.date()
    wish = await _announced(session, STANDALONE, today + timedelta(days=30))
    wish.created_at = ASKING_SINCE - timedelta(days=10)
    await add_edition(session, _on(STANDALONE, today + timedelta(days=90)), today=today)
    moved = await session.scalar(
        select(HistoryEvent).where(HistoryEvent.event_type == "book.release_moved")
    )
    assert moved is not None
    moved.occurred_at = ASKING_SINCE - timedelta(days=1)
    await session.flush()
    assert await ask_by_itself(session, general=GENERAL, now=now) == 0

    # A move after asking started is compared with the day before it.
    await add_edition(session, _on(STANDALONE, today + timedelta(days=120)), today=today)
    assert await ask_by_itself(session, general=GENERAL, now=now) == 1
    [question] = await _questions(session)
    assert question.params["before"] == (today + timedelta(days=90)).isoformat()


async def test_a_moved_release_day_is_asked_about_after_another_question(
    session: AsyncSession,
) -> None:
    anna = await _person(session)
    now = datetime.now(UTC)
    today = now.date()
    wish = await _announced(session, STANDALONE, today + timedelta(days=30))
    # Another question waits for the person when Audible moves the day.
    first = await ask_question(
        session,
        wish,
        QuestionReason.IN_LIBRARY,
        by=None,
        offer_book=await _book(session, EYE),
        now=now,
    )
    await add_edition(session, _on(STANDALONE, today + timedelta(days=90)), today=today)
    assert await ask_by_itself(session, general=GENERAL, now=now) == 0

    await answer_question(session, first, QuestionAnswer.NO, user=anna, today=today, now=now)
    assert await ask_by_itself(session, general=GENERAL, now=now) == 1
    assert (await _questions(session))[-1].reason is QuestionReason.NOT_RELEASED


@pytest.mark.parametrize("taken_back", ["undone", "changed"])
async def test_a_moved_release_day_is_asked_about_after_an_answer_taken_back(
    session: AsyncSession, taken_back: str
) -> None:
    anna = await _person(session)
    now = datetime.now(UTC)
    today = now.date()
    wish = await _announced(session, STANDALONE, today + timedelta(days=30))
    owned = await _book(session, EYE)
    session.add(LibraryItem(book_id=owned.id, path="Jordan/Eye"))
    await session.flush()
    question = await ask_question(
        session, wish, QuestionReason.IN_LIBRARY, by=None, offer_book=owned, now=now
    )
    # Audible moves the day while the question waits.
    await add_edition(session, _on(STANDALONE, today + timedelta(days=90)), today=today)
    # "Yes" for a moment: the request takes the book in the library, then goes back.
    await answer_question(session, question, QuestionAnswer.YES, user=anna, today=today, now=now)
    assert wish.book_id == owned.id
    if taken_back == "undone":
        await undo_answer(session, question, user=anna, today=today)
        await answer_question(session, question, QuestionAnswer.NO, user=anna, today=today, now=now)
    else:
        await change_answer(session, question, QuestionAnswer.NO, user=anna, today=today, now=now)
    await session.refresh(wish, ["book"])
    assert wish.status is WishStatus.PENDING

    # The request has its book since it was made: the move is news to the person.
    assert await ask_by_itself(session, general=GENERAL, now=now) == 1
    moved = (await _questions(session))[-1]
    assert moved.reason is QuestionReason.NOT_RELEASED
    assert moved.params == {
        "release_date": (today + timedelta(days=90)).isoformat(),
        "before": (today + timedelta(days=30)).isoformat(),
    }


async def test_moved_release_days_count_toward_the_few_per_run(session: AsyncSession) -> None:
    now = datetime.now(UTC)
    today = now.date()
    for metadata in (RAD_1, RAD_2, RAD_3, STANDALONE):
        await _announced(session, metadata, today + timedelta(days=30))
        await add_edition(session, _on(metadata, today + timedelta(days=90)), today=today)

    assert await ask_by_itself(session, general=GENERAL, now=now) == MAX_ASKED_PER_RUN
    assert await ask_by_itself(session, general=GENERAL, now=now + timedelta(hours=1)) == 1


@pytest.fixture
def cipher(tmp_path: Path) -> SecretCipher:
    return SecretCipher.load_or_create(tmp_path / "secret.key")


async def test_the_job_asks_only_while_the_switch_is_on(
    session_factory: async_sessionmaker[AsyncSession], cipher: SecretCipher
) -> None:
    store = SettingsStore(session_factory, cipher)
    await store.load()
    async with session_factory() as session:
        wish = await wish_book(session, await _book(session, RAD_2), requested_by="anna")
        english = await _book(session, EYE)
        wish.fallback_state = FallbackState.SUGGESTED
        wish.fallback_book_id = english.id
        await session.commit()
    runner = QuestionRunner(session_factory=session_factory, settings_store=store)
    context = JobContext(job_id=1, kind=QUESTIONS_CHECK, payload={}, attempt=1, max_attempts=1)

    await store.update("general", {"fallback_language": "en"})
    await store.update("portal", {"ask_automatically": False})
    assert (await runner.run(context) or {}).get("asked") == 0
    await store.update("portal", {"ask_automatically": True})
    assert (await runner.run(context) or {}).get("asked") == 1


async def test_the_job_keeps_what_it_closed_when_asking_fails(
    session_factory: async_sessionmaker[AsyncSession],
    cipher: SecretCipher,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = SettingsStore(session_factory, cipher)
    await store.load()
    await store.update("general", {"fallback_language": "en"})
    async with session_factory() as session:
        wish = await wish_book(session, await _book(session, RAD_2), requested_by="anna")
        wish.fallback_state = FallbackState.SUGGESTED
        wish.fallback_book_id = (await _book(session, EYE)).id
        await session.flush()
        assert await ask_by_itself(session, general=GENERAL, now=datetime.now(UTC)) == 1
        wish.status = WishStatus.CANCELLED
        await session.commit()

    async def broken(*_args: object, **_kwargs: object) -> int:
        raise RuntimeError("asking failed")

    monkeypatch.setattr("audioarr.jobs.questions.ask_by_itself", broken)
    runner = QuestionRunner(session_factory=session_factory, settings_store=store)
    context = JobContext(job_id=1, kind=QUESTIONS_CHECK, payload={}, attempt=1, max_attempts=1)
    with pytest.raises(RuntimeError):
        await runner.run(context)

    async with session_factory() as session:
        [question] = await _questions(session)
        assert question.state is QuestionState.OBSOLETE


async def test_a_day_that_was_open_is_not_a_moved_release_day(session: AsyncSession) -> None:
    now = datetime.now(UTC)
    today = now.date()
    await _announced(session, STANDALONE, date(2200, 1, 1))
    assert await ask_by_itself(session, general=GENERAL, now=now) == 0

    # The day is set, far ahead: nothing moved, the request goes on waiting.
    await add_edition(session, _on(STANDALONE, today + timedelta(days=90)), today=today)
    assert await ask_by_itself(session, general=GENERAL, now=now) == 0

    # A real move after that is asked about as ever.
    await add_edition(session, _on(STANDALONE, today + timedelta(days=150)), today=today)
    assert await ask_by_itself(session, general=GENERAL, now=now) == 1
    [question] = await _questions(session)
    assert question.params["before"] == (today + timedelta(days=90)).isoformat()
