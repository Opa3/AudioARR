"""Questions to the person who asked for a request (``core/questions.py``)."""

from datetime import date, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.catalog import add_edition, add_series
from audioarr.core.question_state import admin_counts, asked_requests, still_open
from audioarr.core.question_words import question_sentence
from audioarr.core.questions import (
    QuestionConflict,
    QuestionError,
    answer_question,
    ask_question,
    can_change,
    change_answer,
    change_refusal,
    close_obsolete,
    open_count,
    remind_due,
    undo_answer,
    withdraw_question,
)
from audioarr.core.types import EditionKind
from audioarr.core.wishes import approve_wish, change_awaiting_wish, wish_book, wish_series
from audioarr.db.base import utcnow
from audioarr.db.models import (
    Book,
    Edition,
    FallbackState,
    HistoryEvent,
    LibraryItem,
    QuestionAnswer,
    QuestionReason,
    QuestionState,
    SeriesFollow,
    User,
    WatchlistItem,
    Wish,
    WishStatus,
    WishVersion,
)
from audioarr.integrations.metadata.base import EditionMetadata

from ..fakes import RAD_1, RAD_2, RAD_BOX, STANDALONE, edition, rad_der_zeit_series

TODAY = date(2026, 11, 24)
YES, NO = QuestionAnswer.YES, QuestionAnswer.NO


async def _book(session: AsyncSession, metadata: EditionMetadata = RAD_2) -> Book:
    added = await add_edition(session, metadata)
    return await session.get_one(Book, added.book_id)


async def _anna(session: AsyncSession) -> User:
    user = User(login="anna", role="user")
    session.add(user)
    await session.flush()
    return user


def _now(thing: object, *names: str) -> Any:
    """What ``thing`` holds now, past the narrowing of an earlier assert on it."""
    values = tuple(getattr(thing, name) for name in names)
    return values[0] if len(values) == 1 else values


async def _events(session: AsyncSession, event_type: str) -> list[HistoryEvent]:
    return list(
        await session.scalars(
            select(HistoryEvent)
            .where(HistoryEvent.event_type == event_type)
            .order_by(HistoryEvent.id)
        )
    )


async def test_an_admin_asks_in_own_words_and_the_answer_is_kept(session: AsyncSession) -> None:
    anna = await _anna(session)
    wish = await wish_book(session, await _book(session), requested_by="anna", needs_approval=True)

    with pytest.raises(QuestionError, match="was du fragen willst"):
        await ask_question(session, wish, QuestionReason.OWN_QUESTION, by="alex", text="  ")
    question = await ask_question(
        session, wish, QuestionReason.OWN_QUESTION, by="alex", text=" Lieber gekürzt? "
    )

    assert (question.state, question.text, question.asked_by) == (
        QuestionState.OPEN,
        "Lieber gekürzt?",
        "alex",
    )
    [asked] = await _events(session, "wish.asked")
    assert asked.data["logins"] == ["anna"]
    assert asked.data["asked_by"] == "admin"
    assert await open_count(session, "anna", today=TODAY) == 1
    with pytest.raises(QuestionError, match="Antwort dazu"):
        await answer_question(session, question, YES, user=anna, today=TODAY)

    done = await answer_question(
        session, question, YES, user=anna, text="Nein, ungekürzt bitte", today=TODAY
    )

    assert done.to_search == []
    assert (question.state, question.answer_text) == (
        QuestionState.ANSWERED,
        "Nein, ungekürzt bitte",
    )
    # The admin decides after reading the answer.
    assert wish.status is WishStatus.AWAITING_APPROVAL
    [answered] = await _events(session, "wish.answered")
    assert answered.data["text"] == "Nein, ungekürzt bitte"
    assert await open_count(session, "anna", today=TODAY) == 0


