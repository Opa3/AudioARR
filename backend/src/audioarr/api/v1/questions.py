"""Questions of a request to the person who asked for it (``core/questions.py``).

People see and answer the questions about their own requests: answer, change the answer, take
it back. Whoever manages requests asks instead of rejecting, changes the words of an open
question or withdraws it, and sees the questions of everyone. Which admin asked is never shown
to people without that right ("Ein Admin fragt").
"""

from collections.abc import Sequence
from datetime import date
from typing import Annotated, Any, Literal, NoReturn

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.api.deps import (
    CurrentUserDep,
    JobsDep,
    MetadataDep,
    PipelineDep,
    SessionDep,
    SettingsStoreDep,
)
from audioarr.api.roles import allow, for_users
from audioarr.api.v1.personal import own_user
from audioarr.api.v1.schemas import QuestionOut, WishOut
from audioarr.api.v1.views import question_out, question_output_options
from audioarr.api.v1.wishes import _load as load_wish
from audioarr.api.v1.wishes import _out as wish_output
from audioarr.core.auth import Principal
from audioarr.core.catalog import CatalogError, add_edition
from audioarr.core.permissions import Permission
from audioarr.core.question_state import ADMIN_REASONS
from audioarr.core.questions import (
    MAX_TEXT,
    Answered,
    QuestionConflict,
    QuestionError,
    answer_question,
    ask_question,
    change_answer,
    edit_question,
    questions_of,
    undo_answer,
    withdraw_question,
)
from audioarr.core.settings import SettingsStore
from audioarr.db.base import utcnow
from audioarr.db.models import (
    Book,
    Edition,
    QuestionAnswer,
    QuestionReason,
    QuestionState,
    User,
    Wish,
    WishQuestion,
    WishStatus,
)
from audioarr.integrations.base import IntegrationError
from audioarr.jobs.kinds import queue_request_tags
from audioarr.jobs.pipeline import WishPipeline
from audioarr.jobs.queue import JobQueue

router = APIRouter()


class AnswerIn(BaseModel):
    answer: QuestionAnswer
    text: str | None = Field(default=None, max_length=MAX_TEXT)
    """Own words: needed for "Antworten" on a question in an admin's words."""


class AnsweredOut(BaseModel):
    question: QuestionOut
    wish: WishOut
    """The request as it is after the answer."""


class AskIn(BaseModel):
    wish_id: int
    reason: QuestionReason
    text: str | None = Field(default=None, max_length=MAX_TEXT)
    offer_book_id: int | None = None
    offer_edition_id: int | None = None
    offer_edition_asin: str | None = Field(default=None, min_length=10, max_length=10)
    """An edition from the catalog search (Audible), e.g. the collection; taken into the
    catalog. Instead of ``offer_edition_id``."""


class AskManyIn(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=500)
    reason: Literal[QuestionReason.OWN_QUESTION, QuestionReason.NOT_POSSIBLE]
    text: str | None = Field(default=None, max_length=MAX_TEXT)


class QuestionTextIn(BaseModel):
    text: str | None = Field(default=None, max_length=MAX_TEXT)


class AskFailure(BaseModel):
    wish_id: int
    message: str


class AskManyOut(BaseModel):
    done: list[int]
    failed: list[AskFailure]


def _manages(user: Principal) -> bool:
    return user.can(Permission.MANAGE_REQUESTS)


def _sees_all(user: Principal) -> bool:
    return _manages(user) or user.can(Permission.VIEW_REQUESTS)


def _today() -> date:
    return utcnow().date()


