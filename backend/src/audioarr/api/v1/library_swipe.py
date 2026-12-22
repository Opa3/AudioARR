"""Go through the proposals of the library check one card at a time (swipe mode).

``GET /library/swipe`` deals the next cards: per book folder the proposal of the check, the dry
run of its move, a link to Audible and the check by the language model. With a provider set up,
a card is dealt once the model has looked at the folder; ``POST /library/swipe/prepare`` starts
those checks in the background (``ai.library_check_ahead``).

``POST /library/swipe/{id}`` stores the decision: ``approve`` (swipe right), ``keep`` (swipe
left, the "So lassen" of the review page) or ``reset``. An approval moves nothing.
``POST /library/swipe/move`` plans all approved books again and starts one run, the same safe
way as ``POST /library/moves``: only ``rename``, with undo.
"""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.api.deps import AiDep, CurrentUserDep, JobsDep, SessionDep, SettingsStoreDep
from audioarr.api.v1.ai import AiTaskOut, task_out
from audioarr.api.v1.library_moves import MoveStepOut, RunOut, run_out, step_out
from audioarr.api.v1.library_review import ReviewItem, item_out
from audioarr.core.ai import AiService
from audioarr.core.library import swipe
from audioarr.core.library.swipe import Card, Decision, SwipeError, UnknownCardError
from audioarr.db.base import utcnow
from audioarr.db.models import Job
from audioarr.jobs import ai as ai_jobs
from audioarr.jobs.ai import CheckState, LastCheck
from audioarr.jobs.kinds import queue_moves

router = APIRouter()

MAX_CARDS = 20
SHOWN = frozenset({CheckState.READY, CheckState.FAILED})
"""A card is dealt once its check is through, however it ended."""


class SwipeStatus(BaseModel):
    waiting: int
    """Cards nobody decided on."""
    ready: int
    """Of these, the ones the language model is through with."""
    checking: int
    """Of these, the ones whose check is queued or running."""
    approved: int
    """Approved moves that wait for the run."""
    ai_configured: bool
    ai_limit: str | None
    """Why no folder is checked right now (a limit of the AI settings), in German."""


class SwipeCard(BaseModel):
    item: ReviewItem
    cover_url: str | None
    audible_url: str | None
    """The book the check took the folder for, at Audible; a search when it has no ASIN."""
    step: MoveStepOut
    """The dry run of this move alone."""
    ai_state: CheckState | None
    """``None``: no provider is set up, nothing is checked."""
    check: AiTaskOut | None
    """The newest check of the folder (``LibraryCheckAdvice`` in ``value``)."""


class SwipeDeck(BaseModel):
    status: SwipeStatus
    cards: list[SwipeCard]


class DecisionRequest(BaseModel):
    decision: Decision


class DecisionOut(BaseModel):
    accepted: bool
    """``false``: the book cannot be moved now, see ``step``; nothing was approved."""
    step: MoveStepOut | None
    status: SwipeStatus


class SwipeRun(BaseModel):
    run: RunOut | None
    """``None``: none of the approved books could be moved."""
    refused: list[MoveStepOut]
    """Approved books that were left out, with the reason. They are cards again."""
    status: SwipeStatus


async def _checks(session: AsyncSession, ai: AiService, cards: list[Card]) -> dict[int, LastCheck]:
    if not ai.configured:
        return {}
    return await ai_jobs.last_library_checks(
        session, [item for _check, item in cards], series_for=swipe.unnumbered(cards)
    )


def _state(ai: AiService, checks: dict[int, LastCheck], item_id: int) -> CheckState | None:
    if not ai.configured:
        return None
    last = checks.get(item_id)
    return last.state if last is not None else CheckState.NONE


async def _status(
    session: AsyncSession,
    ai: AiService,
    cards: list[Card] | None = None,
    checks: dict[int, LastCheck] | None = None,
) -> SwipeStatus:
    if cards is None:
        cards = await swipe.waiting(session)
    if checks is None:
        checks = await _checks(session, ai, cards)
    states = [_state(ai, checks, item.id) for _check, item in cards]
    return SwipeStatus(
        waiting=len(cards),
        ready=sum(state is None or state in SHOWN for state in states),
        checking=sum(state is CheckState.RUNNING for state in states),
        approved=len(await swipe.approved(session)),
        ai_configured=ai.configured,
        ai_limit=await ai.limit_reason() if ai.configured else None,
    )