async def test_who_asks_what_and_when(session: AsyncSession) -> None:
    book = await _book(session)
    wish = await wish_book(session, book, requested_by="anna", needs_approval=True)

    with pytest.raises(QuestionError, match="AudioARR selbst"):
        await ask_question(session, wish, QuestionReason.ABRIDGED_ONLY, by="alex")
    with pytest.raises(QuestionConflict, match="solange es nach dem Buch sucht"):
        await ask_question(session, wish, QuestionReason.ABRIDGED_ONLY, by=None)
    with pytest.raises(QuestionError, match="Hörspiel-Ausgabe"):
        await ask_question(session, wish, QuestionReason.AUDIO_DRAMA_ONLY, by="alex")
    await approve_wish(session, wish, by="alex")
    with pytest.raises(QuestionConflict, match="auf Freigabe wartet"):
        await ask_question(session, wish, QuestionReason.OWN_QUESTION, by="alex", text="?")

    nobody = await wish_book(session, await _book(session, STANDALONE))
    with pytest.raises(QuestionError, match="niemand angefragt"):
        await ask_question(session, nobody, QuestionReason.ABRIDGED_ONLY, by=None)


async def test_a_continuing_answer_approves_and_can_be_taken_back(session: AsyncSession) -> None:
    anna = await _anna(session)
    book = await _book(session)
    box = await _book(session, RAD_BOX)
    wish = await wish_book(session, book, requested_by="anna", needs_approval=True)
    question = await ask_question(
        session, wish, QuestionReason.COLLECTION_ONLY, by="alex", offer_book=box
    )
    assert question.params["title"] == box.title

    done = await answer_question(session, question, YES, user=anna, today=TODAY)

    assert done.to_search == [wish.id]
    assert (wish.status, wish.book_id) == (WishStatus.PENDING, box.id)
    [approved] = await _events(session, "wish.approved")
    assert (approved.actor, approved.data["by_answer"]) == ("user:alex", True)
    assert can_change(question, wish)

    wish.status = WishStatus.NOT_FOUND  # searched meanwhile: still changeable
    changed = await change_answer(session, question, NO, user=anna, today=TODAY)

    assert changed.to_search == [wish.id]
    assert (wish.status, wish.book_id) == (WishStatus.PENDING, book.id)
    assert question.answer is NO

    await undo_answer(session, question, user=anna, today=TODAY)

    assert (wish.status, wish.book_id) == (WishStatus.AWAITING_APPROVAL, book.id)
    assert _now(question, "state", "answer", "undo") == (QuestionState.OPEN, None, None)
    assert len(await _events(session, "wish.answer_undone")) == 1

    await answer_question(session, question, NO, user=anna, today=TODAY)
    wish.status = WishStatus.DOWNLOADING
    assert not can_change(question, wish)
    with pytest.raises(QuestionConflict, match="nicht mehr ändern"):
        await undo_answer(session, question, user=anna, today=TODAY)


async def test_audio_drama_and_another_narration(session: AsyncSession) -> None:
    anna = await _anna(session)
    book = await _book(session)
    drama = await add_edition(
        session,
        edition(
            "B0RADDRAMA",
            "Die Jagd beginnt",
            series=(("Das Rad der Zeit", "2", "B0RADSER01"),),
            kind=EditionKind.AUDIO_DRAMA,
            narrators=("Viele",),
        ),
    )
    assert drama.book_id == book.id
    wish = await wish_book(session, book, requested_by="anna", needs_approval=True)
    question = await ask_question(
        session, wish, QuestionReason.AUDIO_DRAMA_ONLY, by="alex", offer_edition=drama
    )

    await answer_question(session, question, YES, user=anna, today=TODAY)

    assert (wish.status, wish.edition_id) == (WishStatus.PENDING, drama.id)

    other = await wish_book(
        session, await _book(session, STANDALONE), requested_by="anna", needs_approval=True
    )
    other.wanted_narrator = "Helmut Krauss"
    asked = await ask_question(session, other, QuestionReason.OTHER_NARRATOR, by="alex")
    assert asked.params["narrator"] == "Helmut Krauss"

    await answer_question(session, asked, YES, user=anna, today=TODAY)

    assert _now(other, "status", "wanted_narrator") == (WishStatus.PENDING, None)