async def _load(session: AsyncSession, question_id: int, user: Principal) -> WishQuestion:
    """The question; for people without the right to see all requests only their own."""
    question = await session.scalar(
        select(WishQuestion)
        .where(WishQuestion.id == question_id)
        .options(*question_output_options())
        .execution_options(populate_existing=True)
    )
    if question is None or not (_sees_all(user) or _owner(question, user)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Frage {question_id} gibt es nicht")
    return question


def _owner(question: WishQuestion, user: Principal) -> bool:
    wish = question.wish
    root = wish.parent if wish.parent is not None else wish
    return user.name in {wish.requested_by, root.requested_by}


@router.get("")
@for_users
async def list_questions(
    session: SessionDep,
    user: CurrentUserDep,
    state: Annotated[Literal["open", "answered", "all"], Query()] = "open",
    wish_id: Annotated[int | None, Query()] = None,
    mine: Annotated[bool, Query()] = False,
) -> list[QuestionOut]:
    """Questions, newest first: ``open`` the ones that wait for an answer, ``answered`` the
    answered ones, ``all`` also withdrawn and obsolete ones. People see the questions about
    their own requests; whoever may see all requests sees everyone's unless ``mine``.
    ``wish_id``: about this request and its volumes."""
    login = None if _sees_all(user) and not mine else user.name
    stored: Sequence[QuestionState] | None = {
        "open": [QuestionState.OPEN],
        "answered": [QuestionState.ANSWERED],
        "all": None,
    }[state]
    rows = await questions_of(
        session, login=login, states=stored, wish_id=wish_id, options=question_output_options()
    )
    today = _today()
    manager = _manages(user)
    outs = [
        await question_out(session, question, manager=manager, today=today) for question in rows
    ]
    if state == "open":
        outs = [out for out in outs if out.state is QuestionState.OPEN]
    return outs


@router.get("/{question_id}")
@for_users
async def get_question(question_id: int, session: SessionDep, user: CurrentUserDep) -> QuestionOut:
    question = await _load(session, question_id, user)
    return await question_out(session, question, manager=_manages(user), today=_today())


_ANSWER_RESPONSES: dict[int | str, dict[str, Any]] = {
    status.HTTP_403_FORBIDDEN: {"description": "only the person who asked for it answers"},
    status.HTTP_409_CONFLICT: {"description": "no longer possible"},
}


@router.post("/{question_id}/answer", responses=_ANSWER_RESPONSES)
@for_users
async def answer(
    question_id: int,
    body: AnswerIn,
    session: SessionDep,
    store: SettingsStoreDep,
    pipeline: PipelineDep,
    jobs: JobsDep,
    user: CurrentUserDep,
) -> AnsweredOut:
    """Answer with the first (``yes``) or the second button (``no``)."""
    question, person = await _answering(session, question_id, user)
    try:
        done = await answer_question(
            session, question, body.answer, user=person, text=body.text, today=_today()
        )
    except QuestionError as exc:
        _refuse(exc)
    return await _answered(session, store, pipeline, jobs, user, done)


@router.put("/{question_id}/answer", responses=_ANSWER_RESPONSES)
@for_users
async def change(
    question_id: int,
    body: AnswerIn,
    session: SessionDep,
    store: SettingsStoreDep,
    pipeline: PipelineDep,
    jobs: JobsDep,
    user: CurrentUserDep,
) -> AnsweredOut:
    """Answer again: the first answer is taken back, the new one applies."""
    question, person = await _answering(session, question_id, user)
    try:
        done = await change_answer(
            session, question, body.answer, user=person, text=body.text, today=_today()
        )
    except QuestionError as exc:
        _refuse(exc)
    return await _answered(session, store, pipeline, jobs, user, done)


@router.delete("/{question_id}/answer", responses=_ANSWER_RESPONSES)
@for_users
async def undo(
    question_id: int,
    session: SessionDep,
    store: SettingsStoreDep,
    pipeline: PipelineDep,
    jobs: JobsDep,
    user: CurrentUserDep,
) -> AnsweredOut:
    """Take the answer back ("Rückgängig"): the request is as before, the question open."""
    question, person = await _answering(session, question_id, user)
    try:
        done = await undo_answer(session, question, user=person, today=_today())
    except QuestionError as exc:
        _refuse(exc)
    return await _answered(session, store, pipeline, jobs, user, done)


async def _answering(
    session: AsyncSession, question_id: int, user: Principal
) -> tuple[WishQuestion, User]:
    question = await _load(session, question_id, user)
    if not _owner(question, user):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Antworten kann nur, wer das Hörbuch angefragt hat"
        )
    return question, await own_user(session, user)


def _refuse(exc: QuestionError) -> NoReturn:
    code = (
        status.HTTP_409_CONFLICT
        if isinstance(exc, QuestionConflict)
        else status.HTTP_422_UNPROCESSABLE_CONTENT
    )
    raise HTTPException(code, str(exc)) from None


async def _answered(
    session: AsyncSession,
    store: SettingsStore,
    pipeline: WishPipeline,
    jobs: JobQueue,
    user: Principal,
    done: Answered,
) -> AnsweredOut:
    question_id = done.question.id
    request_id = done.question.wish.parent_id or done.question.wish_id
    if done.to_search:
        await pipeline.enqueue_search(done.to_search, session=session)
    wish = done.question.wish
    if wish.status == WishStatus.FULFILLED and wish.book_id is not None:
        # "Ja, jetzt hören": the person's own account in Audiobookshelf shows the book soon.
        await queue_request_tags(jobs, [wish.book_id], session=session)
    await session.commit()
    question = await _load(session, question_id, user)
    return AnsweredOut(
        question=await question_out(session, question, manager=_manages(user), today=_today()),
        wish=await wish_output(session, store, await load_wish(session, request_id), user),
    )


