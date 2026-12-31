"""The full check of the library (``jobs/full_check.py``, ``docs/bibliothek.md``).

Admin only. ``POST /library/full-check`` starts it, ``GET`` says how far it is and what stands
out, ``POST /library/full-check/cancel`` stops it. The check only reads the folders; the one
thing it may change is what a single AI check changes too: with ``library.auto_match`` a folder
without a book is linked when the answer is sure.
"""

from fastapi import APIRouter, HTTPException, status

from audioarr.api.deps import AiDep, CurrentUserDep, FullCheckDep
from audioarr.jobs.full_check import FullCheckStatus

router = APIRouter()


@router.get("")
async def get_full_check(full_check: FullCheckDep) -> FullCheckStatus:
    """The newest run with what stands out, and what a new one would cost."""
    return await full_check.status()


@router.post(
    "",
    status_code=status.HTTP_202_ACCEPTED,
    responses={status.HTTP_409_CONFLICT: {"description": "no AI provider configured"}},
)
async def start_full_check(
    full_check: FullCheckDep, ai: AiDep, user: CurrentUserDep
) -> FullCheckStatus:
    """Check every book once more. A run that is under way goes on."""
    if not ai.configured:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Es ist kein KI-Anbieter eingerichtet (Einstellungen, KI und Websuche)",
        )
    await full_check.start(actor=user.name)
    return await full_check.status()


@router.post("/cancel")
async def cancel_full_check(full_check: FullCheckDep) -> FullCheckStatus:
    """Stop the run. Checks under way are finished."""
    await full_check.cancel()
    return await full_check.status()