async def test_no_to_an_audio_drama_ends_the_request(session: AsyncSession) -> None:
    anna = await _anna(session)
    book = await _book(session)
    drama = Edition(
        book_id=book.id, title=book.title, language=book.language, kind=EditionKind.AUDIO_DRAMA
    )
    session.add(drama)
    wish = await wish_book(session, book, requested_by="anna", needs_approval=True)
    question = await ask_question(
        session, wish, QuestionReason.AUDIO_DRAMA_ONLY, by="alex", offer_edition=drama
    )

    await answer_question(session, question, NO, user=anna, today=TODAY)

    assert wish.status is WishStatus.CANCELLED
    await undo_answer(session, question, user=anna, today=TODAY)
    assert _now(wish, "status") is WishStatus.AWAITING_APPROVAL


async def test_only_abridged(session: AsyncSession) -> None:
    anna = await _anna(session)
    wish = await wish_book(session, await _book(session), requested_by="anna")
    question = await ask_question(
        session, wish, QuestionReason.ABRIDGED_ONLY, by=None, params={"runtime_minutes": 360}
    )
    assert question.asked_by is None

    done = await answer_question(session, question, YES, user=anna, today=TODAY)

    assert done.to_search == [wish.id]
    assert wish.wanted_version is WishVersion.ANY
    await change_answer(session, question, NO, user=anna, today=TODAY)
    assert _now(wish, "wanted_version") is WishVersion.UNABRIDGED


async def test_taking_an_answer_back_also_takes_back_what_its_search_did(
    session: AsyncSession,
) -> None:
    anna = await _anna(session)
    wish = await wish_book(session, await _book(session), requested_by="anna")
    wish.status, wish.status_message = WishStatus.NOT_FOUND, "Nichts gefunden"
    question = await ask_question(
        session, wish, QuestionReason.ABRIDGED_ONLY, by=None, params={"runtime_minutes": 360}
    )
    done = await answer_question(session, question, YES, user=anna, today=TODAY)
    assert done.to_search == [wish.id]
    # The search after the answer could not reach the indexer.
    wish.status, wish.status_message = WishStatus.PENDING, "Wartet: Prowlarr antwortet nicht"
    await session.flush()

    await undo_answer(session, question, user=anna, today=TODAY)

    assert (wish.status, wish.status_message, wish.wanted_version) == (
        WishStatus.NOT_FOUND,
        "Nichts gefunden",
        None,
    )


async def test_the_other_language(session: AsyncSession) -> None:
    anna = await _anna(session)
    wish = await wish_book(session, await _book(session), requested_by="anna")
    english = await _book(session, STANDALONE)
    wish.fallback_book_id = english.id
    wish.fallback_state = FallbackState.SUGGESTED
    question = await ask_question(
        session, wish, QuestionReason.OTHER_LANGUAGE, by=None, offer_book=english
    )

    done = await answer_question(session, question, YES, user=anna, today=TODAY)

    assert done.to_search == [wish.id]
    assert wish.fallback_state is FallbackState.READY
    await change_answer(session, question, NO, user=anna, today=TODAY)
    assert _now(wish, "fallback_state", "fallback_book_id") == (FallbackState.DECLINED, None)
    await undo_answer(session, question, user=anna, today=TODAY)
    assert (wish.fallback_state, wish.fallback_book_id) == (FallbackState.SUGGESTED, english.id)