# --- Whoever manages requests -------------------------------------------------------------


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses={status.HTTP_409_CONFLICT: {"description": "not possible now"}},
)
@allow(Permission.MANAGE_REQUESTS)
async def ask(
    body: AskIn, session: SessionDep, metadata: MetadataDep, user: CurrentUserDep
) -> QuestionOut:
    """Ask the person who requested a wish instead of rejecting it ("Nachfragen"), while it
    waits for approval. ``not_possible`` rejects it underneath, with ``text`` as the reason."""
    if body.reason not in ADMIN_REASONS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Diese Frage stellt AudioARR selbst"
        )
    wish = await session.get(Wish, body.wish_id)
    if wish is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Wunsch {body.wish_id} gibt es nicht")
    offer_book = await session.get(Book, body.offer_book_id) if body.offer_book_id else None
    offer_edition = (
        await session.get(Edition, body.offer_edition_id) if body.offer_edition_id else None
    )
    if body.offer_edition_asin is not None:
        try:
            found = await metadata.get_edition(body.offer_edition_asin)
        except IntegrationError as exc:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
        if found is None:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, f"Audible kennt {body.offer_edition_asin} nicht"
            )
        try:
            offer_edition = await add_edition(session, found)
        except CatalogError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    if (body.offer_book_id and offer_book is None) or (
        body.offer_edition_id and offer_edition is None
    ):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Das Angebot gibt es nicht")
    try:
        question = await ask_question(
            session,
            wish,
            body.reason,
            by=user.name,
            text=body.text,
            offer_book=offer_book,
            offer_edition=offer_edition,
        )
    except QuestionError as exc:
        _refuse(exc)
    await session.commit()
    loaded = await _load(session, question.id, user)
    return await question_out(session, loaded, manager=True, today=_today())


@router.post("/bulk")
@allow(Permission.MANAGE_REQUESTS)
async def ask_many(body: AskManyIn, session: SessionDep, user: CurrentUserDep) -> AskManyOut:
    """Ask several requesters the same in own words, or turn several wishes down with a
    reason ("Geht gerade nicht")."""
    done: list[int] = []
    failed: list[AskFailure] = []
    for wish_id in dict.fromkeys(body.ids):
        wish = await session.get(Wish, wish_id)
        if wish is None:
            failed.append(AskFailure(wish_id=wish_id, message=f"Wunsch {wish_id} gibt es nicht"))
            continue
        try:
            await ask_question(session, wish, body.reason, by=user.name, text=body.text)
        except QuestionError as exc:
            failed.append(AskFailure(wish_id=wish_id, message=str(exc)))
            continue
        done.append(wish_id)
    await session.commit()
    return AskManyOut(done=done, failed=failed)


@router.patch("/{question_id}", responses={status.HTTP_409_CONFLICT: {"description": "closed"}})
@allow(Permission.MANAGE_REQUESTS)
async def edit(
    question_id: int, body: QuestionTextIn, session: SessionDep, user: CurrentUserDep
) -> QuestionOut:
    """Change the words of an open question; ``null`` lets the app word it again."""
    question = await _load(session, question_id, user)
    try:
        await edit_question(session, question, text=body.text, by=user.name)
    except QuestionError as exc:
        _refuse(exc)
    await session.commit()
    loaded = await _load(session, question_id, user)
    return await question_out(session, loaded, manager=True, today=_today())


@router.delete("/{question_id}", responses={status.HTTP_409_CONFLICT: {"description": "closed"}})
@allow(Permission.MANAGE_REQUESTS)
async def withdraw(question_id: int, session: SessionDep, user: CurrentUserDep) -> QuestionOut:
    """Take an open question back. Taking back "Geht gerade nicht" lets the wish wait for
    approval again."""
    question = await _load(session, question_id, user)
    try:
        await withdraw_question(session, question, by=user.name)
    except QuestionError as exc:
        _refuse(exc)
    await session.commit()
    loaded = await _load(session, question_id, user)
    return await question_out(session, loaded, manager=True, today=_today())