@router.get("")
async def deal(
    session: SessionDep,
    store: SettingsStoreDep,
    ai: AiDep,
    limit: Annotated[int, Query(ge=1, le=MAX_CARDS)] = 5,
    exclude: Annotated[
        list[int] | None, Query(description="Cards put aside for later", max_length=500)
    ] = None,
    unchecked: Annotated[
        bool, Query(description="Also cards the language model has not checked (yet)")
    ] = False,
) -> SwipeDeck:
    """The next cards, by path. Changes nothing; the dry run only reads."""
    now = utcnow()
    cards = await swipe.waiting(session)
    checks = await _checks(session, ai, cards)
    aside = set(exclude or [])

    def shown(card: Card) -> bool:
        state = _state(ai, checks, card[1].id)
        return state is None or state in SHOWN

    # Checked cards first, so nobody waits for the model while cards are ready.
    dealt = [card for card in cards if card[1].id not in aside and shown(card)]
    if unchecked:
        dealt += [card for card in cards if card[1].id not in aside and not shown(card)]
    dealt = dealt[:limit]

    pile = await swipe.approved(session)
    covers = await swipe.covers(session, [item.id for _check, item in dealt])
    jobs = {
        item.id: await session.get(Job, checks[item.id].job_id)
        for _check, item in dealt
        if item.id in checks
    }
    out: list[SwipeCard] = []
    for check, item in dealt:
        step = await swipe.plan_card(session, store.current.library, (check, item), pile)
        job = jobs.get(item.id)
        out.append(
            SwipeCard(
                item=item_out(check, item, now),
                cover_url=covers.get(item.id),
                audible_url=swipe.audible_url(check),
                step=step_out(step),
                ai_state=_state(ai, checks, item.id),
                check=task_out(job) if job is not None else None,
            )
        )
    return SwipeDeck(status=await _status(session, ai, cards, checks), cards=out)


@router.get("/status")
async def swipe_status(session: SessionDep, ai: AiDep) -> SwipeStatus:
    """How many cards wait and how far the language model is. Cheap enough to ask every few
    seconds while it checks."""
    return await _status(session, ai)


@router.post("/prepare")
async def prepare(
    session: SessionDep, ai: AiDep, jobs: JobsDep, user: CurrentUserDep
) -> SwipeStatus:
    """Let the language model check the cards in the background, the next ones first, a few at
    a time and one after the other, and after them the books without a volume number that lie
    in a series folder: it decides their series, which can make them cards. It goes on when
    the page is closed and stops at the limits of the AI settings. Without a provider nothing
    happens."""
    current = await _status(session, ai)
    if (
        ai.configured
        and current.ai_limit is None
        and (
            current.ready < current.waiting
            or await ai_jobs.series_decisions_due(session, now=utcnow())
        )
    ):
        await ai_jobs.queue_check_ahead(jobs, actor=user.name)
    return current


@router.get("/approved")
async def approved(session: SessionDep) -> list[ReviewItem]:
    """The approved moves that wait for the run, by path."""
    now: datetime = utcnow()
    return [item_out(check, item, now) for check, item in await swipe.approved(session)]


@router.post("/move", status_code=status.HTTP_202_ACCEPTED)
async def move_approved(
    session: SessionDep,
    store: SettingsStoreDep,
    queue: JobsDep,
    ai: AiDep,
    user: CurrentUserDep,
) -> SwipeRun:
    """Move every approved book to where the check puts it, as one run. Plans again first;
    books that may not be moved now are left out and listed under ``refused``."""
    try:
        run_id, moves, refused = await swipe.start_approved(
            session, store.current.library, user=user.name
        )
    except SwipeError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    if moves:
        await queue_moves(queue, run_id, session=session)
    await session.commit()
    return SwipeRun(
        run=run_out(moves) if moves else None,
        refused=[step_out(step) for step in refused],
        status=await _status(session, ai),
    )


@router.post("/{item_id}")
async def decide(
    item_id: int,
    body: DecisionRequest,
    session: SessionDep,
    store: SettingsStoreDep,
    ai: AiDep,
    user: CurrentUserDep,
) -> DecisionOut:
    """Store the decision for one card. ``approve`` checks on the disk first whether the book
    can be moved; if not, nothing is approved and ``step`` says why."""
    try:
        refused = await swipe.decide(
            session,
            store.current.library,
            item_id,
            body.decision,
            user=user.name,
            now=utcnow(),
        )
    except UnknownCardError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except SwipeError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    await session.commit()
    return DecisionOut(
        accepted=refused is None,
        step=step_out(refused.step) if refused is not None else None,
        status=await _status(session, ai),
    )