async def test_the_book_in_the_library_answers_the_request(session: AsyncSession) -> None:
    anna = await _anna(session)
    book = await _book(session)
    owned = await _book(session, RAD_1)
    session.add(LibraryItem(book_id=owned.id, path="Robert Jordan/x"))
    wish = await wish_book(session, book, requested_by="anna")
    question = await ask_question(
        session, wish, QuestionReason.IN_LIBRARY, by=None, offer_book=owned
    )
    assert question.params["same_language"] is True

    await answer_question(session, question, YES, user=anna, today=TODAY)

    assert (wish.status, wish.book_id) == (WishStatus.FULFILLED, owned.id)
    [found] = await _events(session, "wish.found_in_library")
    assert found.data["by_question"] == question.id

    undone = await undo_answer(session, question, user=anna, today=TODAY)

    assert (wish.status, wish.book_id) == (WishStatus.PENDING, book.id)
    assert undone.to_search == [wish.id]
    done = await answer_question(session, question, NO, user=anna, today=TODAY)
    assert done.to_search == [wish.id]


async def test_comes_out_later_and_not_found_for_long(session: AsyncSession) -> None:
    anna = await _anna(session)
    wish = await wish_book(session, await _book(session), requested_by="anna")
    question = await ask_question(
        session, wish, QuestionReason.NOT_RELEASED, by=None, params={"release_date": "2027-03-12"}
    )
    assert still_open(question, wish, today=TODAY)
    assert not still_open(question, wish, today=date(2027, 3, 12))

    await answer_question(session, question, NO, user=anna, today=TODAY)

    assert wish.status is WishStatus.CANCELLED
    await undo_answer(session, question, user=anna, today=TODAY)
    long = await wish_book(session, await _book(session, STANDALONE), requested_by="anna")
    asked = await ask_question(
        session, long, QuestionReason.LONG_NOT_FOUND, by=None, params={"days": 30}
    )
    await answer_question(session, asked, YES, user=anna, today=TODAY)
    assert long.status is WishStatus.PENDING


async def test_not_possible_rejects_and_keeps_the_book_in_mind(session: AsyncSession) -> None:
    anna = await _anna(session)
    book = await _book(session)
    wish = await wish_book(session, book, requested_by="anna", needs_approval=True)

    question = await ask_question(
        session, wish, QuestionReason.NOT_POSSIBLE, by="alex", text="Gibt es nicht bei MAM"
    )

    assert (wish.status, wish.status_message) == (
        WishStatus.REJECTED,
        "Abgelehnt: Gibt es nicht bei MAM",
    )
    [rejected] = await _events(session, "wish.rejected")
    assert rejected.data["question_id"] == question.id

    await answer_question(session, question, YES, user=anna, today=TODAY)

    item = await session.scalar(select(WatchlistItem).where(WatchlistItem.user_id == anna.id))
    assert item is not None and item.book_id == book.id
    # Only kept in mind: the release day does not request what an admin just turned down.
    assert item.request_on_release is False
    await change_answer(session, question, NO, user=anna, today=TODAY)
    assert await session.scalar(select(WatchlistItem)) is None
    assert wish.status is WishStatus.REJECTED


async def test_not_possible_for_a_series_follows_it(session: AsyncSession) -> None:
    anna = await _anna(session)
    result = await wish_series(
        session,
        await add_series(session, rad_der_zeit_series()),
        requested_by="anna",
        needs_approval=True,
    )
    wish = result.wish
    question = await ask_question(session, wish, QuestionReason.NOT_POSSIBLE, by="alex")
    assert all(child.status is WishStatus.REJECTED for child in result.created)

    await answer_question(session, question, YES, user=anna, today=TODAY)

    assert await session.scalar(select(SeriesFollow.series_id)) == wish.series_id
    await undo_answer(session, question, user=anna, today=TODAY)
    assert await session.scalar(select(SeriesFollow)) is None


async def test_withdrawing_not_possible_lets_the_wish_wait_again(session: AsyncSession) -> None:
    wish = await wish_book(session, await _book(session), requested_by="anna", needs_approval=True)
    question = await ask_question(session, wish, QuestionReason.NOT_POSSIBLE, by="alex")

    await withdraw_question(session, question, by="alex")

    assert question.state is QuestionState.WITHDRAWN
    assert wish.status is WishStatus.AWAITING_APPROVAL
    with pytest.raises(QuestionConflict):
        await withdraw_question(session, question, by="alex")


async def test_questions_without_their_reason_go_obsolete(session: AsyncSession) -> None:
    wish = await wish_book(session, await _book(session), requested_by="anna", needs_approval=True)
    question = await ask_question(
        session, wish, QuestionReason.OWN_QUESTION, by="alex", text="Hörspiel okay?"
    )
    await approve_wish(session, wish, by="alex")

    assert not still_open(question, wish, today=TODAY)
    assert await close_obsolete(session, now=utcnow()) == 1
    assert question.state is QuestionState.OBSOLETE


async def test_one_reminder_after_a_week(session: AsyncSession) -> None:
    wish = await wish_book(session, await _book(session), requested_by="anna")
    question = await ask_question(session, wish, QuestionReason.LONG_NOT_FOUND, by=None)
    now = question.asked_at

    assert await remind_due(session, now=now + timedelta(days=6)) == 0
    assert await remind_due(session, now=now + timedelta(days=7)) == 1
    assert await remind_due(session, now=now + timedelta(days=8)) == 0

    [reminded] = await _events(session, "wish.question_reminded")
    assert reminded.data["logins"] == ["anna"]
    assert question.reminder_sent_at is not None


async def test_volumes_of_a_series_count_for_the_person(session: AsyncSession) -> None:
    result = await wish_series(
        session, await add_series(session, rad_der_zeit_series()), requested_by="anna"
    )
    volume: Wish = result.created[0]
    await ask_question(session, volume, QuestionReason.LONG_NOT_FOUND, by=None)

    assert await open_count(session, "anna", today=TODAY) == 1
    assert await open_count(session, "berta", today=TODAY) == 0


def test_questions_in_words() -> None:
    def words(reason: QuestionReason, lang: str = "de", **params: object) -> str:
        return question_sentence(
            reason, params, text=None, title="Project Hail Mary", language=lang
        )

    assert words(QuestionReason.NOT_RELEASED, release_date="2027-03-12") == (
        "„Project Hail Mary“ erscheint erst am 12. März 2027. Sollen wir es dann holen?"
    )
    assert words(QuestionReason.NOT_RELEASED, "en", release_date="2027-03-12") == (
        "“Project Hail Mary” comes out on March 12, 2027. Shall we get it then?"
    )
    assert words(QuestionReason.OTHER_LANGUAGE, language="en", wanted_language="de") == (
        "Auf Deutsch gibt es „Project Hail Mary“ noch nicht. Ist die englische Lesung auch okay?"
    )
    assert words(
        QuestionReason.IN_LIBRARY, title="Der Astronaut", language="de", same_language=False
    ) == (
        "Auf Deutsch gibt es das Buch schon in Audiobookshelf, als „Der Astronaut“. Reicht dir das?"
    )
    own = question_sentence(
        QuestionReason.OWN_QUESTION, {}, text="Auch gekürzt?", title="x", language="de"
    )
    assert own == "Ein Admin fragt: „Auch gekürzt?“"
    assert question_sentence(
        QuestionReason.NOT_POSSIBLE, {}, text=None, title="x", language="en"
    ) == ("An admin writes: that is not possible right now, sorry.")


async def test_asking_again_or_turning_down_replaces_the_open_question(
    session: AsyncSession,
) -> None:
    wish = await wish_book(session, await _book(session), requested_by="anna", needs_approval=True)
    first = await ask_question(
        session, wish, QuestionReason.OWN_QUESTION, by="alex", text="Lieber gekürzt?"
    )

    second = await ask_question(
        session, wish, QuestionReason.NOT_POSSIBLE, by="alex", text="Gibt es nicht"
    )

    assert first.state is QuestionState.OBSOLETE and first.closed_at is not None
    assert second.state is QuestionState.OPEN
    assert wish.status is WishStatus.REJECTED
    assert await open_count(session, "anna", today=TODAY) == 1

    # AudioARR does not ask over a question that still has its reason.
    searching = await wish_book(session, await _book(session, STANDALONE), requested_by="anna")
    await ask_question(session, searching, QuestionReason.LONG_NOT_FOUND, by=None)
    with pytest.raises(QuestionConflict, match="schon eine Frage offen"):
        await ask_question(session, searching, QuestionReason.ABRIDGED_ONLY, by=None)


async def test_changing_an_answer_keeps_what_an_admin_changed_since(
    session: AsyncSession,
) -> None:
    anna = await _anna(session)
    wish = await wish_book(session, await _book(session), requested_by="anna", needs_approval=True)
    question = await ask_question(
        session, wish, QuestionReason.OWN_QUESTION, by="alex", text="Gekürzt okay?"
    )
    await answer_question(session, question, YES, user=anna, text="Ja", today=TODAY)
    await change_awaiting_wish(
        session, wish, version=WishVersion.ABRIDGED, narrator="Helmut Krauss", by="alex"
    )

    await change_answer(session, question, YES, user=anna, text="Ja, gerne", today=TODAY)

    assert (wish.wanted_version, wish.wanted_narrator) == (WishVersion.ABRIDGED, "Helmut Krauss")
    assert question.answer_text == "Ja, gerne"


async def test_an_answer_whose_change_was_changed_again_stays(session: AsyncSession) -> None:
    anna = await _anna(session)
    wish = await wish_book(session, await _book(session), requested_by="anna")
    question = await ask_question(session, wish, QuestionReason.ABRIDGED_ONLY, by=None)
    await answer_question(session, question, YES, user=anna, today=TODAY)
    assert wish.wanted_version is WishVersion.ANY

    wish.wanted_version = WishVersion.UNABRIDGED  # someone set it since

    assert not can_change(question, wish)
    with pytest.raises(QuestionConflict, match="nicht mehr ändern"):
        await undo_answer(session, question, user=anna, today=TODAY)


async def test_no_change_while_a_search_runs(session: AsyncSession) -> None:
    anna = await _anna(session)
    wish = await wish_book(session, await _book(session), requested_by="anna", needs_approval=True)
    question = await ask_question(session, wish, QuestionReason.OTHER_NARRATOR, by="alex")
    await answer_question(session, question, YES, user=anna, today=TODAY)
    assert wish.status is WishStatus.PENDING and can_change(question, wish)

    wish.status = WishStatus.SEARCHING

    assert not can_change(question, wish)
    with pytest.raises(QuestionConflict, match="sucht gerade"):
        await undo_answer(session, question, user=anna, today=TODAY)
    wish.status = WishStatus.NOT_FOUND
    await undo_answer(session, question, user=anna, today=TODAY)
    assert wish.status is WishStatus.AWAITING_APPROVAL


async def test_taking_back_opens_no_second_wish_for_a_book(session: AsyncSession) -> None:
    anna = await _anna(session)
    book = await _book(session)
    box = await _book(session, RAD_BOX)
    wish = await wish_book(session, book, requested_by="anna", needs_approval=True)
    question = await ask_question(
        session, wish, QuestionReason.COLLECTION_ONLY, by="alex", offer_book=box
    )
    await answer_question(session, question, YES, user=anna, today=TODAY)
    assert wish.book_id == box.id
    # The volume has no open wish now, so berta may wish it.
    await wish_book(session, book, requested_by="berta")

    with pytest.raises(QuestionConflict, match="andere Anfrage offen"):
        await undo_answer(session, question, user=anna, today=TODAY)
    with pytest.raises(QuestionConflict, match="andere Anfrage offen"):
        await change_answer(session, question, NO, user=anna, today=TODAY)
    assert (wish.book_id, question.answer) == (box.id, YES)


async def test_an_offer_somebody_else_wished_is_refused(session: AsyncSession) -> None:
    box = await _book(session, RAD_BOX)
    await wish_book(session, box, requested_by="berta")
    wish = await wish_book(session, await _book(session), requested_by="anna", needs_approval=True)

    with pytest.raises(QuestionError, match="schon gewünscht"):
        await ask_question(session, wish, QuestionReason.COLLECTION_ONLY, by="alex", offer_book=box)


async def test_an_offer_somebody_else_wished_meanwhile_is_refused_in_portal_words(
    session: AsyncSession,
) -> None:
    anna = await _anna(session)
    box = await _book(session, RAD_BOX)
    wish = await wish_book(session, await _book(session), requested_by="anna", needs_approval=True)
    question = await ask_question(
        session, wish, QuestionReason.COLLECTION_ONLY, by="alex", offer_book=box
    )
    # berta asks for the collection before anna answers.
    await wish_book(session, box, requested_by="berta")

    with pytest.raises(QuestionConflict) as refused:
        await answer_question(session, question, YES, user=anna, today=TODAY)

    assert str(refused.value) == "„Das Rad der Zeit: Band 1 bis 3“ ist schon angefragt"


async def test_withdrawing_opens_no_second_wish_for_a_book(session: AsyncSession) -> None:
    book = await _book(session)
    wish = await wish_book(session, book, requested_by="anna", needs_approval=True)
    question = await ask_question(session, wish, QuestionReason.NOT_POSSIBLE, by="alex")
    await wish_book(session, book, requested_by="berta", needs_approval=True)

    with pytest.raises(QuestionConflict, match="andere Anfrage offen"):
        await withdraw_question(session, question, by="alex")

    assert (question.state, wish.status) == (QuestionState.OPEN, WishStatus.REJECTED)


async def test_taking_back_keeps_what_others_have_on_their_watchlist(
    session: AsyncSession,
) -> None:
    anna = await _anna(session)
    berta = User(login="berta", role="user")
    session.add(berta)
    book = await _book(session)
    wish = await wish_book(session, book, requested_by="anna", needs_approval=True)
    question = await ask_question(session, wish, QuestionReason.NOT_POSSIBLE, by="alex")
    await answer_question(session, question, YES, user=anna, today=TODAY)
    item = await session.scalar(select(WatchlistItem).where(WatchlistItem.user_id == anna.id))
    assert item is not None
    item_id = item.id
    # anna took it off her list by hand; berta's next entry gets the same id.
    await session.delete(item)
    await session.flush()
    session.add(
        WatchlistItem(id=item_id, user_id=berta.id, book_id=(await _book(session, STANDALONE)).id)
    )
    await session.flush()

    await undo_answer(session, question, user=anna, today=TODAY)

    kept = await session.scalar(select(WatchlistItem).where(WatchlistItem.user_id == berta.id))
    assert kept is not None and kept.id == item_id


async def test_taking_back_a_move_drops_what_was_found_for_the_other_book(
    session: AsyncSession,
) -> None:
    anna = await _anna(session)
    book = await _book(session)
    box = await _book(session, RAD_BOX)
    other = await _book(session, STANDALONE)
    wish = await wish_book(session, book, requested_by="anna", needs_approval=True)
    question = await ask_question(
        session, wish, QuestionReason.COLLECTION_ONLY, by="alex", offer_book=box
    )
    await answer_question(session, question, YES, user=anna, today=TODAY)
    # The search for the collection found nothing and remembered a counterpart of it.
    wish.status = WishStatus.NOT_FOUND
    wish.fallback_state = FallbackState.READY
    wish.fallback_book_id = other.id
    wish.fallback_checked_at = utcnow()

    await undo_answer(session, question, user=anna, today=TODAY)

    assert (wish.book_id, wish.status) == (book.id, WishStatus.AWAITING_APPROVAL)
    assert _now(wish, "fallback_state", "fallback_book_id", "fallback_checked_at") == (
        None,
        None,
        None,
    )


async def test_no_change_after_the_search_switched_the_book(session: AsyncSession) -> None:
    anna = await _anna(session)
    wish = await wish_book(session, await _book(session), requested_by="anna", needs_approval=True)
    question = await ask_question(session, wish, QuestionReason.OTHER_NARRATOR, by="alex")
    await answer_question(session, question, YES, user=anna, today=TODAY)

    # It took the other language and that download failed.
    wish.book_id = (await _book(session, STANDALONE)).id
    wish.status = WishStatus.NOT_FOUND

    assert not can_change(question, wish)


async def test_no_change_once_a_newer_question_is_open(session: AsyncSession) -> None:
    anna = await _anna(session)
    box = await _book(session, RAD_BOX)
    wish = await wish_book(session, await _book(session), requested_by="anna", needs_approval=True)
    first = await ask_question(
        session, wish, QuestionReason.OWN_QUESTION, by="alex", text="Lieber gekürzt?"
    )
    await answer_question(session, first, YES, user=anna, text="Egal", today=TODAY)
    await ask_question(session, wish, QuestionReason.COLLECTION_ONLY, by="alex", offer_book=box)

    assert await change_refusal(session, first) == "Inzwischen gibt es eine neue Frage dazu"
    with pytest.raises(QuestionConflict, match="neue Frage"):
        await undo_answer(session, first, user=anna, today=TODAY)
    assert await open_count(session, "anna", today=TODAY) == 1


async def test_an_offer_wished_by_somebody_else_later_goes_obsolete(
    session: AsyncSession,
) -> None:
    box = await _book(session, RAD_BOX)
    wish = await wish_book(session, await _book(session), requested_by="anna", needs_approval=True)
    question = await ask_question(
        session, wish, QuestionReason.COLLECTION_ONLY, by="alex", offer_book=box
    )
    assert await close_obsolete(session, now=utcnow()) == 0

    await wish_book(session, box, requested_by="berta")

    assert await close_obsolete(session, now=utcnow()) == 1
    assert question.state is QuestionState.OBSOLETE


async def test_an_admin_may_change_the_book_after_an_answer(session: AsyncSession) -> None:
    anna = await _anna(session)
    wish = await wish_book(session, await _book(session), requested_by="anna", needs_approval=True)
    question = await ask_question(
        session, wish, QuestionReason.OWN_QUESTION, by="alex", text="Englisch okay?"
    )
    await answer_question(session, question, YES, user=anna, text="Ja", today=TODAY)
    other = await _book(session, STANDALONE)
    await change_awaiting_wish(session, wish, book=other, by="alex")

    assert can_change(question, wish)
    await change_answer(session, question, YES, user=anna, text="Doch lieber nicht", today=TODAY)

    assert (wish.book_id, question.answer_text) == (other.id, "Doch lieber nicht")


async def test_only_questions_someone_can_answer_count_as_waiting(session: AsyncSession) -> None:
    await _anna(session)
    asked = []
    for metadata, login in ((RAD_1, "anna"), (RAD_2, "hermes"), (STANDALONE, "api")):
        wish = await wish_book(session, await _book(session, metadata), requested_by=login)
        wish.status = WishStatus.NOT_FOUND
        await session.flush()
        await ask_question(session, wish, QuestionReason.LONG_NOT_FOUND, by=None)
        asked.append(wish.id)
    anna, agent, api = asked

    # The chat agent answers for its login while Hermes and its reports are on; nobody sees
    # the question of a request made with the API key.
    assert (await admin_counts(session, today=TODAY, agent="hermes")).asked == 2
    assert await asked_requests(session, today=TODAY) == {anna}
    # Each still sees their own.
    assert await asked_requests(session, today=TODAY, login="api") == {api}
    assert await asked_requests(session, today=TODAY, login="hermes") == {agent}
